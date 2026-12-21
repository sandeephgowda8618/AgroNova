"""Tracing (AGN-DOC-19 §8, §9.3): one OpenTelemetry tracer per service, exported over OTLP to the collector.

Spans are named "HTTP POST /api/v1/diagnoses", "grpc media.GetObject" and "kafka consume
disease.diagnosis.requested.v1". The W3C traceparent travels in HTTP headers, gRPC metadata and the event envelope
(copied by the outbox into Kafka headers, AGN-DOC-06 §8), so one trace spans the request, its synchronous calls and the
asynchronous work it triggers (NFR-PLT-OBS-001). Development samples every trace (parent-based); the collector does
tail sampling for load tests.
"""
import os
from collections.abc import Iterator, Mapping
from contextlib import contextmanager

from opentelemetry import context, propagate, trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased
from opentelemetry.trace import SpanKind, Status, StatusCode

_tracer = trace.get_tracer("agn_common")
_configured = False


def setup_tracing(service: str, version: str, endpoint: str | None = None, ratio: float = 1.0,
                  processor: SpanProcessor | None = None) -> None:
    """Install the tracer provider once per process. Without an endpoint (and no test processor) spans are still
    created, so logs carry trace and span ids, but nothing is exported."""
    global _configured, _tracer
    if _configured:
        return
    provider = TracerProvider(resource=Resource.create({"service.name": service, "service.version": version}),
                              sampler=ParentBased(TraceIdRatioBased(ratio)))
    endpoint = endpoint or os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT")
    if processor is not None:
        provider.add_span_processor(processor)
    elif endpoint:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{endpoint.rstrip('/')}/v1/traces")))
    trace.set_tracer_provider(provider)
    _tracer = provider.get_tracer("agn_common")
    _configured = True


def add_processor(processor: SpanProcessor) -> None:
    """Attach another span processor (tests use an in-memory exporter)."""
    if not _configured:
        setup_tracing("agn-test", "0.0.0", processor=processor)
    else:
        trace.get_tracer_provider().add_span_processor(processor)


def current_ids() -> tuple[str | None, str | None]:
    ctx = trace.get_current_span().get_span_context()
    if not ctx.is_valid:
        return None, None
    return f"{ctx.trace_id:032x}", f"{ctx.span_id:016x}"


def traceparent() -> str | None:
    """The current span as a W3C traceparent, for event envelopes."""
    carrier: dict[str, str] = {}
    propagate.inject(carrier)
    return carrier.get("traceparent")


def inject(metadata: list[tuple[str, str]]) -> list[tuple[str, str]]:
    carrier: dict[str, str] = {}
    propagate.inject(carrier)
    return metadata + list(carrier.items())


@contextmanager
def span(name: str, kind: SpanKind = SpanKind.INTERNAL, carrier: Mapping[str, str] | None = None,
         attributes: dict | None = None) -> Iterator[trace.Span]:
    """A span; with `carrier` (headers, metadata or an envelope) it continues the remote parent's trace."""
    token = context.attach(propagate.extract(dict(carrier))) if carrier is not None else None
    try:
        with _tracer.start_as_current_span(name, kind=kind, attributes=attributes or {},
                                           record_exception=True, set_status_on_exception=True) as s:
            yield s
    finally:
        if token is not None:
            context.detach(token)


def set_error(s: trace.Span, description: str) -> None:
    s.set_status(Status(StatusCode.ERROR, description))
