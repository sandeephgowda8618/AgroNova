"""SVC-11 community-service entry point (REST 8111)."""
import asyncio
from datetime import UTC, datetime

from agn_common.app import create_app, outbox_relay_job
from agn_common.consumer import EventConsumer
from agn_common.grpc import ServiceClient, ServiceIdentity
from agn_common.logging import get_logger
from fastapi import FastAPI

from app.api import router
from app.service import CommunityService
from app.settings import CommunitySettings

log = get_logger(__name__)


def ts(value: str | None) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else datetime.now(UTC)


def make_translator(app: FastAPI):
    """speech-language-service Translate over gRPC (call table: community-service → SVC-07, 3 s, 1 retry)."""
    s: CommunitySettings = app.state.settings
    client: ServiceClient | None = None

    async def translate(text_: str, source: str, target: str) -> tuple[str, str, bool]:
        nonlocal client
        from agn_proto.agronova.speech.v1 import speech_pb2 as pb
        from agn_proto.agronova.speech.v1 import speech_pb2_grpc as pbg

        if client is None:
            identity = getattr(app.state, "service_identity", None) or ServiceIdentity.load(s.service_name, s.secrets_dir)
            client = ServiceClient(identity, "speech-language-service", s.speech_grpc_target, pbg.SpeechStub)
        resp = await client.call("Translate", pb.TranslateRequest(text=text_, source_language=source,
                                                                 target_language=target, use_glossary=True))
        return resp.text, resp.model_version, resp.pivoted

    return translate


async def startup(app: FastAPI) -> None:
    translator = getattr(app.state, "translator", None) or make_translator(app)
    app.state.community = CommunityService(app.state.settings, app.state.redis, translator)


def handlers(community: CommunityService):
    async def registered(session, env):
        d = env["data"]
        await community.upsert_directory(session, d["user_id"], event_time=ts(d.get("registered_at") or env.get("time")),
                                         roles=d["roles"], status=d["status"], language=d.get("language"),
                                         identity_version=d["identity_version"])

    async def identity_state(session, env):  # role.changed and suspended
        d = env["data"]
        status = d["status"]
        await community.upsert_directory(session, d["user_id"], event_time=ts(env.get("time")), roles=d["roles"],
                                         status=status, identity_version=d["identity_version"])

    async def profile_updated(session, env):
        d = env["data"]
        await community.upsert_directory(session, d["user_id"], event_time=ts(env.get("time")), language=d["language"],
                                         district_code=d["district_code"], expertise=d["expertise_crop_ids"],
                                         profile_version=d["profile_version"])

    async def deleted(session, env):
        await community.on_user_deleted(session, env["data"]["user_id"])

    return {"identity.user.registered.v1": registered, "identity.role.changed.v1": identity_state,
            "identity.user.suspended.v1": identity_state, "identity.user.deleted.v1": deleted,
            "profile.profile.updated.v1": profile_updated}


async def consumer_job(app: FastAPI, stop: asyncio.Event) -> None:
    s: CommunitySettings = app.state.settings
    if not s.kafka_enabled:
        return
    consumer = EventConsumer(bootstrap=s.kafka_bootstrap, group_id="community-service.directory",
                             handlers=handlers(app.state.community), maker=app.state.sessionmaker)
    while not stop.is_set():
        try:
            await consumer.run(stop)
        except Exception as exc:
            log.warning("consumer_restart", error=repr(exc))
            await asyncio.sleep(2)


def build(settings: CommunitySettings | None = None) -> FastAPI:
    return create_app(settings or CommunitySettings(), [router], on_startup=[startup],
                      background=[outbox_relay_job, consumer_job])


app = build()
