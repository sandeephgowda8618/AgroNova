import sys, json, os
from agn_style import *
from registry import SERVICES, ERR_PLATFORM
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "proto"))
import resilience as RS, observability as OB

MAIN = __name__ == "__main__"
OUT = sys.argv[1] if MAIN else "/tmp/_unused19.pdf"
doc = AGNDoc(OUT, "AGN-DOC-19", "Fault Tolerance and\nObservability Design", "1.0", "20 December 2026", "Baseline")
HERE = os.path.dirname(os.path.abspath(__file__))
RR = json.load(open(os.path.join(HERE, "resilience_results.json")))
AUD = json.load(open(os.path.join(HERE, "deadline_audit.json")))
RULES = OB.alert_rules()["groups"][0]["rules"]
sname = lambda s: SERVICES[s][0].replace("-service", "")

story = [SP(1)]
story += toc()
story += [H1("1. Document Control"),
          H2("1.1 Version history"),
          T(["Version", "Date", "Author", "Change"],
            [["1.0", "20 Dec 2026", "AgroNova Engineering", f"Baseline: resilience policy, deadline budgets, degradation matrix, health checks, observability stack (resolves OQ-ARC-01), signals, SLOs, alerting, dashboards, failure-injection plan; validated by a prototype ({sum(r['ok'] for r in RR)} of {len(RR)} checks)"]],
            [0.1, 0.15, 0.22, 0.53]),
          H2("1.2 Purpose and scope"),
          P("This document specifies how AgroNova keeps working when parts of it fail, and how engineers see what is "
            "happening. It covers NFR-PLT-REL-002, 003, 004 and 006 and NFR-PLT-OBS-001 to 005, fixes the exact resilience "
            "values that AGN-DOC-05 §6.1 defers here, and chooses the trace and log backends (OQ-ARC-01). Event-level "
            "guarantees (outbox, idempotency, ordering) are in AGN-DOC-18."),
          H2("1.3 Related documents"),
          T(["Document", "Relationship"],
            [["AGN-DOC-05 Microservices Architecture", "Synchronous call table §6.1, shared libraries, observability components"],
             ["AGN-DOC-06 API and Event Contracts", "Error codes, X-Request-ID, traceparent in gRPC and Kafka"],
             ["AGN-DOC-11 Caching and Event Broker Design", "Consumer retries and dead-letter topics"],
             ["AGN-DOC-13 Local AI Model Integration Plan", "Memory budget, model concurrency"],
             ["AGN-DOC-18 Transaction and Consistency Design", "Outbox, idempotent consumers, failure analysis"],
             ["AGN-DOC-22 Testing and Evaluation Plan", "Failure-injection tests (Section 12)"]],
            [0.4, 0.6]),
          H1("2. Failure Model"),
          T(["Failure", "Likely cause on the local stack", "Design response"],
            [["Slow dependency", "Model inference under load, large uploads, cold model load", "Deadlines, bulkheads, fallbacks"],
             ["Dependency down", "Container restart, crash, out-of-memory kill", "Breakers, fallbacks, readiness, restart policy"],
             ["Host model server down", "llama-server stopped on macOS or Metal error", "Assistant returns cited sources only"],
             ["Kafka down", "Broker restart", "Outbox buffers events; requests continue"],
             ["PostgreSQL down", "Restart, disk full", "Owning service not ready; others continue"],
             ["Redis down", "Restart", "Caches bypassed; rate limiting falls back to in-process limits"],
             ["Memory pressure", "All models resident on 24 GB", "On-demand TTS, alerts at 92%, mitigations in AGN-DOC-13"]],
            [0.2, 0.4, 0.4]),
          PageBreak()]

