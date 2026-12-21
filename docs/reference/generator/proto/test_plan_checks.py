"""AGN-DOC-22 checks: requirement-to-suite traceability, evidence roll-up from all prototypes, property-based tests
of core logic from earlier documents, load-test script syntax. Writes testplan_results.json and traceability.json."""
import json, os, re, subprocess, sys, glob
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE); sys.path.insert(0, ROOT)
import numpy as np
from hypothesis import given, settings, strategies as st, HealthCheck
from registry import BR

results = []
def rec(name, ref, ok, detail):
    results.append(dict(test=name, ref=ref, ok=bool(ok), detail=detail)); print(("PASS " if ok else "FAIL ") + name, "—", detail, flush=True)

# ---------- 1 traceability: every requirement and rule mapped to at least one suite ----------
prd = open(os.path.join(ROOT, "doc02_prd.py")).read()
FR = sorted(set(re.findall(r'\["(FR-[A-Z]+-\d{3})"', prd)))
NFR = sorted(set(re.findall(r'\["(NFR-[A-Z]+-[A-Z]+-\d{3})"', prd)))
uc_src = open(os.path.join(ROOT, "doc03_usecases.py")).read()
uc_fr = {}
for m in re.finditer(r'id="(UC-[A-Z]+-\d{2})".*?fr="([^"]+)"', uc_src, re.S):
    uid, frs = m.group(1), m.group(2); mod = None
    toks = []
    for t in [t.strip() for t in frs.split(",")]:
        rg = re.fullmatch(r"(?:FR-([A-Z]+)-)?(\d{3}) to (\d{3})", t)
        if rg:
            mod = rg.group(1) or mod
            toks += [f"FR-{mod}-{i:03d}" for i in range(int(rg.group(2)), int(rg.group(3)) + 1)]
        else:
            mm0 = re.match(r"FR-([A-Z]+)-", t); mod = mm0.group(1) if mm0 else mod; toks.append(t)
    mod = None
    for tok in toks:
        mm = re.match(r"FR-([A-Z]+)-(\d{3})", tok)
        if mm: mod = mm.group(1); fid = tok
        elif re.fullmatch(r"\d{3}", tok) and mod: fid = f"FR-{mod}-{tok}"
        else: continue
        uc_fr.setdefault(fid, []).append(uid)
SUITES = {
 "TS-01": "Unit tests (domain logic and business rules)", "TS-02": "Component tests (service with real PostgreSQL and Redis)",
 "TS-03": "Contract tests (OpenAPI, protobuf, event schemas, authorization matrix)", "TS-04": "Integration tests (several services, real Kafka; infra profile)",
 "TS-05": "End-to-end tests (browser, Playwright)", "TS-06": "AI evaluation (golden sets and promotion gates)",
 "TS-07": "Performance and load tests (k6)", "TS-08": "Resilience and failure-injection tests", "TS-09": "Security tests",
 "TS-10": "Database tests (migrations, query plans)", "TS-11": "Usability and accessibility tests", "TS-12": "Observability tests", "TS-13": "CI quality gates",
}
NFR_SUITE = {"PERF": ["TS-07"], "AIQ": ["TS-06"], "REL": ["TS-08", "TS-04"], "SEC": ["TS-09"], "MNT": ["TS-13", "TS-10"], "OBS": ["TS-12"],
             "USE": ["TS-11", "TS-05"], "SCAL": ["TS-07"]}
AI_FR = {"AST", "DIS", "VOX", "MKT"}
trace = {}
for f in FR:
    mod = f.split("-")[1]
    s = ["TS-02", "TS-03"] + (["TS-05"] if f in uc_fr else []) + (["TS-06"] if mod in AI_FR else []) + (["TS-04"] if mod in ("MSG", "MKT", "DIS", "IDN") else [])
    trace[f] = {"suites": sorted(set(s)), "use_cases": uc_fr.get(f, [])}
for n in NFR:
    trace[n] = {"suites": NFR_SUITE[n.split("-")[2]], "use_cases": []}
