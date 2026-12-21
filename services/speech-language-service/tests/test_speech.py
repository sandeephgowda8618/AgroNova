"""BR-VOX-001 intake, BR-VOX-002 confidence, BR-VOX-003 language choice, FR-VOX-003 pivot, FR-VOX-005 glossary,
AGN-DOC-15 §8 speech text and TTS cache, model slots, gRPC call table. Real Whisper runs when it is installed."""
import asyncio
import shutil
import subprocess
from pathlib import Path

import fakeredis.aioredis
import numpy as np
import pytest
import yaml
from agn_common.errors import AgnError
from app.audio import AudioInvalid, intake
from app.engines import ModelSlot, Unavailable, Whisper
from app.glossary import Glossary
from app.service import SpeechService
from app.settings import SpeechSettings

STORE = Path(__file__).resolve().parents[3] / "ml" / "models"
pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg required")


def tone(seconds: float, fmt: str = "wav", codec: str | None = None, silence: float = 0.0) -> bytes:
    src = f"sine=frequency=440:duration={seconds}"
    graph = ["-f", "lavfi", "-i", src]
    if silence:
        graph = ["-f", "lavfi", "-i", src, "-f", "lavfi", "-i", f"anullsrc=r=16000:cl=mono:d={silence}",
                 "-filter_complex", "[0][1]concat=n=2:v=0:a=1"]
    codec_args = ["-c:a", codec] if codec else []
    return subprocess.run(["ffmpeg", "-v", "error", *graph, "-ar", "16000", "-ac", "1", *codec_args, "-f", fmt,
                           "pipe:1"], capture_output=True, check=True).stdout


LIMITS = dict(max_bytes=5 * 1024 * 1024, max_s=60.0, padding_s=0.5, min_speech_s=1.0)


def test_intake_accepts_and_refuses():  # BR-VOX-001, FR-VOX-008
    a = intake(tone(3), **LIMITS)
    assert a.source_format == "WAV" and 2.5 < a.speech_s <= 3.05 and a.samples.dtype == np.float32
    assert intake(tone(3, "webm", "libopus"), **LIMITS).source_format == "WebM/Opus"
    cases = {"too_long": tone(61.5), "too_short": tone(0.5, silence=3), "unreadable": b"not audio at all" * 100,
             "too_large": b"\0" * (5 * 1024 * 1024 + 1)}
    video = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=64x64:rate=5:duration=2",
                            "-c:v", "libvpx", "-f", "webm", "pipe:1"], capture_output=True, check=True).stdout
    cases["unsupported_format"] = video  # WebM container with a video codec: container alone is not enough
    for reason, data in cases.items():
        with pytest.raises(AudioInvalid) as exc:
            intake(data, **LIMITS)
        assert exc.value.reason == reason


# ------------------------------------------------------------------ fakes for the gated models
class FakeWhisper:
    version, available = "whisper-small-ct2@1.0.0", True

    def __init__(self, probs, text="my tomato leaves have brown spots", conf=0.9):
        self.probs, self.text, self.conf = probs, text, conf
        self.slot = ModelSlot(lambda: None)

    async def language_probs(self, samples):
        return self.probs

    async def transcribe(self, samples, language="en"):
        return self.text, self.conf


class FakeConformer:
    version, available = "indic-conformer-600m@1.0.0", True

    async def transcribe(self, samples, language):
        return {"hi": "मेरे टमाटर पर अर्ली ब्लाइट है", "kn": "ನನ್ನ ಟೊಮ್ಯಾಟೊ ಎಲೆ", "te": "నా టమాటా ఆకు",
                "ta": "என் தக்காளி இலை"}[language], 0.62


class FakeMT:
    version, available = "indictrans2-200m@1.0.0", True

    def __init__(self, drop_tags=False):
        self.calls, self.drop_tags = [], drop_tags

    async def translate(self, sents, src, tgt):
        self.calls.append((tuple(sents), src, tgt))
        out = []
        for s in sents:
            if self.drop_tags:
                s = s.replace("<g1>", "")
            out.append(f"[{tgt}] {s}")
        return out


class FakeTTS:
    version, available = "indic-parler-tts@1.0.0", True

    def __init__(self):
        self.calls = []
        self.slot = ModelSlot(lambda: None, idle_s=600)

    async def synthesize(self, sentence, language, voice):
        self.calls.append((sentence, language))
        t = np.linspace(0, 0.5, 12000, dtype=np.float32)
        return 0.2 * np.sin(2 * np.pi * 220 * t), 24000


