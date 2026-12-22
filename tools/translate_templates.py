"""Fill services/speech-language-service/app/tm_templates.json with machine translations (RC-040).

Each template's {{slots}} are masked as <phN> exactly as for the UI strings (tools/translate_ui.py), translated with
MDL-05 (IndicTrans2 en→indic, beam 4) and restored; a translation that loses a placeholder is left out, so the
template simply does not apply in that language. Existing translations are kept unless --force.
Run in the speech runtime:  PYTHONPATH=libs/agn_common/src:services/speech-language-service \
    .venv-speech/bin/python tools/translate_templates.py
"""
import argparse
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "services" / "speech-language-service" / "app" / "tm_templates.json"
spec = importlib.util.spec_from_file_location("translate_ui", ROOT / "tools" / "translate_ui.py")
ui = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ui)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--store", default=str(ROOT / "ml" / "models"))
    args = ap.parse_args()
    import torch
    from app.engines import model_dir
    from IndicTransToolkit.processor import IndicProcessor
    from transformers import AutoModelForSeq2SeqLM, AutoTokenizer
    path = model_dir(args.store, "indictrans2-en-indic-200m")
    tok = AutoTokenizer.from_pretrained(str(path), trust_remote_code=True)
    model = AutoModelForSeq2SeqLM.from_pretrained(str(path), trust_remote_code=True).eval()
    model._supports_default_dynamic_cache = lambda: False  # see engines.IndicTrans2
    proc = IndicProcessor(inference=True)

    def translate(text: str, tag: str) -> str:
        pre = proc.preprocess_batch([text], src_lang="eng_Latn", tgt_lang=tag)
        enc = tok(pre, truncation=True, padding="longest", max_length=256, return_tensors="pt")
        with torch.inference_mode():
            out = model.generate(**enc, num_beams=4, max_length=256, use_cache=True)
        return proc.postprocess_batch(tok.batch_decode(out, skip_special_tokens=True), lang=tag)[0]

    d = json.loads(FILE.read_text(encoding="utf-8"))
    for e in d["entries"]:
        for lang, tag in ui.TAGS.items():
            if e.get(lang) and not args.force:
                continue
            masked, names = ui.mask(e["en"])
            got = ui.unmask(translate(masked, tag), names)
            if got is None:
                print(f"{e['id']} {lang}: a placeholder was lost; left untranslated")
                e.pop(lang, None)
                continue
            e[lang] = ui.tidy(e["en"], got)
            print(f"{e['id']} {lang}: {e[lang]}")
    FILE.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