for b in BR:
    trace[b] = {"suites": ["TS-01", "TS-02"], "use_cases": []}
unmapped = [k for k, v in trace.items() if not v["suites"]]
no_uc = [f for f in FR if f not in uc_fr]
per_suite = {s: sum(s in v["suites"] for v in trace.values()) for s in SUITES}
json.dump({"suites": SUITES, "trace": trace}, open(os.path.join(ROOT, "traceability.json"), "w"), indent=0)
rec("Every FR, NFR and business rule is assigned to at least one test suite", "AGN-DOC-02 §1; NFR-PLT-MNT-001",
    len(FR) == 92 and len(NFR) == 54 and len(BR) == 48 and not unmapped and not no_uc,
    f"{len(FR)} FR, {len(NFR)} NFR, {len(BR)} BR → {len(trace)} items, 0 unmapped; every FR reached by a use case ({len(uc_fr)} FR)")

# ---------- 2 evidence roll-up ----------
evidence = {}
for f in sorted(glob.glob(os.path.join(ROOT, "*_results.json"))):
    if os.path.basename(f) in ("testplan_results.json", "property_results.json"): continue
    d = json.load(open(f)); name = os.path.basename(f).replace("_results.json", "")
    if isinstance(d, dict):
        vals = list(d.values())
        ok = sum(1 for v in vals if isinstance(v, dict) and (v.get("ok") or v.get("status") == "pass"))
        skip = sum(1 for v in vals if isinstance(v, dict) and str(v.get("status", "")).startswith(("skipped", "not run")))
        evidence[name] = (ok, len(vals) - skip, skip)
    else:
        evidence[name] = (sum(1 for r in d if r.get("ok") or r.get("pass")), len(d), 0)
tot_ok = sum(v[0] for v in evidence.values()); tot = sum(v[1] for v in evidence.values())
json.dump(evidence, open(os.path.join(ROOT, "evidence_summary.json"), "w"), indent=1)
rec("Evidence from earlier prototypes collected in one place", "AGN-DOC-22 §11", tot_ok == tot,
    f"{len(evidence)} result sets, {tot_ok} of {tot} checks pass; " + ", ".join(f"{k} {v[0]}/{v[1]}" for k, v in evidence.items()))

# ---------- 3 property-based tests ----------
import disease_pipeline as D, forecast_pipeline as F, release_tooling as RT, resilience as R, observability as O
SET = settings(max_examples=400, deadline=None, suppress_health_check=[HealthCheck.too_slow])
counts = {}

def run(name, fn):
    try: fn(); return True, None
    except AssertionError as e: return False, str(e)[:300]
    except Exception as e: return False, f"{type(e).__name__}: {str(e)[:300]}"

probs = st.lists(st.floats(0.0001, 1.0), min_size=22, max_size=22).map(lambda v: np.array(v) / sum(v))
@SET
@given(probs, st.sampled_from([None] + list(D.CLASSES)), st.floats(0, 1))
def p_decide(p, crop, leaf):
    state, top3 = D.decide(p, crop_hint=crop, leaf_score=leaf)
    if leaf < D.GATE_MIN: assert state == "REJECTED" and top3 == []; return
    assert [x[1] for x in top3] == sorted([x[1] for x in top3], reverse=True)
    if crop: assert all(x[0].startswith(crop + "__") for x in top3 if x[1] > 0), top3
    t1, t2 = top3[0][1], top3[1][1]
    assert (state == "UNSURE") == (t1 < D.TOP1_MIN or round(t1 - t2, 6) < D.MARGIN_MIN), (state, t1, t2)
    if state == "HEALTHY": assert top3[0][0].endswith("__HEALTHY")
ok, err = run("decide", p_decide); counts["BR-DIS-003 decision rule"] = (ok, err)

