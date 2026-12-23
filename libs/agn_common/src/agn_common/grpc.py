"""Internal gRPC (ADR-004) with service credentials (AGN-DOC-20 §5.3).

Each service holds an Ed25519 key. A caller sends `authorization: Bearer <jwt>` (iss = sub = caller, aud = callee,
exp 5 min) plus `x-caller-service` and `x-request-id`. The callee verifies the signature and audience, then checks
the (caller, callee, method) triple against contracts/call_table.json; anything else is PERMISSION_DENIED.
"""
import asyncio
import json
import os
import pathlib
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import grpc
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from agn_common import metrics, telemetry
from agn_common import resilience as rz
from agn_common.errors import AgnError
from agn_common.logging import get_logger, request_id_var

log = get_logger(__name__)
CALL_TABLE = pathlib.Path(
    os.environ.get("AGN_CALL_TABLE") or pathlib.Path(__file__).resolve().parents[4] / "contracts" / "call_table.json")
TOKEN_TTL_S = 300

# AGN-DOC-06 §4.3: error code -> gRPC status (and back)
_TO_GRPC = {401: grpc.StatusCode.UNAUTHENTICATED, 403: grpc.StatusCode.PERMISSION_DENIED,
            404: grpc.StatusCode.NOT_FOUND, 409: grpc.StatusCode.FAILED_PRECONDITION,
            413: grpc.StatusCode.INVALID_ARGUMENT, 415: grpc.StatusCode.INVALID_ARGUMENT,
            422: grpc.StatusCode.INVALID_ARGUMENT, 429: grpc.StatusCode.RESOURCE_EXHAUSTED,
            503: grpc.StatusCode.UNAVAILABLE, 504: grpc.StatusCode.DEADLINE_EXCEEDED}
_FROM_GRPC = {grpc.StatusCode.INVALID_ARGUMENT: ("PLT_VALIDATION_FAILED", 422),
              grpc.StatusCode.UNAUTHENTICATED: ("PLT_UNAUTHENTICATED", 401),
              grpc.StatusCode.PERMISSION_DENIED: ("PLT_FORBIDDEN", 403),
              grpc.StatusCode.NOT_FOUND: ("PLT_NOT_FOUND", 404),
              grpc.StatusCode.ALREADY_EXISTS: ("PLT_CONFLICT", 409),
              grpc.StatusCode.ABORTED: ("PLT_CONFLICT", 409),
              grpc.StatusCode.FAILED_PRECONDITION: ("PLT_CONFLICT", 409),
              grpc.StatusCode.RESOURCE_EXHAUSTED: ("PLT_SERVICE_UNAVAILABLE", 503),
              grpc.StatusCode.UNAVAILABLE: ("PLT_SERVICE_UNAVAILABLE", 503),
              grpc.StatusCode.DEADLINE_EXCEEDED: ("PLT_TIMEOUT", 504)}
# AGN-DOC-19 §3.1: only these are retried; caller errors (INVALID_ARGUMENT, PERMISSION_DENIED, NOT_FOUND…) are
# never retried and never count against the breaker.
_RETRYABLE = {grpc.StatusCode.UNAVAILABLE, grpc.StatusCode.DEADLINE_EXCEEDED}
_BREAKER_FAILURES = _RETRYABLE | {grpc.StatusCode.RESOURCE_EXHAUSTED, grpc.StatusCode.INTERNAL, grpc.StatusCode.UNKNOWN}


@dataclass(frozen=True)
class CallRule:
    caller: str
    callee: str
    methods: frozenset[str]
    deadline_s: float
    retries: int
    method_deadlines: dict[str, float] = field(default_factory=dict)  # per-RPC deadlines where §6.1 lists several
    non_idempotent: frozenset[str] = frozenset()                       # never retried
    # RC-048: not retried after DEADLINE_EXCEEDED. The callee is still computing the first attempt (a model-backed
    # search keeps running after the client gives up), so a retry doubles the load at the moment it is too high.
    final_deadline: frozenset[str] = frozenset()

    def deadline_for(self, method: str) -> float:
        return self.method_deadlines.get(method, self.deadline_s)


