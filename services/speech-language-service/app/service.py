"""speech-language-service: Transcribe (intake, language ID, STT, confidence), DetectLanguage, Translate (glossary,
pivot, cache) and Synthesize (speech text, TTS, Opus, cache) — AGN-DOC-15, BR-VOX-001 … 003, FR-VOX-003/005."""
import asyncio
import hashlib
import time
import unicodedata
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import numpy as np
from agn_common.errors import AgnError
from agn_common.logging import get_logger
from agn_common.metrics import model_call, model_confidence, split_model
from agn_common.resilience import start_detached
from prometheus_client import Counter

from app import audio as au
from app import lang as langid
from app import tm
from app.engines import FastSpeech2HS, IndicConformer, IndicTrans2, ParlerTTS, TTSRouter, Unavailable, Whisper
from app.glossary import Glossary
from app.settings import SpeechSettings
from app.textproc import sentences, speech_chunks, speech_text

LANGS = ("en", "hi", "kn", "te", "ta")
TM_HITS = Counter("speech_translation_memory_hits", "Sentences translated without the model (RC-040)", ["layer"])
SYSTEM_OWNER = str(uuid.uuid5(uuid.NAMESPACE_URL, "agronova:speech-language-service"))  # owner of cached speech
SVC = "speech-language-service"
log = get_logger(__name__)
GetMedia = Callable[[str], Awaitable[bytes]]
PutMedia = Callable[[str, str, bytes], Awaitable[str]]  # (purpose, content_type, data) -> media_id
SignMedia = Callable[[str], Awaitable[str]]  # media_id -> signed URL the browser can play (AGN-DOC-15 §8)


