"""SVC-10 forecasting-service entry point (REST 8110): weekly training, daily drift check, event consumers."""
import asyncio
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from agn_common.app import create_app, outbox_relay_job
from agn_common.consumer import EventConsumer
from agn_common.grpc import ServiceClient, ServiceIdentity
from agn_common.logging import get_logger
from agn_common.scheduler import LeaderLock
from fastapi import FastAPI

from app.api import router
from app.service import ForecastService
from app.settings import ForecastSettings

log = get_logger(__name__)
IST = ZoneInfo("Asia/Kolkata")
DAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]


def market_fetcher(app: FastAPI):
    """market-data-service GetSeries (call table: forecasting-service → market-data-service, 60 s, 3 retries)."""
    s: ForecastSettings = app.state.settings
    holder: dict = {}

    async def fetch(series_id: str, granularity: str, frm: date, to: date, measure: str):
        from agn_proto.agronova.market.v1 import market_pb2 as mp
        from agn_proto.agronova.market.v1 import market_pb2_grpc as mpg
        if "c" not in holder:
            ident = getattr(app.state, "service_identity", None) or ServiceIdentity.load(s.service_name, s.secrets_dir)
            holder["c"] = ServiceClient(ident, "market-data-service", s.market_grpc_target, mpg.MarketDataStub)
        req = mp.GetSeriesRequest(series_id=series_id, from_date=frm.isoformat(), to_date=to.isoformat(),
                                  granularity=granularity, measure=measure)
        return [(p.period, p.value if p.observed else None) async for p in holder["c"].stream("GetSeries", req)]

    return fetch


async def startup(app: FastAPI) -> None:
    if not hasattr(app.state, "forecast"):
        app.state.forecast = ForecastService(app.state.settings, app.state.sessionmaker, market_fetcher(app))


def next_weekly(now: datetime, spec: str) -> datetime:
    day, hm = spec.split()
    h, m = map(int, hm.split(":"))
    at = now.replace(hour=h, minute=m, second=0, microsecond=0) + timedelta(days=(DAYS.index(day) - now.weekday()) % 7)
    return at if at > now else at + timedelta(days=7)


def next_daily(now: datetime, hm: str) -> datetime:
    h, m = map(int, hm.split(":"))
    at = now.replace(hour=h, minute=m, second=0, microsecond=0)
    return at if at > now else at + timedelta(days=1)


async def _sleep_until(stop: asyncio.Event, at: datetime) -> bool:
    try:
        await asyncio.wait_for(stop.wait(), timeout=max((at - datetime.now(IST)).total_seconds(), 0))
        return False
    except TimeoutError:
        return True


async def training_job(app: FastAPI, stop: asyncio.Event) -> None:
    """BR-MKT-007: all series retrain weekly, Sunday 02:00 IST; one instance via the leader lock (ADR-013)."""
    s: ForecastSettings = app.state.settings
    if not s.training_enabled:
        return
    f: ForecastService = app.state.forecast
    while await _sleep_until(stop, next_weekly(datetime.now(IST), s.training_schedule_ist)):
        lock = LeaderLock(app.state.redis_rl, "forecasting", "training", ttl_ms=6 * 3_600_000)
        if not await lock.acquire():
            continue
        try:
            async with app.state.sessionmaker() as session, session.begin():
                run = await f.start_run(session, "SCHEDULE")
            await f.execute_run(run["run_id"])
        except Exception as exc:
            log.error("scheduled_training_failed", error=repr(exc))
        finally:
            await lock.release()


async def drift_job(app: FastAPI, stop: asyncio.Event) -> None:
    """FR-MKT-013: daily drift check; drifted series retrain at most once a day. RC-039: an incremental run of the
    series with new prices (after the 20:30 and 23:30 ingestions) goes first."""
    s: ForecastSettings = app.state.settings
    if not s.training_enabled:
        return
    f: ForecastService = app.state.forecast
    while await _sleep_until(stop, next_daily(datetime.now(IST), s.drift_check_ist)):
        lock = LeaderLock(app.state.redis_rl, "forecasting", "drift", ttl_ms=3_600_000)
        if not await lock.acquire():
            continue
        try:
            if s.incremental_enabled:  # RC-039: the series that received new prices since their last run
                try:
                    async with app.state.sessionmaker() as session, session.begin():
                        run = await f.start_run(session, "INCREMENTAL")
                    await f.execute_run(run["run_id"], incremental=True)
                except Exception as exc:
                    log.error("incremental_run_failed", error=repr(exc))
            await f.retrain_drifted()
        except Exception as exc:
            log.error("drift_check_failed", error=repr(exc))
        finally:
            await lock.release()


def handlers(app: FastAPI):
    async def price(session, env):
        await app.state.forecast.on_price_ingested(session, env)

    async def inquiry(session, env):
        await app.state.forecast.on_inquiry(session, env)

    return {"market.price.ingested.v1": price, "dealer.inquiry.recorded.v1": inquiry}


async def consumer_job(app: FastAPI, stop: asyncio.Event) -> None:
    s: ForecastSettings = app.state.settings
    if not s.kafka_enabled:
        return
    consumer = EventConsumer(bootstrap=s.kafka_bootstrap, group_id="forecasting-service.signals",
                             handlers=handlers(app), maker=app.state.sessionmaker)
    while not stop.is_set():
        try:
            await consumer.run(stop)
        except Exception as exc:
            log.warning("consumer_restart", error=repr(exc))
            await asyncio.sleep(2)


def build(settings: ForecastSettings | None = None) -> FastAPI:
    return create_app(settings or ForecastSettings(), [router], on_startup=[startup],
                      background=[outbox_relay_job, consumer_job, training_job, drift_job])


app = build()
