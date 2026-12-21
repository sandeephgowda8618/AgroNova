"""Machine-translate the web client's UI strings (frontend/src/i18n/locales/en.json) into hi/kn/te/ta with
IndicTrans2 en→indic (MDL-05), offline. Only keys that are missing or still machine-made are (re)translated:
a string a native reviewer has approved is listed in "_reviewed", one written by hand (e.g. where the model kept
dropping a placeholder) in "_manual"; neither is ever overwritten.

Run in the speech runtime:  .venv-speech/bin/python tools/translate_ui.py [--lang hi] [--force]
Every file is marked "_meta.review": "pending" until a native speaker has checked it (RC-020).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "speech-language-service"))
LOCALES = ROOT / "frontend" / "src" / "i18n" / "locales"
TAGS = {"hi": "hin_Deva", "kn": "kan_Knda", "te": "tel_Telu", "ta": "tam_Taml"}
PH = re.compile(r"\{\{\s*(\w+)\s*\}\}")
# The model transliterates <ph0> into the target script (<पीएच0>, <Ph0>…) but keeps the brackets and the digit.
PH_BACK = re.compile(r"<\s*[^<>\d]{0,12}?\s*(\d+)\s*>")
KEEP = {"AgroNova", "OpenStreetMap", "Aadhaar", "PAN", "KVK"}  # whole strings kept verbatim
# Terms masked like placeholders so the words around them are translated but they stay as written.
TERMS = re.compile(r"\b(?:SARIMAX|ARIMA|Holt-Winters|AgroNova|OpenStreetMap|Aadhaar|PAN|KVK|PDFs?)\b")
SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")


def mask(s: str) -> tuple[str, list[str]]:
    """Replace {{var}} and protected terms with <phN>; names[N] is what goes back in."""
    names: list[str] = []

    def sub(m: re.Match) -> str:
        names.append("{{" + m.group(1) + "}}" if m.group(0).startswith("{{") else m.group(0))
        return f"<ph{len(names) - 1}>"
    return TERMS.sub(sub, PH.sub(sub, s)), names


def unmask(s: str, names: list[str]) -> str | None:
    used: list[int] = []

    def sub(m: re.Match) -> str:
        i = int(m.group(1))
        if i >= len(names):
            raise ValueError
        used.append(i)
        return names[i]
    try:
        out = PH_BACK.sub(sub, s)
    except ValueError:
        return None
    return out if sorted(used) == list(range(len(names))) else None  # every placeholder exactly once


def tidy(src: str, out: str) -> str:
    out = unicodedata.normalize("NFC", out.strip())
    if not src.rstrip().endswith((".", "?", "!", "।")):
        out = out.rstrip("।.").rstrip()
    if src.endswith("…") and not out.endswith("…"):
        out = out.rstrip(". ") + "…"
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lang", choices=sorted(TAGS), action="append")
    ap.add_argument("--force", action="store_true", help="re-translate machine strings too (reviewed ones are kept)")
    ap.add_argument("--store", default=str(ROOT / "ml" / "models"))
    args = ap.parse_args()

    import torch
    from app.engines import model_dir, model_version
    from IndicTransToolkit.processor import IndicProcessor
    from transformers import AutoModelForSeq2SeqLM, AutoTokenizer
    path = model_dir(args.store, "indictrans2-en-indic-200m")
    version = model_version(path, "indictrans2-en-indic-200m@0.0.0")
    tok = AutoTokenizer.from_pretrained(str(path), trust_remote_code=True)
    model = AutoModelForSeq2SeqLM.from_pretrained(str(path), trust_remote_code=True).eval()
    model._supports_default_dynamic_cache = lambda: False  # see engines.IndicTrans2
    proc = IndicProcessor(inference=True)
    en: dict[str, str] = json.loads((LOCALES / "en.json").read_text())

    def translate(batch: list[str], tag: str) -> list[str]:
        pre = proc.preprocess_batch(batch, src_lang="eng_Latn", tgt_lang=tag)
        enc = tok(pre, truncation=True, padding="longest", max_length=256, return_tensors="pt")
        with torch.inference_mode():
            out = model.generate(**enc, num_beams=4, max_length=256, use_cache=True)
        return proc.postprocess_batch(tok.batch_decode(out, skip_special_tokens=True), lang=tag)

    for lang in args.lang or sorted(TAGS):
        file = LOCALES / f"{lang}.json"
        old = json.loads(file.read_text()) if file.exists() else {}
        reviewed, manual = set(old.get("_reviewed", [])), set(old.get("_manual", []))
        keep = reviewed | manual
        out = {k: v for k, v in old.items() if k in en and isinstance(v, str) and (k in keep or not args.force)}
        todo = [k for k in en if k not in out]
        if en and all(en[k] in KEEP for k in todo):
            todo = []
        t0, failed = time.time(), []
        for i in range(0, len(todo), 16):
            keys = todo[i:i + 16]
            masked = [mask(en[k]) for k in keys]
            for k, (m, names), res in zip(keys, masked, translate([m for m, _ in masked], TAGS[lang]), strict=True):
                if en[k] in KEEP:
                    out[k] = en[k]
                    continue
                back = unmask(res, names)
                if back is None and len(parts := SENTENCE.split(en[k])) > 1:
                    # Long strings sometimes drop a placeholder: retry one sentence at a time.
                    pieces = [mask(p) for p in parts]
                    got = [unmask(r, n) for (_, n), r in zip(pieces, translate([m for m, _ in pieces], TAGS[lang]), strict=True)]
                    back = None if None in got else " ".join(tidy(p, g) for p, g in zip(parts, got, strict=True))  # type: ignore[arg-type]
                if back is None:  # still lost: keep English for the reviewer rather than ship a broken string
                    failed.append(k)
                    back = en[k]
                out[k] = tidy(en[k], back)
        meta = {"review": "pending", "generator": version, "generated_at": time.strftime("%Y-%m-%d"),
                "fallback_to_english": sorted(failed)}
        doc = {"_meta": meta, "_reviewed": sorted(reviewed & set(en)), "_manual": sorted(manual & set(en))}
        doc |= {k: out[k] for k in en}
        file.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
        print(f"{lang}: {len(todo)} translated in {time.time() - t0:.0f}s, {len(failed)} placeholder fallbacks {failed[:5]}")


if __name__ == "__main__":
    main()
