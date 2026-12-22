"""Translation memory (Optimization and Data Set guidance §5; RC-040).

Two layers in front of IndicTrans2 (MDL-05):

* **Approved templates** for structured sentences whose only variable parts are values, such as the assistant's price
  answer. The template is translated and reviewed once; at runtime numbers and dates go in verbatim, crop names come
  from the approved glossary, and place names are translated on their own (and remembered). A sentence that matches
  no template, or whose slot cannot be filled from approved sources, goes to the model as before.
* **Phrase memory**: every sentence the model translates is remembered per language pair, model version and glossary
  version, so safety notices, fallback messages and recurring advice are translated once.

Template file (app/tm_templates.json): {"version", "entries": [{"id", "en", "slots": {name: kind}, "hi", "kn", ...}]}
with `{{name}}` placeholders; kind is number | date | crop | place.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

SLOT = re.compile(r"\{\{\s*(\w+)\s*\}\}")
KIND_PATTERN = {"number": r"\d[\d,]*(?:\.\d+)?", "date": r"\d{4}-\d{2}-\d{2}", "crop": r"[A-Za-z][A-Za-z ()\-]{0,40}?",
                "place": r"[A-Z][A-Za-z .\-]{0,60}?"}
DEFAULT_PATH = Path(__file__).with_name("tm_templates.json")


@dataclass
class Template:
    id: str
    en: str
    slots: dict[str, str]
    translations: dict[str, str]
    pattern: re.Pattern = field(init=False)

    def __post_init__(self) -> None:
        parts, last = [], 0
        for m in SLOT.finditer(self.en):
            parts.append(re.escape(self.en[last:m.start()]))
            parts.append(f"(?P<{m.group(1)}>{KIND_PATTERN[self.slots[m.group(1)]]})")
            last = m.end()
        parts.append(re.escape(self.en[last:]))
        self.pattern = re.compile("^" + "".join(parts) + "$")


class Templates:
    def __init__(self, version: str, entries: list[Template]) -> None:
        self.version = version
        self.entries = entries

    @classmethod
    def load(cls, path: Path | None = None) -> Templates:
        p = path or DEFAULT_PATH
        if not p.exists():
            return cls("none", [])
        d = json.loads(p.read_text(encoding="utf-8"))
        langs = ("hi", "kn", "te", "ta")
        return cls(str(d["version"]), [Template(e["id"], e["en"], e.get("slots", {}),
                                                {k: e[k] for k in langs if e.get(k)}) for e in d["entries"]])

    def match(self, sentence: str, tgt: str) -> tuple[Template, dict[str, str]] | None:
        for t in self.entries:
            if tgt not in t.translations:
                continue
            m = t.pattern.match(sentence.strip())
            if m:
                return t, m.groupdict()
        return None


def fill(t: Template, tgt: str, values: dict[str, str], crop_term, places: dict[str, str]) -> str | None:
    """The approved translation with each slot filled from an approved source; None if any slot cannot be."""
    out: dict[str, str] = {}
    for name, value in values.items():
        kind = t.slots[name]
        if kind in ("number", "date"):
            out[name] = value
        elif kind == "crop":
            term = crop_term(value, tgt)
            if term is None:
                return None
            out[name] = term
        else:
            out[name] = places[value]
    return SLOT.sub(lambda m: out[m.group(1)], t.translations[tgt])
