"""Deterministic text rules of the assistant (AGN-DOC-14 §5, §7, §9, §10): sentence splitting, citation markers,
numbers with units, safety and emergency terms, scope, and tool intents with catalogue matching."""
import json
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import yaml

HERE = Path(__file__).parent
CITE = re.compile(r"\[(\d+)\]")
UNITS = (r"(ml|millilitres?|g|grams?|gm|kg|kilograms?|litres?|liters?|l|%|per ?cent|days?|times|weeks?|hours?|ppm"
         r"|quintals?|tonnes?|das|dat|dap|dae)")  # RC-049: guides write "15-20 DAS" for "15-20 days after sowing"
NUM_UNIT = re.compile(rf"(\d+(?:[.,]\d+)?)\s*{UNITS}(?!\w)", re.I)  # (?!\w): '%' has no word boundary after it
REFERENTIAL = re.compile(r"\b(it|this|that|these|those|them|and for|what about|how about|same for)\b", re.I)
PRICE = re.compile(r"\b(price|prices|rate|rates|mandi|market rate|selling at|bhav|bhaav)\b", re.I)
# "rate" in an agronomy phrase is a quantity, not a price: seed rate, application rate, germination rate …
AGRONOMY_RATE = re.compile(r"\b(seed|seeding|sowing|planting|application|spray|spraying|fertili[sz]er|dose|dosage|"
                           r"irrigation|water|watering|flow|growth|germination|survival|interest|discharge|mixing|"
                           r"nitrogen|urea|manure)\s+rates?\b|\brates?\s+of\s+(application|seed|sowing|spray|"
                           r"fertili[sz]er|urea|irrigation)\b", re.I)
DIAGNOSIS = re.compile(r"\b(my (last |latest )?(diagnosis|diagnoses|scan|scans|crop disease|leaf photo)|last scan)\b", re.I)
CHEMICAL = re.compile(r"\b(spray|fungicide|insecticide|pesticide|herbicide|chemical|g per litre|ml per litre|g/l|ml/l)\b", re.I)
PROTECTIVE = re.compile(r"\b(gloves|mask|protective|ppe|goggles|face cover|wash hands|full sleeves?)\b", re.I)


@dataclass(frozen=True)
class Safety:
    banned: tuple[str, ...]
    restricted: tuple[str, ...]
    dose: tuple[str, ...]
    emergency: tuple[str, ...]
    out_of_scope: tuple[str, ...]
    source: dict
    version: str


@cache
def safety() -> Safety:
    d = yaml.safe_load((HERE / "safety.yaml").read_text())
    return Safety(tuple(d["banned"]), tuple(d["restricted"]), tuple(d["dose_escalation"]), tuple(d["emergency"]),
                  tuple(d["out_of_scope"]), d["source"], d["version"])


@cache
def catalogue() -> dict:
    return json.loads((HERE / "catalogue.json").read_text())


def _has(text: str, terms: tuple[str, ...]) -> str | None:
    low = " " + re.sub(r"[^\w%]+", " ", text.lower()) + " "
    return next((t for t in terms if f" {t} " in low), None)


def pesticide_hit(text: str) -> str | None:
    s = safety()
    return _has(text, s.banned + s.restricted)


def route_of(*texts: str) -> tuple[str, str | None]:
    """Safety first (BR-AST-003), then emergencies and scope (§9), then tools (§10), else knowledge."""
    s = safety()
    for t in texts:
        if t and (hit := _has(t, s.emergency)):
            return "emergency", hit
    for t in texts:
        if t and (hit := pesticide_hit(t) or _has(t, s.dose)):
            return "safety", hit
    for t in texts:
        if t and (hit := _has(t, s.out_of_scope)):
            return "out_of_scope", hit
    q = " ".join(t for t in texts if t)
    if DIAGNOSIS.search(q):
        return "tool_diagnoses", None
    if PRICE.search(AGRONOMY_RATE.sub(" ", q)) and match_commodity(q):
        return "tool_price", None
    return "knowledge", None


CROP_ALIASES = {"paddy": "rice", "dhan": "rice", "corn": "maize", "makka": "maize", "tamatar": "tomato",
                "pyaz": "onion", "aloo": "potato", "gehun": "wheat"}


def crops_named(text: str) -> list[str]:
    """Every catalogue crop a question names, in catalogue order (RC-048: knowledge search is limited to them)."""
    low = text.lower()
    named = {c["crop_code"] for c in catalogue()["commodities"] if re.search(rf"\b{c['crop_code']}(e?s)?\b", low)}
    named |= {code for alias, code in CROP_ALIASES.items() if re.search(rf"\b{alias}\b", low)}
    return [c["crop_code"] for c in catalogue()["commodities"] if c["crop_code"] in named]


