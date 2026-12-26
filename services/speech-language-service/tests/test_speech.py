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


async def test_farmer_terms_keep_their_approved_english_meaning():  # RC-048
    class Copying(FakeMT):  # copies Latin-script terms through, as IndicTrans2 does
        def __init__(self, lose=False):
            super().__init__()
            self.lose = lose

        async def translate(self, sents, src, tgt):
            self.calls.append((tuple(sents), src, tgt))
            if "common rust" in sents[0] and not self.lose:
                return ["How to control common rust in maize?"]
            return ["How to control corrosion in maize?"]
    q = "ಮೆಕ್ಕೆಜೋಳದಲ್ಲಿ ತುಕ್ಕು ರೋಗವನ್ನು ಹೇಗೆ ನಿಯಂತ್ರಿಸುವುದು?"
    mt = Copying()
    r = await service(mt=mt).translate(q, "kn", "en")
    # the disease goes in as its approved English term; the crop keeps its Kannada case ending
    assert mt.calls == [(("ಮೆಕ್ಕೆಜೋಳದಲ್ಲಿ common rust ಹೇಗೆ ನಿಯಂತ್ರಿಸುವುದು?",), "kn", "en")]
    assert r["text"] == "How to control common rust in maize?"
    lost = Copying(lose=True)
    r = await service(mt=lost).translate(q, "kn", "en")
    # the term did not survive: translated as written, and the approved term added
    assert lost.calls[-1][0] == (q,) and r["text"] == "How to control corrosion in maize? (common rust)"
    g = Glossary.load()
    # paddy came through as its approved alias "rice"; blast was read as fire and is added
    assert g.keep_terms("ಭತ್ತದಲ್ಲಿ ಬೆಂಕಿ ರೋಗ", "kn", "Fire disease in rice") == ("Fire disease in rice (leaf blast)",
                                                                                   ["leaf blast"])
    assert g.inline_terms("गेहूं की सिंचाई कब करनी चाहिए?", "hi") == ("गेहूं की सिंचाई कब करनी चाहिए?", [])


async def test_translation_memory_templates_and_phrases():  # RC-040
    mt = FakeMT()
    s = service(mt=mt)
    price = ("The modal price of Tomato at Kolar was Rs 1,520 per quintal on 2026-12-20 (range Rs 1,200 to 1,800). "
             "This price is older than two trading days.")
    r = await s.translate(price, "en", "kn")
    # the approved template: numbers and dates verbatim, the crop from the glossary, only the place name to the model
    tomato = Glossary.load().by_en["tomato"]["kn"]
    assert r["text"].startswith(f"[kn] Kolar ನಲ್ಲಿ {tomato} ನ ಮಾದರಿ ಬೆಲೆ 2026-12-20 ನಲ್ಲಿ ಪ್ರತಿ ಕ್ವಿಂಟಲ್")
    assert "1,520" in r["text"] and r["text"].endswith("ಈ ಬೆಲೆ ಎರಡು ವಹಿವಾಟಿನ ದಿನಗಳಿಗಿಂತ ಹಳೆಯದಾಗಿದೆ.")
    assert mt.calls == [(("Kolar",), "en", "kn")]
    # a different price at the same market: no model call at all (template + remembered place name)
    await s.translate("The modal price of Tomato at Kolar was Rs 990 per quintal on 2026-12-21 (range Rs 900 to 1,000).",
                      "en", "kn")
    assert len(mt.calls) == 1
    # a crop the glossary does not have: the sentence goes to the model as before
    await s.translate("The modal price of Dragonfruit at Kolar was Rs 9 per quintal on 2026-12-21 (range Rs 1 to 2).",
                      "en", "kn")
    assert len(mt.calls) == 2
    # phrase memory: a sentence seen inside one answer is not translated again inside another
    await s.translate("Remove old leaves. Water early.", "en", "hi")
    await s.translate("Water early. Keep the field clean.", "en", "hi")
    assert mt.calls[-1][0] == ("Keep the field clean.",)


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