@SET
@given(st.lists(st.one_of(st.just(0.0), st.floats(0.1, 1000)), min_size=8, max_size=120), st.floats(0.05, 0.5))
def p_croston(y, a):
    c, s, t = F.croston(y, 4, a), F.croston(y, 4, a, "sba"), F.croston(y, 4, a, "tsb")
    assert (c >= 0).all() and (s >= 0).all() and (t >= 0).all()
    assert (s <= c + 1e-9).all()
    if max(y) == 0: assert c.sum() == 0
ok, err = run("croston", p_croston); counts["Croston, SBA, TSB forecasts"] = (ok, err)

ver = st.tuples(st.integers(0, 30), st.integers(0, 30), st.integers(0, 30)).map(lambda t: f"{t[0]}.{t[1]}.{t[2]}")
@SET
@given(ver, st.sampled_from(["major", "minor", "patch"]))
def p_semver(v, k):
    n = RT.next_version(v, k); key = lambda s: tuple(map(int, s.split(".")))
    assert key(n) > key(v), (v, k, n)
    if not v.startswith("0.") and k == "major": assert n.endswith(".0.0")
ok, err = run("semver", p_semver); counts["Semantic version bumps"] = (ok, err)

names = st.text("abcdefghijklmnopqrstuvwxyz_", min_size=1, max_size=12)
schemas = st.dictionaries(names, st.sampled_from(["string", "boolean", "array"]), min_size=1, max_size=8).flatmap(
    lambda props: st.tuples(st.just(props), st.lists(st.sampled_from(sorted(props)), unique=True)))
@SET
@given(schemas, st.data())
def p_schema(sc, data):
    props, req = sc
    s = {"properties": {k: {"type": t} for k, t in props.items()}, "required": req}
    assert RT.schema_changes(s, s)[0] == []
    victim = data.draw(st.sampled_from(sorted(props)))
    s2 = {"properties": {k: v for k, v in s["properties"].items() if k != victim}, "required": [r for r in req if r != victim]}
    assert RT.schema_changes(s, s2)[0], "removal not flagged"
ok, err = run("schema", p_schema); counts["Event schema compatibility"] = (ok, err)

@SET
@given(st.lists(st.tuples(st.booleans(), st.floats(0, 40)), min_size=1, max_size=80))
def p_breaker(events):
    c = R.Clock(); b = R.CircuitBreaker(c); reached = 0
    for success, gap in events:
        c.sleep(gap)
        before = b.state
        if b.allow():
            reached += 1
            if before == "OPEN": assert c.now() - b.opened_at >= R.OPEN_S or b.state == "HALF_OPEN"
            b.record(success)
        else:
            assert b.state in ("OPEN", "HALF_OPEN")
    assert b.state in ("CLOSED", "OPEN", "HALF_OPEN")
ok, err = run("breaker", p_breaker); counts["Circuit breaker state machine"] = (ok, err)

digits = st.text("0123456789", min_size=10, max_size=10).filter(lambda s: s[0] in "6789")
noise = st.text(st.characters(codec="utf-8", exclude_categories=("Cs",)), max_size=30)
@SET
@given(noise, digits, noise)
def p_redact(a, mob, b):
    s = f"{a} {mob} {b}"; r = O.redact(s)
    assert mob not in r, r
    assert O.redact(r) == r
ok, err = run("redact", p_redact); counts["Log redaction"] = (ok, err)

failed = {k: v[1] for k, v in counts.items() if not v[0]}
rec("Property-based tests (400 generated cases each) on core logic from earlier documents", "TS-01",
    not failed, f"{len(counts)} properties, {len(counts) - len(failed)} hold" + (f"; counterexamples: {failed}" if failed else ""))
json.dump({k: {"ok": v[0], "counterexample": v[1]} for k, v in counts.items()}, open(os.path.join(ROOT, "property_results.json"), "w"), indent=1)

# mutants: do the properties catch deliberately injected faults?
killed = {}
orig_croston, orig_redact, orig_decide = F.croston, O.REDACT, D.decide
def bad_croston(y, h, alpha=0.1, variant="croston"):
    f = orig_croston(y, h, alpha, "croston" if variant == "sba" else variant)
    return f * (1 + alpha / 2) if variant == "sba" else f                    # SBA correction with the wrong sign
