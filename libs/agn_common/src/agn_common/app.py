"""Service app factory: every AgroNova service gets the same middleware, health, metrics and error handling."""
import asyncio
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager, nullcontext

from fastapi import APIRouter, FastAPI, Request, Response
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text

from agn_common import metrics, resilience, telemetry
from agn_common.auth import JwksCache, TokenVerifier
from agn_common.config import ServiceSettings
from agn_common.db import make_engine, make_sessionmaker
from agn_common.errors import install_error_handlers
from agn_common.ids import new_id
from agn_common.logging import configure_logging, get_logger, request_id_var, user_id_var

log = get_logger(__name__)
Hook = Callable[[FastAPI], Awaitable[None]]


def create_app(
    settings: ServiceSettings,
    routers: Sequence[APIRouter] = (),
    *,
    on_startup: Sequence[Hook] = (),
    on_shutdown: Sequence[Hook] = (),
    background: Sequence[Callable[[FastAPI, asyncio.Event], Awaitable[None]]] = (),
) -> FastAPI:
    configure_logging(settings.service_name, settings.log_level, settings.log_json, settings.service_version)
    telemetry.setup_tracing(settings.service_name, settings.service_version, settings.otel_endpoint,
                            settings.trace_sample_ratio)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.settings = settings
        app.state.stop = asyncio.Event()
        if settings.database_url:
            app.state.engine = make_engine(settings.database_url)
            app.state.sessionmaker = make_sessionmaker(app.state.engine)
        if not hasattr(app.state, "redis"):
            import redis.asyncio as aioredis
            app.state.redis = aioredis.from_url(settings.redis_url)
            app.state.redis_rl = aioredis.from_url(settings.redis_rl_url)
        if not hasattr(app.state, "token_verifier"):
            app.state.token_verifier = TokenVerifier(
                JwksCache(settings.jwks_url, settings.jwks_path), settings.jwt_issuer, settings.jwt_audience,
                settings.jwt_leeway_s, redis=app.state.redis_rl)
        for hook in on_startup:
            await hook(app)
        tasks = [asyncio.create_task(supervise(job, app)) for job in background]
        log.info("service_started", version=settings.service_version)
        try:
            yield
        finally:
            # AGN-DOC-19 §3.2: by now uvicorn has stopped accepting requests (readiness fails) and has given in-flight
            # requests --timeout-graceful-shutdown (20 s, services/Dockerfile); consumers and the relay stop here.
            app.state.stop.set()
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            for hook in on_shutdown:
                await hook(app)
            if getattr(app.state, "engine", None) is not None:
                await app.state.engine.dispose()

    # FastAPI's native telemetry stays off: our middleware owns the server span (§9.3 naming, request id), and its
    # log signal records validation failures with their input values, i.e. request bodies (§9.1 forbids that).
    app = FastAPI(title=settings.service_name, version=settings.service_version, lifespan=lifespan,
                  docs_url="/docs", openapi_url="/openapi.json",
                  telemetry={"tracing": False, "metrics": False, "logs": False, "operation_spans": False})
    install_error_handlers(app)

    @app.middleware("http")
    async def correlation(request: Request, call_next):
        rid = request.headers.get("x-request-id") or new_id()
        token = request_id_var.set(rid)
        deadline_token = resilience.set_deadline(settings.request_deadline_s)
        user_id_var.set(None)
        start = time.perf_counter()
        status = 500
        traced = not request.url.path.startswith(("/health/", "/metrics"))
        span_cm = telemetry.span(f"HTTP {request.method}", telemetry.SpanKind.SERVER, carrier=request.headers) \
            if traced else nullcontext()
        with span_cm as sp:
            try:
                response: Response = await call_next(request)
                status = response.status_code
                response.headers["X-Request-ID"] = rid
                return response
            finally:
                route = request.scope.get("route")
                path = getattr(route, "path", "unmatched")
                if sp is not None:
                    sp.update_name(f"HTTP {request.method} {path}")
                    sp.set_attributes({"http.request.method": request.method, "http.route": path,
                                       "http.response.status_code": status, "agn.request_id": rid})
                    if status >= 500:
                        telemetry.set_error(sp, str(status))
                metrics.HTTP_REQUESTS.labels(settings.service_name, path, request.method, str(status)).inc()
                metrics.HTTP_LATENCY.labels(settings.service_name, path, request.method).observe(
                    time.perf_counter() - start)
                resilience.request_deadline.reset(deadline_token)
                request_id_var.reset(token)

    async def run_checks(checks: dict) -> dict[str, str]:
        out = {}
        for name, check in checks.items():
            try:
                out[name] = "ok" if await check() else "not ready"
            except Exception as exc:
                out[name] = f"error: {type(exc).__name__}"
        return out

    # AGN-DOC-19 §6 health checks.
    @app.get("/health/live", include_in_schema=False)
    async def live():
        """The process answers; never calls a dependency, so an outage elsewhere never causes a restart."""
        return {"status": "ok", "service": settings.service_name, "version": settings.service_version}

    @app.get("/health/startup", include_in_schema=False)
    async def startup(request: Request):
        """Model services: true once their models are loaded (AGN-DOC-13 §7); others are started when they answer."""
        checks = await run_checks(getattr(request.app.state, "ready_checks", {}))
        ok = all(v == "ok" for v in checks.values())
        return JSONResponse({"started": ok, "checks": checks}, status_code=200 if ok else 503)

    async def readiness(state) -> tuple[bool, bool, dict[str, str]]:
        required: dict[str, str] = {}
        if getattr(state, "engine", None) is not None:
            try:
                async with state.engine.connect() as c:
                    await c.execute(text("SELECT 1"))
                required["database"] = "ok"
            except Exception as exc:
                required["database"] = f"error: {type(exc).__name__}"
        required |= await run_checks(getattr(state, "ready_checks", {}))
        optional: dict[str, str] = {}
        if getattr(state, "redis", None) is not None:
            try:
                await asyncio.wait_for(state.redis.ping(), 0.5)
                optional["redis"] = "ok"
            except Exception as exc:
                optional["redis"] = f"error: {type(exc).__name__}"
        ok = all(v == "ok" for v in required.values())
        return ok, any(v != "ok" for v in optional.values()), required | optional

    @app.get("/health/ready", include_in_schema=False)
    async def ready(request: Request):
        """Required: own database and loaded models. Optional (Redis; Kafka is behind the outbox) only mark the
        service degraded."""
        ok, degraded, checks = await readiness(request.app.state)
        return JSONResponse({"ready": ok, "degraded": degraded, "checks": checks}, status_code=200 if ok else 503)

    @app.get("/metrics", include_in_schema=False)
    async def metrics_endpoint(request: Request):
        """Gauges that describe state are measured at scrape time, so they stay true when a loop is stuck."""
        state = request.app.state
        ok, _, _ = await readiness(state)
        metrics.HEALTH_READY.labels(settings.service_name).set(1 if ok else 0)
        if getattr(state, "engine", None) is not None:
            try:
                async with state.engine.connect() as c:
                    row = (await c.execute(text(
                        "SELECT count(*), coalesce(extract(epoch FROM now() - min(created_at)), 0) "
                        "FROM outbox_events WHERE status = 'PENDING'"))).one()
                metrics.OUTBOX_PENDING.labels(settings.service_name).set(row[0])
                metrics.OUTBOX_OLDEST.labels(settings.service_name).set(float(row[1]))
            except Exception:  # services without an outbox, or the database is down (health_ready says so)
                pass
        for hook in getattr(state, "metric_hooks", []):  # service-specific gauges read from its own store
            try:
                await hook(state)
            except Exception as exc:
                log.warning("metric_hook_failed", error=repr(exc))
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    for r in routers:
        app.include_router(r)
    return app


