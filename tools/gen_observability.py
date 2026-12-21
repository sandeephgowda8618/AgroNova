"""Generate alert rules and dashboards from one specification (AGN-DOC-19 §10, §11).

Writes
  infrastructure/prometheus/alert_rules.yml                      Prometheus rules (§10, "loaded by Prometheus")
  infrastructure/grafana/provisioning/alerting/rules.yml         the same rules, evaluated and routed by Grafana
  infrastructure/grafana/dashboards/*.json                       the six §11 dashboards

Run `python tools/gen_observability.py` after changing a rule; `--check` fails if the committed files are stale (CI).
"""
import argparse
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
PROM = ROOT / "infrastructure/prometheus/alert_rules.yml"
GRAFANA_RULES = ROOT / "infrastructure/grafana/provisioning/alerting/rules.yml"
DASHBOARDS = ROOT / "infrastructure/grafana/dashboards"

SLO = 0.995
BUDGET = round(1 - SLO, 6)
API = 'route=~"/api/v1/.*"'
# Ordinary requests: everything except the AI-backed routes, which have their own SLOs (§10).
ORDINARY = 'route=~"/api/v1/.*", route!~"/api/v1/assistant/.*|/api/v1/diagnoses.*"'
# (name, severity, burn factor, long window, short window), §10.1. The 5-minute rule is the acute one: the usual
# 1 h / 6 h pair never paged for a 20-minute outage at 10% errors in the prototype simulation.
BURN = [("ApiErrorBudgetBurn5m", "page", 10.0, "5m", "1m"), ("ApiErrorBudgetBurn1h", "page", 14.4, "1h", "5m"),
        ("ApiErrorBudgetBurn6h", "page", 6.0, "6h", "30m"), ("ApiErrorBudgetBurn1d", "ticket", 3.0, "1d", "2h"),
        ("ApiErrorBudgetBurn3d", "ticket", 1.0, "3d", "6h")]


def error_ratio(window: str) -> str:
    return (f'sum by (service) (rate(http_server_requests_total{{{API}, status=~"5.."}}[{window}])) / '
            f'sum by (service) (rate(http_server_requests_total{{{API}}}[{window}]))')


def rules() -> list[dict]:
    out = []
    for name, sev, factor, long_w, short_w in BURN:
        out.append({"alert": name, "expr": f"({error_ratio(long_w)} > {factor} * {BUDGET}) and "
                                            f"({error_ratio(short_w)} > {factor} * {BUDGET})",
                    "for": "2m", "severity": sev, "runbook": "RB-01",
                    "summary": f"{{{{ $labels.service }}}} is burning its error budget {factor}× too fast"})
    out += [
        {"alert": "ApiLatencyHigh", "for": "10m", "severity": "ticket", "runbook": "RB-02",
         "expr": "histogram_quantile(0.95, sum by (le, service) (rate("
                 f"http_server_request_duration_seconds_bucket{{{ORDINARY}}}[10m]))) > 0.2",
         "summary": "p95 of ordinary requests to {{ $labels.service }} above 200 ms (NFR-PLT-PERF-001)"},
        {"alert": "CircuitBreakerOpen", "for": "1m", "severity": "ticket", "runbook": "RB-03",
         "expr": "max by (service, dependency) (resilience_breaker_state) == 2",
         "summary": "{{ $labels.service }} → {{ $labels.dependency }} breaker open"},
        {"alert": "KafkaConsumerLag", "for": "5m", "severity": "ticket", "runbook": "RB-04",
         "expr": "max by (group, topic) (kafka_consumergroup_lag_seconds) > 30",
         "summary": "Consumer group {{ $labels.group }} more than 30 s behind on {{ $labels.topic }} (NFR-PLT-OBS-005)"},
        {"alert": "OutboxStuck", "for": "1m", "severity": "page", "runbook": "RB-05",
         "expr": "max by (service) (outbox_oldest_pending_seconds) > 60",
         "summary": "Outbox of {{ $labels.service }} not draining (AGN-DOC-18 §6.3)"},
        {"alert": "DeadLetterRecords", "for": "0m", "severity": "ticket", "runbook": "RB-06",
         "expr": "sum by (topic) (increase(kafka_dlt_records_total[15m])) > 0",
         "summary": "Records from {{ $labels.topic }} moved to its dead-letter topic"},
        {"alert": "ServiceNotReady", "for": "2m", "severity": "page", "runbook": "RB-07",
         "expr": 'min by (service) (up{job="agronova"}) == 0 or min by (service) (health_ready) == 0',
         "summary": "{{ $labels.service }} not ready"},
        {"alert": "ModelFallbackRateHigh", "for": "15m", "severity": "ticket", "runbook": "RB-08",
         "expr": "sum by (service, model) (rate(model_fallback_total[15m])) / "
                 "sum by (service, model) (rate(model_requests_total[15m])) > 0.2",
         "summary": "More than 20% of {{ $labels.model }} requests fall back (NFR-PLT-OBS-004)"},
        {"alert": "MarketIngestionMissed", "for": "0m", "severity": "ticket", "runbook": "RB-09",
         "expr": "time() - max(market_ingestion_last_success_timestamp_seconds) > 26 * 3600",
         "summary": "No successful market ingestion for 26 hours"},
        {"alert": "HostMemoryPressure", "for": "10m", "severity": "ticket", "runbook": "RB-10",
         "expr": 'sum(container_memory_working_set_bytes{name!=""}) / 24e9 > 0.92',
         "summary": "Containers use more than 92% of the 24 GB budget (AGN-DOC-13)"},
    ]
    return out


