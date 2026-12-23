"""Grounded-answer evaluation of a GGUF model as llama-server serves it (RC-044).

Runs the held-out examples from tools/build_sft.py through an OpenAI-compatible llama-server with the production
request settings (thinking off, temperature 0.2, at most 192 tokens) and scores:

* citation accuracy — answerable questions: cites the gold passage and no other;
* abstention — NO_ANSWER exactly when no passage answers (precision and recall);
* number fidelity — every number in an answer appears in a passage it cites (rule 3: no invented doses);
* format — every sentence ends with a citation;
* token F1 against the reference answer.

    .venv/bin/python tools/eval_sft.py --url http://127.0.0.1:18090 --name base
"""
import argparse
import json
import re
import time
from collections import Counter
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "datasets" / "agri_llm_finetune" / "sft" / "eval.jsonl"
CITE = re.compile(r"\[(\d+)\]")
NUM = re.compile(r"\d+(?:\.\d+)?")


def words(t: str) -> list[str]:
    return re.findall(r"[a-z0-9]+(?:\.\d+)?", CITE.sub(" ", t.lower()))


def f1(a: str, b: str) -> float:
    x, y = Counter(words(a)), Counter(words(b))
    common = sum((x & y).values())
    if not common:
        return 0.0
    p, r = common / sum(x.values()), common / sum(y.values())
    return 2 * p * r / (p + r)


def passages(user: str) -> dict[int, str]:
    out = {}
    for line in user.split("\n"):
        m = re.match(r"\[(\d+)\] (.*)", line)
        if m:
            out[int(m.group(1))] = m.group(2)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:18090")
    ap.add_argument("--name", required=True)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--data", default=str(DATA))
    ap.add_argument("--out", default=str(ROOT / "ml" / "eval"))
    args = ap.parse_args()
    rows = [json.loads(line) for line in Path(args.data).open(encoding="utf-8")]
    if args.limit:
        rows = rows[: args.limit]
    c = httpx.Client(base_url=args.url, timeout=120)
    res = []
    t0 = time.time()
    for ex in rows:
        body = {"messages": ex["messages"][:2], "max_tokens": 192, "temperature": 0.2, "seed": 7,
                "chat_template_kwargs": {"enable_thinking": False}}
        for attempt in range(6):  # the runtime may restart under memory pressure; wait for it rather than fail the run
            try:
                out = c.post("/v1/chat/completions", json=body).json()["choices"][0]["message"]["content"].strip()
                break
            except (httpx.TransportError, KeyError):
                if attempt == 5:
                    raise
                time.sleep(20)
        out = re.sub(r"<think>.*?</think>", "", out, flags=re.S).strip()
        gold, abstain = ex["meta"]["gold"], ex["meta"]["abstain"]
        cites = {int(x) for x in CITE.findall(out)}
        said_no = out.strip() == "NO_ANSWER" or out.startswith("NO_ANSWER")
        ps = passages(ex["messages"][1]["content"])
        cited_text = " ".join(ps.get(i, "") for i in cites)
        nums = NUM.findall(CITE.sub(" ", out))
        sents = [s for s in re.split(r"(?<=[.!?])\s+", out) if s.strip()]
        res.append({"abstain": abstain, "said_no": said_no, "cite_ok": (not abstain) and cites == {gold},
                    "nums_ok": all(n in cited_text for n in nums) if nums and not said_no else None,
                    "format_ok": said_no or all(CITE.search(s) for s in sents),
                    "f1": None if abstain else f1(out, ex["messages"][2]["content"]), "out": out})
    ans = [r for r in res if not r["abstain"]]
    abst = [r for r in res if r["abstain"]]
    tp = sum(r["said_no"] for r in abst)
    fp = sum(r["said_no"] for r in ans)
    nums = [r["nums_ok"] for r in res if r["nums_ok"] is not None]
    summary = {
        "model": args.name, "examples": len(res), "seconds": round(time.time() - t0),
        "citation_accuracy": round(sum(r["cite_ok"] for r in ans) / len(ans), 3),
        "abstain_recall": round(tp / len(abst), 3) if abst else None,
        "abstain_precision": round(tp / (tp + fp), 3) if tp + fp else None,
        "false_no_answer_rate": round(fp / len(ans), 3),
        "number_fidelity": round(sum(nums) / len(nums), 3) if nums else None,
        "format_ok": round(sum(r["format_ok"] for r in res) / len(res), 3),
        "token_f1": round(sum(r["f1"] for r in ans) / len(ans), 3),
    }
    out = Path(args.out) / f"sft_eval_{args.name}.json"
    out.write_text(json.dumps({"summary": summary, "samples": res[:20]}, ensure_ascii=False, indent=1))
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
