import json
import time
import uuid

import fakeredis.aioredis
import jwt
import pytest
from agn_common.app import create_app
from agn_common.auth import JwksCache, Principal, TokenVerifier, require_roles
from agn_common.config import ServiceSettings
from agn_common.consumer import PermanentError, process_envelope
from agn_common.db import make_engine, make_sessionmaker
from agn_common.errors import AgnError
from agn_common.events import SchemaError, make_envelope, validate_payload
from agn_common.idempotency import IdempotencyStore
from agn_common.ids import uuid7
from agn_common.outbox import add_event, relay_once
from agn_common.pagination import decode_cursor, encode_cursor
from agn_common.scheduler import LeaderLock
from fastapi import APIRouter, Depends
from fastapi.testclient import TestClient
from sqlalchemy import text

ISS, AUD = "https://identity.agronova.local", "agronova-api"


def token(key, roles=("farmer",), ttl=900, aud=AUD, sub=None):
    now = int(time.time())
    return jwt.encode({"iss": ISS, "aud": aud, "sub": sub or str(uuid7()), "roles": list(roles), "sid": str(uuid7()),
                       "iat": now, "nbf": now, "exp": now + ttl, "jti": uuid.uuid4().hex},
                      key, algorithm="EdDSA", headers={"kid": "test-1", "typ": "at+jwt"})


def test_uuid7_is_version_7_and_time_ordered():
    a, b = uuid7(), uuid7()
    assert a.version == 7 and a.variant == uuid.RFC_4122
    assert a.int >> 80 <= b.int >> 80


def test_cursor_roundtrip_and_invalid():
    assert decode_cursor(encode_cursor({"t": "2026-12-20", "id": "x"})) == {"t": "2026-12-20", "id": "x"}
    with pytest.raises(AgnError):
        decode_cursor("!!!not-base64")


def test_event_schema_validation():
    data = {"user_id": "u", "identity_version": 2, "deleted_at": "2026-12-20T00:00:00Z"}
    validate_payload("identity.user.deleted.v1", data)
    with pytest.raises(SchemaError):
        validate_payload("identity.user.deleted.v1", {"user_id": "u"})
    env = make_envelope("identity.user.deleted.v1", "identity-service", "u", data)
    assert env["specversion"] == "1.0" and env["source"] == "/services/identity-service" and env["subject"] == "u"


async def test_token_verifier(signing_key):
    key, jwks = signing_key
    cache = JwksCache()
    cache.set_keys(jwks)
    redis = fakeredis.aioredis.FakeRedis()
    v = TokenVerifier(cache, ISS, AUD, redis=redis)
    p = await v.verify(token(key, ["FARMER"]))
    assert p.roles == {"farmer"}
    with pytest.raises(AgnError) as e:
        await v.verify(token(key, ttl=-100))
    assert e.value.code == "IDN_TOKEN_EXPIRED"
    with pytest.raises(AgnError):
        await v.verify(token(key, aud="other"))
    await redis.set(f"agn:identity:revoked:user:{p.user_id}", 1)
    with pytest.raises(AgnError):
        await v.verify(p.token)


def _app(signing_key):
    key, jwks = signing_key
    router = APIRouter()

    @router.get("/api/v1/expert-only")
    async def expert_only(p: Principal = Depends(require_roles("expert"))):
        return {"user": p.user_id}

    @router.get("/api/v1/boom")
    async def boom():
        raise AgnError("MKT_ALERT_LIMIT", "Too many alerts.", http_status=409, rule="BR-MKT-004")

    app = create_app(ServiceSettings(service_name="test", log_json=False), [router])
    cache = JwksCache()
    cache.set_keys(jwks)
    app.state.redis = app.state.redis_rl = fakeredis.aioredis.FakeRedis()
    app.state.token_verifier = TokenVerifier(cache, ISS, AUD)
    return app, key


def test_app_error_envelope_roles_and_request_id(signing_key):
    app, key = _app(signing_key)
    with TestClient(app) as c:
        r = c.get("/api/v1/boom", headers={"X-Request-ID": "req-1"})
        assert r.status_code == 409 and r.headers["x-request-id"] == "req-1"
        assert r.headers["content-type"].startswith("application/problem+json")
        assert r.json()["error"] == {"code": "MKT_ALERT_LIMIT", "message": "Too many alerts.", "http_status": 409,
                                     "details": [], "request_id": "req-1", "rule": "BR-MKT-004"}
        assert c.get("/api/v1/expert-only").json()["error"]["code"] == "PLT_UNAUTHENTICATED"
        farmer = {"Authorization": f"Bearer {token(key, ['farmer'])}"}
        assert c.get("/api/v1/expert-only", headers=farmer).status_code == 403
        admin = {"Authorization": f"Bearer {token(key, ['admin'])}"}
        expert = {"Authorization": f"Bearer {token(key, ['expert'])}"}
        # AGN-DOC-06 §5 / AGN-DOC-20 matrix: administrators call every User endpoint, not named-role ones
        assert c.get("/api/v1/expert-only", headers=admin).status_code == 403
        assert c.get("/api/v1/expert-only", headers=expert).status_code == 200
        assert c.get("/nope").json()["error"]["code"] == "PLT_NOT_FOUND"
        assert c.get("/health/live").json()["status"] == "ok"
        body = c.get("/metrics").content.decode()
        assert 'http_server_requests_total{method="GET",route="/api/v1/expert-only",service="test",status="403"}' in body
        assert "health_ready" in body and "http_server_request_duration_seconds_bucket" in body


