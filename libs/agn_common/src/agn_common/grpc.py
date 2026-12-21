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
_RETRYABLE = {grpc.StatusCode.UNAVAILABLE, grpc.StatusCode.DEADLINE_EXCEEDED, grpc.StatusCode.RESOURCE_EXHAUSTED}


@dataclass(frozen=True)
class CallRule:
    caller: str
    callee: str
    methods: frozenset[str]
    deadline_s: float
    retries: int


def load_call_table(path: pathlib.Path = CALL_TABLE) -> list[CallRule]:
    data = json.loads(path.read_text())
    return [CallRule(c["caller"], c["callee"], frozenset(c["methods"]), float(c["deadline_s"]), int(c["retries"]))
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
        return await continuation(details)


def _deny_handler(reason: str):
    async def deny(request, context):
        await context.abort(grpc.StatusCode.PERMISSION_DENIED, json.dumps({"code": "PLT_FORBIDDEN", "message": reason}))

    return grpc.unary_unary_rpc_method_handler(deny)


class ServiceClient:
    """Calls another service with credentials, the call-table deadline and bounded retries on transient errors."""

    def __init__(self, identity: ServiceIdentity, callee: str, target: str, stub_factory: Callable,
                 rules: list[CallRule] | None = None, channel: grpc.aio.Channel | None = None) -> None:
        rules = rules if rules is not None else load_call_table()
        rule = next((r for r in rules if r.caller == identity.name and r.callee == callee), None)
        if rule is None:
            raise RuntimeError(f"{identity.name} -> {callee} is not in the call table")
        self.identity, self.callee, self.rule = identity, callee, rule
        self.channel = channel or grpc.aio.insecure_channel(target)
        self.stub = stub_factory(self.channel)

    def metadata(self) -> list[tuple[str, str]]:
        md = [("authorization", f"Bearer {self.identity.token_for(self.callee)}"),
              ("x-caller-service", self.identity.name)]
        if (rid := request_id_var.get()) is not None:
            md.append(("x-request-id", rid))
        return md

    async def call(self, method: str, request, *, deadline_s: float | None = None):
        if method not in self.rule.methods:
            raise RuntimeError(f"{method} not allowed for {self.identity.name} -> {self.callee}")
        fn = getattr(self.stub, method)
        attempt = 0
        while True:
            try:
                return await fn(request, timeout=deadline_s or self.rule.deadline_s, metadata=self.metadata())
            except grpc.aio.AioRpcError as exc:
                if exc.code() in _RETRYABLE and attempt < self.rule.retries:
                    attempt += 1
                    await asyncio.sleep(0.05 * 2 ** attempt)
                    continue
                raise to_agn_error(exc) from exc

    def stream(self, method: str, request, *, deadline_s: float | None = None):
        if method not in self.rule.methods:
            raise RuntimeError(f"{method} not allowed for {self.identity.name} -> {self.callee}")
        return getattr(self.stub, method)(request, timeout=deadline_s or self.rule.deadline_s, metadata=self.metadata())

    async def close(self) -> None:
        await self.channel.close()


def to_agn_error(exc: grpc.aio.AioRpcError) -> AgnError:
    try:
        body = json.loads(exc.details() or "{}")
    except ValueError:
        body = {}
    code, status = _FROM_GRPC.get(exc.code(), ("PLT_INTERNAL", 500))
    return AgnError(body.get("code", code), body.get("message"), http_status=status)


def grpc_server(identity: ServiceIdentity, rules: list[CallRule] | None = None) -> grpc.aio.Server:
    return grpc.aio.server(interceptors=[AuthInterceptor(identity, rules if rules is not None else load_call_table())])
