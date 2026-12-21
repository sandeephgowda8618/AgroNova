"""SVC-07 speech-language-service entry point (health/metrics on 8107, gRPC on 9107)."""
import asyncio

from agn_common.app import create_app
from agn_common.grpc import ServiceClient, ServiceIdentity, grpc_server
from agn_common.logging import get_logger
from agn_proto.agronova.speech.v1 import speech_pb2_grpc as pbg
from fastapi import FastAPI

from app.glossary import Glossary
from app.grpc_api import SpeechServicer
from app.service import SYSTEM_OWNER, SpeechService
from app.settings import SpeechSettings

log = get_logger(__name__)


def _identity(app: FastAPI):
    s: SpeechSettings = app.state.settings
    return getattr(app.state, "service_identity", None) or ServiceIdentity.load(s.service_name, s.secrets_dir)


def media_clients(app: FastAPI):
    """media-service GetObject/PutObject (RC-004; call table: 5 s, 2 retries)."""
    s: SpeechSettings = app.state.settings
    client: ServiceClient | None = None

    def get():
        nonlocal client
        from agn_proto.agronova.media.v1 import media_pb2_grpc as mpg
        if client is None:
            client = ServiceClient(_identity(app), "media-service", s.media_grpc_target, mpg.MediaStub)
        return client

    async def get_media(media_id: str) -> bytes:
        from agn_proto.agronova.media.v1 import media_pb2 as mp
        return b"".join([c.data async for c in get().stream("GetObject", mp.GetObjectRequest(media_id=media_id))])

    async def put_media(purpose: str, content_type: str, data: bytes) -> str:
        from agn_proto.agronova.media.v1 import media_pb2 as mp
        r = await get().call("PutObject", mp.PutObjectRequest(owner_id=SYSTEM_OWNER, purpose=purpose,
                                                               content_type=content_type, data=data))
        return r.media_id

    return get_media, put_media


async def startup(app: FastAPI) -> None:
    s: SpeechSettings = app.state.settings
    if not hasattr(app.state, "speech"):
        get_media, put_media = media_clients(app)
        app.state.speech = SpeechService(s, Glossary.load(), app.state.redis, get_media=get_media, put_media=put_media)
    sp: SpeechService = app.state.speech
    log.info("speech_models", glossary=sp.glossary.version, **sp.models())

    async def ready() -> bool:  # Whisper is the minimum: language ID and English speech-to-text
        if not sp.whisper.available:
            return s.environment in ("test", "local")
        await sp.whisper.slot.get()
        return True
    async def resident() -> bool:  # the rest of the resident set, loaded by warmup_job (not inside a probe)
        return all(slot.model is not None for slot in resident_slots(sp) if slot is not sp.whisper.slot)
    app.state.ready_checks = {"whisper": ready, "resident_models": resident}


def resident_slots(sp: SpeechService) -> list:
    """AGN-DOC-13 §8: MDL-04 (Whisper), MDL-04E (IndicConformer) and MDL-05 (IndicTrans2, both directions) stay
    resident and are loaded at start-up (AGN-DOC-15); only MDL-06 (Parler-TTS) loads on demand. Engines whose model
    is not installed are left out, and degrade as AGN-DOC-15 §9 describes."""
    slots = []
    if sp.whisper.available:
        slots.append(sp.whisper.slot)
    if sp.conformer.available:
        slots.append(sp.conformer.slot)
    if sp.mt.available:
        slots.extend(sp.mt.slots.values())
    return slots


async def warmup_job(app: FastAPI, stop: asyncio.Event) -> None:
    """Load the resident models once at start-up, one after another (loads are serialised anyway), so the first
    farmer's question does not pay for loading translation inside its 15 s budget."""
    for slot in resident_slots(app.state.speech):
        if stop.is_set():
            return
        await slot.get()
    log.info("resident_models_loaded")


async def tts_reaper_job(app: FastAPI, stop: asyncio.Event) -> None:
    """Unload Indic Parler-TTS after vox.tts.idle_unload_s without requests (AGN-DOC-13 §6)."""
    while not stop.is_set():
        if app.state.speech.tts.slot.reap():
            log.info("tts_unloaded")
        try:
            await asyncio.wait_for(stop.wait(), timeout=30)
        except TimeoutError:
            pass


async def grpc_job(app: FastAPI, stop: asyncio.Event) -> None:
    s: SpeechSettings = app.state.settings
    if not s.grpc_port:
        return
    server = grpc_server(_identity(app))
    pbg.add_SpeechServicer_to_server(SpeechServicer(app.state.speech), server)
    server.add_insecure_port(f"0.0.0.0:{s.grpc_port}")
    await server.start()
    await stop.wait()
    await server.stop(5)


def build(settings: SpeechSettings | None = None) -> FastAPI:
    return create_app(settings or SpeechSettings(), [], on_startup=[startup], background=[warmup_job, tts_reaper_job, grpc_job])


app = build()
