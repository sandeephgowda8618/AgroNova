"""Checks for AGN-DOC-19. Writes resilience_results.json, deadline_audit.json and alert_rules.yml."""
import json, os, re, sys, logging, io, random
import numpy as np
sys.path.insert(0, os.path.dirname(__file__))
import resilience as R, observability as O

HERE = os.path.dirname(__file__); ROOT = os.path.join(HERE, "..")
results = []
def rec(name, ref, ok, detail):
    results.append(dict(test=name, ref=ref, ok=bool(ok), detail=detail)); print(("PASS " if ok else "FAIL ") + name, "—", detail, flush=True)

def dep(clock, script):
    """Scripted dependency: each attempt pops an outcome ('ok', 'unavail', 'timeout', 'invalid') with latency."""
    calls = {"n": 0}
    def fn(timeout):
        calls["n"] += 1; kind, lat = script(calls["n"])
        if kind == "timeout" or lat > timeout: clock.sleep(timeout); raise R.DeadlineExceeded()
        clock.sleep(lat)
        if kind == "unavail": raise R.Unavailable()
        if kind == "invalid": raise R.InvalidArgument()
        return "value"
    return fn, calls

# 1 breaker opens after 5 consecutive failures; open calls never reach the dependency
c = R.Clock(); b = R.CircuitBreaker(c); fn, calls = dep(c, lambda n: ("unavail", 0.01))
for _ in range(12): R.call(fn, clock=c, deadline=R.Deadline(c, 5), attempt_timeout=1, retries=0, idempotent=True, breaker=b); c.sleep(0.1)
rec("Breaker opens after 5 consecutive failures; while open, calls fail fast", "NFR-PLT-REL-003; AGN-DOC-05 §6.1",
    b.state == "OPEN" and calls["n"] == 5, f"12 calls, {calls['n']} reached the dependency; state {b.state}")

# 2 opens on ≥ 50% failures over 20 calls without a 5-failure streak
c = R.Clock(); b = R.CircuitBreaker(c); fn, calls = dep(c, lambda n: ("unavail", 0.01) if n % 2 == 0 else ("ok", 0.01))
states = []
for _ in range(20): R.call(fn, clock=c, deadline=R.Deadline(c, 5), attempt_timeout=1, retries=0, idempotent=True, breaker=b); states.append(b.state)
rec("Breaker opens at 50% failures over a 20-call window", "AGN-DOC-05 §6.1", states[18] == "CLOSED" and states[19] == "OPEN", f"alternating success and failure: open at call {states.index('OPEN') + 1}")

# 3 half-open after 30 s: a good trial closes, a bad trial reopens
c = R.Clock(); b = R.CircuitBreaker(c); healthy = {"v": False}
fn, calls = dep(c, lambda n: ("ok", 0.01) if healthy["v"] else ("unavail", 0.01))
for _ in range(5): R.call(fn, clock=c, deadline=R.Deadline(c, 5), attempt_timeout=1, retries=0, idempotent=True, breaker=b)
c.sleep(29); early = R.call(fn, clock=c, deadline=R.Deadline(c, 5), attempt_timeout=1, retries=0, idempotent=True, breaker=b).error
c.sleep(1.1); R.call(fn, clock=c, deadline=R.Deadline(c, 5), attempt_timeout=1, retries=0, idempotent=True, breaker=b); reopened = b.state
c.sleep(30.1); healthy["v"] = True; r = R.call(fn, clock=c, deadline=R.Deadline(c, 5), attempt_timeout=1, retries=0, idempotent=True, breaker=b)
rec("Half-open after 30 s: one trial; failure reopens, success closes", "AGN-DOC-05 §6.1",
    early == "CIRCUIT_OPEN" and reopened == "OPEN" and b.state == "CLOSED" and r.value == "value", " → ".join(s for _, s in b.transitions))

# 4 retry policy
c = R.Clock(); fn, calls = dep(c, lambda n: ("unavail", 0.01) if n < 3 else ("ok", 0.01))
r1 = R.call(fn, clock=c, deadline=R.Deadline(c, 5), attempt_timeout=1, retries=2, idempotent=True)
c2 = R.Clock(); fn2, calls2 = dep(c2, lambda n: ("invalid", 0.01)); r2 = R.call(fn2, clock=c2, deadline=R.Deadline(c2, 5), attempt_timeout=1, retries=2, idempotent=True)
c3 = R.Clock(); fn3, calls3 = dep(c3, lambda n: ("unavail", 0.01)); r3 = R.call(fn3, clock=c3, deadline=R.Deadline(c3, 5), attempt_timeout=1, retries=2, idempotent=False)
rec("Retries only for UNAVAILABLE and DEADLINE_EXCEEDED on idempotent calls", "NFR-PLT-REL-002; AGN-DOC-05 §6.1",
    r1.value == "value" and r1.attempts == 3 and calls2["n"] == 1 and r2.plt_code == "PLT_VALIDATION_FAILED" and calls3["n"] == 1,
    f"transient: success on attempt {r1.attempts}; INVALID_ARGUMENT: {calls2['n']} attempt; non-idempotent (Generate): {calls3['n']} attempt")

