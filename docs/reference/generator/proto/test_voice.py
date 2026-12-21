"""Scenario tests for the voice pipeline prototype (AGN-DOC-15). Writes voice_results.json."""
import json, os, subprocess, sys, tempfile, threading, time
sys.path.insert(0, os.path.dirname(__file__))
import voice_pipeline as V

D = tempfile.mkdtemp()
results = []


def rec(name, ref, ok, detail):
    results.append(dict(test=name, ref=ref, ok=bool(ok), detail=detail))
    print(("PASS " if ok else "FAIL ") + name, "—", detail)


def make(name, args):
    p = os.path.join(D, name)
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args, p], check=True)
    return p


# speech-like test signal: 1.5 s silence, tone bursts, 1.5 s silence
def speechlike(seconds, rate=44100, ch=2):
    return ["-f", "lavfi", "-i", f"anullsrc=r={rate}:cl={'stereo' if ch == 2 else 'mono'}:d=1.5",
            "-f", "lavfi", "-i", f"sine=f=220:r={rate}:d={seconds},volume=0.3,apulsator=hz=3",
            "-f", "lavfi", "-i", f"anullsrc=r={rate}:cl={'stereo' if ch == 2 else 'mono'}:d=1.5",
            "-filter_complex", f"[1]aformat=channel_layouts={'stereo' if ch == 2 else 'mono'}[s];[0][s][2]concat=n=3:v=0:a=1"]


# 1 intake: three accepted formats
for fname, extra in [("a.webm", ["-c:a", "libopus"]), ("a.wav", []), ("a.m4a", ["-c:a", "aac"])]:
    p = make(fname, speechlike(6) + extra)
    try:
        r = V.intake(p)
        rec(f"{r['source_format']} accepted and normalised to 16 kHz mono", "FR-VOX-008; BR-VOX-001",
            r["sample_rate"] == "16000" and r["channels"] == 1 and r["codec_name"] == "pcm_s16le",
            f"{r['duration_s']} s in, {r['speech_s']} s after silence trim, {r['sample_rate']} Hz, {r['channels']} ch")
    except V.AudioInvalid as e:
        rec(f"{fname} accepted", "FR-VOX-008", False, e.reason)

# 2 rejections
cases = [("MP3 refused", make("b.mp3", speechlike(5) + ["-c:a", "libmp3lame"]), "unsupported_format"),
         ("Audio over 60 s refused", make("long.webm", speechlike(62) + ["-c:a", "libopus", "-b:a", "16k"]), "too_long"),
         ("Under 1 s of speech refused (after trimming silence)", make("short.wav", speechlike(0.5)), "too_short"),
         ("WebM container with a non-Opus codec refused", make("vorbis.webm", speechlike(5) + ["-c:a", "libvorbis"]), "unsupported_format"),
         ("File over 5 MB refused", make("big.wav", ["-f", "lavfi", "-i", "anoisesrc=d=40:r=48000", "-ac", "2"]), "too_large"),
         ("Corrupt file refused", None, "unreadable")]
bad = os.path.join(D, "bad.webm"); open(bad, "wb").write(os.urandom(4000))
for name, p, want in cases:
    try:
        V.intake(p or bad); rec(name, "BR-VOX-001", False, "accepted")
    except V.AudioInvalid as e:
        rec(name, "BR-VOX-001", e.reason == want, f"VOX_AUDIO_INVALID ({e.reason})")

# 3 language choice
lc = [({"kn": 0.93, "te": 0.04}, "en", "hi", ("kn", "detected")),
      ({"kn": 0.55, "te": 0.40}, "te", "hi", ("te", "hint")),
      ({"ml": 0.85, "ta": 0.10}, "en", "ta", ("ta", "preferred_fallback")),
      ({"hi": 0.62, "ur": 0.30}, "en", "hi", ("hi", "preferred_fallback"))]
ok = all(V.choose_language(p, h, pr)[0::2] == want for p, h, pr, want in lc)
rec("Language chosen by detection, hint, then preferred language", "BR-VOX-003; FR-VOX-002", ok,
    "; ".join(f"{max(p, key=p.get)} {max(p.values())} → {V.choose_language(p, h, pr)[0]} ({V.choose_language(p, h, pr)[2]})" for p, h, pr, _ in lc))
rec("English to Whisper, Indic languages to IndicConformer", "AGN-DOC-13 MDL-04/04E",
    [V.stt_model(l) for l in ["en", "hi", "kn", "te", "ta"]] == ["MDL-04E"] + ["MDL-04"] * 4, "en→MDL-04E; hi, kn, te, ta→MDL-04")

# 4 confidence
clear = [[0.02, 0.95, 0.03]] * 20 + [[0.97, 0.02, 0.01]] * 10
noisy = [[0.1, 0.5, 0.4]] * 20 + [[0.9, 0.05, 0.05]] * 10
cc, cn = V.ctc_confidence(clear), V.ctc_confidence(noisy)
rec("CTC confidence: clear audio passes, noisy audio asks for confirmation", "BR-VOX-002; FR-VOX-006",
    not V.needs_confirmation(cc) and V.needs_confirmation(cn), f"clear {cc}, noisy {cn}, threshold {V.STT_MIN}")