def prometheus_rules() -> dict:
    return {"groups": [{"name": "agronova", "rules": [
        {"alert": r["alert"], "expr": r["expr"], "for": r["for"], "labels": {"severity": r["severity"]},
         "annotations": {"summary": r["summary"], "runbook": r["runbook"],
                         "runbook_url": f"docs/runbooks.md#{r['runbook'].lower()}"}} for r in rules()]}]}


def grafana_rules() -> dict:
    """Grafana-managed copies: Grafana evaluates them and routes to the contact points (§10.2). Each expression keeps
    only firing series, so `(expr) * 0 + 1` turns any result into 1 with its labels and the threshold is > 0."""
    items = []
    for r in rules():
        items.append({
            "uid": f"agn-{r['alert'].lower()}"[:40], "title": r["alert"], "condition": "B",
            "data": [
                {"refId": "A", "relativeTimeRange": {"from": 600, "to": 0}, "datasourceUid": "prometheus",
                 "model": {"refId": "A", "expr": f"({r['expr']}) * 0 + 1", "instant": True}},
                {"refId": "B", "datasourceUid": "__expr__", "model": {
                    "refId": "B", "type": "threshold", "expression": "A",
                    "conditions": [{"evaluator": {"type": "gt", "params": [0]}}]}},
            ],
            "noDataState": "OK", "execErrState": "Error", "for": r["for"],
            "labels": {"severity": r["severity"]},
            "annotations": {"summary": r["summary"], "runbook_url": f"docs/runbooks.md#{r['runbook'].lower()}"},
        })
    return {"apiVersion": 1, "groups": [{"orgId": 1, "name": "agronova", "folder": "AgroNova", "interval": "1m",
                                         "rules": items}]}


# ---------------------------------------------------------------- dashboards (§11)
DS = {"type": "prometheus", "uid": "prometheus"}


class Board:
    def __init__(self, uid: str, title: str, variables: list[dict] | None = None) -> None:
        self.uid, self.title, self.variables, self.panels, self.y, self.x, self.row_h = uid, title, variables or [], [], 0, 0, 0

    def add(self, kind: str, title: str, targets: list[tuple[str, str]], w: int = 12, h: int = 8, unit: str = "short",
            **extra) -> "Board":
        if self.x + w > 24:
            self.x, self.y = 0, self.y + self.row_h
            self.row_h = 0
        panel = {"id": len(self.panels) + 1, "type": kind, "title": title, "datasource": DS,
                 "gridPos": {"x": self.x, "y": self.y, "w": w, "h": h},
                 "fieldConfig": {"defaults": {"unit": unit} | extra.pop("defaults", {}), "overrides": []},
                 "targets": [{"refId": chr(65 + i), "datasource": DS, "expr": e, "legendFormat": legend}
                             for i, (e, legend) in enumerate(targets)]}
        panel.update(extra)
        self.panels.append(panel)
        self.x += w
        self.row_h = max(self.row_h, h)
        return self

    def json(self) -> dict:
        return {"uid": self.uid, "title": self.title, "tags": ["agronova"], "schemaVersion": 39, "version": 1,
                "editable": False, "time": {"from": "now-6h", "to": "now"}, "refresh": "30s",
                "timezone": "Asia/Kolkata", "templating": {"list": self.variables}, "panels": self.panels}


def var(name: str, query: str, multi: bool = False) -> dict:
    return {"name": name, "type": "query", "datasource": DS, "query": {"query": query, "refId": name},
            "definition": query, "refresh": 2, "includeAll": multi, "multi": multi, "sort": 1}


def p95(metric: str, selector: str, by: str) -> str:
    return f"histogram_quantile(0.95, sum by (le, {by}) (rate({metric}_bucket{{{selector}}}[5m])))"


