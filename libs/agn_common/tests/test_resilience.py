"""AGN-DOC-19 §3 resilience policy, with failure injection against a real gRPC server."""
import asyncio
import time

import grpc
import pytest
from agn_common import resilience as rz
from agn_common.app import create_app
from agn_common.config import ServiceSettings
from agn_common.errors import AgnError
from agn_common.grpc import CallRule, ServiceClient, ServiceIdentity, grpc_server, load_call_table
from agn_proto.agronova.messaging.v1 import messaging_pb2 as pb
from agn_proto.agronova.messaging.v1 import messaging_pb2_grpc as pbg
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import APIRouter, Depends
from fastapi.testclient import TestClient

REQ = pb.HasDealerRepliedRequest(farmer_id="f", dealer_id="d1")


class Faulty(pbg.MessagingServicer):
    """Answers according to `mode`: ok, unavailable, invalid or hang; records each call's remaining budget."""

    def __init__(self) -> None:
        self.mode = "ok"
        self.calls = 0
        self.seen_remaining: list[float | None] = []

    async def HasDealerReplied(self, request, context):
        self.calls += 1
        self.seen_remaining.append(rz.remaining())
        if self.mode == "unavailable":
            await context.abort(grpc.StatusCode.UNAVAILABLE, "down")
        if self.mode == "invalid":
            await context.abort(grpc.StatusCode.INVALID_ARGUMENT, '{"code": "PLT_VALIDATION_FAILED"}')
        if self.mode == "hang":
            await asyncio.sleep(10)
        return pb.HasDealerRepliedResponse(replied=True)


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


@pytest.fixture
async def faulty():
    keys = {n: Ed25519PrivateKey.generate() for n in ("messaging-service", "dealer-service")}
    pubs = {n: k.public_key() for n, k in keys.items()}
    ids = {n: ServiceIdentity(n, k, pubs) for n, k in keys.items()}
    servicer = Faulty()
    srv = grpc_server(ids["messaging-service"])
    pbg.add_MessagingServicer_to_server(servicer, srv)
    port = srv.add_insecure_port("127.0.0.1:0")
    await srv.start()

    def client(**rule_overrides) -> ServiceClient:
        rules = None
        if rule_overrides:
            base = {"deadline_s": 0.5, "retries": 2} | rule_overrides
            rules = [CallRule("dealer-service", "messaging-service", frozenset({"HasDealerReplied"}), **base)]
        return ServiceClient(ids["dealer-service"], "messaging-service", f"127.0.0.1:{port}", pbg.MessagingStub, rules)

    yield servicer, client
    await srv.stop(None)


# ---------------------------------------------------------------- retries
async def test_transient_errors_are_retried_up_to_the_budget(faulty):
    servicer, client = faulty
    servicer.mode = "unavailable"
    c = client()
    with pytest.raises(AgnError) as e:
        await c.call("HasDealerReplied", REQ)
    assert e.value.code == "PLT_SERVICE_UNAVAILABLE" and e.value.http_status == 503
    assert servicer.calls == 3  # 1 + retries (2) from the call table


async def test_caller_errors_are_not_retried_and_do_not_trip_the_breaker(faulty):
    servicer, client = faulty
    servicer.mode = "invalid"
    c = client()
    for _ in range(8):
        with pytest.raises(AgnError) as e:
            await c.call("HasDealerReplied", REQ)
        assert e.value.code == "PLT_VALIDATION_FAILED"
    assert servicer.calls == 8
    assert c.breakers["HasDealerReplied"].state == rz.CircuitBreaker.CLOSED


async def test_non_idempotent_methods_are_never_retried(faulty):
    servicer, client = faulty
    servicer.mode = "unavailable"
    c = client(non_idempotent=frozenset({"HasDealerReplied"}))
    with pytest.raises(AgnError):
        await c.call("HasDealerReplied", REQ)
    assert servicer.calls == 1


async def test_a_timed_out_model_call_is_not_retried(faulty):  # RC-048
    servicer, client = faulty
    servicer.mode = "hang"
    c = client(deadline_s=0.2, final_deadline=frozenset({"HasDealerReplied"}))
    with pytest.raises(AgnError):
        await c.call("HasDealerReplied", REQ)
    assert servicer.calls == 1  # the callee is still working on it: a retry would only add load
    servicer.mode = "unavailable"
    with pytest.raises(AgnError):
        await c.call("HasDealerReplied", REQ)
    assert servicer.calls == 1 + 3  # an unavailable callee is still retried


