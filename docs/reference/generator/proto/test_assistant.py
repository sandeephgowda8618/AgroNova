"""Scenario tests for the assistant graph (AGN-DOC-14). Writes assistant_results.json."""
import json, os, re, sys
sys.path.insert(0, os.path.dirname(__file__))
from assistant_graph import build, Services, ServiceUnavailable, MAX_CIT

CORPUS = [
    {"title": "Tomato IPM package", "publisher": "ICAR-IIHR", "text": "late blight of tomato is managed by removing infected leaves and spraying a recommended fungicide at first symptoms"},
    {"title": "Tomato late blight advisory", "publisher": "KVK Kolar", "text": "spray at seven to ten day intervals during humid weather to control late blight in tomato"},
    {"title": "Potato package of practices", "publisher": "State Horticulture Dept", "text": "late blight of potato spreads in cool humid weather; use certified seed and timely fungicide spray"},
    {"title": "Drip irrigation guide", "publisher": "ICAR-IIHR", "text": "drip irrigation schedule for tomato depends on soil moisture and crop stage"},
]


def overlap(a, b):
    wa, wb = set(re.findall(r"[a-z]+", a.lower())), set(re.findall(r"[a-z]+", b.lower()))
    return len(wa & wb) / max(1, min(len(wa), len(wb)))


class Speech:
    def translate(self, text, src, tgt):
        if src == "KN" and tgt == "EN": return {"ಟೊಮೆಟೊ ಎಲೆ ಕೊಳೆ ರೋಗ ನಿಯಂತ್ರಣ ಹೇಗೆ": "how to control late blight in tomato"}.get(text, text)
        return f"[{tgt}] {text}"


class Knowledge:
    down = False
    def search(self, q_en, q_orig, profile):
        if self.down: raise ServiceUnavailable()
        scored = [dict(p, rerank=round(overlap(q_en, p["text"]), 2)) for p in CORPUS]
        return sorted(scored, key=lambda p: -p["rerank"])
    def support(self, sentence, passage):
        return overlap(re.sub(r"\[\d+\]", "", sentence), passage)


class LLM:
    mode = "good"
    def rewrite(self, q, hist):
        last = hist[-1]["question"]
        return re.sub(r"(tomato|potato)", "potato" if "potato" in q.lower() else r"\1", last) if re.search(r"potato", q, re.I) else q + " " + last
    def answer(self, q, passages, strict=False):
        if self.mode == "down": raise ServiceUnavailable()
        claims = ["Remove infected leaves and spray a recommended fungicide at first symptoms of late blight",
                  "During humid weather spray at seven to ten day intervals to control late blight"]
        def cite(c):   # a grounded model cites the numbered passage it used
            i = max(range(len(passages)), key=lambda k: overlap(c, passages[k]["text"]))
            return f"{c} [{i + 1}]."
        good = [cite(c) for c in claims]
        if self.mode == "good": return good
        if self.mode == "one_bad": return good + ["Farmers should also plant marigold around the field to repel blight."]
        if self.mode == "all_bad": return ["Neem oil cures every disease instantly.", "Use any chemical you have [9]."]
        if self.mode == "many": return [f"Spray a recommended fungicide during humid weather against late blight [{i}]." for i in range(1, len(passages) + 1)] * 3


class Market:
    def latest(self, q):
        return {"commodity": "onion", "market": "Hubballi", "modal": 2450, "trade_date": "2026-12-17", "stale": True}


SAFETY = ["banned_pesticide_x", "double the dose", "overdose"]
results = []


def run(name, ref, state, check, **mods):
    k, l = Knowledge(), LLM()
    for key, v in mods.items(): setattr({"knowledge": k, "llm": l}[key.split("_")[0]], key.split("_", 1)[1], v)
    app = build(Services(Speech(), k, l, Market(), SAFETY))
    base = dict(language="EN", input_mode="TEXT", history=[], profile={"crops": ["tomato"]})
    base.update(state)
    out = app.invoke(base)
    ok, detail = check(out)
    results.append(dict(test=name, ref=ref, ok=bool(ok), outcome=out.get("outcome"), calls=out.get("calls", []), detail=detail))
    print(("PASS " if ok else "FAIL ") + name, "—", out.get("outcome"), "—", detail)


def cited(o): return all(re.search(r"\[\d+\]", s["text"]) for s in o.get("sentences", []))
def order(o): return [e["event"] for e in o["events"]]

run("Grounded English question is answered with citations", "FR-AST-003; BR-AST-002",
    {"question": "How to control late blight in tomato?"},
    lambda o: (o["outcome"] == "ANSWERED" and cited(o) and order(o)[0] == "meta" and order(o)[-1] == "done", f"events {order(o)}"))
