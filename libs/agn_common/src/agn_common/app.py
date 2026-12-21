"""Service app factory: every AgroNova service gets the same middleware, health, metrics and error handling."""
import asyncio
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from sqlalchemy import text

from agn_common.auth import JwksCache, TokenVerifier
from agn_common.config import ServiceSettings
from agn_common.db import make_engine, make_sessionmaker
from agn_common.errors import install_error_handlers
from agn_common.ids import new_id
from agn_common.logging import configure_logging, get_logger, request_id_var, user_id_var

REQUESTS = Counter("agn_http_requests_total", "HTTP requests", ["service", "method", "route", "status"])
LATENCY = Histogram("agn_http_request_duration_seconds", "HTTP latency", ["service", "method", "route"],
                    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.2, 0.5, 1, 2, 5))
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
    configure_logging(settings.service_name, settings.log_level, settings.log_json)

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
        tasks = [asyncio.create_task(job(app, app.state.stop)) for job in background]
        log.info("service_started", version=settings.service_version)
        try:
            yield
        finally:
            app.state.stop.set()
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            for hook in on_shutdown:
                await hook(app)
            if getattr(app.state, "engine", None) is not None:
                await app.state.engine.dispose()

    app = FastAPI(title=settings.service_name, version=settings.service_version, lifespan=lifespan,
                  docs_url="/docs", openapi_url="/openapi.json")
    install_error_handlers(app)

    @app.middleware("http")
    async def correlation(request: Request, call_next):
        rid = request.headers.get("x-request-id") or new_id()
        token = request_id_var.set(rid)
        user_id_var.set(None)
        start = time.perf_counter()
        status = 500
        try:
            response: Response = await call_next(request)
            status = response.status_code
            response.headers["X-Request-ID"] = rid
            return response
        finally:
            route = request.scope.get("route")
            path = getattr(route, "path", "unmatched")
            REQUESTS.labels(settings.service_name, request.method, path, str(status)).inc()
            LATENCY.labels(settings.service_name, request.method, path).observe(time.perf_counter() - start)
            request_id_var.reset(token)

    @app.get("/healthz", include_in_schema=False)
    async def healthz():
        return {"status": "ok", "service": settings.service_name, "version": settings.service_version}

    @app.get("/readyz", include_in_schema=False)
    async def readyz(request: Request):
        checks = {}
        if getattr(request.app.state, "engine", None) is not None:
            try:
                async with request.app.state.engine.connect() as c:
                    await c.execute(text("SELECT 1"))
                checks["database"] = "ok"
            except Exception as exc:
                checks["database"] = f"error: {type(exc).__name__}"
        # Model services register extra checks (AGN-DOC-12 §7: ready only after a warm-up inference succeeds).
        for name, check in getattr(request.app.state, "ready_checks", {}).items():
            try:
                checks[name] = "ok" if await check() else "not ready"
            except Exception as exc:
                checks[name] = f"error: {type(exc).__name__}"
        ok = all(v == "ok" for v in checks.values())
        return Response(content=__import__("json").dumps({"ready": ok, "checks": checks}),
                        status_code=200 if ok else 503, media_type="application/json")

    @app.get("/metrics", include_in_schema=False)
    async def metrics():
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    for r in routers:
        app.include_router(r)
    return app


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
