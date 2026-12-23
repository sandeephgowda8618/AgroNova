"""Grounded fine-tuning set for MDL-01 (RC-044; Optimization and Data Set guidance §MDL-01).

The guidance warns against training on raw (question → answer) call-centre pairs, which teaches the model to recall
old doses from memory. Each example here is (numbered passages + farmer question → grounded, cited answer) in the
assistant's own prompt format (services/assistant-service/app/graph.py SYSTEM and prompt()):

* the call-centre advisory becomes a passage, shuffled among 2-3 advisories that answer other questions;
* the target copies the advisory as short sentences, each ending with that passage's number;
* 15 % are abstentions: only unrelated passages, target NO_ANSWER (the assistant's rule 2).

Sources (both CC0-1.0, datasets/agri_llm_finetune/kaggle/*/SOURCE.json): Farmers Call Query Data (KCC) and Kisan
Call Centre Andhra Pradesh 2025. Answers that name a banned or restricted pesticide (assistant safety.yaml) are
dropped, as are referral-only answers, contact details and non-English answers.

    .venv/bin/python tools/build_sft.py [--train 4000 --eval 300]
"""
import argparse
import csv
import hashlib
import json
import random
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "datasets" / "agri_llm_finetune"
OUT = DATA / "sft"
sys.path.insert(0, str(ROOT / "services" / "assistant-service"))
from app.graph import SYSTEM  # noqa: E402  the exact system prompt the model sees in production

csv.field_size_limit(10_000_000)
SAFETY = yaml.safe_load((ROOT / "services" / "assistant-service" / "app" / "safety.yaml").read_text())
BLOCKED = [t.lower() for t in SAFETY.get("banned", []) + SAFETY.get("restricted", [])]
CONTACT = re.compile(r"\b(\d{10}|\d{3,5}[- ]\d{5,8}|www\.|https?://|@\w+\.(com|in|org))", re.I)
REFERRAL = re.compile(r"^(suggested|advised|told)?\s*(him|her|them|farmer)?\s*(to)?\s*(contact|consult|visit|call|"
                      r"approach|go to)\b", re.I)
LEAD = re.compile(r"^\s*(he was |she was |farmer was )?(suggested|advised|adviced|advise|recommended|told|informed|"
                  r"asked)\s+(him|her|them|the farmer|farmer)?\s*(to|that|for)?\s*(the\s+)?(application of\s+)?", re.I)
ASK = re.compile(r"^\s*(farmer\s+)?(is\s+)?((asking|asked|asks)\s+(about|for|regarding|on)?|query\s+(regarding|related to|"
                 r"about|on)|information\s+(regarding|about|on))\s*(the\s+)?", re.I)


ANIMAL = re.compile(r"\b(goat|cow|cattle|buffalo|calf|calves|heifer|bullock|sheep|pig|piglet|poultry|chick|chicks|"
                    r"hen|broiler|layer birds|duck|fish|fishery|pond|dog|horse|veterinary|vet|inj\.?|injection|i/m|"
                    r"bolus|mastitis|deworm\w*|vaccinat\w*|livestock|dairy|milch)\b", re.I)  # crops only (AgroNova scope)


def english(s: str) -> bool:
    return bool(s) and sum(c.isascii() for c in s) / len(s) > 0.97


def tidy_answer(a: str) -> str:
    a = re.sub(r"\s+", " ", a).strip().strip('"')
    a = LEAD.sub("", a)
    a = re.sub(r"@\s*", " at ", a)
    a = re.sub(r"(\d)\s*(ml|gm|g|kg|lit|litre|liter)\s*/\s*(lit|litre|liter|l|acre|ha)\b", r"\1 \2 per \3", a, flags=re.I)
    a = re.sub(r"\s+", " ", a).strip(" .;,")
    return a[:1].upper() + a[1:] + "." if a else ""


def tidy_question(q: str) -> str:
    q = re.sub(r"\s+", " ", q).strip().strip('"').rstrip(".?")
    raw = ASK.sub("", q)
    if not raw:
        return ""
    return raw[:1].upper() + raw[1:] + "?"


def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z])|;\s+|\.\s*(?:and\s+)?also\s+", text)
    out = []
    for p in parts:
        p = p.strip(" .;,")
        if len(p.split()) >= 3:
            out.append(p[:1].upper() + p[1:] + ".")
    return out[:6]


def rows() -> list[dict]:
    out = []
    f = DATA / "kaggle" / "daskoushik__farmers-call-query-data-qa" / "questionsv4.csv"
    with f.open(encoding="utf-8", errors="replace") as fh:
        for r in csv.DictReader(fh):
            out.append({"q": r.get("questions") or "", "a": r.get("answers") or "", "crop": "", "src": "kcc-farmers-call-query"})
    for f in (DATA / "kaggle" / "gauravduttaiiitb__kisan-call-centre-andhra-pradesh-q-and-a-2025").glob("*.csv"):
        with f.open(encoding="utf-8", errors="replace") as fh:
            for r in csv.DictReader(fh):
                out.append({"q": r.get("QueryText") or "", "a": r.get("KccAns") or "", "crop": r.get("Crop") or "",
                            "src": "kcc-andhra-pradesh-2025"})
    return out


