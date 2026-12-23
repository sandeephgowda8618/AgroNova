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
        # RC-048: approved Indic terms (and their aliases) found in a farmer's words. The languages add case endings
        # to the word ("ತುಕ್ಕು ರೋಗವನ್ನು"), so a term may be followed by more letters of the same word.
        self._src: dict[str, tuple[re.Pattern, dict[str, dict]]] = {}
        for lang in LANGS[1:]:
            table = {}
            for e in self.entries:
                if e.get("category") == "unit" or not e.get(lang):
                    continue
                for t in [e[lang], *e.get("aliases", {}).get(lang, [])]:
                    if len(t) >= 2:
                        table.setdefault(t.lower(), e)
            if table:
                alts = "|".join(re.escape(t) for t in sorted(table, key=len, reverse=True))
                self._src[lang] = (re.compile(rf"(?<![\w\u0900-\u0DFF])({alts})[\u0900-\u0DFF]*", re.I), table)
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

    def terms_in(self, text: str, lang: str) -> list[dict]:
        """The approved entries an Indic text uses, in order, each once."""
        if lang not in self._src:
            return []
        rx, table = self._src[lang]
        return list({id(e): e for e in (table[m.group(1).lower()] for m in rx.finditer(text))}.values())

    @staticmethod
    def english_names(e: dict) -> list[str]:
        return [e["term_en"], *e.get("aliases", {}).get("en", [])]

    def inline_terms(self, text: str, lang: str) -> tuple[str, list[dict]]:
        """Indic→en (RC-048): approved disease, pest and input terms are written in English inside the sentence
        ("ಮೆಕ್ಕೆಜೋಳದಲ್ಲಿ common rust ಹೇಗೆ…"); IndicTrans2 copies Latin-script words through. Crop names stay as written,
        with their case endings, which carry the sentence's grammar (replacing them lost the crop)."""
        found: list[dict] = []
        if lang not in self._src:
            return text, found
        rx, table = self._src[lang]

        def sub(m: re.Match) -> str:
            e = table[m.group(1).lower()]
            if e.get("category") == "crop":
                return m.group(0)
            found.append(e)
            return e["term_en"]
        return rx.sub(sub, text), found

    def has_terms(self, english: str, entries: list[dict]) -> bool:
        low = english.lower()
        return all(any(re.search(rf"\b{re.escape(n.lower())}\b", low) for n in self.english_names(e)) for e in entries)

    def keep_terms(self, source: str, lang: str, english: str) -> tuple[str, list[str]]:
        """Indic→en (RC-048): the approved English term of every glossary term in the source that the translation
        lost is added in brackets ("How to control corrosion in maize? (common rust)"). IndicTrans2 drops <gN> tags
        in this direction (11 of 11 on farmers' questions), so masking cannot be used; the sentence is translated
        as it is and the approved meaning goes with it."""
        low = english.lower()
        lost = [e["term_en"] for e in self.terms_in(source, lang)
                if not any(re.search(rf"\b{re.escape(n.lower())}\b", low) for n in self.english_names(e))]
        return (f"{english} ({', '.join(lost)})" if lost else english), lost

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
