"""SVC-13 messaging-service entry point: REST and WebSocket (8113), gRPC (9113)."""
import asyncio
from datetime import UTC, datetime

from agn_common.app import create_app, outbox_relay_job
from agn_common.consumer import EventConsumer
from agn_common.grpc import ServiceClient, ServiceIdentity, grpc_server
from agn_common.logging import get_logger
from agn_common.scheduler import LeaderLock
from agn_proto.agronova.messaging.v1 import messaging_pb2_grpc as pbg
from fastapi import FastAPI

from app.api import router
from app.grpc_api import MessagingServicer
from app.hub import Hub
from app.service import MessagingService
from app.settings import MessagingSettings

log = get_logger(__name__)


def ts(value: str | None) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else datetime.now(UTC)


def _identity(app: FastAPI):
    s: MessagingSettings = app.state.settings
    return getattr(app.state, "service_identity", None) or ServiceIdentity.load(s.service_name, s.secrets_dir)


def speech_clients(app: FastAPI):
    """speech-language-service Transcribe/Translate (call table: 10 s, 3 retries)."""
    s: MessagingSettings = app.state.settings
    client: ServiceClient | None = None

    def get():
        nonlocal client
        from agn_proto.agronova.speech.v1 import speech_pb2_grpc as spg
        if client is None:
            client = ServiceClient(_identity(app), "speech-language-service", s.speech_grpc_target, spg.SpeechStub)
        return client

    async def transcribe(media_id: str):
        from agn_proto.agronova.speech.v1 import speech_pb2 as sp
        r = await get().call("Transcribe", sp.TranscribeRequest(media_id=media_id))
        return r.text, r.language, r.confidence

    async def translate(text_: str, source: str, target: str):
        from agn_proto.agronova.speech.v1 import speech_pb2 as sp
        r = await get().call("Translate", sp.TranslateRequest(text=text_, source_language=source,
                                                              target_language=target, use_glossary=True))
        return r.text, r.model_version, r.pivoted

    return transcribe, translate


def media_signer(app: FastAPI):
    """media-service GetSignedUrl (RC-004) so participants can open message attachments."""
    s: MessagingSettings = app.state.settings
    client: ServiceClient | None = None

    async def sign(media_id: str) -> str:
        nonlocal client
        from agn_proto.agronova.media.v1 import media_pb2 as mp
        from agn_proto.agronova.media.v1 import media_pb2_grpc as mpg
        if client is None:
            client = ServiceClient(_identity(app), "media-service", s.media_grpc_target, mpg.MediaStub)
        return (await client.call("GetSignedUrl", mp.GetSignedUrlRequest(media_id=media_id, ttl_s=300))).url

    return sign


async def startup(app: FastAPI) -> None:
    s: MessagingSettings = app.state.settings
    app.state.hub = Hub(app.state.redis, s.replica_id, s.presence_ttl_s)
    await app.state.hub.start()
    transcribe, translate = speech_clients(app)
    app.state.messaging = MessagingService(
        s, app.state.redis_rl, app.state.hub, transcriber=getattr(app.state, "transcriber", None) or transcribe,
        translator=getattr(app.state, "translator", None) or translate,
        signer=getattr(app.state, "signer", None) or (media_signer(app) if s.kafka_enabled else None))


async def shutdown(app: FastAPI) -> None:
    await app.state.hub.stop()