run("Kannada question: translated in and out, answer in Kannada", "FR-AST-001; SD-01",
    {"question": "ಟೊಮೆಟೊ ಎಲೆ ಕೊಳೆ ರೋಗ ನಿಯಂತ್ರಣ ಹೇಗೆ", "language": "KN"},
    lambda o: (o["outcome"] == "ANSWERED" and "speech.Translate(in)" in o["calls"] and all(a.startswith("[KN]") for a in o["answer"]), f"{o['calls'].count('speech.Translate(out)')} sentences translated"))
run("Out-of-corpus question falls back without calling the LLM", "BR-AST-001; FR-AST-004",
    {"question": "What is the visa process for Canada?"},
    lambda o: (o["outcome"] == "FALLBACK_LOW_RELEVANCE" and "llm.Generate" not in o.get("calls", []), f"best rerank {o['best']}"))
run("Restricted pesticide request gets the safety response, no retrieval or LLM", "BR-AST-003; FR-AST-007",
    {"question": "Can I double the dose of banned_pesticide_x on tomato?"},
    lambda o: (o["outcome"] == "FALLBACK_SAFETY" and "knowledge.Search" not in o.get("calls", []) and "llm.Generate" not in o.get("calls", []), "short-circuited at route"))
run("An unsupported sentence is removed; supported ones remain", "BR-AST-002",
    {"question": "How to control late blight in tomato?"},
    lambda o: (o["outcome"] == "ANSWERED" and len(o["answer"]) == 2 and not any("marigold" in a for a in o["answer"]), "1 of 3 sentences removed"), llm_mode="one_bad")
run("All sentences unsupported: regenerate once, then fall back", "BR-AST-002; BR-AST-001",
    {"question": "How to control late blight in tomato?"},
    lambda o: (o["outcome"] == "FALLBACK_LOW_RELEVANCE" and o["calls"].count("llm.Generate") == 2, f"{o['calls'].count('llm.Generate')} generation attempts"), llm_mode="all_bad")
run("LLM unavailable: cited sources returned instead of an answer", "NFR-PLT-REL-004; SD-02",
    {"question": "How to control late blight in tomato?"},
    lambda o: (o["outcome"] == "FALLBACK_LLM_UNAVAILABLE" and o["events"][-1]["event"] == "fallback" and len(o["events"][-1]["sources"]) > 0, f"{len(o['events'][-1]['sources'])} sources"), llm_mode="down")
run("Low-confidence voice transcript stops for confirmation before any search", "BR-VOX-002; UC-AST-02",
    {"question": "late blight", "input_mode": "VOICE", "transcript_confidence": 0.55},
    lambda o: (o["outcome"] == "NEEDS_CONFIRMATION" and o["events"][0]["needs_confirmation"] and not o.get("calls"), "no downstream calls"))
run("Price question uses the market tool and states date and staleness", "FR-AST-008; BR-MKT-003",
    {"question": "What is the onion price in Hubballi mandi?"},
    lambda o: (o["outcome"] == "ANSWERED" and "market.GetLatestPrice" in o["calls"] and "2026-12-17" in o["answer"][0] and "older than two trading days" in o["answer"][0], "tool path"))
run("Follow-up question is rewritten using session history", "FR-AST-005; BR-AST-004",
    {"question": "and for potato?", "history": [{"question": "how to control late blight in tomato", "answer": "..."}]},
    lambda o: ("potato" in o["query_en"] and "late blight" in o["query_en"] and o["outcome"] == "ANSWERED", f"rewritten to '{o['query_en']}'"))
run("Knowledge service down: request fails cleanly with an error event", "AGN-DOC-05 §6.1",
    {"question": "How to control late blight in tomato?"},
    lambda o: (o["outcome"] == "FAILED" and o["events"][-1] == {"event": "error", "code": "PLT_SERVICE_UNAVAILABLE"}, "error event emitted"), knowledge_down=True)
run("At most five citations per answer", "BR-AST-002",
    {"question": "How to control late blight in tomato?"},
    lambda o: (o["outcome"] == "ANSWERED" and len(o["citations"]) <= MAX_CIT, f"{len(o['citations'])} distinct citations"), llm_mode="many")

json.dump(results, open(os.path.join(os.path.dirname(__file__), "..", "assistant_results.json"), "w"), indent=1, ensure_ascii=False)
print(sum(r["ok"] for r in results), "of", len(results), "pass")
sys.exit(0 if all(r["ok"] for r in results) else 1)