def load_call_table(path: pathlib.Path = CALL_TABLE) -> list[CallRule]:
    data = json.loads(path.read_text())
    return [CallRule(c["caller"], c["callee"], frozenset(c["methods"]), float(c["deadline_s"]), int(c["retries"]),
                     {k: float(v) for k, v in c.get("method_deadlines_s", {}).items()},
                     frozenset(c.get("non_idempotent", [])), frozenset(c.get("final_deadline", [])))
            for c in data["calls"]]


@dataclass
class ServiceIdentity:
    """This service's private key and the public keys of every other service."""

    name: str
    private_key: Ed25519PrivateKey
    public_keys: dict[str, Ed25519PublicKey] = field(default_factory=dict)

    @classmethod
    def load(cls, name: str, secrets_dir: str) -> "ServiceIdentity":
        """secrets_dir/<name>/service.pem (private) and secrets_dir/public/<service>.pub (all public keys)."""
        d = pathlib.Path(secrets_dir)
        priv = serialization.load_pem_private_key((d / name / "service.pem").read_bytes(), password=None)
        assert isinstance(priv, Ed25519PrivateKey)
        pubs = {}
        for f in (d / "public").glob("*.pub"):
            key = serialization.load_pem_public_key(f.read_bytes())
            assert isinstance(key, Ed25519PublicKey)
            pubs[f.stem] = key
        return cls(name, priv, pubs)

    def token_for(self, callee: str) -> str:
        now = int(time.time())
        return jwt.encode({"iss": self.name, "sub": self.name, "aud": callee, "iat": now, "exp": now + TOKEN_TTL_S},
                          self.private_key, algorithm="EdDSA")


def raise_grpc(context, exc: AgnError):
    """Inside a servicer: abort with the AGN error code as details (domain = agronova)."""
    return context.abort(_TO_GRPC.get(exc.http_status, grpc.StatusCode.INTERNAL),
                         json.dumps({"code": exc.code, "message": exc.message}))


class AuthInterceptor(grpc.aio.ServerInterceptor):
    def __init__(self, identity: ServiceIdentity, rules: list[CallRule]) -> None:
        self.identity = identity
        self.allowed = {(r.caller, m) for r in rules if r.callee == identity.name for m in r.methods}

    async def intercept_service(self, continuation, details):
        method = details.method.rsplit("/", 1)[-1]
        if details.method.startswith("/grpc.health."):
            return await continuation(details)
        md = dict(details.invocation_metadata or ())
        caller = md.get("x-caller-service", "")
        token = md.get("authorization", "").removeprefix("Bearer ").strip()
        reason = None
        key = self.identity.public_keys.get(caller)
        if key is None or not token:
            reason = "unknown caller"
        else:
            try:
                claims = jwt.decode(token, key, algorithms=["EdDSA"], audience=self.identity.name, leeway=30)
                if claims.get("iss") != caller:
                    reason = "issuer mismatch"
            except jwt.InvalidTokenError as exc:
                reason = f"invalid token: {exc}"
        if reason is None and (caller, method) not in self.allowed:
            reason = f"{caller} may not call {method}"
        if reason is not None:
            log.warning("grpc_call_denied", caller=caller, method=method, reason=reason)
            return _deny_handler(reason)
        request_id_var.set(md.get("x-request-id"))
        return _instrumented(await continuation(details), self.identity.name, method)


def _status(context, exc: BaseException | None) -> str:
    if exc is None:
        return "OK"
    code = context.code() if hasattr(context, "code") else None
    if isinstance(code, grpc.StatusCode):
        return code.name
    return "CANCELLED" if isinstance(exc, asyncio.CancelledError) else "INTERNAL"