async def test_idempotency_store():
    store = IdempotencyStore(fakeredis.aioredis.FakeRedis(), "test")
    calls = []

    async def action():
        calls.append(1)
        return 201, {"id": len(calls)}

    k = str(uuid.uuid4())
    assert await store.run("u1", k, {"a": 1}, action) == (201, {"id": 1})
    assert await store.run("u1", k, {"a": 1}, action) == (201, {"id": 1})
    assert len(calls) == 1
    with pytest.raises(AgnError) as e:
        await store.run("u1", k, {"a": 2}, action)
    assert e.value.code == "PLT_IDEMPOTENCY_MISMATCH"


async def test_leader_lock_compare_and_delete():
    r = fakeredis.aioredis.FakeRedis()
    a, b = LeaderLock(r, "market", "ingest"), LeaderLock(r, "market", "ingest")
    assert await a.acquire() and not await b.acquire()
    assert not await b.release() and await a.renew()
    assert await a.release() and await b.acquire()


class FakePublisher:
    def __init__(self, fail=False):
        self.sent, self.fail = [], fail

    async def send_and_wait(self, topic, value, *, key, headers):
        if self.fail:
            raise ConnectionError("broker down")
        self.sent.append((topic, json.loads(value), key, dict(headers)))


async def test_outbox_relay_and_idempotent_consumer(identity_db):
    engine = make_engine(identity_db)
    maker = make_sessionmaker(engine)
    data = {"user_id": "u-1", "identity_version": 3, "deleted_at": "2026-12-20T00:00:00Z"}
    async with maker() as s, s.begin():
        eid = await add_event(s, "identity.user.deleted.v1", "identity-service", "u-1", data)
        with pytest.raises(SchemaError):
            await add_event(s, "identity.user.deleted.v1", "identity-service", "u-1", {"bad": 1})

    async with engine.connect() as conn:  # broker down: nothing is lost, rows stay PENDING
        with pytest.raises(ConnectionError):
            await relay_once(conn, FakePublisher(fail=True))
    pub = FakePublisher()
    async with engine.connect() as conn:
        assert await relay_once(conn, pub) == 1
        assert await relay_once(conn, pub) == 0
    topic, env, key, headers = pub.sent[0]
    assert topic == "identity.user.deleted.v1" and key == b"u-1" and env["id"] == eid
    assert headers["ce_id"] == eid.encode()

    applied = []

    async def handler(session, envelope):
        applied.append(envelope["id"])
        await session.execute(text("SELECT 1"))

    assert await process_envelope(maker, env, handler) is True
    assert await process_envelope(maker, env, handler) is False  # duplicate delivery ignored
    assert applied == [eid]

    async def failing(session, envelope):
        raise RuntimeError("transient")

    env2 = dict(env, id=str(uuid7()))
    with pytest.raises(RuntimeError):
        await process_envelope(maker, env2, failing)
    assert await process_envelope(maker, env2, handler) is True  # failed attempt rolled back its marker
    with pytest.raises(PermanentError):
        await process_envelope(maker, dict(env, id=str(uuid7()), data={}), handler)
    await engine.dispose()


def test_migration_round_trip_keeps_extension_tables():
    """Downgrade to base must not try to drop PostGIS's spatial_ref_sys (regression)."""
    import os
    import subprocess

    from agn_common.migrate import downgrade, upgrade
    from agn_common.testing import PG_ADMIN as ADMIN

    name = f"agn_t_{uuid.uuid4().hex[:8]}"
    base = ADMIN.rsplit("/", 1)[0]
    subprocess.run(["psql", ADMIN, "-qc", f"CREATE DATABASE {name}"], check=True)
    try:
        url = f"{base}/{name}"
        root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
        svc = os.path.join(root, "services", "dealer-service")
        upgrade(svc, url)
        downgrade(svc, url)
        upgrade(svc, url)
        out = subprocess.run(["psql", url, "-Atc", "SELECT count(*) FROM district_centroids"], check=True,
                             capture_output=True, text=True).stdout.strip()
        assert int(out) >= 31
    finally:
        subprocess.run(["psql", ADMIN, "-qc", f"DROP DATABASE {name} WITH (FORCE)"], check=True)
