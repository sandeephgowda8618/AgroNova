"""SVC-03 profile-service entry point."""
import asyncio

from agn_common.app import create_app, outbox_relay_job
from agn_common.consumer import EventConsumer
from agn_common.grpc import ServiceIdentity, grpc_server
from agn_common.logging import get_logger
from agn_proto.agronova.profile.v1 import profile_pb2_grpc as pbg
from fastapi import FastAPI

from app.api import router
from app.grpc_api import ProfileServicer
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


async def grpc_job(app: FastAPI, stop: asyncio.Event) -> None:
    """GetProfile for the assistant (FR-AST-006). It had no server: every answer lost the farmer's crops and district."""
    s: ProfileSettings = app.state.settings
    if not s.grpc_port:
        return
    identity = getattr(app.state, "service_identity", None) or ServiceIdentity.load(s.service_name, s.secrets_dir)
    server = grpc_server(identity)
    pbg.add_ProfileServicer_to_server(ProfileServicer(app), server)
    server.add_insecure_port(f"0.0.0.0:{s.grpc_port}")
    await server.start()
    await stop.wait()
    await server.stop(5)


def build(settings: ProfileSettings | None = None) -> FastAPI:
    return create_app(settings or ProfileSettings(), [router], on_startup=[startup],
                      background=[outbox_relay_job, identity_consumer_job, grpc_job])


app = build()
