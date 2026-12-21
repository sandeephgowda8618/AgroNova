"""AGN-DOC-23: generate the test-case catalogue from AGN-DOC-02/04 and traceability.json, execute boundary cases
against the prototype implementations, and check the defect workflow. Writes test_cases.json, test_cases.csv,
qa_results.json, executed_cases.json and the GitHub issue forms."""
import csv, json, os, re, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE); sys.path.insert(0, ROOT)
import numpy as np, yaml
import doc04_rules as RULES

results = []
def rec(name, ref, ok, detail):
    results.append(dict(test=name, ref=ref, ok=bool(ok), detail=detail)); print(("PASS " if ok else "FAIL ") + name, "—", detail, flush=True)

prd = open(os.path.join(ROOT, "doc02_prd.py")).read()
FR = re.findall(r'\["(FR-[A-Z]+-\d{3})", "((?:[^"\\]|\\.)*)", "([MSC])", "((?:[^"\\]|\\.)*)"\]', prd)
NFR = re.findall(r'\["(NFR-[A-Z]+-[A-Z]+-\d{3})", "((?:[^"\\]|\\.)*)", "((?:[^"\\]|\\.)*)"\]', prd)
TRACE = json.load(open(os.path.join(ROOT, "traceability.json")))["trace"]
clean = lambda s: s.encode().decode("unicode_escape").encode("latin-1", "ignore").decode("utf-8", "ignore") if "\\u" in s else s
PRIO = {"M": "P1", "S": "P2", "C": "P3"}

cases, seq = [], {}
def tc(mod, **kw):
    seq[mod] = seq.get(mod, 0) + 1
    c = {"id": f"TC-{mod}-{seq[mod]:03d}", **kw}; cases.append(c); return c

# functional requirements: one acceptance case each
for fid, text, pr, acc in FR:
    mod = fid.split("-")[1]
    tc(mod, item=fid, kind="Acceptance", title=clean(text)[:140], suite=", ".join(TRACE[fid]["suites"]), priority=PRIO[pr],
       given="Signed in with a role allowed for this function; seeded data", when=clean(text)[:200], then=clean(acc), use_cases=", ".join(TRACE[fid]["use_cases"]))

# business rules: boundary cases from numeric parameters, else one rule case
NUM = re.compile(r"(\d+(?:[.,]\d+)?)")
for r in RULES.R:
    bid, typ, text, params, _why, svc, traces, err = r
    mod = bid.split("-")[1]; made = 0
    code = err[0] if err and err[0] else "—"
    for key, val in params:
        m = NUM.search(str(val))
        if not m or key.endswith(("retention", "unique")): continue
        v = float(m.group(1).replace(",", "")); unit = str(val)[m.end():].strip()
        is_min = key.split(".")[-1].startswith("min_")          # minimums; everything else is a limit not to exceed
        step = 0.01 if v < 1 else 1
        below = round(v - step, 2) if v < 1 else int(v - step)
        at = round(v, 2) if v < 1 else int(v)
        lim = f"{key} = {val}"
        u = f" {unit}" if unit else ""
        short = key.split(".", 1)[1]
        if is_min:
            tc(mod, item=bid, kind="Boundary (below)", title=f"{bid} {short}: {below}{u} is refused (minimum {at}{u})", suite="TS-01, TS-02", priority="P1",
               given=f"Rule parameter {lim}", when=f"Input or score of {below} {unit}".strip(), then=f"Refused or falls back as the rule states (error {code})", use_cases="")
            tc(mod, item=bid, kind="Boundary (at)", title=f"{bid} {short}: exactly {at}{u} is accepted", suite="TS-01, TS-02", priority="P1",
               given=f"Rule parameter {lim}", when=f"Input or score of {at} {unit}".strip(), then="Accepted", use_cases="")
        else:
            tc(mod, item=bid, kind="Boundary (at)", title=f"{bid} {short}: exactly {at}{u} is still allowed", suite="TS-01, TS-02", priority="P1",
               given=f"Rule parameter {lim}", when=f"The {at}th occurrence or a value of {at} {unit}".strip(), then="Allowed", use_cases="")
            tc(mod, item=bid, kind="Boundary (over)", title=f"{bid} {short}: {at + step:g}{u} exceeds the limit", suite="TS-01, TS-02", priority="P1",
               given=f"Rule parameter {lim}", when=f"One more occurrence or a value of {at + step:g} {unit}".strip(), then=f"Refused, limited or expired as the rule states (error {code})", use_cases="")
        made += 2
    if not made:
        tc(mod, item=bid, kind="Rule", title=f"{bid} is enforced", suite="TS-01, TS-02", priority="P1",
           given="Data that triggers the rule", when=clean(text)[:200], then=f"Behaviour as stated (error {code})", use_cases="")