async def test_a_channel_that_reached_another_server_is_resolved_again(faulty):  # RC-048
    servicer, client = faulty
    c = client()
    right = c.target
    other = grpc.aio.server()  # serves no Messaging, like a speech runtime on the speech service's old address
    port = other.add_insecure_port("127.0.0.1:0")
    await other.start()
    try:
        await c.channel.close()  # the channel points at the other server, as after a recreated container
        c.channel = grpc.aio.insecure_channel(f"127.0.0.1:{port}")
        c.stub = pbg.MessagingStub(c.channel)
        assert (await c.call("HasDealerReplied", REQ)).replied  # UNIMPLEMENTED there: resolved again and sent once more
        assert servicer.calls == 1 and c.target == right
    finally:
        await other.stop(None)


def test_full_jitter_backoff_is_bounded():
    assert rz.backoff(1, rng=lambda: 1.0) == pytest.approx(0.1)
    assert rz.backoff(3, rng=lambda: 1.0) == pytest.approx(0.4)
    assert rz.backoff(10, rng=lambda: 1.0) == pytest.approx(1.0)  # cap
    assert rz.backoff(5, rng=lambda: 0.0) == 0.0


# ---------------------------------------------------------------- deadlines
async def test_request_deadline_caps_every_attempt_and_stops_retries(faulty):
    servicer, client = faulty
    servicer.mode = "hang"
    c = client(deadline_s=5.0, retries=3)
    rz.set_deadline(0.3)
    try:
        start = time.monotonic()
        with pytest.raises(AgnError) as e:
            await c.call("HasDealerReplied", REQ)
        elapsed = time.monotonic() - start
    finally:
        rz.request_deadline.set(None)
    assert e.value.code in ("PLT_TIMEOUT", "PLT_SERVICE_UNAVAILABLE")
    assert elapsed < 0.45  # the 5 s per-call deadline never applies past the request's 0.3 s


async def test_no_time_left_means_no_call(faulty):
    servicer, client = faulty
    rz.request_deadline.set(time.monotonic() + 0.01)
    try:
        with pytest.raises(AgnError) as e:
            await client().call("HasDealerReplied", REQ)
    finally:
        rz.request_deadline.set(None)
    assert e.value.code == "PLT_TIMEOUT" and servicer.calls == 0


async def test_callee_runs_with_the_callers_remaining_time(faulty):
    servicer, client = faulty
    await client().call("HasDealerReplied", REQ)  # call table deadline 0.5 s
    left = servicer.seen_remaining[-1]
    # grpc-timeout travels as a rounded value with units, so the callee can see a fraction of a millisecond more
    assert left is not None and 0 < left <= 0.5 + 0.005


def test_per_method_deadlines_from_the_call_table():
    rule = next(r for r in load_call_table() if r.caller == "assistant-service" and r.callee == "speech-language-service")
    assert (rule.deadline_for("Transcribe"), rule.deadline_for("Translate"), rule.deadline_for("Synthesize")) == (10, 3, 8)
    llm = next(r for r in load_call_table() if r.callee == "llm-inference-service")
    assert llm.deadline_for("Generate") == 45  # AGN-DOC-05 §6.1 30 s total; RC-049: 45 s for the 4B model
    media = next(r for r in load_call_table() if r.caller == "speech-language-service" and r.callee == "media-service")
    assert "PutObject" in media.non_idempotent
    knowledge = next(r for r in load_call_table() if r.caller == "assistant-service" and r.callee == "knowledge-service")
    assert knowledge.deadline_for("Search") == 4.0 and knowledge.deadline_for("Score") == 1.5  # RC-045, RC-048
    assert knowledge.final_deadline == frozenset({"Search"})