def match_commodity(text: str) -> dict | None:
    low = text.lower()
    aliases = CROP_ALIASES
    for c in catalogue()["commodities"]:
        if re.search(rf"\b{c['crop_code']}s?\b", low):
            return c
    for alias, code in aliases.items():
        if re.search(rf"\b{alias}\b", low):
            return next(c for c in catalogue()["commodities"] if c["crop_code"] == code)
    return None


def match_market(text: str) -> dict | None:
    low = text.lower()
    for m in catalogue()["markets"]:
        name = re.sub(r"\s*\(.*?\)", "", m["name"]).lower()
        if re.search(rf"\b{re.escape(name)}\b", low):
            return m
    return None


def is_follow_up(question: str) -> bool:
    return len(question.split()) <= 4 or bool(REFERENTIAL.search(question))


def sentences(text: str) -> list[str]:
    """Split generated text into sentences, keeping trailing citation markers with their sentence."""
    text = re.sub(r"\s+", " ", text).strip()
    parts = re.split(r"(?<=[.!?।])\s+(?=[A-Z0-9\"'(\u0900-\u0DFF])", text)
    out = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        if out and CITE.fullmatch(re.sub(r"\s+", "", p) or "x") is None and re.fullmatch(r"(\[\d+\]\s*)+", p):
            out[-1] += " " + p
        else:
            out.append(p)
    return out


def complete_sentences(buffer: str) -> tuple[list[str], str]:
    """Sentences already finished in a streaming buffer (end mark plus any citation markers, then a space)."""
    done, rest = [], buffer
    while True:
        # the next sentence must have begun: a "[" after the full stop is this sentence's citation (". [1]"), still
        # arriving; splitting there cut the citation off and the sentence was refused as uncited (RC-048)
        # RC-049: and it begins with no small letter: "800 sq.m. of nursery" is one sentence, not two
        m = re.search(r"[.!?।](\s*\[\d+\])*\s+(?=[^\s\[a-z])", rest)
        if not m:
            return done, rest
        done.append(rest[: m.end()].strip())
        rest = rest[m.end():]


def refs(sentence: str) -> list[int]:
    return [int(n) for n in CITE.findall(sentence)]


def strip_refs(sentence: str) -> str:
    return re.sub(r"\s*(\[\d+\])+", "", sentence).strip()


def _norm_num(n: str) -> str:
    n = n.replace(",", ".")
    return n.rstrip("0").rstrip(".") if "." in n else n


# RC-049: the 4B model adds causes the guides do not state ("irrigate after sowing to avoid water stagnation").
REASON = re.compile(r"\s*,?\s+\b(because|since|due to|so that|in order to|to avoid|to prevent|to ensure|as this|as it)\b",
                    re.I)


_STOP = frozenset("the and for with what when which where does this that from have your should about into than then "
                  "there their them they will would could also only just specific".split())


def content_words(text: str) -> set[str]:
    """Words that carry meaning (4+ letters, not function words) cut to 5 letters, a crude stem ("irrigate" and
    "irrigation" both "irrig"), for comparing two texts' topics."""
    return {w[:5] for w in re.findall(r"[a-z]{4,}", text.lower()) if w not in _STOP}


def drop_unstated_reason(sentence: str, passages: list[str]) -> str:
    """Cut a reason clause the cited passages do not give a reason for; the instruction before it stays."""
    m = REASON.search(sentence)
    if not m or any(REASON.search(p) for p in passages) or m.start() < 12:
        return sentence
    return sentence[: m.start()].rstrip(" ,;") + "."


def numbers_supported(sentence: str, passages: list[str]) -> bool:
    """§7: every number with a unit must appear, with a unit, in a cited passage (enforces BR-AST-003)."""
    wanted = {_norm_num(n) for n, _ in NUM_UNIT.findall(strip_refs(sentence))}
    if not wanted:
        return True
    have = {_norm_num(n) for p in passages for n, _ in NUM_UNIT.findall(p)}
    return wanted <= have


def protective_sentence(passages: list[str]) -> tuple[int, str] | None:
    """The first protective-equipment sentence in the context, with its passage number (1-based)."""
    for i, p in enumerate(passages, 1):
        for s in re.split(r"(?<=[.!?])\s+", p):
            if PROTECTIVE.search(s) and len(s) < 300:
                return i, s.strip()
    return None
