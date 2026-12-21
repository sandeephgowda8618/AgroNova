"""Prototype of speech-language-service logic (AGN-DOC-15). Real: ffmpeg intake, routing, confidence, glossary
protection, sentence splitting, number normalisation, on-demand model slot. Models are injected stubs."""
import json, math, re, subprocess, threading, time, os, tempfile

LANGS = {"en", "hi", "kn", "te", "ta"}
MAX_S, MIN_S, MAX_BYTES = 60.0, 1.0, 5 * 1024 * 1024     # BR-VOX-001
PADDING_S = 0.5                                          # codec padding tolerated (Opus adds ≈ 8 ms; AGN-DOC-23 finding)
# accepted (ffprobe container, audio codec) pairs: container alone is not enough (Matroska/WebM can carry other codecs)
FORMATS = {("matroska,webm", "opus"): "WebM/Opus", ("wav", "pcm_s16le"): "WAV", ("wav", "pcm_f32le"): "WAV",
           ("mov,mp4,m4a,3gp,3g2,mj2", "aac"): "M4A"}
LID_MIN = 0.80                                          # BR-VOX-003
STT_MIN = 0.70                                          # BR-VOX-002


class AudioInvalid(Exception):
    def __init__(self, reason): super().__init__(reason); self.reason = reason


def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=format_name,duration:stream=codec_name,sample_rate,channels",
                        "-of", "json", path], capture_output=True, text=True)
    if r.returncode: raise AudioInvalid("unreadable")
    return json.loads(r.stdout)


def intake(path):
    """Validate (BR-VOX-001) and normalise to 16 kHz mono 16-bit PCM WAV with silence trimmed and loudness evened."""
    size = os.path.getsize(path)
    if size > MAX_BYTES: raise AudioInvalid("too_large")
    info = probe(path)
    codecs = [st.get("codec_name") for st in info.get("streams", [])]
    fmt = (info["format"]["format_name"], codecs[0] if len(codecs) == 1 else None)   # exactly one audio stream
    if fmt not in FORMATS: raise AudioInvalid("unsupported_format")
    dur = float(info["format"].get("duration") or 0)
    if dur > MAX_S + PADDING_S: raise AudioInvalid("too_long")
    out = tempfile.mktemp(suffix=".wav")
    af = ("silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.2,"
          "areverse,silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.2,areverse,"
          "dynaudnorm=f=150:g=15")
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", path, "-af", af, "-ac", "1", "-ar", "16000", "-sample_fmt", "s16", out],
                       capture_output=True, text=True)
    if r.returncode: raise AudioInvalid("decode_failed")
    speech = float(probe(out)["format"]["duration"])
    if speech < MIN_S: raise AudioInvalid("too_short")      # judged on speech after trimming
    return {"path": out, "source_format": FORMATS[fmt], "duration_s": round(dur, 2), "speech_s": round(speech, 2), **probe(out)["streams"][0]}


def choose_language(lid_probs, hint, preferred):
    """BR-VOX-003. lid_probs from Whisper LID over the first 30 s; hint is a client hint (UI language)."""
    lang, p = max(lid_probs.items(), key=lambda kv: kv[1])
    if p >= LID_MIN and lang in LANGS:
        return lang, p, "detected"
    if hint in LANGS and lid_probs.get(hint, 0) >= 0.2:
        return hint, lid_probs.get(hint, 0), "hint"
    return preferred, lid_probs.get(preferred, 0), "preferred_fallback"


def stt_model(lang):
    return "MDL-04E" if lang == "en" else "MDL-04"


def ctc_confidence(frame_posteriors, blank=0):
    """IndicConformer (CTC): mean of max posterior over non-blank frames."""
    vals = [max(f) for f in frame_posteriors if max(range(len(f)), key=f.__getitem__) != blank]
    return round(sum(vals) / len(vals), 3) if vals else 0.0


def whisper_confidence(segments):
    """Whisper: duration-weighted exp(avg_logprob), penalised when no_speech_prob is high."""
    tot = sum(s["end"] - s["start"] for s in segments) or 1
    c = sum((s["end"] - s["start"]) * math.exp(s["avg_logprob"]) * (1 - max(0, s["no_speech_prob"] - 0.5)) for s in segments) / tot
    return round(c, 3)


def needs_confirmation(conf): return conf < STT_MIN


