"""Prototype of the assistant-service LangGraph workflow (AGN-DOC-14). Model services are stubs with the
AGN-DOC-06 gRPC shapes; the graph, routing, thresholds and checks are the design under test."""
import re
from typing import TypedDict, List, Optional
from langgraph.graph import StateGraph, END

REL_MIN = 0.35          # BR-AST-001 (initial)
SUPPORT_MIN = 0.50      # sentence-to-passage support score
MAX_CIT = 5             # BR-AST-002
REGEN_MAX = 1           # BR-AST-002
STT_MIN = 0.70          # BR-VOX-002
CONTEXT_TURNS = 10      # BR-AST-004


class ServiceUnavailable(Exception):
    pass


class S(TypedDict, total=False):
    question: str; language: str; input_mode: str; transcript_confidence: Optional[float]
    history: List[dict]; profile: dict
    query_en: str; route: str; tool_result: dict
    passages: List[dict]; best: float
    draft: List[str]; sentences: List[dict]; attempts: int
    answer: List[str]; citations: List[dict]
    outcome: str; events: List[dict]; calls: List[str]; error: str


class Services:
    """Injected clients: speech, knowledge, llm, market. Replaced by gRPC clients in the service."""
    def __init__(self, speech, knowledge, llm, market, safety_terms):
        self.speech, self.knowledge, self.llm, self.market, self.safety_terms = speech, knowledge, llm, market, safety_terms