# ---------------------------------------------------------------- circuit breaker
def test_breaker_opens_after_five_consecutive_failures_then_half_opens_once():
    clock = Clock()
    b = rz.CircuitBreaker(("a", "b", "m1"), clock=clock)
    for _ in range(4):
        assert b.allow()
        b.failure()
    assert b.state == b.CLOSED
    b.failure()
    assert b.state == b.OPEN and not b.allow()
    assert b.retry_after() == 30
    clock.t += 29.9
    assert not b.allow()
    clock.t += 0.2
    assert b.allow() and b.state == b.HALF_OPEN
    assert not b.allow()  # exactly one trial call
    b.failure()
    assert b.state == b.OPEN
    clock.t += 30
    assert b.allow()
    b.success()
    assert b.state == b.CLOSED and b.allow()


def test_breaker_opens_at_half_failures_over_twenty_calls():
    b = rz.CircuitBreaker(("a", "b", "m2"))
    for i in range(19):
        (b.failure if i % 2 else b.success)()
    assert b.state == b.CLOSED  # window not yet full
    b.failure()  # 20 calls, 10 failures
    assert b.state == b.OPEN


def test_abandoned_trial_lets_the_next_call_try():
    clock = Clock()
    b = rz.CircuitBreaker(("a", "b", "m3"), clock=clock)
    for _ in range(5):
        b.failure()
    clock.t += 31
    assert b.allow()
    b.abandon()  # e.g. the request was cancelled before an answer
    assert b.allow()


async def test_open_breaker_answers_at_once_without_calling(faulty):
    servicer, client = faulty
    servicer.mode = "unavailable"
    c = client(retries=0)
    clock = Clock()
    c.breakers["HasDealerReplied"] = rz.CircuitBreaker(("dealer-service", "messaging-service", "HasDealerReplied"), clock=clock)
    for _ in range(5):
        with pytest.raises(AgnError):
            await c.call("HasDealerReplied", REQ)
    calls = servicer.calls
    with pytest.raises(AgnError) as e:
        await c.call("HasDealerReplied", REQ)
    assert servicer.calls == calls  # refused before sending
    assert e.value.code == "PLT_SERVICE_UNAVAILABLE" and e.value.headers["Retry-After"] == "30"
    servicer.mode = "ok"
    clock.t += 30
    assert (await c.call("HasDealerReplied", REQ)).replied  # the half-open trial succeeds and closes it
    assert c.breakers["HasDealerReplied"].state == rz.CircuitBreaker.CLOSED


# ---------------------------------------------------------------- bulkhead
async def test_full_bulkhead_refuses_instead_of_queueing(faulty):
    servicer, client = faulty
    servicer.mode = "hang"
    c = client(deadline_s=1.0, retries=0)
    c.bulkhead = rz.Bulkhead(1)
    first = asyncio.create_task(c.call("HasDealerReplied", REQ))
    await asyncio.sleep(0.05)
    start = time.monotonic()
    with pytest.raises(AgnError) as e:
        await c.call("HasDealerReplied", REQ)
    assert time.monotonic() - start < 0.05 and e.value.code == "PLT_SERVICE_UNAVAILABLE"
    with pytest.raises(AgnError):
        await first
    assert c.bulkhead.active == 0  # the slot is released even when the call fails


def test_bulkhead_sizes_follow_the_policy():
    assert rz.BULKHEADS == {"llm-inference-service": 10, "speech-language-service": 4, "knowledge-service": 8}
    assert rz.DEFAULT_BULKHEAD == 16


# ---------------------------------------------------------------- HTTP side
def test_http_requests_get_a_budget_and_ai_routes_a_longer_one():
    r = APIRouter()

    @r.get("/budget")
    async def budget():
        return {"left": rz.remaining()}

    @r.get("/ai-budget", dependencies=[Depends(rz.extend_deadline_for_ai)])
    async def ai_budget():
        return {"left": rz.remaining()}

    s = ServiceSettings(service_name="t", kafka_enabled=False, jwks_url=None, redis_url="redis://127.0.0.1:1/0",
                        redis_rl_url="redis://127.0.0.1:1/1")
    with TestClient(create_app(s, [r])) as c:
        assert 1.5 < c.get("/budget").json()["left"] <= 2.0
        assert 14.5 < c.get("/ai-budget").json()["left"] <= 15.0
        assert c.get("/health/live").json()["status"] == "ok"
        ready = c.get("/health/ready")
        assert ready.status_code == 200  # Redis is optional: unreachable only marks the service degraded
        assert ready.json()["degraded"] is True
        assert c.get("/health/startup").status_code == 200