story += [H1("3. Resilience Policy"),
          H2("3.1 Client side (shared resilience library)"),
          T(["Mechanism", "Setting", "Notes"],
            [["Deadline", "Every request carries a deadline from the gateway; each downstream attempt uses min(call deadline, remaining request time)", "Propagated as the gRPC deadline (Section 4)"],
             ["Retry", f"Only UNAVAILABLE and DEADLINE_EXCEEDED, only idempotent calls, at most the count in AGN-DOC-05 §6.1; full-jitter backoff, base {int(RS.BACKOFF_BASE*1000)} ms, cap {RS.BACKOFF_CAP:g} s; no attempt with less than {int(RS.MIN_ATTEMPT_S*1000)} ms left", "INVALID_ARGUMENT, PERMISSION_DENIED and similar are never retried and never count against the breaker"],
             ["Circuit breaker", f"Per caller, callee and method: open after {RS.CONSECUTIVE} consecutive failures or ≥ {int(RS.RATE*100)}% failures over {RS.WINDOW} calls; open {RS.OPEN_S:g} s; half-open with one trial call", "Open breaker answers at once with PLT_SERVICE_UNAVAILABLE or the fallback"],
             ["Bulkhead", "Concurrent calls capped per dependency: llm-inference 10 (2 slots + queue 8), speech-language 4, knowledge 8, others 16", "Excess calls refused at once rather than queued"],
             ["Fallback", "Defined for every call in AGN-DOC-05 §6.1 and Section 5", "Fallback use is counted (model_fallback_total, resilience_fallback_total)"]],
            [0.15, 0.53, 0.32], bold_first=True),
          H2("3.2 Server side"),
          T(["Mechanism", "Setting"],
            [["Honour deadlines", "Work stops when the caller's deadline passes; model services cancel inference (AGN-DOC-13)"],
             ["Load shedding", "When a service's work queue is full it answers RESOURCE_EXHAUSTED (gRPC) or 503 with Retry-After (HTTP) instead of accepting work it cannot finish in time"],
             ["Graceful shutdown", "On SIGTERM: readiness turns false, in-flight requests get 20 s to finish, Kafka consumers commit and leave the group, outbox relay releases its advisory lock"],
             ["Restart policy", "Docker Compose restart: unless-stopped; memory limits per container from AGN-DOC-13"]],
            [0.2, 0.8], bold_first=True),
          SP(6),
          T(["gRPC status", "HTTP", "Error code (AGN-DOC-06)"],
            [["UNAVAILABLE, RESOURCE_EXHAUSTED, open breaker, full bulkhead", "503", "PLT_SERVICE_UNAVAILABLE (with Retry-After)"],
             ["DEADLINE_EXCEEDED", "504", "PLT_TIMEOUT"], ["INVALID_ARGUMENT", "422", "PLT_VALIDATION_FAILED"], ["INTERNAL, UNKNOWN", "500", "PLT_INTERNAL"]],
            [0.5, 0.12, 0.38]),
          H1("4. Deadline Budgets"),
          P("AGN-DOC-05 §6.1 gives each call its own deadline and retry count. Taken alone, retries can outlast the "
            "request that made them. The audit below compares, for every call, the worst case if every attempt times out "
            "against the response-time target of the request it serves, then runs the shared library with deadline "
            "propagation against a dependency that never answers."),
          T(["Caller → callee", "RPC", "Deadline · retries", "Request target", "Worst case without propagation", "With propagation"],
            [[f"{sname(a[0])} → {sname(a[1])}", a[2], f"{a[3]} · {a[4]}", f"{a[6]} ({a[5]})" if a[6] != "—" else a[5],
              (f"<b>{a[7]}</b>" if a[8].startswith("Exceeds") else a[7]), a[9] if len(a) > 9 else "—"] for a in AUD],
            [0.16, 0.18, 0.17, 0.2, 0.12, 0.17]),
          P(f"{sum(1 for a in AUD if a[8].startswith('Exceeds'))} calls could outlast their request without propagation; with it, "
            "every user-facing call ends within its request's target, and the fallback is used instead of a late answer. "
            "Two per-attempt deadlines (disease → media GetObject 2 s, disease → knowledge Search 1.5 s) equal or exceed the "
            "whole 1.5 s diagnosis target; they remain as hard caps because typical latency is milliseconds, and the "
            "per-stage time budget in AGN-DOC-16 §13 is what keeps the target.", "small"),
          PageBreak()]