def build(svc: Services):
    g = StateGraph(S)

    def ev(state, type_, **data):
        state.setdefault("events", []).append({"event": type_, **data})

    def call(state, name):
        state.setdefault("calls", []).append(name)

    # 1 input guard and transcript confirmation (BR-VOX-002)
    def guard(state: S):
        ev(state, "meta", language=state["language"], needs_confirmation=False)
        if state.get("input_mode") == "VOICE" and (state.get("transcript_confidence") or 1) < STT_MIN:
            state["events"][-1]["needs_confirmation"] = True
            state["outcome"] = "NEEDS_CONFIRMATION"
        return state

    # 2 translate the question to English for lexical search and the prompt
    def translate_in(state: S):
        if state["language"] != "EN":
            call(state, "speech.Translate(in)")
            state["query_en"] = svc.speech.translate(state["question"], state["language"], "EN")
        else:
            state["query_en"] = state["question"]
        return state

    # 3 resolve follow-ups from the last turns (BR-AST-004)
    def rewrite(state: S):
        hist = state.get("history", [])[-CONTEXT_TURNS:]
        q = state["query_en"]
        if hist and (len(q.split()) <= 4 or re.search(r"\b(it|this|that|and for|what about)\b", q, re.I)):
            call(state, "llm.Generate(rewrite)")
            state["query_en"] = svc.llm.rewrite(q, hist)
        return state

    # 4 route: safety first, then tools, else knowledge (BR-AST-003, FR-AST-008)
    def route(state: S):
        q = state["query_en"].lower()
        if any(t in q for t in svc.safety_terms):
            state["route"] = "safety"
        elif re.search(r"\b(price|rate|mandi)\b", q):
            state["route"] = "tool_price"
        else:
            state["route"] = "knowledge"
        return state

    def safety(state: S):
        state["outcome"] = "FALLBACK_SAFETY"
        ev(state, "fallback", reason="safety", sources=[{"title": "Restricted and banned pesticides list", "publisher": "corpus safety document"}])
        return state

    def tool_price(state: S):
        call(state, "market.GetLatestPrice")
        r = svc.market.latest(state["query_en"])
        state["tool_result"] = r
        stale = " This price is older than two trading days." if r["stale"] else ""
        state["answer"] = [f"The modal price of {r['commodity']} in {r['market']} was Rs {r['modal']} per quintal on {r['trade_date']}.{stale}"]
        state["citations"] = [{"index": 1, "title": "AGMARKNET", "publisher": "market-data-service", "section": r["trade_date"]}]
        state["outcome"] = "ANSWERED"
        return state

    # 5 hybrid retrieval with rerank (Q-AST-007 + MDL-03)
    def retrieve(state: S):
        call(state, "knowledge.Search")
        try:
            ps = svc.knowledge.search(state["query_en"], state["question"], state.get("profile", {}))
        except ServiceUnavailable:
            state["outcome"] = "FAILED"; state["error"] = "PLT_SERVICE_UNAVAILABLE"
            ev(state, "error", code="PLT_SERVICE_UNAVAILABLE")
            return state
        state["best"] = max((p["rerank"] for p in ps), default=0.0)
        state["passages"] = [p for p in ps if p["rerank"] >= REL_MIN][:MAX_CIT]   # only relevant passages reach the LLM or the user
        return state

    def low_relevance(state: S):
        state["outcome"] = "FALLBACK_LOW_RELEVANCE"
        ev(state, "fallback", reason="low_relevance", action="ask_expert")
        return state

    # 6 grounded generation
    def generate(state: S):
        call(state, "llm.Generate")
        state["attempts"] = state.get("attempts", 0) + 1
        try:
            state["draft"] = svc.llm.answer(state["query_en"], state["passages"], strict=state["attempts"] > 1)
        except ServiceUnavailable:
            state["draft"] = None
        return state

    def llm_down(state: S):
        state["outcome"] = "FALLBACK_LLM_UNAVAILABLE"
        ev(state, "fallback", reason="llm_unavailable", sources=[{"title": p["title"], "publisher": p["publisher"]} for p in state["passages"]])
        return state

    # 7 citation verification (BR-AST-002)
    def verify(state: S):
        kept = []
        for s in state["draft"]:
            refs = [int(n) for n in re.findall(r"\[(\d+)\]", s)]
            ok = bool(refs) and all(1 <= r <= len(state["passages"]) for r in refs) and \
                 max(svc.knowledge.support(s, state["passages"][r - 1]["text"]) for r in refs) >= SUPPORT_MIN
            if ok: kept.append({"text": s, "refs": refs})
        state["sentences"] = kept
        return state

    # 8 translate the answer sentence by sentence, then emit
    def finish(state: S):
        out = []
        for s in state["sentences"]:
            t = s["text"]
            if state["language"] != "EN":
                call(state, "speech.Translate(out)")
                t = svc.speech.translate(t, "EN", state["language"])
            out.append(t)
            ev(state, "token", text=t)
            for r in s["refs"]:
                ev(state, "citation", index=r, title=state["passages"][r - 1]["title"])
        used = sorted({r for s in state["sentences"] for r in s["refs"]})
        state["answer"] = out
        state["citations"] = [{"index": r, "title": state["passages"][r - 1]["title"]} for r in used][:MAX_CIT]
        state["outcome"] = "ANSWERED"
        return state

    def done(state: S):
        if state.get("outcome") in ("ANSWERED",):
            if state.get("route") == "tool_price":
                ev(state, "token", text=state["answer"][0]); ev(state, "citation", **state["citations"][0])
            ev(state, "done", citations_count=len(state.get("citations", [])))
        return state

    for n, f in [("guard", guard), ("translate_in", translate_in), ("rewrite", rewrite), ("route", route), ("safety", safety),
                 ("tool_price", tool_price), ("retrieve", retrieve), ("low_relevance", low_relevance), ("generate", generate),
                 ("llm_down", llm_down), ("verify", verify), ("finish", finish), ("done", done)]:
        g.add_node(n, f)
    g.set_entry_point("guard")
    g.add_conditional_edges("guard", lambda s: "stop" if s.get("outcome") == "NEEDS_CONFIRMATION" else "go", {"stop": END, "go": "translate_in"})
    g.add_edge("translate_in", "rewrite"); g.add_edge("rewrite", "route")
    g.add_conditional_edges("route", lambda s: s["route"], {"safety": "safety", "tool_price": "tool_price", "knowledge": "retrieve"})
    g.add_edge("safety", "done"); g.add_edge("tool_price", "done")
    g.add_conditional_edges("retrieve", lambda s: "failed" if s.get("outcome") == "FAILED" else ("low" if s["best"] < REL_MIN else "ok"),
                            {"failed": END, "low": "low_relevance", "ok": "generate"})
    g.add_edge("low_relevance", "done")
    g.add_conditional_edges("generate", lambda s: "down" if s["draft"] is None else "ok", {"down": "llm_down", "ok": "verify"})
    g.add_edge("llm_down", "done")
    g.add_conditional_edges("verify", lambda s: "ok" if s["sentences"] else ("retry" if s["attempts"] <= REGEN_MAX else "give_up"),
                            {"ok": "finish", "retry": "generate", "give_up": "low_relevance"})
    g.add_edge("finish", "done"); g.add_edge("done", END)
    return g.compile()