# 5 deadline propagation keeps total time within the caller's budget
c = R.Clock(); fn, calls = dep(c, lambda n: ("timeout", 0))
r = R.call(fn, clock=c, deadline=R.Deadline(c, 1.5), attempt_timeout=1.5, retries=2, idempotent=True, fallback=lambda: "no guidance")
rec("Retries share the caller's deadline: total time never exceeds the request budget", "AGN-DOC-19 §4",
    r.elapsed <= 1.5 + 1e-9 and r.fallback and r.attempts == 1, f"disease → knowledge Search, 1.5 s budget, every attempt hangs: {r.attempts} attempt, {r.elapsed:.2f} s, fallback used ({r.plt_code})")

# 6 bulkhead
c = R.Clock(); bh = R.Bulkhead(4); held = [bh.acquire() for _ in range(4)]
fn, calls = dep(c, lambda n: ("ok", 0.01))
rej = [R.call(fn, clock=c, deadline=R.Deadline(c, 1), attempt_timeout=1, retries=0, idempotent=True, bulkhead=bh) for _ in range(6)]
[bh.release() for _ in held]
rec("Bulkhead: calls beyond the concurrency limit are refused at once", "AGN-DOC-19 §4", all(x.error == "BULKHEAD_FULL" for x in rej) and calls["n"] == 0,
    f"limit 4 in use, 6 more calls → 6 refused in 0 s with PLT_SERVICE_UNAVAILABLE")

# 7 retry storm: fixed backoff vs full jitter against a dependency that recovers
def storm(jitter, clients=300, seed=1):
    rng = random.Random(seed); down_until = 5.0; bucket = {}
    t_next = [rng.uniform(0, 0.2) for _ in range(clients)]; attempt = [0] * clients; done = [False] * clients
    while not all(done):
        i = min((k for k in range(clients) if not done[k]), key=lambda k: t_next[k]); t = t_next[i]
        bucket[int(t * 10)] = bucket.get(int(t * 10), 0) + 1
        if t >= down_until: done[i] = True; continue
        d = min(1.0, 0.1 * 2 ** attempt[i]); attempt[i] += 1
        t_next[i] = t + (rng.uniform(0, d) if jitter else d)
        if attempt[i] > 60: done[i] = True
    retries = [v for k, v in bucket.items() if 20 <= k < 50]         # retry waves once backoff reaches its cap, dependency still down
    return max(retries), max(v for k, v in bucket.items() if k >= 50)
p_fixed, a_fixed = storm(False); p_jit, a_jit = storm(True)
rec("Full jitter spreads retries: lower peak load on a recovering dependency", "NFR-PLT-REL-002", p_jit <= p_fixed * 0.55 and a_jit < a_fixed * 0.5,
    f"300 clients, dependency down 5 s: peak retries per 100 ms from 2 s on: {p_fixed} with fixed backoff vs {p_jit} with full jitter; at recovery {a_fixed} vs {a_jit}")

# 8 deadline audit of the AGN-DOC-05 call table
src = open(os.path.join(ROOT, "doc05_architecture.py")).read()
SYNC = eval(src[src.index("SYNC = [") + 7: src.index("]\n", src.index("SYNC = [")) + 1])
BUDGET = {"SVC-04": ("Assistant first token, NFR-AST-PERF-001", 3.0), "SVC-08": ("Diagnosis, NFR-DIS-PERF-001", 1.5),
          "SVC-11": ("AI-backed request deadline", 15.0), "SVC-12": ("Ordinary request deadline", 2.0), "SVC-02": ("Ordinary request deadline", 2.0)}