def clean(raw: list[dict]) -> list[dict]:
    seen, kept = set(), []
    for r in raw:
        q, a = r["q"].strip(), r["a"].strip()
        if not (english(q) and english(a)) or CONTACT.search(a) or REFERRAL.search(a) or ANIMAL.search(q + " " + a):
            continue
        low = a.lower()
        if any(t in low for t in BLOCKED):
            continue
        q2, a2 = tidy_question(q), tidy_answer(a)
        n = len(a2.split())
        if not q2 or not 6 <= n <= 60 or len(q2.split()) < 3:
            continue
        key = hashlib.sha1(re.sub(r"\W+", " ", (q2 + "|" + a2).lower()).encode()).hexdigest()
        if key in seen:
            continue
        seen.add(key)
        sents = sentences(a2)
        if not sents:
            continue
        kept.append({**r, "question": q2, "advisory": " ".join(sents), "sents": sents})
    return kept


STOP = {"what", "which", "when", "where", "about", "with", "from", "that", "this", "control", "crop", "crops",
        "information", "query", "regarding", "measure", "measures", "management", "farmer", "asked", "there", "their"}


def topic(q: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{4,}", q.lower()) if w not in STOP}


def passage(i: int, r: dict) -> str:
    """A call-centre record as a source passage: its query (the topic) and the advice given."""
    crop = re.sub(r"\s*\(.*?\)", "", r["crop"]).strip()
    where = ", ".join(x for x in ("Kisan Call Centre", "KCC advisory", crop and f"§{crop}") if x)
    return f"[{i}] ({where}) Query: {r['question'].rstrip('?')}. Advice: {r['advisory']}"


def example(r: dict, pool: list[dict], rng: random.Random, abstain: bool) -> dict:
    distract, want, mine = [], (3 if abstain else rng.choice((2, 3))), topic(r["question"])
    while len(distract) < want:  # unrelated records only: no content word shared with the question
        d = rng.choice(pool)
        if d is not r and d not in distract and not (topic(d["question"]) & mine):
            distract.append(d)
    items = distract if abstain else distract + [r]
    rng.shuffle(items)
    blocks = [passage(i, x) for i, x in enumerate(items, 1)]
    user = "PASSAGES\n" + "\n".join(blocks) + "\nFARMER PROFILE: unknown" + f"\nQUESTION: {r['question']}"
    if abstain:
        target = "NO_ANSWER"
    else:
        k = items.index(r) + 1
        target = " ".join(s[:-1] + f" [{k}]." for s in r["sents"])
    return {"messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user},
                         {"role": "assistant", "content": target}],
            "meta": {"source": r["src"], "abstain": abstain, "gold": None if abstain else items.index(r) + 1}}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--train", type=int, default=4000)
    ap.add_argument("--eval", type=int, default=300)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()
    raw = rows()
    kept = clean(raw)
    rng = random.Random(args.seed)
    rng.shuffle(kept)
    # held out by question: no eval question (normalised) appears in training
    eval_rows, train_rows, eval_q = [], [], set()
    for r in kept:
        nq = re.sub(r"\W+", " ", r["question"].lower()).strip()
        if len(eval_rows) < args.eval and nq not in eval_q:
            eval_rows.append(r)
            eval_q.add(nq)
        elif nq not in eval_q and len(train_rows) < args.train:
            train_rows.append(r)
        if len(train_rows) >= args.train and len(eval_rows) >= args.eval:
            break
    OUT.mkdir(parents=True, exist_ok=True)
    for name, part in (("train", train_rows), ("eval", eval_rows)):
        with (OUT / f"{name}.jsonl").open("w", encoding="utf-8") as fh:
            for r in part:
                fh.write(json.dumps(example(r, kept, rng, rng.random() < 0.15), ensure_ascii=False) + "\n")
    meta = {"raw_rows": len(raw), "kept_after_cleaning": len(kept), "train": len(train_rows), "eval": len(eval_rows),
            "abstain_share": 0.15, "seed": args.seed, "licence": "CC0-1.0 (both sources)",
            "sources": ["kaggle:daskoushik/farmers-call-query-data-qa",
                        "kaggle:gauravduttaiiitb/kisan-call-centre-andhra-pradesh-q-and-a-2025"],
            "format": "assistant SYSTEM + PASSAGES/QUESTION user turn → cited answer or NO_ANSWER (RC-044)"}
    (OUT / "SOURCE.json").write_text(json.dumps(meta, indent=1))
    print(json.dumps(meta, indent=1))


if __name__ == "__main__":
    main()
