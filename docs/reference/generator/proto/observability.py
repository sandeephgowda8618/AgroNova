"""Observability helpers for AGN-DOC-19: JSON log formatter with trace correlation and redaction, RED metrics,
burn-rate evaluation, health checks, and Prometheus rule generation."""
import json, logging, re, time
import yaml

SERVICE_VERSION = "1.0.0"
REDACT = [(re.compile(r"\+?91[\s-]?\d{5}[\s-]?\d{5}\b|\b[6-9]\d{9}\b"), "[mobile]"),
          (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "[email]"),
          (re.compile(r"eyJ[\w-]+\.[\w-]+\.[\w-]+"), "[jwt]"),
          (re.compile(r"(?i)(password|otp|token|secret)(\"?\s*[:=]\s*\"?)[^\s\",}]+"), r"\1\2[redacted]")]


def redact(s):
    for rx, rep in REDACT: s = rx.sub(rep, s)
    return s


class JsonFormatter(logging.Formatter):
    """One JSON object per line: NFR-PLT-OBS-002 fields plus trace and span ids from the active OpenTelemetry span."""
    def __init__(self, service): super().__init__(); self.service = service
    def format(self, r):
        from opentelemetry import trace
        ctx = trace.get_current_span().get_span_context()
        doc = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(r.created)) + f".{int(r.msecs):03d}Z", "level": r.levelname.lower(),
               "service": self.service, "version": SERVICE_VERSION, "logger": r.name, "msg": redact(r.getMessage()),
               "trace_id": f"{ctx.trace_id:032x}" if ctx.is_valid else None, "span_id": f"{ctx.span_id:016x}" if ctx.is_valid else None,
               "request_id": getattr(r, "request_id", None)}
        for k in ("route", "status", "duration_ms", "event_type", "error_code"):
            if hasattr(r, k): doc[k] = getattr(r, k)
        if r.exc_info: doc["exc"] = redact(self.formatException(r.exc_info))[-2000:]
        return json.dumps(doc, ensure_ascii=False)


LOG_REQUIRED = {"ts", "level", "service", "version", "msg", "trace_id", "span_id", "request_id"}

# ---- SLO burn rate (multi-window, multi-burn-rate) --------------------------------------------------
SLO = 0.995                                   # availability of ordinary API requests over 30 days
BUDGET = 1 - SLO
# (severity, burn factor, long window s, short window s). The first row is an acute rule added because the
# standard 1 h / 6 h rules never page for a 20-minute outage at 10% errors (AGN-DOC-19 §9 finding).
WINDOWS = [("page", 10.0, 300, 60), ("page", 14.4, 3600, 300), ("page", 6.0, 6 * 3600, 1800),
           ("ticket", 3.0, 86400, 2 * 3600), ("ticket", 1.0, 3 * 86400, 6 * 3600)]

def _w(s): return f"{s // 86400}d" if s % 86400 == 0 else f"{s // 3600}h" if s % 3600 == 0 else f"{s // 60}m"


def burn_alerts(errors, totals, step_s=60):
    """errors/totals: per-step counts. Returns list of (step_index, severity) when an alert would fire."""
    import numpy as np
    e, t = np.asarray(errors, float), np.asarray(totals, float)
    ce, ct = np.concatenate([[0], np.cumsum(e)]), np.concatenate([[0], np.cumsum(t)])
    fired = []
    for i in range(1, len(e) + 1):
        for sev, factor, long_s, short_s in WINDOWS:
            L, S = long_s // step_s, short_s // step_s
            if i < S: continue
            lo, so = max(0, i - L), max(0, i - S)
            rl = (ce[i] - ce[lo]) / max(1, ct[i] - ct[lo]); rs = (ce[i] - ce[so]) / max(1, ct[i] - ct[so])
            if rl > factor * BUDGET and rs > factor * BUDGET:
                fired.append((i, sev)); break
    return fired


# ---- health -------------------------------------------------------------------------------------
def readiness(checks):
    """checks: {name: (required: bool, fn)}. Ready only if every required dependency answers; optional ones only
    mark the service degraded. Liveness never calls dependencies."""
    out, ready, degraded = {}, True, []
    for name, (required, fn) in checks.items():
        t0 = time.perf_counter()
        try: fn(); ok = True
        except Exception: ok = False
        out[name] = {"ok": ok, "required": required, "ms": round((time.perf_counter() - t0) * 1000, 1)}
        if not ok and required: ready = False
        if not ok and not required: degraded.append(name)
    return (200 if ready else 503), {"status": "ready" if ready else "not_ready", "degraded": degraded, "checks": out}