async def supervise(job: Callable[[FastAPI, asyncio.Event], Awaitable[None]], app: FastAPI,
                    first_delay: float = 1.0, max_delay: float = 30.0) -> None:
    """Run a background job (outbox relay, consumers, schedulers) until shutdown. A job that raises is logged and
    started again with exponential back-off, so one bad start (broker down, a missing library) cannot silently stop
    the service's event flow for the rest of its life. A job that returns normally (disabled by settings) stays off."""
    name = getattr(job, "__qualname__", repr(job))
    delay = first_delay
    while not app.state.stop.is_set():
        try:
            await job(app, app.state.stop)
            return
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.error("background_job_failed", job=name, error=repr(exc), retry_in_s=delay)
            try:
                await asyncio.wait_for(app.state.stop.wait(), delay)
            except TimeoutError:
                pass
            delay = min(delay * 2, max_delay)


def outbox_relay_job(app: FastAPI, stop: asyncio.Event):
    """Background job wiring the outbox relay to a Kafka producer (enabled per settings)."""
    from agn_common.kafka import make_producer
    from agn_common.outbox import run_relay

    async def _run():
        s: ServiceSettings = app.state.settings
        if not (s.kafka_enabled and s.outbox_relay_enabled and s.database_url):
            return
        producer = make_producer(s.kafka_bootstrap)
        while not stop.is_set():
            try:
                await producer.start()
                break
            except Exception as exc:
                log.warning("kafka_unavailable", error=repr(exc))
                await asyncio.sleep(2)
        try:
            await run_relay(app.state.engine, producer, stop)
        finally:
            await producer.stop()

    return _run()