def _instrumented(handler, service: str, method: str):
    """Run the handler with the caller's remaining time as the request deadline (AGN-DOC-19 §3.1), so calls it makes
    downstream can never outlive the call that caused them, and count it (grpc_server_handled_total, §9.2). The
    deadline is set inside the handler, in the handler's own task."""
    if handler is None:
        return None

    short = service.removesuffix("-service")

    def enter(context):
        left = context.time_remaining()
        if left is not None:
            rz.set_deadline(left)
        carrier = {k: v for k, v in (context.invocation_metadata() or ()) if isinstance(v, str)}
        sp = telemetry.span(f"grpc {short}.{method}", telemetry.SpanKind.SERVER, carrier=carrier,
                            attributes={"rpc.system": "grpc", "rpc.method": method})
        sp.__enter__()
        return time.perf_counter(), sp

    def leave(context, started, exc: BaseException | None) -> None:
        start, sp = started
        code = _status(context, exc)
        metrics.GRPC_HANDLED.labels(service, method, code).inc()
        metrics.GRPC_LATENCY.labels(service, method).observe(time.perf_counter() - start)
        if exc is not None and code not in ("OK",):
            sp.__exit__(type(exc), exc, exc.__traceback__)
        else:
            sp.__exit__(None, None, None)

    if handler.unary_unary:
        inner = handler.unary_unary

        async def unary_unary(request, context):
            start, exc = enter(context), None
            try:
                return await inner(request, context)
            except BaseException as e:
                exc = e
                raise
            finally:
                leave(context, start, exc)
        return grpc.unary_unary_rpc_method_handler(unary_unary, request_deserializer=handler.request_deserializer,
                                                   response_serializer=handler.response_serializer)
    if handler.unary_stream:
        inner_stream = handler.unary_stream

        async def unary_stream(request, context):
            start, exc = enter(context), None
            try:
                async for item in inner_stream(request, context):
                    yield item
            except BaseException as e:
                exc = e
                raise
            finally:
                leave(context, start, exc)
        return grpc.unary_stream_rpc_method_handler(unary_stream, request_deserializer=handler.request_deserializer,
                                                    response_serializer=handler.response_serializer)
    return handler


def _deny_handler(reason: str):
    async def deny(request, context):
        await context.abort(grpc.StatusCode.PERMISSION_DENIED, json.dumps({"code": "PLT_FORBIDDEN", "message": reason}))

    return grpc.unary_unary_rpc_method_handler(deny)