# ---------------------------------------------------------------- §9.2 metrics
def _sample(name: str, labels: dict[str, str]) -> float:
    from prometheus_client import REGISTRY
    return REGISTRY.get_sample_value(name, labels) or 0.0


async def test_grpc_server_counts_each_call_by_status_code(faulty):
    servicer, client = faulty
    ok = {"service": "messaging-service", "method": "HasDealerReplied", "code": "OK"}
    bad = ok | {"code": "INVALID_ARGUMENT"}
    before_ok, before_bad = _sample("grpc_server_handled_total", ok), _sample("grpc_server_handled_total", bad)
    await client().call("HasDealerReplied", REQ)
    servicer.mode = "invalid"
    with pytest.raises(AgnError):
        await client().call("HasDealerReplied", REQ)
    assert _sample("grpc_server_handled_total", ok) == before_ok + 1
    assert _sample("grpc_server_handled_total", bad) == before_bad + 1


async def test_fallbacks_and_breaker_state_use_the_documented_names(faulty):
    servicer, client = faulty
    servicer.mode = "unavailable"
    c = client(retries=0)
    for _ in range(5):
        with pytest.raises(AgnError):
            await c.call("HasDealerReplied", REQ)
    labels = {"service": "dealer-service", "dependency": "messaging-service", "method": "HasDealerReplied"}
    assert _sample("resilience_breaker_state", labels) == 2
    before = _sample("resilience_fallback_total", labels)
    rz.record_fallback("dealer-service", "messaging-service", "HasDealerReplied")
    assert _sample("resilience_fallback_total", labels) == before + 1


def test_model_call_counts_outcomes_and_fallbacks():
    from agn_common import metrics
    lab = {"service": "t", "model": "m", "version": "1.0.0"}
    with metrics.model_call("t", *metrics.split_model("m@1.0.0")):
        pass
    with pytest.raises(RuntimeError), metrics.model_call("t", "m", "1.0.0"):
        raise RuntimeError("down")
    assert _sample("model_requests_total", lab | {"outcome": "ok"}) == 1
    assert _sample("model_requests_total", lab | {"outcome": "error"}) == 1
    assert _sample("model_fallback_total", {"service": "t", "model": "m"}) == 1
    assert _sample("model_latency_seconds_count", lab) == 2


def test_no_service_exports_state_it_does_not_own():
    """A label-less gauge reads 0 in every process; for the ingestion timestamp that meant 1970 and a false
    MarketIngestionMissed from every service. Every §9.2 metric must be labelled."""
    from agn_common import metrics
    from prometheus_client.metrics import MetricWrapperBase
    unlabelled = [m._name for m in vars(metrics).values() if isinstance(m, MetricWrapperBase) and not m._labelnames]
    assert unlabelled == []


# ---------------------------------------------------------------- streams
async def test_stream_failures_are_agn_errors(faulty):
    """A streaming call that hits its deadline is PLT_TIMEOUT (504, "try again"), as a unary call is. It surfaced
    as a raw gRPC error, so a slow media-service turned diagnoses into 500s (TS-08 slow-dependency scenario)."""
    from grpc.aio import AioRpcError, Metadata

    class Hanging:
        def __init__(self, _channel) -> None:
            pass

        def GetObject(self, request, timeout=None, metadata=None):  # noqa: N802 (gRPC method name)
            async def items():
                raise AioRpcError(grpc.StatusCode.DEADLINE_EXCEEDED, Metadata(), Metadata(), "Deadline Exceeded")
                yield  # pragma: no cover
            return items()

    _, client = faulty
    c = client()
    c.rule = CallRule("dealer-service", "messaging-service", frozenset({"GetObject"}), deadline_s=0.5, retries=0)
    c.breakers["GetObject"] = rz.CircuitBreaker(("dealer-service", "messaging-service", "GetObject"))
    c.stub = Hanging(None)
    with pytest.raises(AgnError) as e:
        async for _ in c.stream("GetObject", REQ):
            pass
    assert e.value.code == "PLT_TIMEOUT" and e.value.http_status == 504