def dashboards() -> dict[str, dict]:
    thresholds = {"thresholds": {"mode": "absolute", "steps": [{"color": "red", "value": None},
                                                               {"color": "green", "value": 1}]}}
    overview = (Board("agn-overview", "AgroNova · Platform overview")
        .add("timeseries", "Requests per second by service",
             [(f"sum by (service) (rate(http_server_requests_total{{{API}}}[5m]))", "{{service}}")], unit="reqps")
        .add("timeseries", "5xx error ratio by service", [(error_ratio("5m"), "{{service}}")], unit="percentunit")
        .add("timeseries", "p95 latency, ordinary requests (SLO 200 ms)",
             [(p95("http_server_request_duration_seconds", ORDINARY, "service"), "{{service}}")], unit="s")
        .add("timeseries", "Error-budget burn rate, 1 h (1 = on budget)",
             [(f"({error_ratio('1h')}) / {BUDGET}", "{{service}}")])
        .add("stat", "Ready", [("min by (service) (health_ready)", "{{service}}")], w=16, h=6,
             defaults=thresholds, options={"colorMode": "background", "textMode": "name"})
        .add("stat", "Open circuit breakers", [("count(resilience_breaker_state == 2) or vector(0)", "open")],
             w=8, h=6))
    service = (Board("agn-service", "AgroNova · Service",
                     [var("service", 'label_values(http_server_requests_total, service)')])
        .add("timeseries", "Requests per route",
             [('sum by (route, method) (rate(http_server_requests_total{service="$service"}[5m]))',
               "{{method}} {{route}}")], unit="reqps")
        .add("timeseries", "Errors per route (5xx)",
             [('sum by (route) (rate(http_server_requests_total{service="$service", status=~"5.."}[5m]))', "{{route}}")],
             unit="reqps")
        .add("timeseries", "p95 per route",
             [(p95("http_server_request_duration_seconds", 'service="$service"', "route"), "{{route}}")], unit="s")
        .add("timeseries", "gRPC calls handled by method and code",
             [('sum by (method, code) (rate(grpc_server_handled_total{service="$service"}[5m]))',
               "{{method}} {{code}}")], unit="reqps")
        .add("timeseries", "gRPC p95 by method",
             [(p95("grpc_server_handling_seconds", 'service="$service"', "method"), "{{method}}")], unit="s")
        .add("state-timeline", "Breakers to dependencies (0 closed, 1 half-open, 2 open)",
             [('max by (dependency, method) (resilience_breaker_state{service="$service"})',
               "{{dependency}} {{method}}")])
        .add("timeseries", "Retries and fallbacks",
             [('sum by (dependency) (rate(resilience_retries_total{service="$service"}[5m]))', "retry {{dependency}}"),
              ('sum by (dependency) (rate(resilience_fallback_total{service="$service"}[5m]))',
               "fallback {{dependency}}")], unit="ops")
        .add("timeseries", "Calls refused (breaker open, bulkhead full)",
             [('sum by (dependency, reason) (rate(resilience_rejected_total{service="$service"}[5m]))',
               "{{dependency}} {{reason}}")], unit="ops"))
    events = (Board("agn-events", "AgroNova · Events")
        .add("timeseries", "Outbox pending events", [("max by (service) (outbox_pending_events)", "{{service}}")])
        .add("timeseries", "Outbox oldest pending (page at 60 s)",
             [("max by (service) (outbox_oldest_pending_seconds)", "{{service}}")], unit="s")
        .add("timeseries", "Consumer lag (ticket at 30 s)",
             [("max by (group, topic) (kafka_consumergroup_lag_seconds)", "{{group}} · {{topic}}")], unit="s")
        .add("timeseries", "Records consumed by outcome",
             [("sum by (group, outcome) (rate(kafka_consumer_records_total[5m]))", "{{group}} {{outcome}}")],
             unit="ops")
        .add("timeseries", "Records dead-lettered",
             [("sum by (topic) (increase(kafka_dlt_records_total[15m]))", "{{topic}}")])
        .add("timeseries", "Consumer p95 processing time",
             [(p95("kafka_consumer_processing_seconds", "", "group"), "{{group}}")], unit="s"))
    models = (Board("agn-models", "AgroNova · Models")
        .add("timeseries", "Model p95 latency",
             [(p95("model_latency_seconds", "", "model, version"), "{{model}}@{{version}}")], unit="s")
        .add("timeseries", "Fallback rate (ticket above 20%)",
             [("sum by (model) (rate(model_fallback_total[15m])) / sum by (model) (rate(model_requests_total[15m]))",
               "{{model}}")], unit="percentunit")
        .add("heatmap", "Confidence distribution",
             [("sum by (le) (increase(model_confidence_bucket[1h]))", "{{le}}")],
             options={"calculate": False, "yAxis": {"unit": "percentunit"}})
        .add("timeseries", "Requests by outcome",
             [("sum by (model, outcome) (rate(model_requests_total[5m]))", "{{model}} {{outcome}}")], unit="reqps")
        .add("timeseries", "Assistant first token and full answer p95 (SLO 3 s / 15 s)",
             [("histogram_quantile(0.95, sum by (le) (rate(assistant_first_token_seconds_bucket[1h])))", "first token"),
              ("histogram_quantile(0.95, sum by (le) (rate(assistant_answer_seconds_bucket[1h])))", "full answer"),
              ("histogram_quantile(0.95, sum by (le) (rate(agn_llm_time_to_first_token_seconds_bucket[1h])))",
               "LLM alone")], unit="s")
        .add("timeseries", "Diagnoses and assistant turns by outcome",
             [("sum by (outcome) (increase(diagnoses_total[1h]))", "diagnosis {{outcome}}"),
              ("sum by (outcome) (increase(assistant_answers_total[1h]))", "assistant {{outcome}}")]))
    market = (Board("agn-market", "AgroNova · Market pipeline")
        .add("stat", "Hours since the last successful ingestion (ticket at 26)",
             [("(time() - max(market_ingestion_last_success_timestamp_seconds)) / 3600", "hours")], w=8, h=6,
             defaults={"decimals": 1, "thresholds": {"mode": "absolute", "steps": [
                 {"color": "green", "value": None}, {"color": "orange", "value": 24}, {"color": "red", "value": 26}]}})
        .add("timeseries", "Market API requests", [
            ('sum by (route) (rate(http_server_requests_total{service="market-data-service"}[5m]))', "{{route}}")],
            w=16, h=6, unit="reqps")
        .add("timeseries", "Forecasting service p95",
             [(p95("http_server_request_duration_seconds", 'service="forecasting-service"', "route"), "{{route}}")],
             unit="s")
        .add("timeseries", "Ingestion and forecast events consumed",
             [('sum by (topic, outcome) (rate(kafka_consumer_records_total{topic=~"market.*|forecast.*"}[1h]))',
               "{{topic}} {{outcome}}")], unit="ops"))
    host = (Board("agn-host", "AgroNova · Host resources")
        .add("stat", "Memory against the 24 GB budget (ticket at 92%)",
             [('sum(container_memory_working_set_bytes{name!=""}) / 24e9', "used")], w=8, h=6, unit="percentunit",
             defaults={"thresholds": {"mode": "absolute", "steps": [
                 {"color": "green", "value": None}, {"color": "orange", "value": 0.8}, {"color": "red", "value": 0.92}]}})
        .add("timeseries", "Memory per container",
             [('sum by (name) (container_memory_working_set_bytes{name!=""})', "{{name}}")], w=16, h=6, unit="bytes")
        .add("timeseries", "CPU per container",
             [('sum by (name) (rate(container_cpu_usage_seconds_total{name!=""}[5m]))', "{{name}}")], unit="cores")
        .add("timeseries", "LLM slots: queue depth and tokens per second",
             [("agn_llm_queue_depth", "queue"),
              ("histogram_quantile(0.5, sum by (le) (rate(agn_llm_tokens_per_second_bucket[5m])))", "tokens/s p50")],
             description="llama-server runs on the host for Metal; no standard Metal exporter exists (OQ-OBS-02)."))
    return {b.uid: b.json() for b in (overview, service, events, models, market, host)}


def render() -> dict[Path, str]:
    dump = lambda d: yaml.safe_dump(d, sort_keys=False, allow_unicode=True, width=120)  # noqa: E731
    head = "# Generated by tools/gen_observability.py: edit the generator, not this file.\n"
    files = {PROM: head + dump(prometheus_rules()), GRAFANA_RULES: head + dump(grafana_rules())}
    for uid, board in dashboards().items():
        files[DASHBOARDS / f"{uid}.json"] = json.dumps(board, indent=2, ensure_ascii=False) + "\n"
    return files


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="fail if the committed files differ from the generator")
    args = ap.parse_args()
    stale = []
    for path, text in render().items():
        if args.check:
            if not path.exists() or path.read_text() != text:
                stale.append(path.relative_to(ROOT))
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
    if stale:
        print("stale (run python tools/gen_observability.py):", *stale, sep="\n  ")
        return 1
    print(f"{len(rules())} alert rules, {len(dashboards())} dashboards" + (" up to date" if args.check else " written"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
