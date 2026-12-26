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
# RC-048: a numbered heading is a section number ("8.", "1.2", "1.1.1.") and then words; "60 kg for hybrids",
# "4 4" and "0 | 100 | 25" are table cells and figures that became section names and citations.
NUMBERED = re.compile(r"^([1-9]\d?\.(\d{1,2}\.)*\d{0,2}|[1-9]\d?(\.\d{1,2})+)\s+[A-Z(]")  # "0.1 per cent" is a figure
# RC-049: a crop's own heading in the guides, "Big onion or common onion (Allium cepa var. cepa); Alliaceae" or
# "4. Potato (Solanum tuberosum L.); Solanaceae". Its ";" made it look like a table line, and onion and garlic shared
# one "Bulb vegetables" section, so search could not tell them apart.
CROP_HEADING = re.compile(r"^.{2,90}\([A-Z][a-z]+ [a-z][^)]{0,60}\)\s*;\s*[A-Z][a-z]+aceae\.?$")
TABLE_CHARS = re.compile(r"[|=@%:;]")


def is_heading(s: str) -> bool:
    if not (s and HEADING.match(s) and len(s.split()) <= 12 and not s.endswith((".", ","))):
        return False
    if TABLE_CHARS.search(s):
        return False
    letters = sum(c.isalpha() for c in s)
    if letters < 4 or sum(c.isdigit() for c in s) > letters / 2:
        return False
    if s[0].isdigit():
        return bool(NUMBERED.match(s))
    if sum(any(c.isdigit() for c in w) for w in s.split()) >= 2:  # "ADT 37, CORH 3, ASD 16": variety codes
        return False
    return any(len(w) >= 5 and w.isalpha() for w in s.split())  # "NWPZ", "AKDW NIAW": zone and variety codes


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
            # RC-049: text outside the tables, then each table row on one line. Read with the page text, a table's
            # columns ran together and one pest's dose read as the next pest's ("Thrips: carbofuran" became FAW's).
            tables = page.find_tables()
            boxes = [t.bbox for t in tables]
            text = page.filter(lambda o, b=boxes: not _inside(o, b)).extract_text() or ""
            for table in tables:
                text += "\n" + "\n".join(table_lines(table.extract()))
            if len(text.strip()) < min_chars:
                text = _ocr(page, language) or text
            pages.append(text)
    return pages


def _inside(obj: dict, boxes: list) -> bool:
    return any(x0 - 1 <= obj.get("x0", 0) and obj.get("x1", 0) <= x1 + 1 and top - 1 <= obj.get("top", 0)
               and obj.get("bottom", 0) <= bottom + 1 for x0, top, x1, bottom in boxes)


def table_lines(rows: list[list]) -> list[str]:
    """One line per table row, cells joined by " | "; a cell's wrapped lines joined, and a row whose first cell is
    empty (the PDF's continuation of the row above) merged into that row."""
    cells = [[re.sub(r"\s+", " ", c or "").strip() for c in r] for r in rows]
    merged: list[list[str]] = []
    for r in (r for r in cells if any(r)):
        if merged and not r[0] and len(r) == len(merged[-1]):
            merged[-1] = [f"{a} {b}".strip() for a, b in zip(merged[-1], r, strict=True)]
        else:
            merged.append(r)
    return [" | ".join(c for c in r if c) for r in merged]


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
# RC-048: some PDF pages (rotated tables in the IIWBR wheat guide) extract mirrored: "munaloS ;)uhtabrahK(",
# ")SAD 12(" for "(21 DAS)". Common words read backwards mark such a line; it is reversed back.
_FWD = frozenset("the and of for with is are from this that water wheat seed sowing days crop".split())
_REV = frozenset(w[::-1] for w in _FWD)


def _mirrored(line: str) -> int:
    """>0 when the line reads backwards, <0 when forwards, 0 when it does not say."""
    words = re.findall(r"[A-Za-z]+", line.lower())
    rev = sum(w in _REV for w in words) + len(re.findall(r"\)[A-Za-z]+\(", line))
    return rev - sum(w in _FWD for w in words)


def unmirror(page: str) -> str:
    lines = page.splitlines()
    votes = [_mirrored(ln) for ln in lines]
    page_backwards = sum(votes) > 0
    return "\n".join(ln[::-1] if v > 0 or (v == 0 and page_backwards) else ln for ln, v in zip(lines, votes, strict=True))


def clean(pages: list[str]) -> str:
    """Drop repeated headers/footers and page numbers, join hyphenation, NFC, strip injection strings."""
    pages = [unmirror(p) for p in pages]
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

    text = re.sub(r";\s*\n\s*([A-Z][a-z]+aceae\.?)[ \t]*$", r"; \1", text, flags=re.M)  # a crop heading wrapped
    for ln in text.splitlines():
        s = ln.strip()
        if CROP_HEADING.match(s):  # under the chapter heading, in place of any earlier crop
            flush()
            keep = path[:1] if path and not CROP_HEADING.match(path[0]) else []
            path[:] = keep + [s]
        elif is_heading(s):
            flush()
            depth = len(s.split()[0].rstrip(".").split(".")) if s[0].isdigit() else 1
            path[:] = path[:depth - 1] + [s]
        else:
            buf.append(ln)
    flush()
    return out


def join_units(units: list[str]) -> str:
    """Text joined with spaces (the PDF's wrapped lines become sentences again); each table row on its own line."""
    out, out_row = "", False
    for u in units:
        row = " | " in u
        out += ("\n" if out and (row or out_row) else " " if out else "") + u
        out_row = row
    return out.strip()


def split(secs: list[Section], count_tokens: Callable[[str], int], target: int = 350, overlap: int = 50,
          minimum: int = 50, maximum: int = 512, row_minimum: int = 12) -> list[Chunk]:
    """Sentence-packed chunks of ~target tokens with ~overlap tokens carried over; never above maximum."""
    chunks: list[Chunk] = []
    for sec in secs:
        # a table row (cells joined by " | ") is one unit: split at its full stops, a dose leaves its pest (RC-049)
        sentences = [s for ln in sec.text.splitlines() if ln.strip()
                     for s in ([ln] if " | " in ln else re.split(r"(?<=[.!?।])\s+", ln)) if s.strip()]
        cur: list[tuple[str, int]] = []
        size = 0
        fresh = 0  # sentences in `cur` not yet emitted (the rest is overlap carried from the previous chunk)

        def emit(sec: Section = sec) -> None:
            nonlocal cur, size, fresh
            body = join_units([s for s, _ in cur])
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
            if " | " in sent and n >= row_minimum:
                # RC-049: a table row is one recommendation (a pest or disease and what to do); as its own passage it
                # is found by its name, where among other rows its score was diluted (maize rust 0.14-0.34)
                if fresh:
                    emit()
                chunks.append(Chunk(len(chunks), sec.path, sec.language, sent, n))
                cur, size, fresh = [], 0, 0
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