def handlers(app: FastAPI):
    m = lambda: app.state.messaging  # noqa: E731

    async def registered(session, env):
        d = env["data"]
        await m().upsert_directory(session, d["user_id"], event_time=ts(d.get("registered_at") or env.get("time")),
                                   roles=d["roles"], status=d["status"], language=d.get("language"),
                                   identity_version=d["identity_version"])

    async def roles(session, env):
        d = env["data"]
        await m().upsert_directory(session, d["user_id"], event_time=ts(env.get("time")), roles=d["roles"],
                                   status=d["status"], identity_version=d["identity_version"])

    async def suspended(session, env):
        d = env["data"]
        until = ts(d["until"]) if d.get("until") else None
        await m().upsert_directory(session, d["user_id"], event_time=ts(env.get("time")), roles=d["roles"],
                                   status=d["status"], identity_version=d["identity_version"],
                                   suspended_until=until if d["suspended"] else None,
                                   clear_suspension=not d["suspended"])

    async def profile(session, env):
        d = env["data"]
        await m().upsert_directory(session, d["user_id"], event_time=ts(env.get("time")), language=d["language"],
                                   district_code=d["district_code"], expertise=d["expertise_crop_ids"],
                                   profile_version=d["profile_version"])

    async def deleted(session, env):
        await m().on_user_deleted(session, env["data"]["user_id"])

    async def sent(session, env):
        await m().transcribe(session, env["data"])

    async def transcribed(session, env):
        await app.state.hub.publish(await m().transcript_frames(session, env["data"]))

    async def notification(session, env):
        d = env["data"]
        frame = {"type": "notification", **{k: d[k] for k in ("notification_id", "type", "title", "body", "link",
                                                              "unread_count")}}
        await app.state.hub.publish([("user", d["user_id"], [d["user_id"]], frame)])

    return {"identity.user.registered.v1": registered, "identity.role.changed.v1": roles,
            "identity.user.suspended.v1": suspended, "identity.user.deleted.v1": deleted,
            "profile.profile.updated.v1": profile, "messaging.message.sent.v1": sent,
            "messaging.message.transcribed.v1": transcribed, "notification.notification.created.v1": notification}


def _consumer(group: str, topics: set[str]):
    async def job(app: FastAPI, stop: asyncio.Event) -> None:
        s: MessagingSettings = app.state.settings
        if not s.kafka_enabled:
            return
        hs = {k: v for k, v in handlers(app).items() if k in topics}
        consumer = EventConsumer(bootstrap=s.kafka_bootstrap, group_id=group, handlers=hs, maker=app.state.sessionmaker)
        while not stop.is_set():
            try:
                await consumer.run(stop)
            except Exception as exc:
                log.warning("consumer_restart", group=group, error=repr(exc))
                await asyncio.sleep(2)
    return job


# AGN-DOC-11 §8 consumer groups. Real-time fan-out groups (transcripts, notifications) must reach every replica,
# so their group id carries the replica id.
identity_job = _consumer("messaging-service.identity", {"identity.user.registered.v1", "identity.role.changed.v1",
                                                         "identity.user.suspended.v1", "identity.user.deleted.v1"})
profile_job = _consumer("messaging-service.profile", {"profile.profile.updated.v1"})
worker_job = _consumer("messaging-service.worker", {"messaging.message.sent.v1"})


async def fanout_job(app: FastAPI, stop: asyncio.Event) -> None:
    s: MessagingSettings = app.state.settings
    await _consumer(f"messaging-service.notification.{s.replica_id}",
                    {"messaging.message.transcribed.v1", "notification.notification.created.v1"})(app, stop)


async def grpc_job(app: FastAPI, stop: asyncio.Event) -> None:
    s: MessagingSettings = app.state.settings
    if not s.grpc_port:
        return
    server = grpc_server(_identity(app))
    pbg.add_MessagingServicer_to_server(MessagingServicer(app), server)
    server.add_insecure_port(f"0.0.0.0:{s.grpc_port}")
    await server.start()
    await stop.wait()
    await server.stop(5)


async def nightly_job(app: FastAPI, stop: asyncio.Event) -> None:
    """Q-MSG-013 expert reply times and BR-MSG-003 90-day edit-history purge, once a day on one replica."""
    lock = LeaderLock(app.state.redis_rl, "messaging", "nightly", ttl_ms=600_000)
    while not stop.is_set():
        try:
            if await lock.acquire():
                try:
                    async with app.state.sessionmaker() as session, session.begin():
                        await app.state.messaging.refresh_reply_times(session)
                        await app.state.messaging.purge_edit_history(session)
                finally:
                    await lock.release()
        except Exception as exc:
            log.warning("nightly_failed", error=repr(exc))
        try:
            await asyncio.wait_for(stop.wait(), timeout=24 * 3600)
        except TimeoutError:
            pass


def build(settings: MessagingSettings | None = None) -> FastAPI:
    return create_app(settings or MessagingSettings(), [router], on_startup=[startup], on_shutdown=[shutdown],
                      background=[outbox_relay_job, identity_job, profile_job, worker_job, fanout_job, grpc_job,
                                  nightly_job])


app = build()
