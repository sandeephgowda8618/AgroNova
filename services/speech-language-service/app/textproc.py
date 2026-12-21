"""Sentence splitting and speech text for TTS (AGN-DOC-15 §6, §8): citations removed, units expanded from the
glossary, numbers spelled out where a reviewed speller exists (en, kn, te through num2words)."""
import re

from app.glossary import Glossary

SENT = re.compile(r"(?<=[.?!\u0964\u0965])\s+")
CITE = re.compile(r"\s*\[\d+\](\[\d+\])*")
SPELLERS = {"en", "kn", "te"}  # Hindi and Tamil spellers pending review (OQ-VOX-02)


def sentences(text: str) -> list[str]:
    return [s.strip() for s in SENT.split(text) if s.strip()]


def speech_text(text: str, lang: str, glossary: Glossary) -> tuple[str, bool]:
    from num2words import num2words

    units = glossary.units()
    t = CITE.sub("", text)
    t = re.sub(r"(?:₹|\bRs\.?)\s*(\d[\d,]*(?:\.\d+)?)", r"\1 rs", t, flags=re.I)
    abbr = "|".join(sorted((re.escape(a) for a in units), key=len, reverse=True))

    def word(e: dict, plural: bool) -> str:
        if lang == "en":
            return e.get("plural_en", e["term_en"]) if plural else e["term_en"]
        return e.get(lang) or e["term_en"]

    def amount(m: re.Match) -> str:
        return f"{m.group(1)} {word(units[m.group(2).lower()], m.group(1) != '1')}"

    t = re.sub(rf"(\d[\d,]*(?:\.\d+)?)\s*({abbr})(?![\w])", amount, t, flags=re.I)
    t = re.sub(rf"\bper\s+({abbr})(?![\w])", lambda m: "per " + word(units[m.group(1).lower()], False), t, flags=re.I)
    spelled = lang in SPELLERS

    def num(m: re.Match) -> str:
        nonlocal spelled
        if lang not in SPELLERS:
            return m.group(0)
        v = m.group(0).replace(",", "")
        try:
            return num2words(float(v) if "." in v else int(v), lang=lang)
        except Exception:
            spelled = False
            return m.group(0)
    t = re.sub(r"\d[\d,]*(?:\.\d+)?", num, t)
    return re.sub(r"\s+", " ", t).strip(), spelled
