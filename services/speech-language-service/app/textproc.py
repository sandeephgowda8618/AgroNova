"""Sentence splitting and speech text for TTS (AGN-DOC-15 §6, §8): citations removed, units expanded from the
glossary, numbers spelled out where a reviewed speller exists (en, kn, te through num2words)."""
import re

from app.glossary import Glossary

SENT = re.compile(r"(?<=[.?!\u0964\u0965])\s+")
CITE = re.compile(r"\s*\[\d+\](\[\d+\])*")
SPELLERS = {"en", "kn", "te"}  # Hindi and Tamil spellers pending review (OQ-VOX-02)


def sentences(text: str) -> list[str]:
    return [s.strip() for s in SENT.split(text) if s.strip()]


CLAUSE = re.compile(r"(?<=[,;:\u2014])\s+")
FIRST_CHUNK_WORDS = 5    # the first chunk is short so its audio is ready fast (AGN-DOC-15 §12: < 6 s to first audio)
FIRST_CHUNK_SLACK = 3    # up to 8 words, the first sentence is not cut
MAX_CHUNK_WORDS = 16     # later chunks stay short too: Parler-TTS's cost grows with length, and each one is a request


def _split_words(words: list[str], size: int) -> list[list[str]]:
    """Even pieces of at most `size` words, so no piece is a stub."""
    n = -(-len(words) // size)
    step = -(-len(words) // n)
    return [words[i:i + step] for i in range(0, len(words), step)]


def speech_chunks(text: str, first_words: int = FIRST_CHUNK_WORDS, max_words: int = MAX_CHUNK_WORDS) -> list[str]:
    """Spoken text in short chunks (RC-035): sentences, long sentences at clause punctuation, and long clauses into
    even pieces. The first chunk is held to `first_words` so the farmer hears the start quickly. Deterministic: the
    same text always gives the same chunks, so a client can ask for them one by one."""
    out: list[str] = []
    for sent in sentences(text) or ([text.strip()] if text.strip() else []):
        for clause in CLAUSE.split(sent):
            words = clause.split()
            if not words:
                continue
            limit = first_words if not out else max_words
            if len(words) > limit + FIRST_CHUNK_SLACK and not out:  # the first chunk: the first even piece, then
                # the rest as usual; a short first sentence stays whole (no "two point five | grams per litre")
                head = _split_words(words, first_words)[0]
                out.append(" ".join(head))
                words = words[len(head):]
                limit = max_words
            if not out:
                limit += FIRST_CHUNK_SLACK
            out.extend(" ".join(piece) for piece in _split_words(words, limit)) if len(words) > limit else \
                out.append(" ".join(words))
    return out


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
