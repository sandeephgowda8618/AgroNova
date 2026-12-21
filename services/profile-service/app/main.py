"""SVC-03 profile-service entry point."""
import asyncio

from agn_common.app import create_app, outbox_relay_job
from agn_common.consumer import EventConsumer
from agn_common.logging import get_logger
from fastapi import FastAPI

from app.api import router
from app.service import ProfileService
from app.settings import ProfileSettings

log = get_logger(__name__)


def handlers(profiles: ProfileService):
    async def registered(session, env):
        await profiles.on_registered(session, env["data"])

    async def roles(session, env):
        await profiles.on_roles(session, env["data"])

    async def deleted(session, env):
        await profiles.on_deleted(session, env["data"])

    async def decided(session, env):  # roles arrive via identity.role.changed.v1; nothing else to store
        return None

    return {"identity.user.registered.v1": registered, "identity.role.changed.v1": roles,
            "identity.user.deleted.v1": deleted, "identity.verification.decided.v1": decided}


async def startup(app: FastAPI) -> None:
    app.state.profiles = ProfileService(app.state.settings, app.state.redis)


async def identity_consumer_job(app: FastAPI, stop: asyncio.Event) -> None:
    s: ProfileSettings = app.state.settings
    if not s.kafka_enabled:
        return
    consumer = EventConsumer(bootstrap=s.kafka_bootstrap, group_id="profile-service.identity",
                             handlers=handlers(app.state.profiles), maker=app.state.sessionmaker)
    while not stop.is_set():
        try:
            await consumer.run(stop)
        except Exception as exc:
            log.warning("identity_consumer_restart", error=repr(exc))
            await asyncio.sleep(2)


def build(settings: ProfileSettings | None = None) -> FastAPI:
    return create_app(settings or ProfileSettings(), [router], on_startup=[startup],
                      background=[outbox_relay_job, identity_consumer_job])


app = build()