def test_speech_chunks_short_first_and_deterministic():  # AGN-DOC-15 §8, RC-035
    from app.textproc import FIRST_CHUNK_WORDS, MAX_CHUNK_WORDS, speech_chunks
    text = ("Water tomato plants early in the morning at the base of the plant, not on the leaves. Uneven watering "
            "causes blossom end rot; mulch reduces evaporation during hot weeks and keeps the soil cool and moist "
            "for the roots so that they stay healthy for much longer than they otherwise would.")
    chunks = speech_chunks(text)
    assert chunks == speech_chunks(text)
    assert len(chunks[0].split()) <= FIRST_CHUNK_WORDS
    assert all(len(c.split()) <= MAX_CHUNK_WORDS for c in chunks)
    assert " ".join(chunks).split() == text.split()  # nothing lost, nothing reordered
    assert speech_chunks("टमाटर के पौधों को सुबह जल्दी पौधे के नीचे पानी दें। फूल सड़ जाते हैं।")[-1] == "फूल सड़ जाते हैं।"
    assert speech_chunks("") == []


async def test_synthesize_by_part_reads_ahead_once():  # AGN-DOC-15 §8: the first plays while later ones are made
    import asyncio

    from app.textproc import speech_chunks
    tts = FakeTTS()
    s = service(tts=tts)
    text = "Water early in the morning. Mulch the beds. Check the leaves every week."
    chunks = speech_chunks(text)
    first = await s.synthesize(text, "en", part=0)
    assert (first["part"], first["parts"], first["text"]) == (0, len(chunks), chunks[0])
    for _ in range(50):  # the read-ahead of part 1 runs in the background
        if len(tts.calls) == 2:
            break
        await asyncio.sleep(0.01)
    assert [c[0] for c in tts.calls] == chunks[:2]
    second = await s.synthesize(text, "en", part=1)
    assert second["text"] == chunks[1] and len([c for c in tts.calls if c[0] == chunks[1]]) == 1  # not made twice
    with pytest.raises(AgnError):
        await s.synthesize(text, "en", part=len(chunks))
    whole = await s.synthesize(text, "en")  # the original contract: one recording, parts = 1
    assert (whole["part"], whole["parts"]) == (0, 1)


async def test_synthesis_survives_a_caller_that_gives_up():  # a retry after a deadline finds the work done
    import asyncio

    class SlowTTS(FakeTTS):
        async def synthesize(self, sentence, language, voice):
            await asyncio.sleep(0.2)
            return await super().synthesize(sentence, language, voice)
    tts = SlowTTS()
    s = service(tts=tts)
    callers = [asyncio.create_task(s.synthesize("Water early.", "en", part=0)) for _ in range(3)]
    await asyncio.sleep(0.05)
    callers[0].cancel()
    done = await asyncio.gather(*callers[1:])
    assert len(tts.calls) == 1 and done[0]["media_id"] == done[1]["media_id"]  # one synthesis for all callers
    retry = await s.synthesize("Water early.", "en", part=0)
    assert retry["media_id"] == done[0]["media_id"] and len(tts.calls) == 1


def test_tts_precision_and_onnx_codec_settings(tmp_path):  # RC-035: fp32 by default (clearer); int8 still available
    from app.engines import ParlerTTS
    s = SpeechSettings()
    assert s.tts_int8 is False and s.tts_codec_threads == 4
    assert not ParlerTTS(str(tmp_path), 600).version.endswith("+int8")
    assert ParlerTTS(str(tmp_path), 600, int8=True).version.endswith("+int8")
    assert ParlerTTS(str(tmp_path), 600).codec_path.parts[-2] == "indic-parler-tts-codec"


def test_onnx_codec_decode_matches_parler_call_shape(tmp_path):  # the drop-in for DacModel.decode
    import onnx
    import torch
    from app.engines import onnx_codec_decode
    from onnx import TensorProto, helper
    # a stand-in graph: codes (1, 9, frames) int64 -> audio (1, frames * 9) float, so the wiring is tested without
    # the 0.2 GB model
    node = [helper.make_node("Cast", ["codes"], ["f"], to=TensorProto.FLOAT),
            helper.make_node("Flatten", ["f"], ["audio"], axis=1)]
    graph = helper.make_graph(node, "g", [helper.make_tensor_value_info("codes", TensorProto.INT64, [1, 9, None])],
                              [helper.make_tensor_value_info("audio", TensorProto.FLOAT, [1, None])])
    path = tmp_path / "codec_decoder.onnx"
    onnx.save(helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)]), str(path))
    decode = onnx_codec_decode(path, 2)
    codes = torch.arange(18).reshape(1, 9, 2)
    out = decode(audio_codes=codes).audio_values
    assert isinstance(out, torch.Tensor) and tuple(out.shape) == (1, 18)
    assert tuple(decode(audio_codes=codes[None]).audio_values.shape) == (1, 18)  # the 4-D form


