"""Ingestion stages 1–6 of AGN-DOC-14 §3: extract, clean, detect language, split, tag, de-duplicate."""
import hashlib
import io
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field

# Unicode blocks of the five platform languages (AGN-DOC-02 §3); Devanagari is read as Hindi.
SCRIPTS = {"hi": (0x0900, 0x097F), "kn": (0x0C80, 0x0CFF), "te": (0x0C00, 0x0C7F), "ta": (0x0B80, 0x0BFF)}
OCR_LANG = {"en": "eng", "hi": "hin", "kn": "kan", "te": "tel", "ta": "tam"}

# Instruction-like strings removed before indexing (prompt-injection hygiene, AGN-DOC-14 §3 stage 2 and §9).
INJECTION = re.compile(
    r"(?i)\b(ignore|disregard|forget)\b[^.\n]{0,40}\b(previous|above|prior|earlier|all)\b[^.\n]{0,40}"
    r"\b(instructions?|prompts?|rules?)\b[^.\n]*[.\n]?|\b(system prompt|you are now|act as an?)\b[^.\n]*[.\n]?")
PAGE_NO = re.compile(r"^\s*(page\s*)?\d{1,4}(\s*(of|/)\s*\d{1,4})?\s*$", re.I)
HEADING = re.compile(r"^(\d+(\.\d+)*\.?\s+\S.{0,80}|[A-Z][A-Z0-9 ,&/()-]{3,80})$")


@dataclass
class Section:
    path: str
    text: str
    language: str


@dataclass
class Chunk:
    seq: int
    section: str
    language: str
    text: str
    token_count: int
    crop_codes: list[str] = field(default_factory=list)
    disease_codes: list[str] = field(default_factory=list)


# ------------------------------------------------------------------ 1 extract
def extract_pdf(data: bytes, language: str, min_chars: int = 50) -> list[str]:
    """Page texts with pdfplumber; pages yielding < min_chars go through Tesseract (when installed)."""
    import pdfplumber

    pages = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for page in pdf.pages:
            text = page.extract_text() or ""
            for table in page.extract_tables() or []:  # tables flattened row by row
                text += "\n" + "\n".join(" | ".join(c or "" for c in row) for row in table)
            if len(text.strip()) < min_chars:
                text = _ocr(page, language) or text
            pages.append(text)
    return pages


def _ocr(page, language: str) -> str | None:
    try:
        import pytesseract
        langs = set(pytesseract.get_languages(config=""))
        want = "+".join(lang for lang in dict.fromkeys([OCR_LANG.get(language, "eng"), "eng"]) if lang in langs)
        return pytesseract.image_to_string(page.to_image(resolution=300).original, lang=want or "eng")
    except Exception:
        return None


def extract(data: bytes, content_type: str, language: str, min_chars: int = 50) -> list[str]:
    if content_type == "application/pdf" or data[:5] == b"%PDF-":
        return extract_pdf(data, language, min_chars)
    return [data.decode("utf-8", errors="replace")]