def liveness(): return 200, {"status": "alive"}


# ---- alert rules ------------------------------------------------------------------------------------
def alert_rules():
    burn = []
    for sev, factor, long_s, short_s in WINDOWS:
        lw, sw = _w(long_s), _w(short_s)
        burn.append({"alert": f"ApiErrorBudgetBurn{lw}", "for": "2m", "labels": {"severity": sev},
                     "expr": f"(sum by (service) (rate(http_server_requests_total{{status=~\"5..\"}}[{lw}])) / sum by (service) (rate(http_server_requests_total[{lw}])) > {factor} * {BUDGET:.3f}) "
                             f"and (sum by (service) (rate(http_server_requests_total{{status=~\"5..\"}}[{sw}])) / sum by (service) (rate(http_server_requests_total[{sw}])) > {factor} * {BUDGET:.3f})",
                     "annotations": {"summary": f"{{{{ $labels.service }}}} is burning its error budget {factor}× too fast", "runbook": f"RB-01"}})
    rules = burn + [
        {"alert": "ApiLatencyHigh", "for": "10m", "labels": {"severity": "ticket"},
         "expr": "histogram_quantile(0.95, sum by (le, service) (rate(http_server_request_duration_seconds_bucket{route!~\"/v1/assistant/.*|/v1/diagnoses.*\"}[10m]))) > 0.2",
         "annotations": {"summary": "p95 of ordinary requests above 200 ms (NFR-PLT-PERF-001)", "runbook": "RB-02"}},
        {"alert": "CircuitBreakerOpen", "for": "1m", "labels": {"severity": "ticket"},
         "expr": "max by (service, dependency) (resilience_breaker_state) == 2",
         "annotations": {"summary": "{{ $labels.service }} → {{ $labels.dependency }} breaker open", "runbook": "RB-03"}},
        {"alert": "KafkaConsumerLag", "for": "5m", "labels": {"severity": "ticket"},
         "expr": "max by (group, topic) (kafka_consumergroup_lag_seconds) > 30",
         "annotations": {"summary": "Consumer group {{ $labels.group }} more than 30 s behind (NFR-PLT-OBS-005)", "runbook": "RB-04"}},
        {"alert": "OutboxStuck", "for": "1m", "labels": {"severity": "page"},
         "expr": "max by (service) (outbox_oldest_pending_seconds) > 60",
         "annotations": {"summary": "Outbox of {{ $labels.service }} not draining (AGN-DOC-18 §6.3)", "runbook": "RB-05"}},
        {"alert": "DeadLetterRecords", "for": "0m", "labels": {"severity": "ticket"},
         "expr": "increase(kafka_dlt_records_total[15m]) > 0",
         "annotations": {"summary": "Records moved to a dead-letter topic", "runbook": "RB-06"}},
        {"alert": "ServiceNotReady", "for": "2m", "labels": {"severity": "page"},
         "expr": "min by (service) (up{job=\"agronova\"}) == 0 or min by (service) (health_ready) == 0",
         "annotations": {"summary": "{{ $labels.service }} not ready", "runbook": "RB-07"}},
        {"alert": "ModelFallbackRateHigh", "for": "15m", "labels": {"severity": "ticket"},
         "expr": "sum by (service, model) (rate(model_fallback_total[15m])) / sum by (service, model) (rate(model_requests_total[15m])) > 0.2",
         "annotations": {"summary": "More than 20% of {{ $labels.model }} requests fall back (NFR-PLT-OBS-004)", "runbook": "RB-08"}},
        {"alert": "MarketIngestionMissed", "for": "0m", "labels": {"severity": "ticket"},
         "expr": "time() - max(market_ingestion_last_success_timestamp_seconds) > 26 * 3600",
         "annotations": {"summary": "No successful market ingestion for 26 hours", "runbook": "RB-09"}},
        {"alert": "HostMemoryPressure", "for": "10m", "labels": {"severity": "ticket"},
         "expr": "sum(container_memory_working_set_bytes) / 24e9 > 0.92",
         "annotations": {"summary": "Containers use more than 92% of the 24 GB budget (AGN-DOC-13)", "runbook": "RB-10"}},
    ]
    return {"groups": [{"name": "agronova", "rules": rules}]}
