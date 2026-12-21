"""Glossary loading, masking for translation, transcript alias correction and safety terms (AGN-DOC-15 §7)."""
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

LANGS = ("en", "hi", "kn", "te", "ta")


def _boundary(term: str) -> str:
    # \b does not work for Indic scripts (combining marks are not \w in every position); use look-arounds on letters.
    return rf"(?<![\w\u0900-\u0DFF]){re.escape(term)}(?![\w\u0900-\u0DFF])"


@dataclass
class Glossary:
    version: str
    entries: list[dict]
    by_en: dict[str, dict] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.by_en = {e["term_en"].lower(): e for e in self.entries}
        terms = sorted((t for e in self.entries if e.get("category") != "unit"
                        for t in [e["term_en"], *e.get("aliases", {}).get("en", [])]), key=len, reverse=True)
        self._en = re.compile("|".join(_boundary(t) for t in terms), re.I) if terms else None
        self._alias = {}
        for lang in LANGS:
            pairs = [(a, e[lang] if lang != "en" else e["term_en"]) for e in self.entries
                     for a in e.get("aliases", {}).get(lang, []) if e.get(lang) or lang == "en"]
            pairs.sort(key=lambda p: len(p[0]), reverse=True)
            if pairs:
                self._alias[lang] = (re.compile("|".join(_boundary(a) for a, _ in pairs), re.I),
                                     {a.lower(): c for a, c in pairs})

    @classmethod
    def load(cls, path: Path | None = None) -> "Glossary":
        d = yaml.safe_load((path or Path(__file__).with_name("glossary.yaml")).read_text())
        return cls(str(d["version"]), d["entries"])

    def _canonical(self, matched: str) -> dict:
        m = matched.lower()
        if m in self.by_en:
            return self.by_en[m]
        return next(e for e in self.entries if m in (a.lower() for a in e.get("aliases", {}).get("en", [])))

    def protect(self, text: str) -> tuple[str, list[dict]]:
        """Replace English glossary terms with <gN> tags before en→Indic translation."""
        found: list[dict] = []
        if self._en is None:
            return text, found

        def sub(m: re.Match) -> str:
            found.append(self._canonical(m.group(0)))
            return f"<g{len(found)}>"
        return self._en.sub(sub, text), found

    @staticmethod
    def restore(text: str, found: list[dict], lang: str) -> str | None:
        """Put the approved term back for each tag; None when the model dropped a tag."""
        for i, e in enumerate(found, 1):
            tag = f"<g{i}>"
            if tag not in text:
                return None
            text = text.replace(tag, e.get(lang) or e["term_en"], 1)
        return text

    def correct_transcript(self, text: str, lang: str) -> str:
        """Alias matches in a transcript become the canonical term in that language."""
        if lang not in self._alias:
            return text
        rx, table = self._alias[lang]
        return rx.sub(lambda m: table[m.group(0).lower()], text)

    def units(self) -> dict[str, dict]:
        return {a.lower(): e for e in self.entries if e.get("category") == "unit" for a in e.get("abbr", [])}

    def safety_terms(self) -> list[dict]:
        return [e for e in self.entries if e.get("status") in ("banned", "restricted")]