class Down:
    version, available = "x@0.0.0", False

    async def transcribe(self, *a):
        raise Unavailable("not installed")

    async def translate(self, *a):
        raise Unavailable("not installed")


def service(**engines):
    media = {"m1": tone(3)}
    stored = {}

    async def get_media(mid):
        return media[mid]

    async def put_media(purpose, ct, data):
        stored[f"tts-{len(stored)}"] = (purpose, ct, data)
        return f"tts-{len(stored) - 1}"
    s = SpeechService(SpeechSettings(model_store="/nonexistent", log_json=False), Glossary.load(),
                      fakeredis.aioredis.FakeRedis(), get_media=get_media, put_media=put_media, **engines)
    s.media, s.stored = media, stored
    return s


def test_language_choice_rule():  # BR-VOX-003, FR-VOX-002
    s = service()
    assert s.choose_language({"kn": 0.91, "en": 0.05}, "hi", "te") == ("kn", 0.91, "detected")
    assert s.choose_language({"mr": 0.85, "hi": 0.10}, None, "hi") == ("hi", 0.10, "preferred_fallback")  # unsupported
    assert s.choose_language({"hi": 0.55, "ur": 0.30}, "hi", "en") == ("hi", 0.55, "hint")
    assert s.choose_language({"hi": 0.55, "ta": 0.25}, "ta", "en") == ("ta", 0.25, "hint")
    assert s.choose_language({"hi": 0.55, "ta": 0.15}, "ta", "en")[2] == "preferred_fallback"


async def test_transcribe_routes_and_confidence():  # BR-VOX-002, AGN-DOC-15 §5, FR-VOX-001
    en = service(whisper=FakeWhisper({"en": 0.97}), conformer=FakeConformer())
    r = await en.transcribe("m1", "en")
    assert r["language"] == "en" and r["model_version"].startswith("whisper") and not r["needs_confirmation"]
    hi = service(whisper=FakeWhisper({"hi": 0.88, "ur": 0.1}), conformer=FakeConformer())
    r = await hi.transcribe("m1", "hi")
    assert r["language"] == "hi" and r["model_version"].startswith("indic-conformer")
    assert r["text"] == "मेरे टमाटर पर अगेती झुलसा है"  # alias corrected to the glossary term
    assert r["needs_confirmation"] is True  # 0.62 < 0.70
    for lang in ("kn", "te", "ta"):  # FR-VOX-001: every Indic language goes to IndicConformer
        r = await service(whisper=FakeWhisper({lang: 0.9}), conformer=FakeConformer()).transcribe("m1", lang)
        assert r["language"] == lang and r["model_version"].startswith("indic-conformer") and r["text"]
    down = service(whisper=FakeWhisper({"kn": 0.9}), conformer=Down())
    with pytest.raises(AgnError) as exc:
        await down.transcribe("m1", "kn")
    assert exc.value.code == "PLT_SERVICE_UNAVAILABLE"
    bad = service(whisper=FakeWhisper({"en": 0.9}))
    bad.media["m1"] = tone(0.4, silence=2)
    with pytest.raises(AgnError) as exc:
        await bad.transcribe("m1", "en")
    assert exc.value.code == "VOX_AUDIO_INVALID" and exc.value.details[0]["reason"] == "too_short"


async def test_translate_glossary_pivot_and_cache():  # FR-VOX-003/005, agn:speech:tr cache, FR-VOX-005
    mt = FakeMT()
    s = service(mt=mt)
    r = await s.translate("Spray mancozeb for early blight. Remove old leaves.", "en", "kn")
    assert r["text"] == "[kn] Spray ಮ್ಯಾಂಕೋಜೆಬ್ for ಮುಂಚಿನ ಎಲೆ ಅಂಗಮಾರಿ. [kn] Remove old leaves."
    assert mt.calls[0][0] == ("Spray <g1> for <g2>.", "Remove old leaves.")
    again = await s.translate("Spray mancozeb for early blight. Remove old leaves.", "en", "kn")
    assert again == r and len(mt.calls) == 1  # served from cache
    piv = await s.translate("ನಮಸ್ಕಾರ", "kn", "hi")
    assert piv["pivoted"] is True and [c[1:] for c in mt.calls[1:]] == [("kn", "en"), ("en", "hi")]
    lost = FakeMT(drop_tags=True)
    s2 = service(mt=lost)
    await s2.translate("Spray mancozeb now.", "en", "hi")
    assert lost.calls[-1][0] == ("Spray mancozeb now.",)  # retranslated without masking
    with pytest.raises(AgnError):
        await s2.translate("hello", "en", "fr")
    with pytest.raises(AgnError) as exc:
        await service(mt=Down()).translate("hello", "en", "hi")
    assert exc.value.code == "PLT_SERVICE_UNAVAILABLE"


