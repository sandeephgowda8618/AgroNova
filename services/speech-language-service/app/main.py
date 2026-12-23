"""SVC-07 speech-language-service entry point (health/metrics on 8107, gRPC on 9107)."""
import asyncio

from agn_common.app import create_app
from agn_common.grpc import ServiceClient, ServiceIdentity, grpc_server
from agn_common.logging import get_logger
from agn_proto.agronova.speech.v1 import runtime_pb2_grpc as rpg
from agn_proto.agronova.speech.v1 import speech_pb2_grpc as pbg
from fastapi import FastAPI

from app.engines import FastSpeech2HS, IndicConformer, IndicTrans2, ParlerTTS, TTSRouter, Whisper
from app.glossary import Glossary
from app.grpc_api import SpeechServicer
from app.runtime import RemoteConformer, RemoteMT, RemoteTTS, RemoteWhisper, RuntimeServicer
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

    async def sign_media(media_id: str) -> str:
        from agn_proto.agronova.media.v1 import media_pb2 as mp
        return (await get().call("GetSignedUrl", mp.GetSignedUrlRequest(media_id=media_id))).url

    return get_media, put_media, sign_media


def remote_engines(app: FastAPI) -> dict:
    """RC-036: the API container's engines are proxies to the three model containers (same identity, SVC-07)."""
    s: SpeechSettings = app.state.settings
    ident = _identity(app)
    stt = ServiceClient(ident, "speech-language-service", s.stt_grpc_target, rpg.SpeechRuntimeStub)
    mt = ServiceClient(ident, "speech-language-service", s.mt_grpc_target, rpg.SpeechRuntimeStub)
    tts = ServiceClient(ident, "speech-language-service", s.tts_grpc_target, rpg.SpeechRuntimeStub)
    return {"whisper": RemoteWhisper(stt, s.model_store), "conformer": RemoteConformer(stt, s.model_store, s.stt_conformer_int8),
            "mt": RemoteMT(mt, s.model_store, s.mt_int8),
            "tts": RemoteTTS(tts, s.model_store, s.tts_int8, s.tts_fast_languages)}


def runtime_engines(s: SpeechSettings) -> dict:
    """The models one model container holds (RC-036)."""
    if s.role == "stt":
        return {"whisper": Whisper(s.model_store, s.threads),
                "conformer": IndicConformer(s.model_store, s.threads, s.stt_conformer_int8)}
    if s.role == "mt":
        return {"mt": IndicTrans2(s.model_store, s.threads, s.mt_int8)}
    if s.role == "tts":
        return {"tts": TTSRouter(FastSpeech2HS(s.model_store, s.tts_fast_threads, s.tts_fast_languages),
                                 ParlerTTS(s.model_store, s.tts_idle_unload_s, s.tts_int8, s.tts_codec_threads))}
    raise ValueError(f"unknown speech role {s.role!r}")


async def startup(app: FastAPI) -> None:
    s: SpeechSettings = app.state.settings
    if s.role in ("stt", "mt", "tts"):
        return await runtime_startup(app)
    if not hasattr(app.state, "speech"):
        get_media, put_media, sign_media = media_clients(app)
        engines = remote_engines(app) if s.role == "api" else {}
        app.state.speech = SpeechService(s, Glossary.load(), app.state.redis, get_media=get_media, put_media=put_media,
                                         sign_media=sign_media, **engines)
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


async def runtime_startup(app: FastAPI) -> None:
    s: SpeechSettings = app.state.settings
    engines = runtime_engines(s)
    app.state.runtime = engines
    log.info("speech_runtime", role=s.role, models={k: e.available for k, e in engines.items()})

    async def resident() -> bool:  # stt, mt and the fast tts voices are ready once loaded; Parler-TTS on demand
        return all(slot.model is not None for slot in runtime_resident_slots(engines))
    app.state.ready_checks = {"resident_models": resident}


def runtime_resident_slots(engines: dict) -> list:
    slots = []
    for name in ("whisper", "conformer"):
        if name in engines and engines[name].available:
            slots.append(engines[name].slot)
    if "mt" in engines and engines["mt"].available:
        slots.extend(engines["mt"].slots.values())
    fast = getattr(engines.get("tts"), "fast", None)  # RC-047: the FastSpeech2-HS voices stay loaded
    if fast is not None and fast.available:
        slots.append(fast.slot)
    return slots


async def warmup_job(app: FastAPI, stop: asyncio.Event) -> None:
    """Load the resident models once at start-up, one after another (loads are serialised anyway), so the first
    farmer's question does not pay for loading translation inside its 15 s budget. In the API container (RC-036)
    this asks each model container to confirm its models, retrying while they start."""
    role = getattr(getattr(app.state, "settings", None), "role", "all")
    if role in ("stt", "mt", "tts"):
        slots = runtime_resident_slots(app.state.runtime)
    else:
        slots = resident_slots(app.state.speech)
    for slot in slots:
        while not stop.is_set():
            try:
                await slot.get()
                break
            except Exception as exc:  # noqa: BLE001 - a model container still starting; asked again
                log.info("waiting_for_model", error=type(exc).__name__)
                try:
                    await asyncio.wait_for(stop.wait(), timeout=5)
                except TimeoutError:
                    pass
        if stop.is_set():
            return
    log.info("resident_models_loaded")


async def tts_reaper_job(app: FastAPI, stop: asyncio.Event) -> None:
    """Unload Indic Parler-TTS after vox.tts.idle_unload_s without requests (AGN-DOC-13 §6); the FastSpeech2-HS
    voices (RC-047) stay loaded."""
    s: SpeechSettings = app.state.settings
    if s.role in ("stt", "mt", "api"):
        return  # the tts container unloads its own model
    tts = app.state.runtime["tts"] if s.role == "tts" else app.state.speech.tts
    while not stop.is_set():
        if tts.slot.reap():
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
    if s.role in ("stt", "mt", "tts"):
        rpg.add_SpeechRuntimeServicer_to_server(RuntimeServicer(**app.state.runtime), server)
    else:
        pbg.add_SpeechServicer_to_server(SpeechServicer(app.state.speech), server)
    server.add_insecure_port(f"0.0.0.0:{s.grpc_port}")
    await server.start()
    await stop.wait()
    await server.stop(5)


def build(settings: SpeechSettings | None = None) -> FastAPI:
    return create_app(settings or SpeechSettings(), [], on_startup=[startup], background=[warmup_job, tts_reaper_job, grpc_job])


app = build()
