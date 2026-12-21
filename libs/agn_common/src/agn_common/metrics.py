"""Prometheus metrics named as AGN-DOC-19 §9.2 specifies, so the generated alert rules and dashboards match.

Cardinality: routes are templates (/api/v1/diagnoses/{diagnosis_id}), never raw paths; no user, conversation or
message ids as labels; latency buckets span 10 ms to 30 s.
"""
import asyncio
import time
from contextlib import contextmanager

from prometheus_client import Counter, Gauge, Histogram

BUCKETS = (0.01, 0.025, 0.05, 0.1, 0.2, 0.3, 0.5, 1, 1.5, 2, 3, 5, 10, 15, 30)

# NFR-PLT-OBS-003: RED per route and RPC
HTTP_REQUESTS = Counter("http_server_requests", "HTTP requests", ["service", "route", "method", "status"])
HTTP_LATENCY = Histogram("http_server_request_duration_seconds", "HTTP latency", ["service", "route", "method"],
                         buckets=BUCKETS)
GRPC_HANDLED = Counter("grpc_server_handled", "gRPC calls handled", ["service", "method", "code"])
GRPC_LATENCY = Histogram("grpc_server_handling_seconds", "gRPC handling time", ["service", "method"], buckets=BUCKETS)

# Events: NFR-PLT-OBS-003/005, NFR-PLT-REL-002/005
CONSUMER_RECORDS = Counter("kafka_consumer_records", "Records consumed", ["group", "topic", "outcome"])
CONSUMER_LATENCY = Histogram("kafka_consumer_processing_seconds", "Record processing time", ["group", "topic"],
                             buckets=BUCKETS)
CONSUMER_LAG = Gauge("kafka_consumergroup_lag_seconds", "Age of the last record taken by the group when consumed",
                     ["group", "topic"])
DLT_RECORDS = Counter("kafka_dlt_records", "Records moved to a dead-letter topic", ["topic"])
OUTBOX_PENDING = Gauge("outbox_pending_events", "Outbox rows not yet published", ["service"])
OUTBOX_OLDEST = Gauge("outbox_oldest_pending_seconds", "Age of the oldest unpublished outbox row", ["service"])

# Models: NFR-PLT-OBS-004
MODEL_REQUESTS = Counter("model_requests", "Model requests", ["service", "model", "version", "outcome"])
MODEL_LATENCY = Histogram("model_latency_seconds", "Model latency", ["service", "model", "version"], buckets=BUCKETS)
MODEL_CONFIDENCE = Histogram("model_confidence", "Model confidence", ["service", "model", "version"],
                             buckets=(0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.85, 0.9, 0.95, 0.99))
MODEL_FALLBACKS = Counter("model_fallback", "Requests answered by a fallback instead of the model", ["service", "model"])

# NFR-PLT-REL-006
HEALTH_READY = Gauge("health_ready", "1 when the service is ready", ["service"])

# Product dashboards
DIAGNOSES = Counter("diagnoses", "Diagnoses by outcome", ["outcome", "crop"])
ASSISTANT_ANSWERS = Counter("assistant_answers", "Assistant turns by outcome", ["outcome", "language"])
# NFR-AST-PERF-001/002 as the farmer sees them: from the question to the first answer token, and to the whole answer
TURN_BUCKETS = (0.25, 0.5, 1, 1.5, 2, 3, 4, 5, 7.5, 10, 15, 20, 30, 60)
ASSISTANT_FIRST_TOKEN = Histogram("assistant_first_token_seconds", "Question to first answer token", ["language"],
                                  buckets=TURN_BUCKETS)
ASSISTANT_ANSWER = Histogram("assistant_answer_seconds", "Question to complete answer", ["language"],
                             buckets=TURN_BUCKETS)
# Labelled so that only market-data-service exports it: a label-less gauge would read 0 (1970) in every service.
INGESTION_LAST_SUCCESS = Gauge("market_ingestion_last_success_timestamp_seconds", "Last successful ingestion run",
                               ["service"])


def split_model(model_version: str) -> tuple[str, str]:
    """`indictrans2-en-indic-200m@1.0.0` → (`indictrans2-en-indic-200m`, `1.0.0`)."""
    model, _, version = model_version.partition("@")
    return model, version or "unknown"


@contextmanager
def model_call(service: str, model: str, version: str):
    """Times one model request and counts its outcome: `ok`, or `error` (and a fallback) when the block raises."""
    start = time.perf_counter()
    try:
        yield
    except (GeneratorExit, asyncio.CancelledError):  # the caller went away: not the model's failure
        MODEL_REQUESTS.labels(service, model, version, "cancelled").inc()
        raise
    except BaseException:
        MODEL_REQUESTS.labels(service, model, version, "error").inc()
        MODEL_FALLBACKS.labels(service, model).inc()  # every model failure is answered by a fallback (§5)
        raise
    finally:
        MODEL_LATENCY.labels(service, model, version).observe(time.perf_counter() - start)
    MODEL_REQUESTS.labels(service, model, version, "ok").inc()


def model_confidence(service: str, model: str, version: str, value: float) -> None:
    MODEL_CONFIDENCE.labels(service, model, version).observe(value)


def model_fallback(service: str, model: str) -> None:
    MODEL_FALLBACKS.labels(service, model).inc()
