"""Typed-text language identification (AGN-DOC-15 §4): script decides for Indic text; Latin text is English when
≥ 60 % of its words are English, otherwise the caller's preferred language (romanised Indic, OQ-VOX-04)."""
import re

SCRIPTS = {"hi": (0x0900, 0x097F), "kn": (0x0C80, 0x0CFF), "te": (0x0C00, 0x0C7F), "ta": (0x0B80, 0x0BFF)}
# Frequent English function words plus farming vocabulary; romanised Hindi/Kannada/Telugu/Tamil rarely hit these.
ENGLISH = set("""a about after again all also am an and any are as at be because been before being below between both
but by can could did do does doing down during each few for from further had has have having he her here hers him his
how i if in into is it its just me more most my no nor not now of off on once only or other our out over own same she
should so some such than that the their them then there these they this those through to too under until up very was
we were what when where which while who whom why will with would you your yes please thanks thank help need want get
give tell show much many price prices rate market mandi today tomorrow week month sell buy crop crops plant plants leaf
leaves yellow brown spots spot disease diseases pest pests insect insects spray sprayed fertilizer fertiliser urea seed
seeds sowing harvest yield water irrigation rain soil field farm farmer acre acres kg quintal litre per dose control
treatment cure medicine fungicide pesticide insecticide organic tomato onion potato rice paddy maize corn wheat blight
rust curl virus fungus rot wilt how's what's should i my""".split())
WORD = re.compile(r"[^\W\d_]+", re.U)


def detect(text: str, preferred: str = "en") -> tuple[str, float]:
    counts = dict.fromkeys(SCRIPTS, 0)
    latin = 0
    for ch in text:
        o = ord(ch)
        if ch.isascii():
            latin += ch.isalpha()
            continue
        for lang, (lo, hi) in SCRIPTS.items():
            if lo <= o <= hi:
                counts[lang] += 1
                break
    total = sum(counts.values()) + latin
    if total == 0:
        return preferred, 0.0
    lang, n = max(counts.items(), key=lambda kv: kv[1])
    if n >= latin and n > 0:  # mixed scripts: the majority script decides
        return lang, round(n / total, 3)
    words = [w.lower() for w in WORD.findall(text) if w.isascii()]
    share = sum(w in ENGLISH for w in words) / max(len(words), 1)
    if share >= 0.6:
        return "en", round(share, 3)
    return preferred, round(1 - share, 3)
