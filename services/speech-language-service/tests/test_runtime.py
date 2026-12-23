"""RC-036: the Speech API's engines as proxies to model containers. A proxy and the runtime servicer are joined
back to back (no network), so this checks the wire format both ways and that the service behaves the same."""
import fakeredis.aioredis
import numpy as np
import pytest
from agn_proto.agronova.speech.v1 import runtime_pb2 as rp
from app.glossary import Glossary
from app.runtime import RemoteConformer, RemoteMT, RemoteTTS, RemoteWhisper, RuntimeServicer, from_pcm, to_pcm
from app.service import SpeechService
from app.settings import SpeechSettings

from tests.test_speech import FakeConformer, FakeMT, FakeTTS, FakeWhisper, tone


class Aborted(Exception):
    pass


class Context:
    async def abort(self, code, details):
        raise Aborted(code, details)

    def set_trailing_metadata(self, md):
        pass


class Direct:
    """Stands in for ServiceClient: calls the servicer method of the same name."""

    def __init__(self, servicer):
        self.servicer, self.calls = servicer, []

    async def call(self, method, request, **_):
        self.calls.append(method)
        return await getattr(self.servicer, method)(request, Context())


def test_pcm_round_trip_is_close_and_compact():
    x = np.sin(np.linspace(0, 200, 16000)).astype(np.float32) * 0.8
    data = to_pcm(x)
    assert len(data) == 2 * len(x)  # 16-bit: 60 s of 16 kHz is 1.9 MB, under gRPC's 4 MB limit
    assert np.max(np.abs(from_pcm(data) - x)) < 1e-4


async def test_api_through_runtimes_matches_in_process(tmp_path):
    stt = Direct(RuntimeServicer(whisper=FakeWhisper({"hi": 0.93, "en": 0.05}), conformer=FakeConformer()))
    mt = Direct(RuntimeServicer(mt=FakeMT()))
    tts_engine = FakeTTS()
    tts = Direct(RuntimeServicer(tts=tts_engine))
    store = str(tmp_path)
    media = {"m1": tone(3)}
    stored = {}

    async def get_media(mid):
        return media[mid]

    async def put_media(purpose, ct, data):
        stored[f"tts-{len(stored)}"] = data
        return f"tts-{len(stored) - 1}"
    s = SpeechService(SpeechSettings(model_store=store, log_json=False), Glossary.load(),
                      fakeredis.aioredis.FakeRedis(), get_media=get_media, put_media=put_media,
                      whisper=RemoteWhisper(stt, store), conformer=RemoteConformer(stt, store),
                      mt=RemoteMT(mt, store, True), tts=RemoteTTS(tts, store, False))
    r = await s.transcribe("m1", language_hint="hi", preferred="hi")
    assert r["language"] == "hi" and r["text"].startswith("मेरे")
    assert set(stt.calls) == {"LanguageProbs", "TranscribeAudio"}
    out = await s.translate("Water early in the morning.", "en", "hi")
    assert out["text"].startswith("[hi]") and mt.calls == ["TranslateBatch"]
    spoken = await s.synthesize("Water early in the morning.", "en", part=0)
    assert spoken["media_id"] in stored and tts.calls == ["SynthesizeSentence"] and tts_engine.calls


async def test_runtime_refuses_models_it_does_not_hold():
    rt = RuntimeServicer(mt=FakeMT())
    with pytest.raises(Aborted):
        await rt.Load(rp.RuntimeLoadRequest(model="tts"), Context())
    with pytest.raises(Aborted):
        await rt.SynthesizeSentence(rp.RuntimeSynthesizeRequest(sentence="x", language="en"), Context())


def test_remote_tts_reports_the_voice_each_language_uses(tmp_path):  # RC-047
    import json
    d = tmp_path / "fastspeech2-hs" / "abc1234"
    d.mkdir(parents=True)
    (d / "MANIFEST.json").write_text(json.dumps({"model_id": "fastspeech2-hs", "version": "1.0.0"}))
    (tmp_path / "fastspeech2-hs" / "current").symlink_to("abc1234")
    tts = RemoteTTS(None, str(tmp_path), False, ("hi", "kn", "ta", "te"))
    assert tts.version_for("kn") == "fastspeech2-hs@1.0.0"
    assert tts.version_for("en").startswith("indic-parler-tts@")
    assert RemoteTTS(None, str(tmp_path / "empty"), False, ("kn",)).version_for("kn").startswith("indic-parler-tts@")


async def test_a_call_that_reaches_the_wrong_runtime_reconnects():  # RC-048
    from agn_common.errors import AgnError
    from app.engines import Unavailable
    from app.runtime import _call

    class Client:
        target = "speech-tts-runtime:9107"

        def __init__(self, answers):
            self.answers, self.reconnects = list(answers), 0

        async def call(self, method, request):
            a = self.answers.pop(0)
            if isinstance(a, Exception):
                raise a
            return a

        async def reconnect(self):
            self.reconnects += 1
    wrong = AgnError("PLT_VALIDATION_FAILED", "This runtime does not hold 'tts'.")
    c = Client([wrong, "pcm"])
    assert await _call(c, "Synthesize", None) == "pcm" and c.reconnects == 1
    c = Client([wrong, wrong])
    with pytest.raises(Unavailable):
        await _call(c, "Synthesize", None)
    c = Client([AgnError("PLT_VALIDATION_FAILED", "bad sentence")])
    with pytest.raises(AgnError):  # any other refusal is not a routing problem
        await _call(c, "Synthesize", None)
    assert c.reconnects == 0