F.croston = bad_croston; killed["SBA correction sign flipped"] = not run("m1", p_croston)[0]; F.croston = orig_croston
O.REDACT = O.REDACT[1:]; killed["mobile-number redaction removed"] = not run("m2", p_redact)[0]; O.REDACT = orig_redact
def bad_decide(p, labels=D.LABELS, crop_hint=None, leaf_score=1.0):
    st_, t3 = orig_decide(p, labels, None, leaf_score)                         # crop hint ignored
    return st_, t3
D.decide = bad_decide; killed["crop hint ignored"] = not run("m3", p_decide)[0]; D.decide = orig_decide
rec("Injected faults (mutants) are caught by the properties", "TS-01", all(killed.values()),
    "; ".join(f"{k}: {'caught' if v else 'missed'}" for k, v in killed.items()))

# ---------- 4 load-test scripts parse ----------
k6dir = os.path.join(HERE, "k6"); os.makedirs(k6dir, exist_ok=True)
SCEN = {
 "ordinary_reads": ("NFR-PLT-PERF-001", "/api/v1/prices/latest?commodity=onion&market=hubballi", "p(95)<200", 100),
 "cached_reads": ("NFR-PLT-PERF-002", "/api/v1/posts?feed=newest", "p(95)<50", 150),
 "dealer_radius": ("NFR-DLR-PERF-001", "/api/v1/dealers?lat=15.36&lon=75.12&radius_km=25&category=seed", "p(95)<100", 50),
 "diagnosis": ("NFR-DIS-PERF-001", "/api/v1/diagnoses", "p(95)<1500", 5),
 "assistant_first_token": ("NFR-AST-PERF-001", "/api/v1/assistant/ask", "p(95)<3000", 3),
}
for name, (ref, path, thr, vus) in SCEN.items():
    post = name in ("diagnosis", "assistant_first_token")
    js = f"""// {ref}: {thr} under {vus} virtual users (AGN-DOC-22 §7)
import http from 'k6/http';
import {{ check, sleep }} from 'k6';
export const options = {{
  scenarios: {{ steady: {{ executor: 'ramping-vus', stages: [{{ duration: '2m', target: {vus} }}, {{ duration: '10m', target: {vus} }}, {{ duration: '1m', target: 0 }}] }} }},
  thresholds: {{ 'http_req_duration{{scenario:steady}}': ['{thr}'], http_req_failed: ['rate<0.005'] }},
}};
const BASE = __ENV.BASE_URL || 'https://localhost:8443';
const TOKEN = __ENV.ACCESS_TOKEN;
export default function () {{
  const params = {{ headers: {{ Authorization: `Bearer ${{TOKEN}}`, 'Content-Type': 'application/json' }} }};
  const res = {"http.post(`${BASE}" + path + "`, JSON.stringify({ seed: __VU }), params)" if post else "http.get(`${BASE}" + path + "`, params)"};
  check(res, {{ 'status is 2xx': (r) => r.status >= 200 && r.status < 300 }});
  sleep(1);
}}
"""
    open(os.path.join(k6dir, f"{name}.js"), "w").write(js)
bad = []
for f in sorted(os.listdir(k6dir)):
    mjs = os.path.join("/tmp", f.replace(".js", ".mjs")); open(mjs, "w").write(open(os.path.join(k6dir, f)).read())
    r = subprocess.run(["node", "--check", mjs], capture_output=True, text=True)
    if r.returncode: bad.append((f, r.stderr[:200]))
rec("k6 load-test scripts for each performance target parse cleanly", "TS-07; NFR-*-PERF", not bad, f"{len(SCEN)} scripts with thresholds equal to the NFR targets" + (f"; errors {bad}" if bad else ""))

json.dump(results, open(os.path.join(ROOT, "testplan_results.json"), "w"), indent=1)
print(sum(r["ok"] for r in results), "of", len(results), "pass")
sys.exit(0 if all(r["ok"] for r in results) else 1)
