"""Model engines for SVC-07 (AGN-DOC-13 §6, AGN-DOC-15 §4–8). Each engine loads lazily from the local model store;
a missing model makes the engine unavailable, and the caller degrades as AGN-DOC-15 §9 describes."""
import asyncio
import json
import math
import re
import threading
import time
import unicodedata
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
from agn_common.logging import get_logger
from agn_common.model_integrity import ModelIntegrityError, verify_model

log = get_logger(__name__)
LID_LANGS = ("en", "hi", "kn", "te", "ta", "mr", "ur", "ml")  # supported plus common confusions (AGN-DOC-15 §4)
IT2_TAGS = {"en": "eng_Latn", "hi": "hin_Deva", "kn": "kan_Knda", "te": "tel_Telu", "ta": "tam_Taml"}
# One speaker per language from the Indic Parler-TTS card's recommended list (final choice: listening test, §11).
TTS_VOICES = {"en": "Thoma", "hi": "Rohit", "kn": "Suresh", "te": "Prakash", "ta": "Jaya"}
TTS_STYLE = ("{speaker} speaks at a moderate pace with a clear, close-sounding voice and very clear audio, "
             "with no background noise.")


class Unavailable(Exception):
    """The model is not installed or failed to load."""


def model_dir(store: str, model_id: str) -> Path:
    """The installed version's own directory (the `current` link resolved): models loaded with trust_remote_code get
    their module name from the directory, so two models must never share the name `current`."""
    link = Path(store) / model_id / "current"
    return link.resolve() if link.exists() else link


def verified(path: Path) -> None:
    """AGN-DOC-20 §10: installed files match their SHA-256 values, or the engine reports itself unavailable."""
    try:
        verify_model(path)
    except ModelIntegrityError as exc:
        raise Unavailable(str(exc)) from exc


def model_version(path: Path, fallback: str) -> str:
    m = path / "MANIFEST.json"
    if m.exists():
        d = json.loads(m.read_text())
        return f"{d['model_id']}@{d['version']}"
    return fallback


# One model load at a time in the whole process: transformers' lazy imports are not thread-safe, and two slots loading
# at once (both translation directions on the first Kannada question) failed with "cannot import name
# AutoModelForSeq2SeqLM" on the running stack. Loads are rare; inference stays concurrent.
LOAD_LOCK = threading.Lock()


def _load_serialised(loader: Callable[[], Any]) -> Any:
    with LOAD_LOCK:
        return loader()


class ModelSlot:
    """Loads a model on first use, shares one load among concurrent callers and (optionally) unloads after idle_s."""

    def __init__(self, loader: Callable[[], Any], idle_s: float | None = None) -> None:
        self.loader, self.idle_s = loader, idle_s
        self.model: Any = None
        self.loads = 0
        self.last = 0.0
        self.lock = asyncio.Lock()

    async def get(self) -> Any:
        async with self.lock:
            if self.model is None:
                self.model = await asyncio.to_thread(_load_serialised, self.loader)
                self.loads += 1
            self.last = time.monotonic()
            return self.model

    def reap(self, now: float | None = None) -> bool:
        if self.idle_s and self.model is not None and (now or time.monotonic()) - self.last >= self.idle_s:
            self.model = None
            return True
        return False


# ------------------------------------------------------------------ MDL-04E Whisper small (faster-whisper)
class Whisper:
    def __init__(self, store: str, threads: int = 2) -> None:
        self.path = model_dir(store, "whisper-small-ct2")
        self.version = model_version(self.path, "whisper-small-ct2@0.0.0")
        self.threads = threads
        self.slot = ModelSlot(self._load)

    @property
    def available(self) -> bool:
        return (self.path / "model.bin").exists()

    def _load(self):
        if not self.available:
            raise Unavailable("whisper-small-ct2 not installed")
        verified(self.path)
        from faster_whisper import WhisperModel
        # two workers: language ID and an English transcript can run at the same time (RC-035); weights are shared
        return WhisperModel(str(self.path), device="cpu", compute_type="int8", cpu_threads=self.threads, num_workers=2)

    async def language_probs(self, samples: np.ndarray) -> dict[str, float]:
        model = await self.slot.get()

        def run():
            _, _, probs = model.detect_language(samples[: 30 * 16000])
            return dict(probs)
        probs = await asyncio.to_thread(run)
        kept = {lang: probs.get(lang, 0.0) for lang in LID_LANGS}
        total = sum(kept.values()) or 1.0
        return {k: round(v / total, 4) for k, v in kept.items()}

    async def transcribe(self, samples: np.ndarray, language: str = "en") -> tuple[str, float]:
        model = await self.slot.get()

        def run():
            segments, _ = model.transcribe(samples, language=language, beam_size=5, temperature=0.0,
                                           vad_filter=True, without_timestamps=True, condition_on_previous_text=False)
            return list(segments)
        segs = await asyncio.to_thread(run)
        text = " ".join(s.text.strip() for s in segs).strip()
        return unicodedata.normalize("NFC", text), whisper_confidence(
            [{"start": s.start, "end": s.end, "avg_logprob": s.avg_logprob, "no_speech_prob": s.no_speech_prob}
             for s in segs])