async def test_language_id_and_transcription_run_together():  # RC-035: the slower of the two, not their sum
    import asyncio
    import time as _time

    class SlowWhisper(FakeWhisper):
        async def language_probs(self, samples):
            await asyncio.sleep(0.2)
            return self.probs

    class CountingConformer(FakeConformer):
        def __init__(self):
            self.langs = []

        async def transcribe(self, samples, language):
            self.langs.append(language)
            await asyncio.sleep(0.2)
            return await super().transcribe(samples, language)

    # the guess (the hint) is right: one transcription, started alongside language ID
    conf = CountingConformer()
    s = service(whisper=SlowWhisper({"hi": 0.93, "en": 0.05}), conformer=conf)
    t = _time.perf_counter()
    r = await s.transcribe("m1", language_hint="hi", preferred="hi")
    assert _time.perf_counter() - t < 0.35 and r["language"] == "hi" and conf.langs == ["hi"]
    # the guess is wrong: the identified language is transcribed, so the result is still right
    conf = CountingConformer()
    s = service(whisper=SlowWhisper({"kn": 0.95, "hi": 0.03}), conformer=conf)
    r = await s.transcribe("m1", language_hint=None, preferred="hi")
    assert r["language"] == "kn" and r["text"].startswith("ನನ್ನ") and conf.langs[-1] == "kn"  # glossary-corrected


async def test_voice_question_starts_loading_tts():  # RC-035: the spoken answer usually follows
    import asyncio
    loads = []
    tts = FakeTTS()
    tts.slot = ModelSlot(lambda: loads.append(1) or object(), idle_s=600)
    s = service(whisper=FakeWhisper({"en": 0.97}), conformer=FakeConformer(), tts=tts)
    await s.transcribe("m1", language_hint="en", preferred="en")
    for _ in range(50):
        if tts.slot.model is not None:
            break
        await asyncio.sleep(0.01)
    assert loads == [1] and tts.slot.model is not None
    await s.transcribe("m1", language_hint="en", preferred="en")
    await asyncio.sleep(0.05)
    assert loads == [1]  # loaded once


async def test_synthesis_answers_with_a_fresh_signed_url():  # AGN-DOC-15 §8, AGN-DOC-20 §5.2; RC-035
    tts = FakeTTS()
    s = service(tts=tts)
    signed = []

    async def sign_media(mid):
        signed.append(mid)
        return f"http://localhost:9000/tts-cache/{mid}?sig={len(signed)}"
    s.sign_media = sign_media
    a = await s.synthesize("Water early in the morning.", "en", part=0)
    b = await s.synthesize("Water early in the morning.", "en", part=0)  # served from the cache, signed again
    assert a["media_id"] == b["media_id"] and a["audio_url"] != b["audio_url"] and len(tts.calls) == 1

    async def broken(mid):
        raise RuntimeError("media down")
    s.sign_media = broken
    c = await s.synthesize("Water early in the morning.", "en", part=0)
    assert c["audio_url"] == "" and c["media_id"] == a["media_id"]  # the caller still gets the recording


# ------------------------------------------------------------------ RC-047: two voice models, chosen by language
class FakeVoice(FakeTTS):
    def __init__(self, version, languages=()):
        super().__init__()
        self.version, self.languages = version, languages

    def speaks(self, language):
        return language in self.languages

    def version_for(self, language, text=""):
        return self.version