story += [H1("5. Degradation Matrix"),
          T(["When this is down", "Users still get", "Users lose", "Requirement"],
            [["LLM (host llama-server or llm-inference)", "Cited source passages for their question", "Generated answer", "NFR-PLT-REL-004"],
             ["Text-to-speech", "Text answers and guidance", "Spoken audio", "NFR-PLT-REL-004, FR-VOX-007"],
             ["Speech-to-text or translation", "Typed questions; original-language text with a notice", "Voice input, translation", "FR-VOX-007"],
             ["forecasting-service", "Last published forecast, outdated after 14 days", "New forecasts", "NFR-PLT-REL-004"],
             ["knowledge-service", "Diagnoses without guidance; assistant answers \u201cnot available now\u201d", "Retrieval", "AGN-DOC-05 §6.1"],
             ["market-data-service", "Everything except prices, alerts and price tool", "Market screens", "AGN-DOC-05 §6.1"],
             ["messaging-service", "All modules; reviews refused (fail closed)", "Chat, dealer review eligibility", "BR-DLR-004"],
             ["notification-service", "All actions; notifications delivered when it returns (events retained)", "Live notifications", "AGN-DOC-12"],
             ["Kafka", "All synchronous features; events buffered in outboxes", "Cross-service updates (delayed)", "NFR-PLT-REL-005"],
             ["Redis", "All features; slower feeds and prices", "Caches; shared rate limits (in-process limits apply)", "AGN-DOC-11"],
             ["MinIO", "Text features", "Uploads, images, audio", "AGN-DOC-05 §6.1"],
             ["One service's PostgreSQL database", "Every other module", "That module", "ADR-007"],
             ["Kong gateway", "Nothing (single entry point)", "Everything", "Restart policy; health check every 10 s"]],
            [0.25, 0.33, 0.24, 0.18]),
          H1("6. Health Checks"),
          T(["Endpoint", "Checks", "Used by"],
            [["/health/live", "Process responds; event loop not blocked. Never calls dependencies, so a dependency outage never causes restarts", "Docker restart decision"],
             ["/health/ready", "Required dependencies: own PostgreSQL database, loaded models (model services). Optional ones (Redis, Kafka for producers thanks to the outbox) only mark the service degraded", "Compose depends_on, gateway upstream health, the ServiceNotReady alert"],
             ["/health/startup", "Model services only: true once models are loaded (up to 120 s for speech)", "Delays readiness checks during model load"]],
            [0.18, 0.55, 0.27]),
          P("Compose health checks call /health/ready every 10 s with a 2 s timeout and 3 retries. Kafka consumers are "
            "required for consumer-only workers, whose readiness includes group membership.", "small"),
          H1("7. Consumer Failures"),
          P("Consumer retries, pausing and dead-letter topics follow AGN-DOC-11 §11 and satisfy NFR-PLT-REL-002. A record "
            "in a DLT raises the DeadLetterRecords alert. After the cause is fixed, an Administrator replays it with the "
            "replay tool, which republishes to the original topic; idempotent consumers make replay safe (AGN-DOC-18)."),
          PageBreak()]