WORKER = {("SVC-10", "SVC-09"), ("SVC-13", "SVC-07"), ("SVC-05", "SVC-15")}
audit = []
for a, b_, rpc, dl, rt, fb in SYNC:
    first = float(re.findall(r"[\d.]+", dl)[0]) * (1 if "ms" not in dl.split("/")[0] else 0.001) if "ms" in dl else float(re.findall(r"[\d.]+", dl)[0])
    n_retry = int(re.findall(r"\d+", rt)[0]) if re.findall(r"\d+", rt) else 0
    naive = first * (n_retry + 1) + sum(min(R.BACKOFF_CAP, R.BACKOFF_BASE * 2 ** i) for i in range(n_retry))
    if (a, b_) in WORKER or (a == "SVC-13" and b_ == "SVC-07"):
        audit.append([a, b_, rpc, dl, rt, "Background worker", "—", f"{naive:.1f} s", "OK"]); continue
    if a == "SVC-13": label, bud = "Ordinary request deadline", 2.0
    elif "Generate" in rpc: label, bud = "Assistant answer, NFR-AST-PERF-002", 15.0
    elif "Transcribe" in rpc: label, bud = "Voice transcription, NFR-VOX-PERF-001", 10.0
    else: label, bud = BUDGET[a]
    c = R.Clock(); fn, calls = dep(c, lambda n: ("timeout", 0))
    rr = R.call(fn, clock=c, deadline=R.Deadline(c, bud), attempt_timeout=first, retries=n_retry, idempotent=n_retry > 0)
    audit.append([a, b_, rpc, dl, rt, label, f"{bud:g} s", f"{naive:.1f} s", "Exceeds without propagation" if naive > bud else "OK",
                  f"{rr.attempts} attempt(s), {rr.elapsed:.2f} s"])
over = [x for x in audit if x[8].startswith("Exceeds")]
bounded = all(float(x[9].split(", ")[1][:-2]) <= float(x[6][:-2]) + 1e-9 for x in audit if len(x) > 9)
json.dump(audit, open(os.path.join(ROOT, "deadline_audit.json"), "w"), indent=1)
rec("Call-table audit: naive retry worst cases vs request budgets; propagation bounds them all", "AGN-DOC-05 §6.1; AGN-DOC-19 §4",
    bounded and len(over) > 0, f"{len(over)} of {len(audit)} calls could exceed their caller's budget if retries ignored the deadline; with propagation all {len([x for x in audit if len(x) > 9])} user-facing calls stay within budget")

# 9 trace context across HTTP → gRPC → Kafka → consumer
from opentelemetry import trace, context
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
exp = InMemorySpanExporter(); tp = TracerProvider(); tp.add_span_processor(SimpleSpanProcessor(exp)); trace.set_tracer_provider(tp)
prop = TraceContextTextMapPropagator(); tr = trace.get_tracer("agronova")
with tr.start_as_current_span("HTTP POST /v1/diagnoses", kind=trace.SpanKind.SERVER):
    with tr.start_as_current_span("grpc media.GetObject", kind=trace.SpanKind.CLIENT):
        md = {}; prop.inject(md)                                   # gRPC metadata
    with tr.start_as_current_span("kafka publish disease.diagnosis.requested.v1", kind=trace.SpanKind.PRODUCER):
        headers = {}; prop.inject(headers)                         # Kafka headers (via outbox payload traceparent)
ctx = prop.extract(md)
with tr.start_as_current_span("grpc server media.GetObject", context=ctx, kind=trace.SpanKind.SERVER): pass
ctx2 = prop.extract(headers)
with tr.start_as_current_span("kafka consume disease.diagnosis.requested.v1", context=ctx2, kind=trace.SpanKind.CONSUMER):
    log_stream = io.StringIO(); h = logging.StreamHandler(log_stream); h.setFormatter(O.JsonFormatter("disease-service"))
    lg = logging.getLogger("t"); lg.handlers = [h]; lg.setLevel(logging.INFO)
    lg.info("diagnosis for farmer +91 98450 12345 email ravi@example.com token=eyJhbGciOi.eyJzdWIi.sig otp=482913",
            extra={"request_id": "01JFZB2M", "event_type": "disease.diagnosis.requested.v1"})
spans = exp.get_finished_spans()
tids = {s.context.trace_id for s in spans}
rec("One trace spans HTTP, gRPC and Kafka hops", "NFR-PLT-OBS-001", len(spans) == 5 and len(tids) == 1, f"{len(spans)} spans, {len(tids)} trace id; traceparent carried in gRPC metadata and Kafka headers")

# 10 log schema and redaction
doc = json.loads(log_stream.getvalue().strip())
leak = any(x in doc["msg"] for x in ["98450", "ravi@", "eyJ", "482913"])
rec("JSON log line has the required fields, the trace id, and no personal data or secrets", "NFR-PLT-OBS-002; AGN-DOC-20",
    O.LOG_REQUIRED <= set(doc) and doc["trace_id"] == f"{list(tids)[0]:032x}" and not leak, doc["msg"])