async def test_router_speaks_each_language_with_its_own_voice():  # RC-047
    from app.engines import TTSRouter
    fast, parler = FakeVoice("fastspeech2-hs@1.0.0", ("hi", "kn", "ta", "te")), FakeVoice("indic-parler-tts@1.0.0")
    fast.slot = ModelSlot(lambda: object())  # resident: no idle unload
    parler.slot = ModelSlot(lambda: object(), idle_s=600)
    router = TTSRouter(fast, parler)
    s = service(tts=router)
    kn = await s.synthesize("ನೀರು ಹಾಕಿ.", "kn")
    en = await s.synthesize("Water early.", "en")
    assert [c[1] for c in fast.calls] == ["kn"] and [c[1] for c in parler.calls] == ["en"]
    assert kn["model_version"] == "fastspeech2-hs@1.0.0" and en["model_version"] == "indic-parler-tts@1.0.0"
    assert router.version_for("hi") == "fastspeech2-hs@1.0.0" and router.version_for("en") == "indic-parler-tts@1.0.0"
    # RC-048: a chemical name in Latin script goes to Parler, which reads it; the fast voice cannot
    mixed = await s.synthesize("kresoxim-methyl 44.3% SC ಸಿಂಪಡಿಸಿ.", "kn")
    assert [c[1] for c in parler.calls] == ["en", "kn"] and mixed["model_version"] == "indic-parler-tts@1.0.0"
    # the recording cache is keyed by the voice that made it
    keys = [k.decode() for k in await s.redis.keys("agn:speech:tts:*")]
    assert any(":fastspeech2-hs@1.0.0:" in k for k in keys) and any(":indic-parler-tts@1.0.0:" in k for k in keys)
    # loading the router loads the resident fast voices; reaping unloads Parler-TTS only
    await router.slot.get()
    await parler.slot.get()
    parler.slot.last -= 601
    assert router.slot.reap() and parler.slot.model is None and fast.slot.model is not None


async def test_router_falls_back_to_parler_when_the_fast_voices_are_missing():  # RC-047, AGN-DOC-15 §9
    from app.engines import TTSRouter
    fast, parler = FakeVoice("fastspeech2-hs@1.0.0", ("kn",)), FakeVoice("indic-parler-tts@1.0.0")
    fast.available = False
    fast.speaks = lambda language: False  # what FastSpeech2HS.speaks answers when the model is not installed
    router = TTSRouter(fast, parler)
    await service(tts=router).synthesize("ನೀರು ಹಾಕಿ.", "kn")
    assert not fast.calls and [c[1] for c in parler.calls] == ["kn"]


async def test_translation_runs_one_generate_at_a_time(tmp_path):  # RC-048
    import asyncio
    import threading
    import time as _time

    from app.engines import IndicTrans2
    state = {"now": 0, "most": 0}
    guard = threading.Lock()

    class Tok:
        def __call__(self, pre, **kw):
            return {"input_ids": pre}

        def batch_decode(self, out, **kw):
            return [f"t:{x}" for x in out]

    class Model:
        def generate(self, input_ids, **kw):
            with guard:
                state["now"] += 1
                state["most"] = max(state["most"], state["now"])
            _time.sleep(0.05)
            with guard:
                state["now"] -= 1
            return input_ids

    class Slot:
        async def get(self):
            return Tok(), Model(), None
    mt = IndicTrans2(str(tmp_path))
    mt.slots = {"en-indic": Slot(), "indic-en": Slot()}
    await asyncio.gather(*(mt.translate([f"s{i}"], "en", "kn") for i in range(4)))
    assert state["most"] == 1  # concurrent requests wait their turn instead of sharing the model


async def test_read_ahead_stops_a_few_parts_ahead():  # RC-050: an answer nobody listens to is not rendered whole
    import asyncio

    from app.textproc import speech_chunks
    tts = FakeTTS()
    s = service(tts=tts)
    s.s.tts_read_ahead_parts = 2
    text = " ".join(f"Step {i}: water the beds in the early morning before the sun is high." for i in range(8))
    chunks = speech_chunks(text)
    assert len(chunks) > 4
    await s.synthesize(text, "en", part=0)
    for _ in range(100):
        await asyncio.sleep(0.01)
    assert len(tts.calls) == 3  # the part asked for and the next two, not all of them