def whisper_confidence(segments: list[dict]) -> float:
    """Duration-weighted exp(average log-probability), reduced when no-speech probability > 0.5."""
    if not segments:
        return 0.0
    total = sum(s["end"] - s["start"] for s in segments) or 1.0
    c = sum((s["end"] - s["start"]) * math.exp(s["avg_logprob"]) * (1 - max(0.0, s["no_speech_prob"] - 0.5))
            for s in segments) / total
    return round(min(max(c, 0.0), 1.0), 3)


def ctc_confidence(frame_posteriors: np.ndarray, blank: int) -> float:
    """IndicConformer (CTC): mean of the maximum posterior over non-blank frames."""
    best = frame_posteriors.argmax(axis=-1)
    keep = frame_posteriors.max(axis=-1)[best != blank]
    return round(float(keep.mean()), 3) if keep.size else 0.0


# ------------------------------------------------------------------ MDL-04 IndicConformer 600M multilingual
class IndicConformer:
    CTC_SESSIONS = ("encoder", "ctc_decoder")  # the CTC path this service uses (BR-VOX-002 confidence from CTC)

    def __init__(self, store: str, threads: int = 2, int8: bool = False) -> None:
        # RC-036: the INT8 encoder (indic-conformer-600m-int8) when installed and enabled, else the FP32 checkpoint
        quantised = model_dir(store, "indic-conformer-600m-int8")
        use_int8 = int8 and (quantised / "config.json").exists()
        self.path = quantised if use_int8 else model_dir(store, "indic-conformer-600m")
        self.version = model_version(self.path, "indic-conformer-600m@0.0.0")
        self.threads = threads
        self.slot = ModelSlot(self._load)

    @property
    def available(self) -> bool:
        return (self.path / "config.json").exists()

    def _load(self):
        if not self.available:
            raise Unavailable("indic-conformer-600m not installed (gated: accept terms and run download_models.py --gated)")
        verified(self.path)
        # The checkpoint's own from_pretrained always calls snapshot_download (network). Build the model class from the
        # pinned model_onnx.py in the installed directory instead, pointing it at the local assets.
        import importlib.util
        spec = importlib.util.spec_from_file_location("agn_indic_conformer_onnx", self.path / "model_onnx.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        # The checkpoint's code opens 28 ONNX sessions with default options: each sizes its thread pool to every CPU
        # (14 here), against the 2-thread budget (AGN-DOC-13 §8), and they starved Whisper's language ID when both
        # ran together; opening them all also doubled the memory peak while loading. Let its constructor open none,
        # then open the two the CTC path uses, with the budget. The RNN-T ones are never called (or installed, INT8).
        import types

        import onnxruntime as ort
        real_ort = mod.ort
        mod.ort = types.SimpleNamespace(InferenceSession=lambda *a, **k: None)
        try:
            model = mod.IndicASRModel(mod.IndicASRConfig(ts_folder=str(self.path)))
        finally:
            mod.ort = real_ort
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = self.threads
        opts.inter_op_num_threads = 1
        for name in list(model.models):
            if name == "preprocessor":
                continue
            model.models[name] = (ort.InferenceSession(str(self.path / "assets" / f"{name}.onnx"), opts,
                                                       providers=["CPUExecutionProvider"])
                                  if name in self.CTC_SESSIONS else None)
        return model

    async def transcribe(self, samples: np.ndarray, language: str) -> tuple[str, float]:
        model = await self.slot.get()

        def run():
            import torch
            wav = torch.from_numpy(samples).unsqueeze(0)
            enc, lengths = model.encode(wav)
            text = model._ctc_decode(enc, lengths, language)
            # Frame posteriors from the same CTC head and language mask the decoder uses (BR-VOX-002 confidence).
            logits = model.models["ctc_decoder"].run(["logprobs"], {"encoder_output": enc})[0]
            post = torch.from_numpy(logits[:, :, model.language_masks[language]]).log_softmax(dim=-1)[0].exp().numpy()
            return text, ctc_confidence(post, model.config.BLANK_ID)
        text, conf = await asyncio.to_thread(run)
        return unicodedata.normalize("NFC", str(text).strip()), conf


# ------------------------------------------------------------------ MDL-05 IndicTrans2 distilled 200M (two directions)
class IndicTrans2:
    def __init__(self, store: str, threads: int = 2, int8: bool = False) -> None:
        self.paths = {"en-indic": model_dir(store, "indictrans2-en-indic-200m"),
                      "indic-en": model_dir(store, "indictrans2-indic-en-200m")}
        self.version = model_version(self.paths["en-indic"], "indictrans2-200m@0.0.0") + ("+int8" if int8 else "")
        self.threads, self.int8 = threads, int8
        self.slots = {k: ModelSlot(lambda k=k: self._load(k)) for k in self.paths}
        self.gen_locks = {k: asyncio.Lock() for k in self.paths}

    @property
    def available(self) -> bool:
        return all((p / "config.json").exists() for p in self.paths.values())

    def _load(self, direction: str):
        path = self.paths[direction]
        if not (path / "config.json").exists():
            raise Unavailable(f"indictrans2 {direction} not installed (gated)")
        verified(path)  # before trust_remote_code imports the model's own Python
        import torch
        from transformers import AutoModelForSeq2SeqLM, AutoTokenizer
        torch.set_num_threads(self.threads)
        tok = AutoTokenizer.from_pretrained(str(path), trust_remote_code=True)
        model = AutoModelForSeq2SeqLM.from_pretrained(str(path), trust_remote_code=True, low_cpu_mem_usage=True).eval()
        # IndicTrans2's remote code reads the KV cache as legacy tuples; without this, transformers ≥ 4.5x hands it a
        # Cache object and generation fails (or, with use_cache=False, runs ~6× slower). Output verified identical.
        model._supports_default_dynamic_cache = lambda: False
        if self.int8:  # dynamic int8 on Linear layers (see SpeechSettings.mt_int8)
            model = torch.ao.quantization.quantize_dynamic(model, {torch.nn.Linear}, dtype=torch.qint8)
        try:
            from IndicTransToolkit.processor import IndicProcessor
            proc = IndicProcessor(inference=True)
        except ImportError:
            proc = None
        return tok, model, proc

    async def translate(self, sentences: list[str], src: str, tgt: str) -> list[str]:
        """One direction, sentence batches of up to 16, beam 4, at most 256 tokens (AGN-DOC-15 §6)."""
        direction = "en-indic" if src == "en" else "indic-en"
        tok, model, proc = await self.slots[direction].get()
        s_tag, t_tag = IT2_TAGS[src], IT2_TAGS[tgt]

        def run(batch: list[str]) -> list[str]:
            import torch
            pre = proc.preprocess_batch(batch, src_lang=s_tag, tgt_lang=t_tag) if proc else \
                [f"{s_tag} {t_tag} {s}" for s in batch]
            enc = tok(pre, truncation=True, padding="longest", max_length=256, return_tensors="pt")
            with torch.inference_mode():
                out = model.generate(**enc, num_beams=4, max_length=256, use_cache=True)
            dec = tok.batch_decode(out, skip_special_tokens=True, clean_up_tokenization_spaces=True)
            return proc.postprocess_batch(dec, lang=t_tag) if proc else dec

        out: list[str] = []
        # RC-048: one generate at a time per direction. Concurrent requests ran model.generate on several threads at
        # once: each held its own beam buffers (5.1 GB, killed by the kernel) and the dynamically quantised layers
        # crashed (exit 139). On the runtime's two cores, parallel runs gained nothing.
        async with self.gen_locks[direction]:
            for i in range(0, len(sentences), 16):
                out.extend(await asyncio.to_thread(run, sentences[i:i + 16]))
        return [unicodedata.normalize("NFC", s) for s in out]


# ------------------------------------------------------------------ MDL-06 Indic Parler-TTS (on demand)
def onnx_codec_decode(path: Path, threads: int) -> Callable[..., Any]:
    """A drop-in for DacModel.decode, as Parler-TTS's generate calls it (audio_codes=..., returns .audio_values)."""
    import onnxruntime as ort
    import torch
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = threads
    sess = ort.InferenceSession(str(path), opts, providers=["CPUExecutionProvider"])

    def decode(audio_codes, **_ignored):
        codes = audio_codes.detach().cpu().numpy().astype(np.int64)
        while codes.ndim > 3:  # the 4-D (chunk, batch, codebooks, frames) form, one chunk
            codes = codes[0]
        audio = sess.run(None, {"codes": codes})[0]
        return SimpleNamespace(audio_values=torch.from_numpy(audio))
    return decode


class ParlerTTS:
    def __init__(self, store: str, idle_s: float, int8: bool = False, codec_threads: int = 2) -> None:
        self.path = model_dir(store, "indic-parler-tts")
        self.codec_path = model_dir(store, "indic-parler-tts-codec")
        self.version = model_version(self.path, "indic-parler-tts@0.0.0") + ("+int8" if int8 else "")
        self.int8, self.codec_threads = int8, codec_threads
        self.slot = ModelSlot(self._load, idle_s=idle_s)

    @property
    def available(self) -> bool:
        return (self.path / "config.json").exists()

    def _load(self):
        if not self.available:
            raise Unavailable("indic-parler-tts not installed (gated)")
        verified(self.path)
        from parler_tts import ParlerTTSForConditionalGeneration
        from transformers import AutoTokenizer
        # weights load straight into the model (accelerate): no randomly initialised second copy of 3.75 GB
        model = ParlerTTSForConditionalGeneration.from_pretrained(str(self.path), low_cpu_mem_usage=True).eval()
        if self.int8:
            import torch
            model.decoder = torch.ao.quantization.quantize_dynamic(model.decoder, {torch.nn.Linear}, dtype=torch.qint8)
        if (self.codec_path / "codec_decoder.onnx").exists():
            verified(self.codec_path)
            model.audio_encoder.decode = onnx_codec_decode(self.codec_path / "codec_decoder.onnx", self.codec_threads)
        tok = AutoTokenizer.from_pretrained(str(self.path))
        local = self.path / "description_tokenizer"  # pinned in ml/models.yaml and installed with the model
        if not local.exists():  # never fall back to the config's Hub id: runtime downloads are unpinned (AGN-DOC-20 §10)
            raise Unavailable("indic-parler-tts description tokenizer not installed")
        desc_tok = AutoTokenizer.from_pretrained(str(local))
        return model, tok, desc_tok

    def version_for(self, language: str) -> str:
        return self.version

    async def synthesize(self, sentence: str, language: str, voice: str | None) -> tuple[np.ndarray, int]:
        model, tok, desc_tok = await self.slot.get()
        speaker = voice or TTS_VOICES.get(language, "Thoma")

        def run():
            import torch
            desc = desc_tok(TTS_STYLE.format(speaker=speaker), return_tensors="pt")
            prompt = tok(sentence, return_tensors="pt")
            with torch.inference_mode():
                audio = model.generate(input_ids=desc.input_ids, attention_mask=desc.attention_mask,
                                       prompt_input_ids=prompt.input_ids, prompt_attention_mask=prompt.attention_mask)
            return audio.cpu().numpy().squeeze().astype(np.float32), int(model.config.sampling_rate)
        return await asyncio.to_thread(run)


# ------------------------------------------------------------------ MDL-06 for hi/kn/ta/te: FastSpeech2-HS (RC-047)
FS2_LANGUAGES = {"hi": "hindi", "kn": "kannada", "ta": "tamil", "te": "telugu"}


class FastSpeech2HS:
    """IIT Madras FastSpeech2 + HiFi-GAN, about 1 s a sentence on 4 CPU threads where Parler-TTS takes 12-27 s, and as
    clear on the transcribe-back check for these four languages (RC-047). It runs in a worker process of its own
    (app.fs2_worker: the text front-end needs a writable working directory), stays loaded (about 1 GB) and speaks
    one sentence at a time."""

    def __init__(self, store: str, threads: int = 4, languages: tuple[str, ...] = tuple(FS2_LANGUAGES)) -> None:
        self.path = model_dir(store, "fastspeech2-hs")
        self.version = model_version(self.path, "fastspeech2-hs@0.0.0")
        self.languages = tuple(lang for lang in languages if lang in FS2_LANGUAGES)
        self.threads = threads
        self.slot = ModelSlot(self._load)

    @property
    def available(self) -> bool:
        voc = self.path / "vocoder" / "female" / "aryan" / "hifigan" / "generator.safetensors"
        return bool(self.languages) and voc.exists() and all(
            (self.path / FS2_LANGUAGES[lang] / "female" / "model" / "model.pth").exists() for lang in self.languages)

    def speaks(self, language: str) -> bool:
        return language in self.languages and self.available

    def version_for(self, language: str) -> str:
        return self.version

    def _load(self):
        if not self.available:
            raise Unavailable("fastspeech2-hs not installed")
        verified(self.path)
        import multiprocessing
        from concurrent.futures import ProcessPoolExecutor

        from app import fs2_worker
        # spawn, not fork: the service process has running threads (gRPC, ONNX Runtime) a fork would copy mid-flight
        pool = ProcessPoolExecutor(1, mp_context=multiprocessing.get_context("spawn"), initializer=fs2_worker.init,
                                   initargs=(str(self.path), [FS2_LANGUAGES[x] for x in self.languages], self.threads))
        try:
            loaded = pool.submit(fs2_worker.ready).result(timeout=300)
        except Exception as exc:
            pool.shutdown(wait=False, cancel_futures=True)
            raise Unavailable(f"fastspeech2-hs failed to load: {exc}") from exc
        log.info("fastspeech2_loaded", voices=loaded)
        return pool

    async def synthesize(self, sentence: str, language: str, voice: str | None) -> tuple[np.ndarray, int]:
        from concurrent.futures.process import BrokenProcessPool

        from app import fs2_worker
        pool = await self.slot.get()
        try:
            audio = await asyncio.get_running_loop().run_in_executor(
                pool, fs2_worker.synthesize, sentence, FS2_LANGUAGES[language])
        except BrokenProcessPool as exc:  # the worker died (out of memory, say): the next sentence starts a new one
            self.slot.model = None
            raise Unavailable("fastspeech2-hs worker stopped") from exc
        return audio, fs2_worker.SAMPLE_RATE


class _RouterSlot:
    """The slot the service and the runtime see for "tts": loading means the resident fast voices (cheap, kept);
    reaping unloads only Parler-TTS, which still loads on demand for the languages it speaks (AGN-DOC-13 §6)."""

    def __init__(self, fast, parler) -> None:
        self.fast, self.parler = fast, parler

    @property
    def model(self):
        return self.fast.slot.model if self.fast.available else self.parler.slot.model

    async def get(self):
        return await (self.fast.slot.get() if self.fast.available else self.parler.slot.get())

    def reap(self, now: float | None = None) -> bool:
        return self.parler.slot.reap(now)


def fast_reads(text: str) -> bool:
    """RC-048: the FastSpeech2-HS front end reads English words through g2p_en, which the image does not carry, and
    fails on them. Answers name chemicals in Latin script ("kresoxim-methyl 44.3% SC"), so such text goes to Parler,
    which reads mixed text, rather than losing the words that matter most."""
    return re.search(r"[A-Za-z]", text) is None


class TTSRouter:
    """RC-047: FastSpeech2-HS speaks the languages it was measured clear in; Parler-TTS speaks the rest (English: on
    the same check the FastSpeech2 English voice changed the meaning of 4 of 10 farming sentences, Parler none)."""

    def __init__(self, fast: FastSpeech2HS, parler: ParlerTTS) -> None:
        self.fast, self.parler = fast, parler
        self.slot = _RouterSlot(fast, parler)

    @property
    def available(self) -> bool:
        return self.fast.available or self.parler.available

    @property
    def version(self) -> str:  # the default (Parler) voice; per-language recordings use version_for
        return self.parler.version

    def engine_for(self, language: str, text: str = ""):
        return self.fast if self.fast.speaks(language) and fast_reads(text) else self.parler

    def version_for(self, language: str, text: str = "") -> str:
        return self.engine_for(language, text).version_for(language)

    async def synthesize(self, sentence: str, language: str, voice: str | None) -> tuple[np.ndarray, int]:
        return await self.engine_for(language, sentence).synthesize(sentence, language, voice)
