"""SVC-15 media-service entry point: REST (8115) and gRPC (9115)."""
import asyncio

from agn_common.app import create_app, outbox_relay_job
from agn_common.consumer import EventConsumer
from agn_common.grpc import ServiceIdentity, grpc_server
from agn_common.logging import get_logger
from agn_common.scheduler import LeaderLock
from agn_proto.agronova.media.v1 import media_pb2_grpc as pbg
from fastapi import FastAPI

from app.api import router
from app.grpc_api import MediaServicer
from app.policy import PURPOSES
from app.service import MediaService
from app.settings import MediaSettings
from app.storage import MinioStore

log = get_logger(__name__)


async def startup(app: FastAPI) -> None:
    s: MediaSettings = app.state.settings
    if not hasattr(app.state, "store"):
        app.state.store = MinioStore(s.minio_endpoint, s.minio_public_endpoint, s.minio_access_key,
                                     s.minio_secret_key, s.minio_secure, s.minio_region)
    try:
        await app.state.store.ensure_buckets(sorted({p.bucket for p in PURPOSES.values()} | {s.staging_bucket}))
    except Exception as exc:  # degrade: uploads fail with a retry message, existing objects unaffected
        log.error("object_store_unavailable", error=repr(exc))
    app.state.media = MediaService(s, app.state.store)


async def grpc_job(app: FastAPI, stop: asyncio.Event) -> None:
    s: MediaSettings = app.state.settings
    if not s.grpc_port:
        return
    identity = getattr(app.state, "service_identity", None) or ServiceIdentity.load(s.service_name, s.secrets_dir)
    server = grpc_server(identity)
    pbg.add_MediaServicer_to_server(MediaServicer(app), server)
    server.add_insecure_port(f"0.0.0.0:{s.grpc_port}")
    await server.start()
    await stop.wait()
    await server.stop(5)


async def expiry_job(app: FastAPI, stop: asyncio.Event) -> None:
    lock = LeaderLock(app.state.redis_rl, "media", "expire-uploads")
    while not stop.is_set():
        try:
            if await lock.acquire():
                try:
                    async with app.state.sessionmaker() as session, session.begin():
                        await app.state.media.expire_uploads(session)
                finally:
                    await lock.release()
        except Exception as exc:
            log.warning("upload_expiry_failed", error=repr(exc))
        try:
            await asyncio.wait_for(stop.wait(), timeout=300)
        except TimeoutError:
            pass


def deleted_handler(app: FastAPI):
    async def handle(session, env):
        await app.state.media.on_user_deleted(session, env["data"]["user_id"])
    return handle


async def identity_consumer_job(app: FastAPI, stop: asyncio.Event) -> None:
    s: MediaSettings = app.state.settings
    if not s.kafka_enabled:
        return
    consumer = EventConsumer(bootstrap=s.kafka_bootstrap, group_id="media-service.identity",
                             handlers={"identity.user.deleted.v1": deleted_handler(app)}, maker=app.state.sessionmaker)
    while not stop.is_set():
        try:
            await consumer.run(stop)
        except Exception as exc:
            log.warning("identity_consumer_restart", error=repr(exc))
            await asyncio.sleep(2)


def build(settings: MediaSettings | None = None) -> FastAPI:
    return create_app(settings or MediaSettings(), [router], on_startup=[startup],
                      background=[outbox_relay_job, grpc_job, expiry_job, identity_consumer_job])


app = build()