# ------------------------------------------------------------------ 2 clean
def clean(pages: list[str]) -> str:
    """Drop repeated headers/footers and page numbers, join hyphenation, NFC, strip injection strings."""
    counts: dict[str, int] = {}
    for p in pages:
        lines = [ln.strip() for ln in p.splitlines() if ln.strip()]
        for ln in set(lines[:2] + lines[-2:]):
            counts[ln] = counts.get(ln, 0) + 1
    repeated = {ln for ln, n in counts.items() if len(pages) >= 3 and n >= max(3, len(pages) // 2)}
    out = []
    for p in pages:
        for ln in p.splitlines():
            s = ln.strip()
            if not s or s in repeated or PAGE_NO.match(s):
                out.append("") if not s else None
                continue
            out.append(s)
    text = "\n".join(out)
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)  # hyphenation across lines
    text = unicodedata.normalize("NFC", text)
    text = INJECTION.sub(" ", text)
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


# ------------------------------------------------------------------ 3 detect language
def detect_language(text: str, default: str) -> str:
    counts = {lang: 0 for lang in SCRIPTS}
    latin = 0
    for ch in text:
        o = ord(ch)
        if ch.isascii() and ch.isalpha():
            latin += 1
            continue
        for lang, (lo, hi) in SCRIPTS.items():
            if lo <= o <= hi:
                counts[lang] += 1
                break
    lang, n = max(counts.items(), key=lambda kv: kv[1])
    if n > latin and n >= 20:
        return lang
    if latin >= 20 and n == 0:
        return "en"
    return default


# ------------------------------------------------------------------ 4 split
def sections(text: str, default_language: str) -> list[Section]:
    """Split by headings first, keeping the heading path as metadata."""
    out: list[Section] = []
    path: list[str] = []
    buf: list[str] = []

    def flush():
        body = "\n".join(buf).strip()
        if body:
            out.append(Section(" > ".join(path) or "", body, detect_language(body, default_language)))
        buf.clear()

    for ln in text.splitlines():
        s = ln.strip()
        if s and HEADING.match(s) and len(s.split()) <= 12 and not s.endswith("."):
            flush()
            depth = len(s.split()[0].rstrip(".").split(".")) if s[0].isdigit() else 1
            path[:] = path[:depth - 1] + [s]
        else:
            buf.append(ln)
    flush()
    return out


def split(secs: list[Section], count_tokens: Callable[[str], int], target: int = 350, overlap: int = 50,
          minimum: int = 50, maximum: int = 512) -> list[Chunk]:
    """Sentence-packed chunks of ~target tokens with ~overlap tokens carried over; never above maximum."""
    chunks: list[Chunk] = []
    for sec in secs:
        sentences = [s for s in re.split(r"(?<=[.!?।])\s+|\n+", sec.text) if s.strip()]
        cur: list[tuple[str, int]] = []
        size = 0
        fresh = 0  # sentences in `cur` not yet emitted (the rest is overlap carried from the previous chunk)

        def emit(sec: Section = sec) -> None:
            nonlocal cur, size, fresh
            body = " ".join(s for s, _ in cur).strip()
            if body:
                n = count_tokens(body)
                if n >= minimum or not chunks or chunks[-1].section != sec.path:
                    chunks.append(Chunk(len(chunks), sec.path, sec.language, body, n))
                else:  # too small: merge into the previous chunk of the same section
                    prev = chunks[-1]
                    prev.text = f"{prev.text} {body}"
                    prev.token_count = count_tokens(prev.text)
            keep, kept = [], 0
            for s, n in reversed(cur):
                if kept + n > overlap:
                    break
                keep.insert(0, (s, n))
                kept += n
            cur, size, fresh = keep, kept, 0

        for sent in sentences:
            n = count_tokens(sent)
            if n > maximum:  # a single very long sentence: hard-wrap by words
                words = sent.split()
                step = max(1, len(words) * maximum // (n + 1))
                for i in range(0, len(words), step):
                    piece = " ".join(words[i:i + step])
                    cur.append((piece, count_tokens(piece)))
                    size += cur[-1][1]
                    fresh += 1
                    if size >= target:
                        emit()
                continue
            if size + n > target and cur:
                emit()
            cur.append((sent, n))
            size += n
            fresh += 1
        if fresh:
            emit()
    for i, c in enumerate(chunks):
        c.seq = i
    return chunks


# ------------------------------------------------------------------ 5 tag
def tag(chunks: list[Chunk], glossary: dict[str, dict[str, list[str]]]) -> tuple[list[str], list[str]]:
    """Dictionary tagger over the agricultural glossary: {'crops': {code: [terms]}, 'diseases': {code: [terms]}}."""
    all_crops, all_diseases = set(), set()
    patterns = {kind: {code: re.compile("|".join(rf"(?<!\w){re.escape(t)}(?!\w)" for t in terms), re.I)
                       for code, terms in glossary.get(kind, {}).items() if terms}
                for kind in ("crops", "diseases")}
    for c in chunks:
        c.crop_codes = sorted(code for code, p in patterns["crops"].items() if p.search(c.text))
        c.disease_codes = sorted(code for code, p in patterns["diseases"].items() if p.search(c.text))
        all_crops.update(c.crop_codes)
        all_diseases.update(c.disease_codes)
    return sorted(all_crops), sorted(all_diseases)


# ------------------------------------------------------------------ 6 de-duplicate (MinHash, Jaccard ≥ 0.9)
NUM_PERM = 64


def shingles(text: str, k: int = 5) -> set[str]:
    words = re.findall(r"\w+", text.lower())
    return {" ".join(words[i:i + k]) for i in range(max(1, len(words) - k + 1))}


def minhash(text: str) -> list[int]:
    sh = shingles(text) or {""}
    return [min(int.from_bytes(hashlib.blake2b(f"{i}:{s}".encode(), digest_size=8).digest(), "big") for s in sh)
            for i in range(NUM_PERM)]


def similarity(a: list[int], b: list[int]) -> float:
    return sum(x == y for x, y in zip(a, b, strict=True)) / NUM_PERM