wc = V.whisper_confidence([{"start": 0, "end": 4, "avg_logprob": -0.15, "no_speech_prob": 0.02}, {"start": 4, "end": 6, "avg_logprob": -0.9, "no_speech_prob": 0.7}])
rec("Whisper confidence weights segments and penalises likely non-speech", "BR-VOX-002", 0.6 < wc < 0.8, f"{wc}")

# 5 glossary protection through translation
G = V.Glossary({"late blight": {"kn": "ಅಂಗಮಾರಿ", "hi": "पछेती झुलसा"}, "mancozeb": {"kn": "ಮ್ಯಾಂಕೋಜೆಬ್", "hi": "मैंकोजेब"}}, "2026.12.1")
def mt_good(t, s, g): return f"<{g}>" + t            # keeps masks
def mt_drop(t, s, g): return f"<{g}>" + t.replace("<g1>", "x")
out, piv, n = V.translate("Spray mancozeb at first sign of late blight.", "en", "kn", mt_good, G)
rec("Glossary terms masked and restored with the approved translation", "FR-VOX-005",
    "ಮ್ಯಾಂಕೋಜೆಬ್" in out and "ಅಂಗಮಾರಿ" in out and not n, "both terms replaced from glossary version 2026.12.1")
out, piv, n = V.translate("Spray mancozeb at first sign of late blight.", "en", "kn", mt_drop, G)
rec("Mask dropped by the model: retranslated unmasked and flagged", "FR-VOX-005", "mask_lost" in n and any(x.startswith("glossary_unverified") for x in n), ", ".join(n))
calls = []
def mt_log(t, s, g): calls.append((s, g)); return t
_, piv, _ = V.translate("ಪ್ರಶ್ನೆ", "kn", "ta", mt_log, G)
rec("Indic to Indic pivots through English", "FR-VOX-003", piv and calls == [("kn", "en"), ("en", "ta")], f"calls {calls}")

# 6 sentences and speech text
ss = V.sentences("पत्तियाँ हटाएँ। दवा छिड़कें [1]। Spray again in 7 days [2]. Is it raining?")
rec("Sentence splitting handles the danda and Latin punctuation", "AGN-DOC-14 §8", len(ss) == 4, f"{len(ss)} sentences")
st, sp = V.speech_text("Spray 2.5 g per litre [1]. Modal price Rs 2,450 per qtl.", "en")
rec("Speech text drops citations, expands units and spells numbers (en)", "FR-VOX-004",
    "[1]" not in st and "two point five grams" in st and "two thousand" in st and "per quintal" in st and sp, st)
res = {}
for l in ["kn", "te", "hi", "ta"]:
    res[l] = V.speech_text("2450", l)[1]
rec("Number spelling available for kn and te; hi and ta need a reviewed speller", "FR-VOX-004; OQ-VOX-02",
    res == {"kn": True, "te": True, "hi": False, "ta": False}, ", ".join(f"{k}: {'spelled' if v else 'digits kept'}" for k, v in res.items()))

# 7 on-demand TTS model
loads = []
def loader(): time.sleep(0.3); loads.append(1); return "parler"
slot = V.ModelSlot(loader, idle_s=600)
th = [threading.Thread(target=slot.get) for _ in range(8)]
[t.start() for t in th]; [t.join() for t in th]
first = slot.loads
reaped_early = slot.reap(now=slot.last + 599)
reaped = slot.reap(now=slot.last + 601)
slot.get()
rec("TTS model loads once for concurrent requests and unloads after 10 min idle", "AGN-DOC-13 §7; MDL-06",
    first == 1 and not reaped_early and reaped and slot.loads == 2, f"8 concurrent → {first} load; unloaded at 601 s; reload on next use")

# 8 evaluation metrics harness
import jiwer, sacrebleu
ref = ["tomato leaves have brown spots", "spray fungicide in the evening"]
hyp = ["tomato leaf have brown spots", "spray fungicide in evening"]
w = jiwer.wer(ref, hyp); c = jiwer.cer(ref, hyp)
chrf = sacrebleu.corpus_chrf(["ಎಲೆಗಳನ್ನು ತೆಗೆದುಹಾಕಿ"], [["ಎಲೆಗಳನ್ನು ತೆಗೆಯಿರಿ"]]).score
rec("Scoring tools run (WER, CER, chrF++ on Indic script)", "NFR-VOX-AIQ-001", 0 < w < 0.5 and c < w and 0 < chrf < 100,
    f"WER {w:.2f}, CER {c:.2f}, chrF {chrf:.1f}")

json.dump(results, open(os.path.join(os.path.dirname(__file__), "..", "voice_results.json"), "w"), indent=1, ensure_ascii=False)
print(sum(r["ok"] for r in results), "of", len(results), "pass")
sys.exit(0 if all(r["ok"] for r in results) else 1)