async def test_synthesize_speech_text_opus_and_cache():  # AGN-DOC-15 §8, FR-VOX-004
    tts = FakeTTS()
    s = service(tts=tts)
    r = await s.synthesize("Spray 2.5 g per l [1]. Sell at ₹2,050 per qtl [2].", "en")
    assert [c[0] for c in tts.calls] == ["Spray two point five grams per litre.",
                                         "Sell at two thousand and fifty rupees per quintal."]
    purpose, ct, data = s.stored[r["media_id"]]
    assert (purpose, ct) == ("tts_audio", "audio/ogg") and data[:4] == b"OggS" and r["duration_s"] > 1.0
    again = await s.synthesize("Spray 2.5 g per l [1]. Sell at ₹2,050 per qtl [2].", "en")
    assert again["media_id"] == r["media_id"] and len(tts.calls) == 2  # cached: synthesised once


async def test_model_slot_shares_one_load_and_unloads():  # AGN-DOC-13 §6
    loads = []

    def loader():
        loads.append(1)
        return object()
    slot = ModelSlot(loader, idle_s=600)
    got = await asyncio.gather(*(slot.get() for _ in range(5)))
    assert len(loads) == 1 and len({id(g) for g in got}) == 1
    assert slot.reap(now=slot.last + 599) is False and slot.reap(now=slot.last + 601) is True and slot.model is None


def test_glossary_covers_reference_data():  # AGN-DOC-15 §7 coverage check, FR-VOX-005
    from app.glossary import LANGS
    d = yaml.safe_load((Path(__file__).parents[1] / "app" / "glossary.yaml").read_text())
    codes = {c for e in d["entries"] for c in e.get("codes", [])}
    crops = {"tomato", "onion", "potato", "rice", "maize", "wheat"}  # AGN-DOC-02 §4.1
    diseases = {f"{c}__{x}" for c, xs in {
        "TOMATO": ["BACTERIAL_SPOT", "EARLY_BLIGHT", "LATE_BLIGHT", "LEAF_MOLD", "SEPTORIA_LEAF_SPOT",
                   "YELLOW_LEAF_CURL_VIRUS", "MOSAIC_VIRUS", "HEALTHY"],
        "POTATO": ["EARLY_BLIGHT", "LATE_BLIGHT", "HEALTHY"], "MAIZE": ["COMMON_RUST", "NORTHERN_LEAF_BLIGHT",
                                                                        "GRAY_LEAF_SPOT", "HEALTHY"],
        "RICE": ["BACTERIAL_LEAF_BLIGHT", "BROWN_SPOT", "LEAF_BLAST", "HEALTHY"],
        "WHEAT": ["BROWN_RUST", "YELLOW_RUST", "HEALTHY"]}.items() for x in xs}
    assert len(diseases) == 22 and crops | diseases <= codes
    for e in d["entries"]:
        assert all(e.get(lang) for lang in LANGS if lang != "en"), e["term_en"]


async def test_grpc_call_table():
    from agn_common.grpc import ServiceClient, ServiceIdentity, grpc_server
    from agn_proto.agronova.speech.v1 import speech_pb2 as pb
    from agn_proto.agronova.speech.v1 import speech_pb2_grpc as pbg
    from app.grpc_api import SpeechServicer
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key = Ed25519PrivateKey.generate()
    pubs = {n: key.public_key() for n in ("speech-language-service", "community-service", "assistant-service")}
    server = grpc_server(ServiceIdentity("speech-language-service", key, pubs))
    pbg.add_SpeechServicer_to_server(SpeechServicer(service(mt=FakeMT())), server)
    port = server.add_insecure_port("127.0.0.1:0")
    await server.start()
    try:
        community = ServiceClient(ServiceIdentity("community-service", key, pubs), "speech-language-service",
                                  f"127.0.0.1:{port}", pbg.SpeechStub)
        r = await community.call("Translate", pb.TranslateRequest(text="Remove old leaves.", source_language="en",
                                                                  target_language="ta", use_glossary=True))
        assert r.text == "[ta] Remove old leaves." and r.model_version == "indictrans2-200m@1.0.0"
        with pytest.raises(RuntimeError, match="not allowed"):
            await community.call("Synthesize", pb.SynthesizeRequest(text="x", language="en"))
        assistant = ServiceClient(ServiceIdentity("assistant-service", key, pubs), "speech-language-service",
                                  f"127.0.0.1:{port}", pbg.SpeechStub)
        lang = await assistant.call("DetectLanguage", pb.DetectLanguageRequest(text="ಟೊಮೆಟೊ ಬೆಲೆ ಎಷ್ಟು?"))
        assert lang.language == "kn"
        await community.close()
        await assistant.close()
    finally:
        await server.stop(0)