# 11 metric cardinality
from prometheus_client import CollectorRegistry, Histogram
def series_count(label_fn):
    reg = CollectorRegistry(); hst = Histogram("http_server_request_duration_seconds", "d", ["service", "route", "method", "status"], registry=reg,
                                              buckets=(0.01, 0.025, 0.05, 0.1, 0.2, 0.5, 1, 2.5, 5, 15, 30))
    for i in range(2000): hst.labels("disease-service", label_fn(i), "GET", "200").observe(0.03)
    return sum(1 for m in reg.collect() for s in m.samples if s.name.endswith("_count"))
raw, tmpl = series_count(lambda i: f"/v1/diagnoses/{i:08d}"), series_count(lambda i: "/v1/diagnoses/{id}")
rec("Route label uses the template, not the raw path", "NFR-PLT-OBS-003", tmpl == 1 and raw == 2000, f"2,000 requests: {raw} series with raw paths vs {tmpl} with the template")

# 12 burn-rate alerting
steps = 7 * 24 * 60; tot = np.full(steps, 600); rng = np.random.default_rng(3)
base = rng.binomial(600, 0.001, steps)
inc = base.copy(); s0 = 3 * 24 * 60; inc[s0:s0 + 20] = rng.binomial(600, 0.10, 20)
slow = base.copy(); s1 = 2 * 24 * 60; slow[s1:s1 + 48 * 60] = rng.binomial(600, 0.02, 48 * 60)
a_base, a_inc, a_slow = O.burn_alerts(base, tot), O.burn_alerts(inc, tot), O.burn_alerts(slow, tot)
first_inc = next((i for i, s in a_inc if s == "page" and i > s0), None); first_slow = next((i for i, s in a_slow if i > s1), None)
std = [w for w in O.WINDOWS if w[2] >= 3600]
O_std = O.WINDOWS; O.WINDOWS = std; a_inc_std = O.burn_alerts(inc, tot); O.WINDOWS = O_std
rec("Standard 1 h / 6 h burn-rate rules miss a 20-minute outage at 10% errors", "AGN-DOC-19 §9 (finding)",
    not [x for x in a_inc_std if x[1] == "page" and s0 <= x[0] < s0 + 120], f"pages during or just after the outage: {len([x for x in a_inc_std if x[1] == 'page' and s0 <= x[0] < s0 + 120])}")
rec("With the acute 5-minute rule: quiet at 0.1%, page within minutes at 10%, ticket on a slow 2% burn", "NFR-PLT-OBS-003; AGN-DOC-19 §9",
    not a_base and first_inc is not None and first_inc - s0 <= 5 and first_slow is not None and dict(a_slow).get(first_slow) == "ticket",
    f"baseline week: {len(a_base)} alerts; 10% for 20 min: page after {first_inc - s0} min; 2% for 2 days: {dict(a_slow).get(first_slow)} after {(first_slow - s1) / 60:.1f} h")

# 13 health endpoints against real PostgreSQL
import psycopg
def pg(port): return lambda: psycopg.connect(f"host=/tmp port={port} user=postgres dbname=agn_disease connect_timeout=1").close()
def redis_down(): raise ConnectionError()
s_ok, b_ok = O.readiness({"postgres": (True, pg(5499)), "redis": (False, redis_down)})
s_bad, b_bad = O.readiness({"postgres": (True, pg(5599)), "redis": (False, redis_down)})
l_code, _ = O.liveness()
rec("Readiness fails only on required dependencies; liveness never checks them", "NFR-PLT-REL-006",
    s_ok == 200 and b_ok["degraded"] == ["redis"] and s_bad == 503 and l_code == 200,
    f"PostgreSQL up, Redis down → {s_ok} degraded {b_ok['degraded']}; PostgreSQL down → {s_bad}; liveness {l_code}")

# 14 alert rules file
rules = O.alert_rules(); import yaml
open(os.path.join(HERE, "alert_rules.yml"), "w").write(yaml.safe_dump(rules, sort_keys=False, width=200))
rs = rules["groups"][0]["rules"]
okr = all({"alert", "expr", "for", "labels", "annotations"} <= set(r) and r["labels"]["severity"] in ("page", "ticket") and r["annotations"].get("runbook") for r in rs)
rec("Alert rules are complete: expression, duration, severity and runbook", "NFR-PLT-OBS-003 to 005", okr, f"{len(rs)} rules written to proto/alert_rules.yml")

json.dump(results, open(os.path.join(ROOT, "resilience_results.json"), "w"), indent=1)
print(sum(r["ok"] for r in results), "of", len(results), "pass")
sys.exit(0 if all(r["ok"] for r in results) else 1)