story += [H1("8. Observability Stack"),
          P("This resolves OQ-ARC-01. All services use the OpenTelemetry SDK through the shared telemetry package and "
            "export OTLP to one OpenTelemetry Collector, which routes each signal to its backend."),
          T(["Component", "Role", "Memory cap", "Retention", "Licence"],
            [["OpenTelemetry Collector", "Receives OTLP; batches; tail sampling; exports", "150 MB", "—", "Apache-2.0"],
             ["Prometheus", "Metrics store and alert rules (scrapes the collector and Kafka exporter)", "350 MB", "15 days", "Apache-2.0"],
             ["Grafana Tempo (single binary)", "Traces", "250 MB", "3 days", "AGPL-3.0"],
             ["Grafana Loki (single binary)", "Logs", "250 MB", "7 days", "AGPL-3.0"],
             ["Grafana", "Dashboards, trace-to-log and log-to-trace links", "150 MB", "—", "AGPL-3.0"],
             ["<b>Total</b>", "", "<b>1,150 MB</b> (budget 1.2 GB, AGN-DOC-13)", "", ""]],
            [0.24, 0.36, 0.17, 0.1, 0.13]),
          NOTE("Grafana, Loki and Tempo are AGPL-3.0. They run unmodified as separate local tools and are never "
               "distributed or offered to users, so AGPL obligations (which attach to modified versions offered over a "
               "network) do not arise. ADR-018 governs models and data, not tooling; Jaeger (Apache-2.0) is the drop-in "
               "alternative for traces if this ever changes.", "Licence note"),
          T(["Sampling", "Rule"],
            [["Development and demos", "Parent-based, 100% of traces"],
             ["Load tests (AGN-DOC-22)", "Tail sampling in the collector: keep every trace with an error or a span over 1 s, and 20% of the rest"]],
            [0.3, 0.7], bold_first=True),
          H1("9. Signals"),
          H2("9.1 Logs"),
          T(["Field", "Content"],
            [["ts, level, service, version, logger, msg", "NFR-PLT-OBS-002"], ["trace_id, span_id", "From the active span, so Grafana links logs and traces"],
             ["request_id", "X-Request-ID from the gateway (AGN-DOC-06)"], ["route, status, duration_ms, event_type, error_code", "When relevant"],
             ["Redaction", "Mobile numbers, e-mail addresses, JWTs, and values of password, OTP, token and secret fields are masked before writing (AGN-DOC-20)"],
             ["Never logged", "Request bodies, images, audio, message text, assistant questions and answers"]],
            [0.35, 0.65]),
          H2("9.2 Metrics"),
          T(["Metric", "Type and labels", "Requirement"],
            [["http_server_requests_total, http_server_request_duration_seconds", "Counter, histogram; service, route (template), method, status", "NFR-PLT-OBS-003"],
             ["grpc_server_handled_total, grpc_server_handling_seconds", "Counter, histogram; service, method, code", "NFR-PLT-OBS-003"],
             ["kafka_consumer_records_total, kafka_consumer_processing_seconds", "Counter, histogram; group, topic, outcome", "NFR-PLT-OBS-003"],
             ["kafka_consumergroup_lag_seconds", "Gauge; group, topic (Kafka exporter)", "NFR-PLT-OBS-005"],
             ["kafka_dlt_records_total", "Counter; topic", "NFR-PLT-REL-002"],
             ["outbox_pending_events, outbox_oldest_pending_seconds", "Gauges; service", "NFR-PLT-REL-005"],
             ["resilience_breaker_state, resilience_retries_total, resilience_fallback_total", "Gauge (0 closed, 1 half-open, 2 open), counters; service, dependency", "NFR-PLT-REL-003"],
             ["model_requests_total, model_latency_seconds, model_confidence, model_fallback_total", "Counters, histograms; service, model, version, outcome", "NFR-PLT-OBS-004"],
             ["health_ready", "Gauge; service", "NFR-PLT-REL-006"],
             ["Business: diagnoses_total, assistant_answers_total, market_ingestion_last_success_timestamp_seconds", "Labels for outcome (DIAGNOSED, UNSURE …), crop, language", "Product dashboards"]],
            [0.4, 0.42, 0.18]),
          P("Cardinality rules: route labels use the route template (/v1/diagnoses/{id}), never the raw path; no user, "
            "conversation or message ids as labels; histogram buckets 10 ms to 30 s. In the prototype, 2,000 requests "
            "produced 2,000 series with raw paths and 1 with the template.", "small"),
          H2("9.3 Traces"),
          P("Spans are named \u201cHTTP POST /v1/diagnoses\u201d, \u201cgrpc media.GetObject\u201d and \u201ckafka consume "
            "disease.diagnosis.requested.v1\u201d. traceparent travels in gRPC metadata and in Kafka headers, which the "
            "outbox copies from the originating request (AGN-DOC-06 §8), so one trace spans the request, its synchronous "
            "calls and the asynchronous work it triggers (NFR-PLT-OBS-001). Model spans carry model and version attributes."),
          PageBreak()]

page_rules = [r for r in RULES if r["alert"].startswith("ApiErrorBudgetBurn")]
other_rules = [r for r in RULES if not r["alert"].startswith("ApiErrorBudgetBurn")]
story += [H1("10. Service Level Objectives and Alerting"),
          T(["SLO", "Objective", "Window"],
            [["Availability of ordinary API requests", f"{OB.SLO * 100:.1f}% non-5xx (error budget {OB.BUDGET * 100:.1f}%)", "30 days"],
             ["Latency of ordinary requests", "p95 < 200 ms (NFR-PLT-PERF-001)", "Rolling 10 minutes"],
             ["Assistant first token", "p95 < 3 s (NFR-AST-PERF-001)", "Rolling 1 hour"],
             ["Diagnosis", "p95 < 1.5 s (NFR-DIS-PERF-001)", "Rolling 1 hour"],
             ["Event delivery", "Outbox oldest pending < 60 s; consumer lag < 30 s", "Continuous"]],
            [0.35, 0.45, 0.2]),
          H2("10.1 Error-budget burn alerts"),
          T(["Alert", "Severity", "Long window", "Short window", "Burn factor"],
            [[r["alert"], r["labels"]["severity"], f"{w[2] // 3600} h" if w[2] >= 3600 and w[2] < 86400 else (f"{w[2] // 86400} d" if w[2] >= 86400 else f"{w[2] // 60} min"),
              f"{w[3] // 3600} h" if w[3] >= 3600 else f"{w[3] // 60} min", f"{w[1]:g}×"] for r, w in zip(page_rules, OB.WINDOWS)],
            [0.32, 0.13, 0.18, 0.18, 0.19]),
          P("Finding: the commonly used 1-hour and 6-hour rules never paged for a 20-minute outage at 10% errors in the "
            "simulation, because the outage does not move the hourly average far enough. The acute 5-minute rule pages "
            "within 3 minutes in that case and stays silent at a normal 0.1% error rate; the 1-day ticket rule catches a "
            "steady 2% burn within a day.", "small"),
          H2("10.2 Other alerts"),
          T(["Alert", "Severity", "Condition", "Runbook"],
            [[r["alert"], r["labels"]["severity"], r["annotations"]["summary"].replace("{{ $labels.service }}", "service").replace("{{ $labels.dependency }}", "dependency").replace("{{ $labels.group }}", "group").replace("{{ $labels.model }}", "model"), r["annotations"]["runbook"]] for r in other_rules],
            [0.24, 0.1, 0.56, 0.1]),
          P("The rules are generated as proto/alert_rules.yml and loaded by Prometheus. Alerts are routed by Grafana to "
            "the developer's desktop notifications and e-mail; \u201cpage\u201d means act now, \u201cticket\u201d means act "
            "within a working day. Each runbook RB-01 to RB-10 states symptoms, checks and safe actions.", "small"),
          H1("11. Dashboards"),
          T(["Dashboard", "Panels"],
            [["Platform overview", "Requests, errors and p95 per service; readiness; burn rate; open breakers"],
             ["Service (one per service)", "RED per route and gRPC method; dependencies with breaker state; logs"],
             ["Events", "Outbox pending and oldest age per service; consumer lag per group; DLT records"],
             ["Models", "Latency, confidence distribution, fallback rate per model and version (NFR-PLT-OBS-004)"],
             ["Market pipeline", "Ingestion runs, rejects by check, stale series, training runs, MASE distribution"],
             ["Host resources", "Memory per container against the 24 GB budget; CPU; Metal utilisation of llama-server"]],
            [0.25, 0.75]),
          PageBreak()]

