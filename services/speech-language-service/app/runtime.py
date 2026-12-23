"""SVC-07 model runtimes (RC-036): the models in their own containers, and the proxies the API container uses.

The API container (role ``api``) builds its SpeechService from the ``Remote*`` proxies below. They have the same
methods as the engines in app.engines, so the service code (language routing, glossary, chunking, caching) is the
same whether a model runs in this process (role ``all``, used by tests and single-container runs) or in another
container. Each model container (role ``stt``, ``mt`` or ``tts``) serves only its own models through
``RuntimeServicer``.
"""
from __future__ import annotations

from typing import Any

import numpy as np
from agn_common.errors import AgnError
from agn_common.grpc import raise_grpc
from agn_common.logging import get_logger
from agn_proto.agronova.speech.v1 import runtime_pb2 as rp
from agn_proto.agronova.speech.v1 import runtime_pb2_grpc as rpg

from app.engines import FS2_LANGUAGES, Unavailable, fast_reads, model_dir, model_version

log = get_logger(__name__)

SR = 16_000


def to_pcm(samples: np.ndarray) -> bytes:
    return (np.clip(samples, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()


def from_pcm(data: bytes) -> np.ndarray:
    return np.frombuffer(data, dtype="<i2").astype(np.float32) / 32767.0


# ------------------------------------------------------------------ model container side
class RuntimeServicer(rpg.SpeechRuntimeServicer):
    """Serves the engines this container holds; a model it does not hold is FAILED_PRECONDITION."""

    def __init__(self, *, whisper=None, conformer=None, mt=None, tts=None) -> None:
        self.whisper, self.conformer, self.mt, self.tts = whisper, conformer, mt, tts

    def _slot(self, model: str):
        if model == "whisper" and self.whisper:
            return self.whisper.slot, self.whisper.version
        if model == "conformer" and self.conformer:
            return self.conformer.slot, self.conformer.version
        if model.startswith("mt:") and self.mt and model[3:] in self.mt.slots:
            return self.mt.slots[model[3:]], self.mt.version
        if model == "tts" and self.tts:
            return self.tts.slot, self.tts.version
        raise AgnError("PLT_VALIDATION_FAILED", f"This runtime does not hold {model!r}.",
                       details=[{"field": "model", "reason": "NOT_HERE"}])

    async def _guard(self, context, coro):
        try:
            return await coro
        except AgnError as exc:
            await raise_grpc(context, exc)
        except Unavailable as exc:
            await raise_grpc(context, AgnError("PLT_SERVICE_UNAVAILABLE", str(exc)))

    async def Load(self, request, context):
        async def run():
            slot, version = self._slot(request.model)
            await slot.get()
            return rp.RuntimeLoadResponse(loaded=True, model_version=version)
        return await self._guard(context, run())

    async def LanguageProbs(self, request, context):
        async def run():
            if not self.whisper:
                self._slot("whisper")
            probs = await self.whisper.language_probs(from_pcm(request.pcm_s16le))
            return rp.RuntimeLanguageProbs(probs={k: float(v) for k, v in probs.items()})
        return await self._guard(context, run())

    async def TranscribeAudio(self, request, context):
        async def run():
            engine = self.whisper if request.language == "en" else self.conformer
            if engine is None:
                self._slot("whisper" if request.language == "en" else "conformer")
            text, conf = await engine.transcribe(from_pcm(request.pcm_s16le), request.language)
            return rp.RuntimeTranscript(text=text, confidence=float(conf))
        return await self._guard(context, run())

    async def TranslateBatch(self, request, context):
        async def run():
            if not self.mt:
                self._slot("mt:en-indic")
            out = await self.mt.translate(list(request.sentences), request.source, request.target)
            return rp.RuntimeTranslateResponse(sentences=out)
        return await self._guard(context, run())

    async def SynthesizeSentence(self, request, context):
        async def run():
            if not self.tts:
                self._slot("tts")
            wav, rate = await self.tts.synthesize(request.sentence, request.language, request.voice or None)
            return rp.RuntimeSynthesizeResponse(pcm_s16le=to_pcm(wav), sample_rate=int(rate))
        return await self._guard(context, run())


# ------------------------------------------------------------------ API container side
async def _call(client, method: str, request):
    """A model container that is down, starting or too slow is the same to the service as a model that is not
    installed: engines.Unavailable, which it already turns into the farmer-facing "unavailable" answers."""
    for attempt in (1, 2):
        try:
            return await client.call(method, request)
        except AgnError as exc:
            if exc.code in ("PLT_SERVICE_UNAVAILABLE", "PLT_DEADLINE_EXCEEDED", "PLT_TIMEOUT"):
                raise Unavailable(f"speech runtime: {exc.code}") from exc
            if wrong_runtime(exc):
                # RC-048: the three runtimes share port 9107. When they are recreated together their addresses can
                # swap, and a channel still open to the old address reaches another runtime, which says so
                if attempt == 1:
                    log.warning("speech_runtime_reconnect", target=client.target, method=method)
                    await client.reconnect()
                    continue
                raise Unavailable("speech runtime: wrong container") from exc
            raise
    raise AssertionError("unreachable")


def wrong_runtime(exc: AgnError) -> bool:
    # only the code and message cross gRPC (agn_common.grpc.raise_grpc), so the servicer's own words are matched
    return exc.code == "PLT_VALIDATION_FAILED" and "does not hold" in (exc.message or "")


class RemoteSlot:
    """Stands in for engines.ModelSlot. ``model`` is what this process last saw (the runtime may have unloaded an
    on-demand model since; the next call loads it again there). ``get`` asks the runtime to load the model."""

    def __init__(self, client, name: str) -> None:
        self.client, self.name = client, name
        self.model: Any = None

    async def get(self) -> Any:
        await _call(self.client, "Load", rp.RuntimeLoadRequest(model=self.name))
        self.model = True
        return self.model

    def reap(self, now: float | None = None) -> bool:  # the runtime unloads its own on-demand models
        return False


class _Remote:
    def __init__(self, client, store: str, model_id: str, fallback: str) -> None:
        self.client = client
        self.path = model_dir(store, model_id)
        self.version = model_version(self.path, fallback)

    @property
    def available(self) -> bool:  # same model store, mounted read-only into every speech container
        return self.path.exists()


class RemoteWhisper(_Remote):
    def __init__(self, client, store: str) -> None:
        super().__init__(client, store, "whisper-small-ct2", "whisper-small-ct2@0.0.0")
        self.slot = RemoteSlot(client, "whisper")

    async def language_probs(self, samples: np.ndarray) -> dict[str, float]:
        r = await _call(self.client, "LanguageProbs", rp.RuntimeAudio(pcm_s16le=to_pcm(samples)))
        self.slot.model = True
        return dict(r.probs)

    async def transcribe(self, samples: np.ndarray, language: str = "en") -> tuple[str, float]:
        r = await _call(self.client, "TranscribeAudio", rp.RuntimeAudio(pcm_s16le=to_pcm(samples), language=language))
        return r.text, r.confidence


class RemoteConformer(_Remote):
    def __init__(self, client, store: str, int8: bool = False) -> None:
        quantised = int8 and (model_dir(store, "indic-conformer-600m-int8") / "config.json").exists()
        super().__init__(client, store, "indic-conformer-600m-int8" if quantised else "indic-conformer-600m",
                         "indic-conformer-600m@0.0.0")
        self.slot = RemoteSlot(client, "conformer")

    async def transcribe(self, samples: np.ndarray, language: str) -> tuple[str, float]:
        r = await _call(self.client, "TranscribeAudio", rp.RuntimeAudio(pcm_s16le=to_pcm(samples), language=language))
        self.slot.model = True
        return r.text, r.confidence


class RemoteMT:
    def __init__(self, client, store: str, int8: bool) -> None:
        self.client = client
        self.paths = {"en-indic": model_dir(store, "indictrans2-en-indic-200m"),
                      "indic-en": model_dir(store, "indictrans2-indic-en-200m")}
        self.version = model_version(self.paths["en-indic"], "indictrans2-200m@0.0.0") + ("+int8" if int8 else "")
        self.slots = {k: RemoteSlot(client, f"mt:{k}") for k in self.paths}

    @property
    def available(self) -> bool:
        return all((p / "config.json").exists() for p in self.paths.values())

    async def translate(self, sentences: list[str], src: str, tgt: str) -> list[str]:
        r = await _call(self.client, "TranslateBatch", rp.RuntimeTranslateRequest(sentences=sentences, source=src,
                                                                                target=tgt))
        return list(r.sentences)


class RemoteTTS(_Remote):
    def __init__(self, client, store: str, int8: bool, fast_languages: tuple[str, ...] = ()) -> None:
        super().__init__(client, store, "indic-parler-tts", "indic-parler-tts@0.0.0")
        self.version += "+int8" if int8 else ""
        self.slot = RemoteSlot(client, "tts")
        # RC-047: which model the tts container speaks each language with, read from the same model store, so the
        # API container keys its recording cache by the voice that made it
        fast = model_dir(store, "fastspeech2-hs")
        self.fast_version = model_version(fast, "fastspeech2-hs@0.0.0")
        self.fast_languages = tuple(lang for lang in fast_languages if lang in FS2_LANGUAGES) if fast.exists() else ()

    @property
    def available(self) -> bool:
        return self.path.exists() or bool(self.fast_languages)

    def version_for(self, language: str, text: str = "") -> str:
        return self.fast_version if language in self.fast_languages and fast_reads(text) else self.version

    async def synthesize(self, sentence: str, language: str, voice: str | None) -> tuple[np.ndarray, int]:
        r = await _call(self.client, "SynthesizeSentence", rp.RuntimeSynthesizeRequest(
            sentence=sentence, language=language, voice=voice or ""))
        self.slot.model = True
        return np.frombuffer(r.pcm_s16le, dtype="<i2").astype(np.float32) / 32767.0, r.sample_rate
