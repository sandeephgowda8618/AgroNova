"""AGN-DOC-19 §9.1 logs and §9.3 traces: one trace spans HTTP, gRPC and Kafka hops; logs carry its ids, no secrets."""
import json

import pytest
from agn_common import telemetry
from agn_common.app import create_app
from agn_common.config import ServiceSettings
from agn_common.consumer import process_envelope
from agn_common.events import make_envelope
from agn_common.grpc import CallRule, ServiceClient, ServiceIdentity, grpc_server
from agn_common.logging import configure_logging, get_logger, redact
from agn_proto.agronova.messaging.v1 import messaging_pb2 as pb
from agn_proto.agronova.messaging.v1 import messaging_pb2_grpc as pbg
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import APIRouter
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

EXPORTER = InMemorySpanExporter()
telemetry.add_processor(SimpleSpanProcessor(EXPORTER))


@pytest.fixture(autouse=True)
def clear():
    EXPORTER.clear()


class Echo(pbg.MessagingServicer):
    async def HasDealerReplied(self, request, context):
        return pb.HasDealerRepliedResponse(replied=True)


async def test_one_trace_spans_http_grpc_and_the_event_it_publishes(monkeypatch):
    keys = {n: Ed25519PrivateKey.generate() for n in ("messaging-service", "dealer-service")}
    pubs = {n: k.public_key() for n, k in keys.items()}
    ids = {n: ServiceIdentity(n, k, pubs) for n, k in keys.items()}
    srv = grpc_server(ids["messaging-service"])
    pbg.add_MessagingServicer_to_server(Echo(), srv)
    port = srv.add_insecure_port("127.0.0.1:0")
    await srv.start()
    rules = [CallRule("dealer-service", "messaging-service", frozenset({"HasDealerReplied"}), deadline_s=1, retries=0)]
    client = ServiceClient(ids["dealer-service"], "messaging-service", f"127.0.0.1:{port}", pbg.MessagingStub, rules)
    envelopes = []

    with telemetry.span("HTTP POST /api/v1/dealers/{dealer_id}/reviews", telemetry.SpanKind.SERVER):
        await client.call("HasDealerReplied", pb.HasDealerRepliedRequest(farmer_id="f", dealer_id="d"))
        envelopes.append(make_envelope("dealer.review.created.v1", "dealer-service", "d", {},
                                       traceparent=telemetry.traceparent()))
    await srv.stop(None)

    async def fake_apply(maker, envelope, handler):  # no database here; process_envelope owns the span
        return True
    monkeypatch.setattr("agn_common.consumer._apply", fake_apply)
    monkeypatch.setattr("agn_common.consumer.validate_payload", lambda *a: None)
    await process_envelope(None, envelopes[0], None)

    spans = {s.name: s for s in EXPORTER.get_finished_spans()}
    assert set(spans) >= {"HTTP POST /api/v1/dealers/{dealer_id}/reviews", "grpc messaging.HasDealerReplied",
                          "kafka consume dealer.review.created.v1"}
    assert len({s.context.trace_id for s in spans.values()}) == 1
    names = [s.name for s in EXPORTER.get_finished_spans()]
    assert names.count("grpc messaging.HasDealerReplied") == 2  # client and server


def test_http_span_uses_the_route_template_and_continues_the_callers_trace():
    router = APIRouter(prefix="/api/v1")

    @router.get("/diagnoses/{diagnosis_id}")
    async def get_one(diagnosis_id: str):
        return {"id": diagnosis_id}

    app = create_app(ServiceSettings(service_name="t", database_url=None), [router])
    parent = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"
    with TestClient(app) as c:
        c.get("/api/v1/diagnoses/abc", headers={"traceparent": parent})
        c.get("/health/live")
    spans = EXPORTER.get_finished_spans()
    assert [s.name for s in spans] == ["HTTP GET /api/v1/diagnoses/{diagnosis_id}"]  # health checks are not traced
    assert f"{spans[0].context.trace_id:032x}" == "4bf92f3577b34da6a3ce929d0e0e4736"
    assert spans[0].attributes["http.route"] == "/api/v1/diagnoses/{diagnosis_id}"


def test_log_lines_have_the_required_fields_and_no_personal_data(capsys):
    configure_logging("disease-service", version="1.0.0")
    log = get_logger("agn.test")
    with telemetry.span("work"):
        trace_id, span_id = telemetry.current_ids()
        log.info("diagnosis for farmer +91 98450 12345 mail a.b@example.com", otp="123456",
                 note="token=abc.def password: hunter2", tokens_per_second=40)
    line = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert {"ts", "level", "service", "version", "logger", "msg", "trace_id", "span_id"} <= set(line)
    assert (line["trace_id"], line["span_id"], line["logger"]) == (trace_id, span_id, "agn.test")
    assert line["msg"] == "diagnosis for farmer [mobile] mail [email]"
    assert line["otp"] == "[redacted]" and line["note"] == "token=[redacted] password: [redacted]"
    assert line["tokens_per_second"] == 40
    assert redact("Bearer eyJhbGciOi.eyJzdWIiOi.c2lnbmF0dXJl") == "Bearer [jwt]"
