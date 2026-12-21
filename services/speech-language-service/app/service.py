"""speech-language-service: Transcribe (intake, language ID, STT, confidence), DetectLanguage, Translate (glossary,
pivot, cache) and Synthesize (speech text, TTS, Opus, cache) — AGN-DOC-15, BR-VOX-001 … 003, FR-VOX-003/005."""
import asyncio
import hashlib
import unicodedata
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import numpy as np
from agn_common.errors import AgnError
from agn_common.logging import get_logger
from agn_common.metrics import model_call, model_confidence, split_model

from app import audio as au
from app import lang as langid
from app.engines import IndicConformer, IndicTrans2, ParlerTTS, Unavailable, Whisper
from app.glossary import Glossary
from app.settings import SpeechSettings
from app.textproc import sentences, speech_text

LANGS = ("en", "hi", "kn", "te", "ta")
SYSTEM_OWNER = str(uuid.uuid5(uuid.NAMESPACE_URL, "agronova:speech-language-service"))  # owner of cached speech
SVC = "speech-language-service"
log = get_logger(__name__)
GetMedia = Callable[[str], Awaitable[bytes]]
PutMedia = Callable[[str, str, bytes], Awaitable[str]]  # (purpose, content_type, data) -> media_id


def _sha(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()[:32]


class SpeechService:
    def __init__(self, settings: SpeechSettings, glossary: Glossary, redis, *, whisper=None, conformer=None, mt=None,
                 tts=None, get_media: GetMedia | None = None, put_media: PutMedia | None = None) -> None:
        self.s, self.glossary, self.redis = settings, glossary, redis
        self.whisper = whisper or Whisper(settings.model_store, settings.threads)
        self.conformer = conformer or IndicConformer(settings.model_store)
        self.mt = mt or IndicTrans2(settings.model_store, settings.threads, settings.mt_int8)
        self.tts = tts or ParlerTTS(settings.model_store, settings.tts_idle_unload_s)
        self.get_media, self.put_media = get_media, put_media

    # ------------------------------------------------------------------ language choice (BR-VOX-003)
    def choose_language(self, probs: dict[str, float], hint: str | None, preferred: str) -> tuple[str, float, str]:
        lang, p = max(probs.items(), key=lambda kv: kv[1])
        if p >= self.s.langid_min_probability and lang in LANGS:
            return lang, p, "detected"
        if hint in LANGS and probs.get(hint, 0.0) >= 0.2:
            return hint, probs[hint], "hint"
        return preferred, probs.get(preferred, 0.0), "preferred_fallback"

    # ------------------------------------------------------------------ Transcribe (UC-VOX-01)
    async def transcribe(self, media_id: str, language_hint: str | None = None,
                         preferred: str | None = None) -> dict[str, Any]:
        if self.get_media is None:
            raise AgnError("PLT_SERVICE_UNAVAILABLE")
        data = await self.get_media(media_id)
        try:
            a = await asyncio.to_thread(au.intake, data, self.s.audio_max_bytes, self.s.audio_max_seconds,
                                        self.s.audio_padding_s, self.s.audio_min_speech_s)
        except au.AudioInvalid as exc:
            raise AgnError("VOX_AUDIO_INVALID", "We could not use this recording.", rule="BR-VOX-001",
                           details=[{"field": "audio", "reason": exc.reason}]) from exc
        hint = language_hint if language_hint in LANGS else None
        pref = preferred if preferred in LANGS else (hint or "en")
        try:
            with model_call(SVC, *split_model(self.whisper.version)):
                probs = await self.whisper.language_probs(a.samples)
            lang, p, how = self.choose_language(probs, hint, pref)
            engine = self.whisper if lang == "en" else self.conformer
            version = engine.version
            with model_call(SVC, *split_model(version)):
                text, conf = await engine.transcribe(a.samples, lang)
            model_confidence(SVC, *split_model(version), conf)
        except Unavailable as exc:
            log.warning("stt_unavailable", error=str(exc))
            raise AgnError("PLT_SERVICE_UNAVAILABLE", "Voice is unavailable, please type your question.") from exc
        text = self.glossary.correct_transcript(unicodedata.normalize("NFC", text), lang)
        log.info("transcribed", language=lang, decided_by=how, detected=max(probs, key=probs.get), hint=hint,
                 preferred=pref, confidence=conf, source_format=a.source_format, speech_s=a.speech_s)
        return {"text": text, "language": lang, "language_probability": p, "confidence": conf,
                "duration_s": a.duration_s, "model_version": version,
                "needs_confirmation": conf < self.s.stt_min_confidence}

    # ------------------------------------------------------------------ DetectLanguage
    def detect_language(self, text: str, preferred: str = "en") -> tuple[str, float]:
        return langid.detect(text, preferred)

    # ------------------------------------------------------------------ Translate (UC-VOX-02)
    async def translate(self, text: str, src: str, tgt: str, use_glossary: bool = True) -> dict[str, Any]:
        if src not in LANGS or tgt not in LANGS:
            raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "language", "reason": "UNSUPPORTED"}])
        text = unicodedata.normalize("NFC", text.strip())
        if src == tgt or not text:
            return {"text": text, "pivoted": False, "model_version": self.mt.version}
        model_seg = f"{self.mt.version}+g{self.glossary.version if use_glossary else '-'}"
        key = f"agn:speech:tr:{src}:{tgt}:{model_seg}:{_sha(text)}"
        try:
            cached = await self.redis.get(key)
            if cached is not None:
                return {"text": cached.decode() if isinstance(cached, bytes) else cached,
                        "pivoted": src != "en" and tgt != "en", "model_version": self.mt.version}
        except Exception:
            pass
        try:
            with model_call(SVC, *split_model(self.mt.version)):
                out, pivoted, notes = await self._translate(text, src, tgt, use_glossary)
        except Unavailable as exc:
            raise AgnError("PLT_SERVICE_UNAVAILABLE", "Translation is unavailable right now.") from exc
        for n in notes:
            log.info("glossary_note", note=n, src=src, tgt=tgt)
        try:
            await self.redis.set(key, out, ex=self.s.cache_ttl_s)
        except Exception:
            pass
        return {"text": out, "pivoted": pivoted, "model_version": self.mt.version}

    async def _translate(self, text: str, src: str, tgt: str, use_glossary: bool) -> tuple[str, bool, list[str]]:
        if src != "en" and tgt != "en":  # Indic → Indic pivots through English (FR-VOX-003)
            mid, _, n1 = await self._translate(text, src, "en", use_glossary)
            out, _, n2 = await self._translate(mid, "en", tgt, use_glossary)
            return out, True, n1 + n2
        sents = sentences(text) or [text]
        notes: list[str] = []
        if not (use_glossary and src == "en"):
            return " ".join(await self.mt.translate(sents, src, tgt)), False, notes
        masked = [self.glossary.protect(s) for s in sents]
        outs = await self.mt.translate([m for m, _ in masked], src, tgt)
        result = []
        for sent, (_, found), out in zip(sents, masked, outs, strict=True):
            restored = self.glossary.restore(out, found, tgt) if found else out
            if restored is None:  # the model dropped a tag: translate unmasked and check the approved terms
                notes.append("mask_lost")
                restored = (await self.mt.translate([sent], src, tgt))[0]
                missing = [e["term_en"] for e in found if (e.get(tgt) or e["term_en"]) not in restored]
                if missing:
                    notes.append("glossary_unverified:" + ",".join(missing))
            result.append(restored)
        return " ".join(result), False, notes

    # ------------------------------------------------------------------ Synthesize (UC-VOX-03)
    async def synthesize(self, text: str, language: str, voice: str | None = None) -> dict[str, Any]:
        if language not in LANGS:
            raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "language", "reason": "UNSUPPORTED"}])
        spoken, _ = speech_text(text, language, self.glossary)
        if not spoken:
            raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "text", "reason": "REQUIRED"}])
        key = f"agn:speech:tts:{language}:{voice or '-'}:{self.tts.version}:{_sha(spoken)}"
        try:
            hit = await self.redis.hgetall(key)
            if hit:
                return {"media_id": hit[b"media_id"].decode(), "duration_s": float(hit[b"duration_s"]),
                        "model_version": self.tts.version}
        except Exception:
            pass
        if self.put_media is None:
            raise AgnError("PLT_SERVICE_UNAVAILABLE")
        try:
            pieces, rate = [], 24000
            with model_call(SVC, *split_model(self.tts.version)):
                for sent in sentences(spoken) or [spoken]:  # one sentence at a time (AGN-DOC-15 §8)
                    wav, rate = await self.tts.synthesize(sent, language, voice)
                    pieces.extend([wav, np.zeros(int(rate * 0.15), np.float32)])
        except Unavailable as exc:
            raise AgnError("PLT_SERVICE_UNAVAILABLE", "Spoken answers are unavailable right now.") from exc
        samples = np.concatenate(pieces)
        data = await asyncio.to_thread(au.encode_opus, samples, rate, self.s.tts_bitrate)
        media_id = await self.put_media("tts_audio", "audio/ogg", data)
        duration = round(len(samples) / rate, 2)
        try:
            await self.redis.hset(key, mapping={"media_id": media_id, "duration_s": duration})
            await self.redis.expire(key, self.s.cache_ttl_s)
        except Exception:
            pass
        return {"media_id": media_id, "duration_s": duration, "model_version": self.tts.version}

    def models(self) -> dict[str, bool]:
        return {"whisper": self.whisper.available, "indic_conformer": self.conformer.available,
                "indictrans2": self.mt.available, "parler_tts": self.tts.available}