class ServiceClient:
    """Calls another service with credentials and the AGN-DOC-19 §3.1 policy: per-attempt deadline of
    min(call-table deadline, remaining request time); retries only on UNAVAILABLE / DEADLINE_EXCEEDED for idempotent
    methods, with full-jitter backoff and never with < 50 ms left; a circuit breaker per method; a bulkhead per
    dependency. Open breakers and full bulkheads answer at once with PLT_SERVICE_UNAVAILABLE."""

    def __init__(self, identity: ServiceIdentity, callee: str, target: str, stub_factory: Callable,
                 rules: list[CallRule] | None = None, channel: grpc.aio.Channel | None = None) -> None:
        rules = rules if rules is not None else load_call_table()
        rule = next((r for r in rules if r.caller == identity.name and r.callee == callee), None)
        if rule is None:
            raise RuntimeError(f"{identity.name} -> {callee} is not in the call table")
        self.identity, self.callee, self.rule = identity, callee, rule
        self.target, self._stub_factory = target, stub_factory
        self.channel = channel or grpc.aio.insecure_channel(target)
        self.stub = stub_factory(self.channel)
        self.breakers = {m: rz.CircuitBreaker((identity.name, callee, m)) for m in rule.methods}
        self.bulkhead = rz.Bulkhead(rz.BULKHEADS.get(callee, rz.DEFAULT_BULKHEAD))

    def metadata(self) -> list[tuple[str, str]]:
        md = [("authorization", f"Bearer {self.identity.token_for(self.callee)}"),
              ("x-caller-service", self.identity.name)]
        if (rid := request_id_var.get()) is not None:
            md.append(("x-request-id", rid))
        return telemetry.inject(md)  # traceparent in gRPC metadata (§9.3)

    def _admit(self, method: str) -> rz.CircuitBreaker:
        if method not in self.rule.methods:
            raise RuntimeError(f"{method} not allowed for {self.identity.name} -> {self.callee}")
        labels = (self.identity.name, self.callee, method)
        breaker = self.breakers[method]
        if not breaker.allow():
            rz.REJECTED.labels(*labels, "breaker_open").inc()
            raise rz.unavailable(self.callee, "circuit open", breaker.retry_after())
        if not self.bulkhead.try_acquire():
            rz.REJECTED.labels(*labels, "bulkhead_full").inc()
            breaker.abandon()  # a half-open trial that never went out
            raise rz.unavailable(self.callee, "too many concurrent calls")
        return breaker

    def _timeout(self, method: str, deadline_s: float | None) -> float:
        timeout = rz.attempt_timeout(deadline_s or self.rule.deadline_for(method))
        if timeout < rz.MIN_ATTEMPT_S:
            raise AgnError("PLT_TIMEOUT", f"No time left to call {self.callee}.{method}.", http_status=504)
        return timeout

    @staticmethod
    def _record(breaker: rz.CircuitBreaker, exc: grpc.aio.AioRpcError) -> None:
        if exc.code() in _BREAKER_FAILURES:
            breaker.failure()
        else:
            breaker.success()  # the dependency answered; the request itself was wrong

    async def call(self, method: str, request, *, deadline_s: float | None = None):
        with telemetry.span(f"grpc {self.callee.removesuffix('-service')}.{method}", telemetry.SpanKind.CLIENT,
                            attributes={"rpc.system": "grpc", "rpc.method": method, "peer.service": self.callee}):
            return await self._call(method, request, deadline_s)

    async def _call(self, method: str, request, deadline_s: float | None):
        breaker = self._admit(method)
        fn = getattr(self.stub, method)
        retries = 0 if method in self.rule.non_idempotent else self.rule.retries
        attempt, verdict, moved = 0, False, False
        try:
            while True:
                timeout = self._timeout(method, deadline_s)
                try:
                    result = await fn(request, timeout=timeout, metadata=self.metadata())
                except grpc.aio.AioRpcError as exc:
                    if exc.code() == grpc.StatusCode.UNIMPLEMENTED and not moved:
                        # RC-048: the callee serves this method (call table), so the channel reached another server:
                        # after containers are recreated an old address can belong to a different one on the same
                        # port. Resolve the name again and send once more; the request never ran.
                        moved = True
                        await self.reconnect()
                        fn = getattr(self.stub, method)
                        continue
                    self._record(breaker, exc)
                    verdict = True
                    final = exc.code() == grpc.StatusCode.DEADLINE_EXCEEDED and method in self.rule.final_deadline
                    if exc.code() in _RETRYABLE and not final and attempt < retries and breaker.allow() \
                            and await rz.sleep_backoff(attempt + 1):
                        attempt += 1
                        verdict = False
                        rz.RETRIES.labels(self.identity.name, self.callee, method).inc()
                        continue
                    raise to_agn_error(exc) from exc
                breaker.success()
                verdict = True
                return result
        finally:
            if not verdict:
                breaker.abandon()
            self.bulkhead.release()

    async def stream(self, method: str, request, *, deadline_s: float | None = None):
        """Server stream, consumed with `async for`. Stream RPCs are not retried (their items may already have been
        used); the bulkhead slot is held until the stream ends. Failures surface as AgnError, as for unary calls
        (PLT_TIMEOUT, PLT_SERVICE_UNAVAILABLE, ...): a raw gRPC error became a 500 in every streaming caller."""
        breaker = self._admit(method)
        verdict = False
        try:
            call = getattr(self.stub, method)(request, timeout=self._timeout(method, deadline_s),
                                              metadata=self.metadata())
            async for item in call:
                yield item
            breaker.success()
            verdict = True
        except grpc.aio.AioRpcError as exc:
            if exc.code() == grpc.StatusCode.UNIMPLEMENTED:
                await self.reconnect()  # as in _call; a stream is not resent, the next one goes to the right server
            self._record(breaker, exc)
            verdict = True
            raise to_agn_error(exc) from exc
        finally:
            if not verdict:
                breaker.abandon()
            self.bulkhead.release()

    async def close(self) -> None:
        await self.channel.close()

    async def reconnect(self) -> None:
        """A fresh channel, so the target's name is resolved again (RC-048: after containers are recreated, an old
        address can belong to a different container on the same port)."""
        old = self.channel
        self.channel = grpc.aio.insecure_channel(self.target)
        self.stub = self._stub_factory(self.channel)
        await old.close()


def to_agn_error(exc: grpc.aio.AioRpcError) -> AgnError:
    try:
        body = json.loads(exc.details() or "{}")
    except ValueError:
        body = {}
    code, status = _FROM_GRPC.get(exc.code(), ("PLT_INTERNAL", 500))
    return AgnError(body.get("code", code), body.get("message"), http_status=status)


def grpc_server(identity: ServiceIdentity, rules: list[CallRule] | None = None) -> grpc.aio.Server:
    return grpc.aio.server(interceptors=[AuthInterceptor(identity, rules if rules is not None else load_call_table())])