# non-functional requirements: one measurement case each
for nid, req, target in NFR:
    mod = nid.split("-")[1]
    tc(mod, item=nid, kind="Measurement", title=clean(req)[:140], suite=", ".join(TRACE[nid]["suites"]), priority="P1" if "PERF" in nid or "SEC" in nid or "REL" in nid else "P2",
       given="Environment and data of AGN-DOC-22 for this suite", when=f"Measure: {clean(req)}", then=f"Pass if {clean(target)}", use_cases="")

items = {c["item"] for c in cases}
expected = {f[0] for f in FR} | {n[0] for n in NFR} | {r[0] for r in RULES.R}
by_kind = {}
for c in cases: by_kind[c["kind"]] = by_kind.get(c["kind"], 0) + 1
json.dump(cases, open(os.path.join(ROOT, "test_cases.json"), "w"), indent=0, ensure_ascii=False)
with open(os.path.join(ROOT, "test_cases.csv"), "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=["id", "item", "kind", "title", "priority", "suite", "use_cases", "given", "when", "then"]); w.writeheader(); w.writerows(cases)
dup = len(cases) - len({c["id"] for c in cases})
rec("Test-case catalogue generated: every requirement and rule has at least one case", "AGN-DOC-22 §5",
    items == expected and not dup and len(FR) == 92 and len(NFR) == 54,
    f"{len(cases)} cases for {len(expected)} items; " + ", ".join(f"{k} {v}" for k, v in sorted(by_kind.items())))

# ---------- execute boundary cases against the prototypes ----------
import disease_pipeline as D, voice_pipeline as V, forecast_pipeline as F, assistant_graph as AG
import pandas as pd, cv2
ex = []
def run(bid, title, fn, expect):
    try: got = fn()
    except Exception as e: got = f"{type(e).__name__}: {e}"
    ex.append({"rule": bid, "case": title, "expected": expect, "actual": got, "pass": got == expect})

# BR-DIS-002 size boundary
img = lambda w, h: cv2.add(np.full((h, w, 3), (40, 150, 50), np.uint8), np.random.default_rng(0).integers(0, 120, (h, w, 3), dtype=np.uint8))
run("BR-DIS-002", "223 px side", lambda: D.quality(img(300, 223))[1], ["TOO_SMALL"])
run("BR-DIS-002", "224 px side", lambda: D.quality(img(300, 224))[1], [])
run("BR-DIS-002", "brightness 39", lambda: D.quality(np.full((300, 300, 3), 39, np.uint8))[1], ["TOO_DARK"])
run("BR-DIS-002", "brightness 40, textured", lambda: D.quality(np.clip(img(300, 300).astype(int) - (img(300, 300).mean() - 40), 0, 255).astype(np.uint8))[1][:1] != ["TOO_DARK"], True)
# BR-DIS-003 thresholds
def probs(t1, t2):
    p = np.zeros(22); p[D.LABELS.index("TOMATO__LATE_BLIGHT")] = t1; p[D.LABELS.index("TOMATO__EARLY_BLIGHT")] = t2
    p[p == 0] = (1 - t1 - t2) / 20; return p
run("BR-DIS-003", "top-1 0.59, margin 0.30", lambda: D.decide(probs(0.59, 0.29))[0], "UNSURE")
run("BR-DIS-003", "top-1 0.60, margin 0.15", lambda: D.decide(probs(0.60, 0.45))[0], "DIAGNOSED")
run("BR-DIS-003", "top-1 0.70, margin 0.14", lambda: D.decide(probs(0.70, 0.56))[0], "UNSURE")
run("BR-DIS-003", "leaf score 0.49", lambda: D.decide(probs(0.9, 0.05), leaf_score=0.49)[0], "REJECTED")
# BR-VOX-001 duration (real ffmpeg)
def audio(sec):
    p = tempfile.mktemp(suffix=".webm")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=f=220:d={sec},volume=0.3,apulsator=hz=3", "-c:a", "libopus", "-b:a", "16k", p], check=True)
    return p
def intake(sec):
    try: V.intake(audio(sec)); return "accepted"
    except V.AudioInvalid as e: return e.reason
run("BR-VOX-001", "60.0 s audio", lambda: intake(60), "accepted")
run("BR-VOX-001", "61 s audio", lambda: intake(61), "too_long")
run("BR-VOX-002", "confidence 0.69", lambda: V.needs_confirmation(0.69), True)
run("BR-VOX-002", "confidence 0.70", lambda: V.needs_confirmation(0.70), False)
run("BR-VOX-003", "detection 0.79, hint absent", lambda: V.choose_language({"kn": 0.79, "te": 0.21}, "xx", "hi")[2], "preferred_fallback")
run("BR-VOX-003", "detection 0.80", lambda: V.choose_language({"kn": 0.80, "te": 0.20}, "xx", "hi")[2], "detected")
# BR-MKT-001 outlier band
def band(ratio):
    days = pd.date_range("2026-10-01", periods=31, freq="D")
    rows = [dict(trade_date=d, market="M", commodity="C", variety="V", grade="FAQ", min=900.0, max=1100.0, modal=1000.0, arrivals_t=10.0) for d in days[:30]]
    m = 1000.0 * ratio; rows.append(dict(trade_date=days[30], market="M", commodity="C", variety="V", grade="FAQ", min=m * 0.9, max=m * 1.1, modal=m, arrivals_t=10.0))
    v, q = F.validate(pd.DataFrame(rows)); return q["check"].tolist()
run("BR-MKT-001", "modal 0.19 × 30-day median", lambda: band(0.19), ["OUTLIER_LOW"])
run("BR-MKT-001", "modal 0.20 × median", lambda: band(0.20), [])
run("BR-MKT-001", "modal 5.0 × median", lambda: band(5.0), [])
run("BR-MKT-001", "modal 5.01 × median", lambda: band(5.01), ["OUTLIER_HIGH"])
# BR-MKT-006 intermittency
def inter(zeros):
    a = np.full(104, 50.0); a[:zeros] = 0; return F.classify_intermittent(pd.Series(a))[0]
run("BR-MKT-006", "31 of 104 weeks zero (29.8%)", lambda: inter(31), False)
run("BR-MKT-006", "32 of 104 weeks zero (30.8%)", lambda: inter(32), True)
# BR-MKT-007 drift
run("BR-MKT-007", "4-week MAPE 1.50 × backtest", lambda: F.drift(np.array([100.0] * 4), np.array([115.0] * 4), 0.10)[0], False)
run("BR-MKT-007", "4-week MAPE 1.51 × backtest", lambda: F.drift(np.array([100.0] * 4), np.array([115.1] * 4), 0.10)[0], True)
# BR-AST-001 relevance gate through the real graph
class _Sp:
    def translate(self, t, s, g): return t
class _Kn:
    def __init__(self, s): self.s = s
    def search(self, *a): return [{"title": "T", "publisher": "P", "text": "late blight tomato spray", "rerank": self.s}]
    def support(self, a, b): return 1.0
class _Ll:
    def rewrite(self, q, h): return q
    def answer(self, q, p, strict=False): return ["Spray at first symptoms [1]."]
class _Mk:
    def latest(self, q): return {}
def ast(score):
    g = AG.build(AG.Services(_Sp(), _Kn(score), _Ll(), _Mk(), []))
    return g.invoke(dict(question="how to control late blight", language="EN", input_mode="TEXT", history=[], profile={}))["outcome"]
run("BR-AST-001", "best rerank 0.34", lambda: ast(0.34), "FALLBACK_LOW_RELEVANCE")
run("BR-AST-001", "best rerank 0.35", lambda: ast(0.35), "ANSWERED")
json.dump(ex, open(os.path.join(ROOT, "executed_cases.json"), "w"), indent=1, default=str)
fails = [e for e in ex if not e["pass"]]
rec("Boundary cases executed against the prototype implementations", "TS-01",
    not fails, f"{len(ex)} cases over {len({e['rule'] for e in ex})} rules, {len(ex) - len(fails)} pass" + (f"; failing: {[(e['rule'], e['case'], e['actual']) for e in fails]}" if fails else ""))

# ---------- defect workflow ----------
STATES = ["NEW", "TRIAGED", "IN_PROGRESS", "IN_REVIEW", "FIXED", "VERIFIED", "CLOSED", "REOPENED", "DEFERRED", "DUPLICATE", "WONT_FIX", "CANNOT_REPRODUCE"]
T = {"NEW": {"TRIAGED", "DUPLICATE", "CANNOT_REPRODUCE"}, "TRIAGED": {"IN_PROGRESS", "DEFERRED", "WONT_FIX", "DUPLICATE"},
     "IN_PROGRESS": {"IN_REVIEW", "TRIAGED"}, "IN_REVIEW": {"FIXED", "IN_PROGRESS"}, "FIXED": {"VERIFIED", "REOPENED"},
     "VERIFIED": {"CLOSED"}, "REOPENED": {"IN_PROGRESS"}, "DEFERRED": {"TRIAGED"}, "CLOSED": {"REOPENED"},
     "DUPLICATE": set(), "WONT_FIX": {"REOPENED"}, "CANNOT_REPRODUCE": {"REOPENED"}}
SLA_H = {"S1": (4, 48), "S2": (24, 120), "S3": (72, None), "S4": (168, None)}     # (triage hours, fix hours)
def move(d, to, who):
    if to not in T[d["state"]]: raise ValueError(f"{d['state']} → {to} not allowed")
    if to == "FIXED" and not d.get("regression_test"): raise ValueError("FIXED needs a linked regression test")
    if to == "VERIFIED" and who == d.get("fixed_by"): raise ValueError("verifier must differ from the fixer")
    if to == "CLOSED" and d["severity"] in ("S1", "S2") and not d.get("root_cause"): raise ValueError("S1/S2 need a root cause before closing")
    d["state"] = to; d.setdefault("history", []).append(to)
d = {"id": "DEF-0042", "severity": "S2", "state": "NEW", "fixed_by": "dev-a"}
errs = []
for to, who in [("TRIAGED", "qa"), ("IN_PROGRESS", "dev-a"), ("IN_REVIEW", "dev-a")]: move(d, to, who)
for to, who in [("FIXED", "dev-a")]:
    try: move(d, to, who)
    except ValueError as e: errs.append(str(e))
d["regression_test"] = "TC-MKT-031"; move(d, "FIXED", "dev-a")
try: move(d, "VERIFIED", "dev-a")
except ValueError as e: errs.append(str(e))
move(d, "VERIFIED", "qa")
try: move(d, "CLOSED", "qa")
except ValueError as e: errs.append(str(e))
d["root_cause"] = "Outlier band compared with the median including the new value"; move(d, "CLOSED", "qa")
try: move({"state": "NEW", "severity": "S3"}, "FIXED", "x")
except ValueError as e: errs.append(str(e))
def release_gate(defects):
    blocking = [x for x in defects if x["severity"] in ("S1", "S2") and x["state"] not in ("CLOSED", "VERIFIED", "DUPLICATE", "WONT_FIX", "CANNOT_REPRODUCE")]
    s3_open = [x for x in defects if x["severity"] == "S3" and x["state"] not in ("CLOSED", "VERIFIED", "DEFERRED", "DUPLICATE", "WONT_FIX", "CANNOT_REPRODUCE")]
    return (not blocking and len(s3_open) <= 5), len(blocking), len(s3_open)
g_ok = release_gate([{"severity": "S2", "state": "CLOSED"}, {"severity": "S3", "state": "IN_PROGRESS"}, {"severity": "S4", "state": "NEW"}])
g_bad = release_gate([{"severity": "S1", "state": "FIXED"}, {"severity": "S3", "state": "NEW"}])
rec("Defect lifecycle enforces its rules; release gate blocks on open S1 or S2", "AGN-DOC-23 §8–§10",
    d["state"] == "CLOSED" and len(errs) == 4 and g_ok[0] and not g_bad[0],
    f"lifecycle {' → '.join(['NEW'] + d['history'])}; refused: {len(errs)} invalid moves (no regression test, self-verification, S2 without root cause, NEW → FIXED); gate: clean set passes, a FIXED-but-unverified S1 blocks")

# ---------- GitHub issue forms ----------
forms = os.path.join(HERE, "issue_forms"); os.makedirs(forms, exist_ok=True)
SVCS = ["identity", "profile", "assistant", "knowledge", "llm-inference", "speech-language", "disease", "market-data", "forecasting", "community", "dealer", "messaging", "notification", "media", "gateway", "frontend"]
bug = {"name": "Bug report", "description": "Something does not work as specified", "title": "[Bug] ", "labels": ["type:bug", "status:new"],
       "body": [
        {"type": "dropdown", "id": "severity", "attributes": {"label": "Severity", "options": ["S1 Critical", "S2 Major", "S3 Moderate", "S4 Minor"]}, "validations": {"required": True}},
        {"type": "dropdown", "id": "component", "attributes": {"label": "Component", "options": SVCS}, "validations": {"required": True}},
        {"type": "input", "id": "requirement", "attributes": {"label": "Requirement, rule or test case", "placeholder": "FR-MKT-003, BR-MKT-001, TC-MKT-031"}},
        {"type": "input", "id": "version", "attributes": {"label": "Version", "placeholder": "market-data-service 1.3.0 or platform 2027.01.0"}, "validations": {"required": True}},
        {"type": "dropdown", "id": "language", "attributes": {"label": "UI language", "options": ["English", "Hindi", "Kannada", "Telugu", "Tamil", "Not relevant"]}},
        {"type": "textarea", "id": "steps", "attributes": {"label": "Steps to reproduce"}, "validations": {"required": True}},
        {"type": "textarea", "id": "expected", "attributes": {"label": "Expected"}, "validations": {"required": True}},
        {"type": "textarea", "id": "actual", "attributes": {"label": "Actual, with X-Request-ID"}, "validations": {"required": True}},
        {"type": "checkboxes", "id": "privacy", "attributes": {"label": "Privacy", "options": [{"label": "I removed personal data (phone numbers, e-mails, photos of people) from this report", "required": True}]}}]}
model = {"name": "Model quality issue", "description": "Wrong diagnosis, ungrounded answer, bad translation or transcription, poor forecast", "title": "[Model] ", "labels": ["type:model-quality", "status:new"],
         "body": [
          {"type": "dropdown", "id": "model", "attributes": {"label": "Model", "options": ["MDL-01 assistant LLM", "MDL-02/03 retrieval", "MDL-04/04E speech-to-text", "MDL-05 translation", "MDL-06 text-to-speech", "MDL-07/08 disease", "MDL-09 forecasting"]}, "validations": {"required": True}},
          {"type": "input", "id": "model_version", "attributes": {"label": "Model version"}, "validations": {"required": True}},
          {"type": "dropdown", "id": "category", "attributes": {"label": "Category", "options": ["Wrong result", "Unsupported or uncited claim", "Unsafe advice", "Wrong language", "Glossary term wrong", "Too slow", "Other"]}},
          {"type": "textarea", "id": "input", "attributes": {"label": "Input (question, image id, audio id or series)"}, "validations": {"required": True}},
          {"type": "textarea", "id": "output", "attributes": {"label": "Output and what it should have been"}, "validations": {"required": True}},
          {"type": "checkboxes", "id": "golden", "attributes": {"label": "Evaluation", "options": [{"label": "Add this example to the golden set once confirmed"}]}}]}
open(os.path.join(forms, "bug.yml"), "w").write(yaml.safe_dump(bug, sort_keys=False, allow_unicode=True))
open(os.path.join(forms, "model-quality.yml"), "w").write(yaml.safe_dump(model, sort_keys=False, allow_unicode=True))
def form_ok(f):
    d = yaml.safe_load(open(f)); ids = [b["id"] for b in d["body"] if "id" in b]
    return {"name", "description", "body"} <= set(d) and len(ids) == len(set(ids)) and all(b["type"] in ("dropdown", "input", "textarea", "checkboxes", "markdown") for b in d["body"])
rec("GitHub issue forms for bugs and model-quality issues are well-formed", "AGN-DOC-23 §7",
    all(form_ok(os.path.join(forms, f)) for f in os.listdir(forms)), f"{len(os.listdir(forms))} forms; required severity, component, version and privacy confirmation")

json.dump(results, open(os.path.join(ROOT, "qa_results.json"), "w"), indent=1)
print(sum(r["ok"] for r in results), "of", len(results), "pass")
sys.exit(0 if all(r["ok"] for r in results) else 1)