# ---- glossary protection -----------------------------------------------------------------------
class Glossary:
    def __init__(self, entries, version):
        self.entries, self.version = entries, version          # {term_en: {lang: term}}
        keys = sorted(entries, key=len, reverse=True)
        self.rx = re.compile(r"\b(" + "|".join(map(re.escape, keys)) + r")\b", re.I)

    def protect(self, text):
        found = []
        def sub(m):
            found.append(m.group(1).lower()); return f"<g{len(found)}>"
        return self.rx.sub(sub, text), found

    def restore(self, text, found, lang):
        for i, term in enumerate(found, 1):
            text = text.replace(f"<g{i}>", self.entries[term].get(lang, term), 1)
        return text


def translate(text, src, tgt, mt, glossary=None):
    """FR-VOX-003/005. Indic→Indic pivots through English. Glossary terms masked; if the model drops a mask the
    sentence is retranslated unmasked and the glossary term checked afterwards."""
    if src == tgt: return text, False, []
    if src != "en" and tgt != "en":
        mid, _, n1 = translate(text, src, "en", mt, glossary)
        out, _, n2 = translate(mid, "en", tgt, mt, glossary)
        return out, True, n1 + n2
    notes = []
    if glossary and src == "en":
        masked, found = glossary.protect(text)
        out = mt(masked, src, tgt)
        if all(f"<g{i}>" in out for i in range(1, len(found) + 1)):
            return glossary.restore(out, found, tgt), False, notes
        notes.append("mask_lost")
        out = mt(text, src, tgt)
        missing = [t for t in found if glossary.entries[t].get(tgt) not in out]
        if missing: notes.append("glossary_unverified:" + ",".join(missing))
        return out, False, notes
    return mt(text, src, tgt), False, notes


# ---- sentences and speech text ------------------------------------------------------------------
SENT = re.compile(r"(?<=[.?!\u0964\u0965])\s+")
CITE = re.compile(r"\s*\[\d+\]")


def sentences(text):
    return [s.strip() for s in SENT.split(text) if s.strip()]


UNITS = {"kg": {"en": "kilograms"}, "g": {"en": "grams"}, "ml": {"en": "millilitres"}, "l": {"en": "litres"},
         "ha": {"en": "hectares"}, "%": {"en": "percent"}, "rs": {"en": "rupees"}, "qtl": {"en": "quintals"}}
PER = {"kg": {"en": "kilogram"}, "qtl": {"en": "quintal"}, "ha": {"en": "hectare"}, "l": {"en": "litre"}, "ml": {"en": "millilitre"}, "g": {"en": "gram"}}


def speech_text(text, lang, units=UNITS):
    """Text for TTS: remove citation markers, expand units from the glossary, spell numbers where a speller exists."""
    from num2words import num2words
    t = CITE.sub("", text)
    t = re.sub(r"\bRs\.?\s*(\d[\d,]*)", lambda m: f"{m.group(1)} rs", t)
    def unit(m):
        u = units.get(m.group(2).lower(), {})
        return f"{m.group(1)} {u.get(lang, u.get('en', m.group(2)))}"
    t = re.sub(r"(\d[\d,.]*)\s*(kg|ml|qtl|ha|g|l|%|rs)\b", unit, t, flags=re.I)
    t = re.sub(r"(\d[\d,.]*)\s*%", unit, t)
    t = re.sub(r"\bper (kg|qtl|ha|ml|g|l)\b", lambda m: "per " + PER[m.group(1).lower()].get(lang, PER[m.group(1).lower()]["en"]), t, flags=re.I)
    spelled = True
    def num(m):
        nonlocal spelled
        v = m.group(0).replace(",", "")
        try: return num2words(float(v) if "." in v else int(v), lang=lang)
        except Exception: spelled = False; return m.group(0)
    t = re.sub(r"\d[\d,]*(?:\.\d+)?", num, t)
    return re.sub(r"\s+", " ", t).strip(), spelled


# ---- on-demand model slot (MDL-06) --------------------------------------------------------------
class ModelSlot:
    """Loads a large model on first use, shares one load among concurrent callers, unloads after idle_s."""
    def __init__(self, loader, idle_s):
        self.loader, self.idle_s, self.model, self.loads, self.last = loader, idle_s, None, 0, 0
        self.lock = threading.Lock()

    def get(self):
        with self.lock:
            if self.model is None:
                self.model = self.loader(); self.loads += 1
            self.last = time.monotonic()
            return self.model

    def reap(self, now=None):
        with self.lock:
            if self.model is not None and (now or time.monotonic()) - self.last >= self.idle_s:
                self.model = None; return True
            return False