story += [H1("12. Failure-Injection Plan"),
          T(["Scenario", "Injection", "Expected", "Requirement"],
            [["LLM down", "Stop llama-server", "Assistant streams a fallback event with sources", "NFR-PLT-REL-004"],
             ["TTS down", "Stop the TTS worker", "Answers in text, play control hidden", "NFR-PLT-REL-004"],
             ["Forecasting down", "Stop forecasting-service", "Last forecast served, outdated label later", "NFR-PLT-REL-004"],
             ["Breaker", "Make knowledge-service return UNAVAILABLE", "Breaker opens after 5 failures, closes after recovery", "NFR-PLT-REL-003"],
             ["Slow dependency", "Add 3 s latency to media-service", "Diagnosis returns the retry message within its deadline", "NFR-PLT-REL-003"],
             ["Poison event", "Publish a malformed event", "Retries, then DLT, partition continues", "NFR-PLT-REL-002"],
             ["Crash after commit", "Kill a service between commit and relay", "Event published after restart", "NFR-PLT-REL-005"],
             ["Database down", "Stop one service's database", "That service not ready; others unaffected", "NFR-PLT-REL-006"]],
            [0.17, 0.27, 0.38, 0.18]),
          P("These run in the infra profile with real Kafka and are specified in AGN-DOC-22.", "small"),
          H1("13. Prototype Validation"),
          P("proto/resilience.py implements deadlines, retries, the breaker, bulkheads and fallbacks on an injectable "
            "clock; proto/observability.py implements the log formatter, burn-rate evaluation, health checks and alert "
            "rules. proto/test_resilience.py exercises them, including OpenTelemetry trace propagation, Prometheus label "
            "cardinality and readiness against the real PostgreSQL server."),
          T(["Check", "Ref", "Result", "Detail"],
            [[r["test"], r["ref"], "Pass" if r["ok"] else "Fail", r["detail"]] for r in RR], [0.3, 0.17, 0.08, 0.45]),
          H1("14. Open Questions"),
          T(["ID", "Question", "Resolved in"],
            [["OQ-OBS-01", "Measured memory of the observability stack under load against the 1.15 GB caps", "AGN-DOC-22 performance runs"],
             ["OQ-OBS-02", "Metal utilisation metrics for llama-server on macOS (no standard exporter)", "Implementation"],
             ["OQ-TXN-02", "Failure injection with real Kafka", "AGN-DOC-22 (infra profile)"]],
            [0.13, 0.57, 0.3])]

assert (RS.CONSECUTIVE, RS.RATE, RS.WINDOW, RS.OPEN_S) == (5, 0.5, 20, 30.0)
assert {"PLT_SERVICE_UNAVAILABLE", "PLT_TIMEOUT", "PLT_VALIDATION_FAILED", "PLT_INTERNAL"} <= set(ERR_PLATFORM)
assert len(page_rules) == len(OB.WINDOWS)

if MAIN:
    build(doc, story)
    print("ok")
