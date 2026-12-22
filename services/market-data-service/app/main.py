"""SVC-09 market-data-service entry point: REST (8109) and gRPC (9109)."""
import asyncio
from datetime import datetime, timedelta

from agn_common import metrics
from agn_common.app import create_app, outbox_relay_job
from agn_common.consumer import EventConsumer
from agn_common.grpc import ServiceIdentity, grpc_server
from agn_common.logging import get_logger
from agn_common.scheduler import LeaderLock
from agn_proto.agronova.market.v1 import market_pb2_grpc as pbg
from fastapi import FastAPI
from sqlalchemy import text

from app.api import router
from app.covariates import Covariates
from app.grpc_api import MarketServicer
from app.ingest import IST, SERVICE, Ingestor, today_ist
from app.service import MarketService
from app.settings import MarketSettings
from app.source import DataGovSource

log = get_logger(__name__)


async def ingestion_gauge(state) -> None:
    """market_ingestion_last_success_timestamp_seconds from the runs table, so MarketIngestionMissed (RB-09) holds
    across restarts."""
    async with state.engine.connect() as c:
        ts = (await c.execute(text(
            "SELECT extract(epoch FROM max(finished_at)) FROM ingestion_runs "
            "WHERE status IN ('SUCCEEDED', 'PARTIAL')"))).scalar()
    if ts is not None:
        metrics.INGESTION_LAST_SUCCESS.labels(SERVICE).set(float(ts))


async def startup(app: FastAPI) -> None:
    s: MarketSettings = app.state.settings
    app.state.market = MarketService(s, app.state.redis)
    app.state.covariates = Covariates(app.state.sessionmaker)
    app.state.metric_hooks = [ingestion_gauge]
    app.state.tasks = set()
    if not hasattr(app.state, "source_factory"):
        app.state.source_factory = lambda: (DataGovSource(s.datagov_base_url, s.datagov_resource_id, s.datagov_api_key,
                                                          s.datagov_page_size, s.datagov_timeout_s)
                                            if s.datagov_api_key else None)


def handlers(app: FastAPI):
    async def price_ingested(session, env):
        await app.state.market.on_price_ingested(session, env)

    async def forecast_published(session, env):
        await app.state.market.on_forecast_published(session, env)

    return {"market.price.ingested.v1": price_ingested, "forecast.forecast.published.v1": forecast_published}


async def consumer_job(app: FastAPI, stop: asyncio.Event) -> None:
    s: MarketSettings = app.state.settings
    if not s.kafka_enabled:
        return
    consumer = EventConsumer(bootstrap=s.kafka_bootstrap, group_id="market-data-service.market",
                             handlers=handlers(app), maker=app.state.sessionmaker)
    while not stop.is_set():
        try:
            await consumer.run(stop)
        except Exception as exc:
            log.warning("consumer_restart", error=repr(exc))
            await asyncio.sleep(2)


def next_run(now: datetime, times: list[str]) -> datetime:
    """Next scheduled time (IST wall clock) after now."""
    candidates = []
    for day in (0, 1):
        for t in times:
            h, m = map(int, t.split(":"))
            at = (now + timedelta(days=day)).replace(hour=h, minute=m, second=0, microsecond=0)
            if at > now:
                candidates.append(at)
    return min(candidates)


async def ingest_job(app: FastAPI, stop: asyncio.Event) -> None:
    """Daily ingestion at 20:30 and 23:30 IST; one instance via the Redis leader lock (ADR-013)."""
    s: MarketSettings = app.state.settings
    if not s.ingest_enabled:
        return
    while not stop.is_set():
        now = datetime.now(IST)
        wait = (next_run(now, s.ingest_schedule_ist) - now).total_seconds()
        try:
            await asyncio.wait_for(stop.wait(), timeout=wait)
            return
        except TimeoutError:
            pass
        source = app.state.source_factory()
        if source is None:
            log.warning("ingest_skipped", reason="datagov_api_key not configured")
            continue
        lock = LeaderLock(app.state.redis_rl, "market", "ingest", ttl_ms=3_600_000)
        if not await lock.acquire():
            continue
        try:
            day = today_ist()
            ingestor = Ingestor(app.state.sessionmaker)
            run_id = await ingestor.start_run("DAILY", "API", day - timedelta(days=1), day, None)
            stats = await ingestor.execute(run_id, source, day - timedelta(days=1), day)
            log.info("ingest_done", run_id=str(run_id), upserted=stats.upserted, quarantined=stats.quarantined)
        except Exception as exc:
            log.error("ingest_failed", error=repr(exc))
        finally:
            await lock.release()


async def covariates_job(app: FastAPI, stop: asyncio.Event) -> None:
    """RC-038: once a day, the 16-day weather forecast and the latest reanalysis days at every market, and soil where
    missing. One instance via the Redis leader lock."""
    s: MarketSettings = app.state.settings
    if not s.covariates_enabled:
        return
    while not stop.is_set():
        now = datetime.now(IST)
        wait = (next_run(now, s.covariates_schedule_ist) - now).total_seconds()
        try:
            await asyncio.wait_for(stop.wait(), timeout=wait)
            return
        except TimeoutError:
            pass
        lock = LeaderLock(app.state.redis_rl, "market", "covariates", ttl_ms=3_600_000)
        if not await lock.acquire():
            continue
        try:
            stats = await app.state.covariates.refresh(today_ist())
            log.info("covariates_done", **stats)
        except Exception as exc:
            log.error("covariates_failed", error=repr(exc))
        finally:
            await lock.release()


async def grpc_job(app: FastAPI, stop: asyncio.Event) -> None:
    s: MarketSettings = app.state.settings
    if not s.grpc_port:
        return
    identity = getattr(app.state, "service_identity", None) or ServiceIdentity.load(s.service_name, s.secrets_dir)
    server = grpc_server(identity)
    pbg.add_MarketDataServicer_to_server(MarketServicer(app), server)
    server.add_insecure_port(f"0.0.0.0:{s.grpc_port}")
    await server.start()
    await stop.wait()
    await server.stop(5)


def build(settings: MarketSettings | None = None) -> FastAPI:
    return create_app(settings or MarketSettings(), [router], on_startup=[startup],
                      background=[outbox_relay_job, consumer_job, ingest_job, covariates_job, grpc_job])


app = build()