@pytest.mark.skipif(not (STORE / "whisper-small-ct2" / "current" / "model.bin").exists() or not shutil.which("say"),
                    reason="needs the installed Whisper model and macOS speech synthesis")
async def test_real_whisper_language_id_and_english_stt(tmp_path):
    """Real MDL-04E on speech made with macOS voices (en Samantha, hi Lekha, kn Soumya, ta Vani)."""
    def speak(voice, text):
        aiff = tmp_path / f"{voice}.aiff"
        subprocess.run(["say", "-v", voice, "-o", str(aiff), text], check=True)
        return subprocess.run(["ffmpeg", "-v", "error", "-i", str(aiff), "-ac", "1", "-ar", "16000", "-c:a", "libopus",
                               "-b:a", "24k", "-f", "webm", "pipe:1"], capture_output=True, check=True).stdout

    s = SpeechService(SpeechSettings(model_store=str(STORE), log_json=False), Glossary.load(),
                      fakeredis.aioredis.FakeRedis(), whisper=Whisper(str(STORE)), conformer=FakeConformer())
    clips = {"en": speak("Samantha", "My tomato leaves have brown spots with rings. What should I spray?"),
             "hi": speak("Lekha", "मेरे टमाटर के पत्तों पर भूरे धब्बे हैं। मुझे क्या छिड़कना चाहिए?"),
             "kn": speak("Soumya", "ನನ್ನ ಟೊಮೆಟೊ ಎಲೆಗಳ ಮೇಲೆ ಕಂದು ಚುಕ್ಕೆಗಳಿವೆ. ನಾನು ಏನು ಸಿಂಪಡಿಸಬೇಕು?")}

    async def get_media(mid):
        return clips[mid]
    s.get_media = get_media
    r = await s.transcribe("en", "en")
    assert r["language"] == "en" and "tomato" in r["text"].lower() and r["confidence"] >= 0.7
    probs = await s.whisper.language_probs(intake(clips["hi"], **LIMITS).samples)
    assert max(probs, key=probs.get) == "hi"
    r = await s.transcribe("kn", "kn")
    assert r["language"] == "kn"  # detected, or the Kannada hint when Whisper is unsure (BR-VOX-003)


async def test_model_loads_never_overlap():  # found on the stack: concurrent loads broke transformers' lazy imports
    import asyncio
    import threading
    import time as _time
    active, peak, guard = 0, 0, threading.Lock()

    def loader():
        nonlocal active, peak
        with guard:
            active += 1
            peak = max(peak, active)
        _time.sleep(0.05)
        with guard:
            active -= 1
        return object()

    slots = [ModelSlot(loader) for _ in range(4)]
    await asyncio.gather(*(s.get() for s in slots))
    assert peak == 1 and all(s.model is not None for s in slots)


async def test_resident_models_load_at_startup_and_gate_readiness():  # AGN-DOC-13 §8, AGN-DOC-15
    import asyncio
    from types import SimpleNamespace

    from app.main import resident_slots, warmup_job
    eng = lambda: SimpleNamespace(available=True, slot=ModelSlot(lambda: object()))  # noqa: E731
    mt = SimpleNamespace(available=True, slots={"en-indic": ModelSlot(lambda: object()),
                                                "indic-en": ModelSlot(lambda: object())})
    tts = SimpleNamespace(available=True, slot=ModelSlot(lambda: object()))
    sp = SimpleNamespace(whisper=eng(), conformer=eng(), mt=mt, tts=tts)
    assert len(resident_slots(sp)) == 4  # TTS is not resident
    sp.conformer.available = False  # not installed: left out, degrades instead of blocking readiness
    assert len(resident_slots(sp)) == 3
    app = SimpleNamespace(state=SimpleNamespace(speech=sp))
    await warmup_job(app, asyncio.Event())
    assert all(s.model is not None for s in resident_slots(sp)) and sp.tts.slot.model is None


def test_translation_model_version_names_int8(tmp_path):  # AGN-DOC-15 §6 int8; RC-034
    from app.engines import IndicTrans2
    from app.settings import SpeechSettings
    assert SpeechSettings().mt_int8 is True
    assert IndicTrans2(str(tmp_path), int8=True).version.endswith("+int8")
    assert not IndicTrans2(str(tmp_path)).version.endswith("+int8")
