"""SVC-04 assistant-service entry point (REST 8104): the LangGraph assistant, retention purge, user deletion."""
import asyncio

from agn_common.app import create_app, outbox_relay_job
from agn_common.consumer import EventConsumer
from agn_common.grpc import ServiceIdentity
from agn_common.logging import get_logger
from agn_common.scheduler import LeaderLock
from fastapi import FastAPI

from app.api import router
from app.service import AssistantService
from app.settings import AssistantSettings

log = get_logger(__name__)


async def startup(app: FastAPI) -> None:
    s: AssistantSettings = app.state.settings
    clients = getattr(app.state, "assistant_clients", None)
    if clients is None:
        from app.clients import GrpcClients
        identity = getattr(app.state, "service_identity", None) or ServiceIdentity.load(s.service_name, s.secrets_dir)
        clients = GrpcClients(identity, s)
    app.state.assistant = AssistantService(s, app.state.sessionmaker, app.state.redis, clients)


async def purge_job(app: FastAPI, stop: asyncio.Event) -> None:
    """BR-AST-004: sessions idle for 180 days are deleted (Q-AST-004), daily, on one instance."""
    lock = LeaderLock(app.state.redis_rl, "assistant", "purge", ttl_ms=600_000)
    while not stop.is_set():
        try:
            if await lock.acquire():
                try:
                    async with app.state.sessionmaker() as session, session.begin():
                        n = await app.state.assistant.purge(session)
                    if n:
                        log.info("sessions_purged", count=n)
                finally:
                    await lock.release()
        except Exception as exc:
            log.warning("purge_failed", error=repr(exc))
        try:
            await asyncio.wait_for(stop.wait(), timeout=86_400)
        except TimeoutError:
            pass


async def consumer_job(app: FastAPI, stop: asyncio.Event) -> None:
    s: AssistantSettings = app.state.settings
    if not s.kafka_enabled:
        return

    async def deleted(session, env):
        await app.state.assistant.on_user_deleted(session, env)

    consumer = EventConsumer(bootstrap=s.kafka_bootstrap, group_id="assistant-service.identity",
                             handlers={"identity.user.deleted.v1": deleted}, maker=app.state.sessionmaker)
    while not stop.is_set():
        try:
            await consumer.run(stop)
        except Exception as exc:
            log.warning("consumer_restart", error=repr(exc))
            await asyncio.sleep(2)


async def prerecord_job(app: FastAPI, stop: asyncio.Event) -> None:
    """RC-047: the fixed messages, spoken in advance (AssistantService.prerecord)."""
    s: AssistantSettings = app.state.settings
    if not s.audio_prerecord or s.environment == "test":
        return
    try:
        await asyncio.wait_for(stop.wait(), timeout=s.prerecord_delay_s)
        return
    except TimeoutError:
        pass
    try:
        await app.state.assistant.prerecord(stop)
    except Exception as exc:  # noqa: BLE001 - best effort: each message is still spoken on demand
        log.warning("prerecord_failed", error=repr(exc))


def build(settings: AssistantSettings | None = None) -> FastAPI:
    return create_app(settings or AssistantSettings(), [router], on_startup=[startup],
                      background=[outbox_relay_job, consumer_job, purge_job, prerecord_job])


app = build()