def _sha(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()[:32]


class SpeechService:
    def __init__(self, settings: SpeechSettings, glossary: Glossary, redis, *, whisper=None, conformer=None, mt=None,
                 tts=None, get_media: GetMedia | None = None, put_media: PutMedia | None = None,
                 sign_media: SignMedia | None = None, templates: tm.Templates | None = None) -> None:
        self.s, self.glossary, self.redis = settings, glossary, redis
        self.templates = templates if templates is not None else tm.Templates.load()
        self.whisper = whisper or Whisper(settings.model_store, settings.threads)
        self.conformer = conformer or IndicConformer(settings.model_store, settings.threads,
                                                     settings.stt_conformer_int8)
        self.mt = mt or IndicTrans2(settings.model_store, settings.threads, settings.mt_int8)
        self.tts = tts or TTSRouter(
            FastSpeech2HS(settings.model_store, settings.tts_fast_threads, settings.tts_fast_languages),
            ParlerTTS(settings.model_store, settings.tts_idle_unload_s, settings.tts_int8, settings.tts_codec_threads))
        self.get_media, self.put_media, self.sign_media = get_media, put_media, sign_media
        self._inflight: dict[str, asyncio.Future] = {}  # synthesis by cache key: one run per recording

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
        self._warm_tts()
        try:
            a = await asyncio.to_thread(au.intake, data, self.s.audio_max_bytes, self.s.audio_max_seconds,
                                        self.s.audio_padding_s, self.s.audio_min_speech_s)
        except au.AudioInvalid as exc:
            raise AgnError("VOX_AUDIO_INVALID", "We could not use this recording.", rule="BR-VOX-001",
                           details=[{"field": "audio", "reason": exc.reason}]) from exc
        hint = language_hint if language_hint in LANGS else None
        pref = preferred if preferred in LANGS else (hint or "en")
        try:
            # Language ID and speech-to-text run at the same time (RC-035): the transcript is started in the language
            # the farmer most likely spoke (the hint, else their profile language) while Whisper identifies it. When
            # the identification agrees, as it usually does, the result is ready after the slower of the two instead
            # of their sum; when it does not, the right engine transcribes again, so a wrong guess costs time only.
            guess = hint or pref
            speculative = asyncio.ensure_future(self._stt(guess, a.samples))
            try:
                with model_call(SVC, *split_model(self.whisper.version)):
                    probs = await self.whisper.language_probs(a.samples)
                lang, p, how = self.choose_language(probs, hint, pref)
                if lang == guess:
                    text, conf, version = await speculative
                else:
                    speculative.cancel()
                    text, conf, version = await self._stt(lang, a.samples)
            finally:
                if not speculative.done():
                    speculative.cancel()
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

    def _warm_tts(self) -> None:
        """A voice question is usually followed by a spoken answer: start loading Parler-TTS now (about 9 s), while
        the question is transcribed and answered, instead of when Listen is tapped (RC-035). The model still unloads
        after vox.tts.idle_unload_s without use (AGN-DOC-13 §7)."""
        if not getattr(self.tts, "available", False) or getattr(self.tts.slot, "model", None) is not None:
            return
        if "tts-load" in self._inflight:
            return
        task = start_detached(self.tts.slot.get())
        self._inflight["tts-load"] = task

        def done(t: asyncio.Future) -> None:
            self._inflight.pop("tts-load", None)
            if not t.cancelled() and t.exception() is not None:
                log.warning("tts_warm_failed", error=str(t.exception()))
        task.add_done_callback(done)

    async def _stt(self, lang: str, samples: np.ndarray) -> tuple[str, float, str]:
        engine = self.whisper if lang == "en" else self.conformer
        with model_call(SVC, *split_model(engine.version)):
            text, conf = await engine.transcribe(samples, lang)
        return text, conf, engine.version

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
        if use_glossary and src != "en" and self.s.glossary_keep_terms:
            model_seg += "+it"  # RC-048: translations made before approved terms were kept are not reused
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
        if not use_glossary or src != "en" and not self.s.glossary_keep_terms:
            return " ".join(await self._mt(sents, src, tgt, "-")), False, notes
        if src != "en":
            return " ".join(await self._from_indic(sents, src, notes)), False, notes
        done: dict[int, str] = {}
        for i, sent in enumerate(sents):  # RC-040: approved templates first
            hit = await self._template(sent, tgt)
            if hit is not None:
                done[i] = hit
        rest = [i for i in range(len(sents)) if i not in done]
        masked = [self.glossary.protect(sents[i]) for i in rest]
        outs = await self._mt([m for m, _ in masked], src, tgt, self.glossary.version)
        result = dict(done)
        for i, (_, found), out in zip(rest, masked, outs, strict=True):
            sent = sents[i]
            restored = self.glossary.restore(out, found, tgt) if found else out
            if restored is None:  # the model dropped a tag: translate unmasked and check the approved terms
                notes.append("mask_lost")
                restored = (await self.mt.translate([sent], src, tgt))[0]
                missing = [e["term_en"] for e in found if (e.get(tgt) or e["term_en"]) not in restored]
                if missing:
                    notes.append("glossary_unverified:" + ",".join(missing))
            result[i] = restored
        return " ".join(result[i] for i in range(len(sents))), False, notes

    async def _from_indic(self, sents: list[str], src: str, notes: list[str]) -> list[str]:
        """Indic→en with the approved terms kept (RC-048). Each disease, pest or input term goes in as its English
        term; a sentence whose translation then lacks a term or a crop it named is translated as written, and any
        approved term that is lost is added in brackets."""
        inl = [self.glossary.inline_terms(x, src) for x in sents]
        outs = await self._mt([t for t, _ in inl], src, "en", "-")
        crops = [[e for e in self.glossary.terms_in(x, src) if e.get("category") == "crop"] for x in sents]
        bad = [i for i, ((_, found), out) in enumerate(zip(inl, outs, strict=True))
               if found and not self.glossary.has_terms(out, found + crops[i])]
        if bad:
            notes.append("inline_lost")
            plain = await self._mt([sents[i] for i in bad], src, "en", "-")
            for i, out in zip(bad, plain, strict=True):
                outs[i], lost = self.glossary.keep_terms(sents[i], src, out)
                if lost:
                    notes.append("glossary_added:" + ",".join(lost))
        return outs

    async def _template(self, sentence: str, tgt: str) -> str | None:
        """An approved template's translation with its slots filled (RC-040), or None."""
        hit = self.templates.match(sentence, tgt)
        if hit is None:
            return None
        t, values = hit
        places = [v for k, v in values.items() if t.slots[k] == "place"]
        names = dict(zip(places, await self._mt(places, "en", tgt, "-"), strict=True)) if places else {}

        def crop(value: str, lang: str) -> str | None:
            e = self.glossary.by_en.get(value.strip().lower())
            return (e or {}).get(lang)
        out = tm.fill(t, tgt, values, crop, names)
        if out is not None:
            TM_HITS.labels("template").inc()
        return out

    async def _mt(self, sents: list[str], src: str, tgt: str, glossary_version: str) -> list[str]:
        """IndicTrans2 behind the phrase memory (RC-040): only sentences not translated before reach the model."""
        if not sents:
            return []
        seg = f"{self.mt.version}+g{glossary_version}"
        keys = [f"agn:speech:tm:{src}:{tgt}:{seg}:{_sha(x)}" for x in sents]
        try:
            got = await self.redis.mget(keys)
        except Exception:
            got = [None] * len(sents)
        out = [None if g is None else (g.decode() if isinstance(g, bytes) else g) for g in got]
        todo = [i for i, o in enumerate(out) if o is None]
        TM_HITS.labels("phrase").inc(len(sents) - len(todo))
        if todo:
            fresh = await self.mt.translate([sents[i] for i in todo], src, tgt)
            for i, f in zip(todo, fresh, strict=True):
                out[i] = f
            try:
                async with self.redis.pipeline(transaction=False) as p:
                    for i in todo:
                        p.set(keys[i], out[i], ex=self.s.tm_ttl_s)
                    await p.execute()
            except Exception:
                pass
        return out  # type: ignore[return-value]

    # ------------------------------------------------------------------ Synthesize (UC-VOX-03)
    async def synthesize(self, text: str, language: str, voice: str | None = None,
                         part: int | None = None) -> dict[str, Any]:
        """UC-VOX-03. With `part`, one short chunk of the spoken text (AGN-DOC-15 §8: the first plays while later
        ones are generated) and the next chunk is started in the background; without it, the whole text as one
        recording (API-08-004 callers that have not moved to parts)."""
        if language not in LANGS:
            raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "language", "reason": "UNSUPPORTED"}])
        spoken, _ = speech_text(text, language, self.glossary)
        chunks = speech_chunks(spoken)
        if not chunks:
            raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "text", "reason": "REQUIRED"}])
        if self.put_media is None:
            raise AgnError("PLT_SERVICE_UNAVAILABLE")
        if part is None:
            out = await self._recording(chunks, language, voice)
            return {**out, "part": 0, "parts": 1, "text": spoken, "audio_url": await self._signed(out["media_id"])}
        if not 0 <= part < len(chunks):
            raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "part", "reason": "OUT_OF_RANGE"}])
        out = await self._recording([chunks[part]], language, voice)
        if part + 1 < len(chunks):  # read-ahead: the next chunks, one after another, while this one plays
            # RC-050: the next few only. The player asks for each part as it plays, which reads further ahead; an
            # answer nobody listens to past its start no longer keeps the slow English voice busy for minutes, which
            # slowed knowledge search on the shared cores past its deadline
            self._read_ahead(chunks[part + 1:part + 1 + self.s.tts_read_ahead_parts], language, voice)
        return {**out, "part": part, "parts": len(chunks), "text": chunks[part],
                "audio_url": await self._signed(out["media_id"])}

    async def _signed(self, media_id: str) -> str:
        """A fresh signed URL for each answer, never cached: it expires (AGN-DOC-20), the recording does not."""
        if self.sign_media is None:
            return ""
        try:
            return await self.sign_media(media_id)
        except Exception as exc:  # noqa: BLE001 - the media id is still returned; the caller reports it
            log.warning("tts_sign_failed", error=type(exc).__name__)
            return ""

    def _read_ahead(self, chunks: list[str], language: str, voice: str | None) -> None:
        """Synthesise the remaining chunks one after another in the background (one run per text). Generation is
        slower than playback on CPU (about 2.5-3x the audio's length), so starting the whole rest at once, rather
        than one chunk per request, is what keeps the gaps between chunks short."""
        key = f"ahead:{language}:{voice or '-'}:{_sha(*chunks)}"
        if key in self._inflight:
            return

        async def run() -> None:
            for chunk in chunks:
                try:
                    await self._recording_task([chunk], language, voice)
                except Exception:  # noqa: BLE001 - asked for again by the client, which then sees the error
                    return
        task = start_detached(run())
        self._inflight[key] = task
        task.add_done_callback(lambda _t: self._inflight.pop(key, None))

    async def _recording(self, chunks: list[str], language: str, voice: str | None) -> dict[str, Any]:
        """The recording of these chunks, from the cache, from a synthesis already running, or a new one. The work
        is shielded: a caller that gives up (deadline, retry) does not cancel it, so a retry finds it done."""
        return await asyncio.shield(self._recording_task(chunks, language, voice))

    def _recording_task(self, chunks: list[str], language: str, voice: str | None) -> asyncio.Future:
        key = f"agn:speech:tts:{language}:{voice or '-'}:{self._tts_version(language, chunks)}:{_sha(*chunks)}"
        if (task := self._inflight.get(key)) is not None:
            return task
        task = start_detached(self._synthesise(key, chunks, language, voice))
        self._inflight[key] = task
        task.add_done_callback(lambda _t: self._inflight.pop(key, None))
        return task

    async def _synthesise(self, key: str, chunks: list[str], language: str, voice: str | None) -> dict[str, Any]:
        try:
            hit = await self.redis.hgetall(key)
            if hit:
                return {"media_id": hit[b"media_id"].decode(), "duration_s": float(hit[b"duration_s"]),
                        "model_version": self._tts_version(language, chunks)}
        except Exception:
            pass
        t0 = time.perf_counter()
        try:
            pieces, rate = [], 24000
            with model_call(SVC, *split_model(self._tts_version(language, chunks))):
                for chunk in chunks:
                    wav, rate = await self.tts.synthesize(chunk, language, voice)
                    pieces.extend([wav, np.zeros(int(rate * 0.15), np.float32)])
        except Unavailable as exc:
            raise AgnError("PLT_SERVICE_UNAVAILABLE", "Spoken answers are unavailable right now.") from exc
        samples = np.concatenate(pieces[:-1])  # no trailing silence: chunks play back to back
        t1 = time.perf_counter()
        data = await asyncio.to_thread(au.encode_opus, samples, rate, self.s.tts_bitrate)
        t2 = time.perf_counter()
        media_id = await self.put_media("tts_audio", "audio/ogg", data)
        duration = round(len(samples) / rate, 2)
        log.info("synthesised", language=language, chunks=len(chunks), audio_s=duration,
                 model_s=round(t1 - t0, 2), encode_s=round(t2 - t1, 2), store_s=round(time.perf_counter() - t2, 2))
        try:
            await self.redis.hset(key, mapping={"media_id": media_id, "duration_s": duration})
            await self.redis.expire(key, self.s.cache_ttl_s)
        except Exception:
            pass
        return {"media_id": media_id, "duration_s": duration, "model_version": self._tts_version(language, chunks)}

    def _tts_version(self, language: str, chunks: list[str] | None = None) -> str:
        """The voice model that speaks this text (RC-047, RC-048): part of the cache key, so a recording made by one
        voice is never served for another."""
        version_for = getattr(self.tts, "version_for", None)
        return version_for(language, " ".join(chunks or [])) if version_for else self.tts.version

    def models(self) -> dict[str, bool]:
        return {"whisper": self.whisper.available, "indic_conformer": self.conformer.available,
                "indictrans2": self.mt.available, "tts": self.tts.available}
