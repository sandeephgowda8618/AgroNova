"""Acceptance tests TC-IDN-* for identity-service against a real PostgreSQL schema."""
import uuid

import jwt

PW = "Kharif-monsoon-2026"


def register(c, email="ravi@example.in", mobile=None, password=PW):
    return c.post("/api/v1/auth/register", json={"email": email, "mobile": mobile, "password": password,
                                                  "display_name": "Ravi", "language": "kn"})


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def login(c, identifier, password=PW, ip="10.0.0.1"):
    return c.post("/api/v1/auth/login", json={"identifier": identifier, "password": password},
                  headers={"X-Forwarded-For": ip})


def admin_token(c):
    return login(c, "admin@agronova.local", "Krishi-control-2026").json()["access_token"]


def test_register_assigns_farmer_and_rejects_duplicates(client, db):  # TC-IDN-001, BR-IDN-001
    r = register(client, mobile="98450 12345")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["roles"] == ["farmer"]
    claims = jwt.decode(body["access_token"], options={"verify_signature": False})
    assert claims["aud"] == "agronova-api" and claims["exp"] - claims["iat"] == 900
    assert jwt.get_unverified_header(body["access_token"])["alg"] == "EdDSA"
    assert db.execute("SELECT mobile_e164 FROM users WHERE email = 'ravi@example.in'").fetchone()[0] == "+919845012345"
    dup = register(client, email="RAVI@example.in")
    assert dup.status_code == 409 and dup.json()["error"]["code"] == "IDN_DUPLICATE_ACCOUNT"
    assert register(client, email="other@example.in", mobile="+919845012345").status_code == 409
    events = [r[0] for r in db.execute("SELECT event_type FROM outbox_events ORDER BY seq")]
    assert events.count("identity.user.registered.v1") == 2  # bootstrap admin + ravi


def test_password_policy(client):  # BR-IDN-002
    for pw, reason in [("short1", "TOO_SHORT"), ("onlyletterslong", "NEEDS_LETTER_AND_DIGIT"),
                       ("password123", "COMMONLY_BREACHED"), ("ravi-secret-99", "CONTAINS_IDENTIFIER")]:
        r = register(client, password=pw)
        assert r.status_code == 422 and r.json()["error"]["code"] == "IDN_WEAK_PASSWORD"
        assert reason in [d["reason"] for d in r.json()["error"]["details"]], pw


def test_login_refresh_rotation_and_reuse(client):  # TC-IDN-002, BR-IDN-003
    register(client)
    r = login(client, "ravi@example.in")
    assert r.status_code == 200
    first = r.json()["refresh_token"]
    r2 = client.post("/api/v1/auth/refresh", json={"refresh_token": first})
    assert r2.status_code == 200
    second = r2.json()["refresh_token"]
    reuse = client.post("/api/v1/auth/refresh", json={"refresh_token": first})
    assert reuse.status_code == 401 and reuse.json()["error"]["code"] == "IDN_TOKEN_REUSED"
    # the whole family is revoked, including the legitimately rotated token
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": second}).status_code == 401
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": "nonsense-token"}).json()["error"]["code"] == \
        "IDN_TOKEN_EXPIRED"


def test_logout_revokes_session_immediately(client):
    register(client)
    tok = login(client, "ravi@example.in").json()
    assert client.get("/api/v1/verifications/me", headers=auth(tok["access_token"])).status_code == 200
    assert client.post("/api/v1/auth/logout", headers=auth(tok["access_token"])).status_code == 204
    assert client.get("/api/v1/verifications/me", headers=auth(tok["access_token"])).status_code == 401
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": tok["refresh_token"]}).status_code == 401


def test_session_limit_revokes_oldest(client):  # BR-IDN-003: max 5 sessions
    register(client)
    sessions = [login(client, "ravi@example.in").json()["refresh_token"] for _ in range(6)]
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": sessions[0]}).status_code == 401
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": sessions[1]}).status_code == 200


def test_account_and_ip_lockout(client):  # BR-IDN-006
    register(client)
    for _ in range(5):
        assert login(client, "ravi@example.in", "Wrong-pass-123").status_code == 401
    locked = login(client, "ravi@example.in")
    assert locked.status_code == 423 and locked.json()["error"]["code"] == "IDN_ACCOUNT_LOCKED"
    assert int(locked.headers["retry-after"]) > 0
    for _ in range(20):
        login(client, "nobody@example.in", "Wrong-pass-123", ip="10.9.9.9")
    blocked = login(client, "admin@agronova.local", "Krishi-control-2026", ip="10.9.9.9")
    assert blocked.status_code == 423
    assert login(client, "admin@agronova.local", "Krishi-control-2026", ip="10.1.1.1").status_code == 200


def test_unknown_and_wrong_password_look_identical(client):
    register(client)
    a = login(client, "ravi@example.in", "Wrong-pass-123").json()["error"]
    b = login(client, "ghost@example.in", "Wrong-pass-123").json()["error"]
    assert (a["code"], a["message"]) == (b["code"], b["message"])


def test_password_reset_flow(client, db):  # TC-IDN-007, BR-IDN-004
    register(client)
    old = login(client, "ravi@example.in").json()
    ack1 = client.post("/api/v1/auth/password-reset/request", json={"identifier": "ravi@example.in"})
    ack2 = client.post("/api/v1/auth/password-reset/request", json={"identifier": "ghost@example.in"})
    assert ack1.status_code == ack2.status_code == 202 and ack1.json() == ack2.json()
    mails = client.app_state.mailer.outbox
    assert len(mails) == 1
    token = mails[0].get_content().split("token=")[1].split()[0]
    weak = client.post("/api/v1/auth/password-reset/confirm", json={"token": token, "new_password": "short"})
    assert weak.status_code == 422
    ok = client.post("/api/v1/auth/password-reset/confirm", json={"token": token, "new_password": "Rabi-season-2027"})
    assert ok.status_code == 204
    again = client.post("/api/v1/auth/password-reset/confirm", json={"token": token, "new_password": "Rabi-season-2028"})
    assert again.json()["error"]["code"] == "IDN_RESET_TOKEN_INVALID"
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": old["refresh_token"]}).status_code == 401
    assert login(client, "ravi@example.in", "Rabi-season-2027").status_code == 200
    for _ in range(3):
        client.post("/api/v1/auth/password-reset/request", json={"identifier": "ravi@example.in"})
    assert len(mails) == 3  # 3 per hour in total: 1 earlier + 2 more delivered, the 4th silently capped


def test_verification_and_admin_decision(client, db):  # TC-IDN-003, BR-IDN-005, UC-IDN-05, FR-DLR-002
    farmer = register(client).json()
    h = auth(farmer["access_token"])
    bad = client.post("/api/v1/verifications", json={"role": "expert", "evidence": {}, "document_media_ids": []},
                      headers=h)
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "IDN_EVIDENCE_INVALID"
    body = {"role": "dealer", "evidence": {"licences": [{"category": "seed", "number": "KA-SD-1"}],
                                           "shop_address": "APMC Yard, Tumakuru"},
            "document_media_ids": [str(uuid.uuid4())]}
    key = str(uuid.uuid4())
    app1 = client.post("/api/v1/verifications", json=body, headers={**h, "Idempotency-Key": key})
    assert app1.status_code == 201, app1.text
    replay = client.post("/api/v1/verifications", json=body, headers={**h, "Idempotency-Key": key})
    assert replay.json()["id"] == app1.json()["id"]
    dup = client.post("/api/v1/verifications", json=body, headers=h)
    assert dup.status_code == 409
    assert client.get("/api/v1/admin/verifications", headers=h).status_code == 403
    ah = auth(admin_token(client))
    q = client.get("/api/v1/admin/verifications", headers=ah).json()
    assert [i["id"] for i in q["items"]] == [app1.json()["id"]]
    d = client.post(f"/api/v1/admin/verifications/{app1.json()['id']}/decision",
                    json={"decision": "approved", "reason": "Licence checked"}, headers=ah)
    assert d.status_code == 200 and d.json()["status"] == "approved"
    again = client.post(f"/api/v1/admin/verifications/{app1.json()['id']}/decision",
                        json={"decision": "rejected", "reason": "x" * 5}, headers=ah)
    assert again.status_code == 409
    roles = login(client, "ravi@example.in").json()["roles"]
    assert roles == ["dealer", "farmer"]
    evt = db.execute("SELECT payload FROM outbox_events WHERE event_type = 'identity.verification.decided.v1'").fetchone()
    assert evt[0]["data"]["categories"] == ["seed"] and evt[0]["data"]["decision"] == "approved"


def test_suspension_blocks_tokens_and_audit_is_queryable(client, db):  # FR-IDN-009, FR-IDN-010, FR-IDN-006
    farmer = register(client).json()
    ah = auth(admin_token(client))
    r = client.post(f"/api/v1/admin/users/{farmer['user_id']}/suspension", json={"reason": "spam reports"}, headers=ah)
    assert r.status_code == 200
    assert client.get("/api/v1/verifications/me", headers=auth(farmer["access_token"])).status_code == 401
    assert login(client, "ravi@example.in").status_code == 403
    assert client.delete(f"/api/v1/admin/users/{farmer['user_id']}/suspension", headers=ah).status_code == 204
    assert login(client, "ravi@example.in").status_code == 200
    m = client.patch(f"/api/v1/admin/users/{farmer['user_id']}/roles", json={"grant": ["moderator"]}, headers=ah)
    assert m.json()["roles"] == ["farmer", "moderator"]
    page = client.get("/api/v1/admin/audit", params={"target_id": farmer["user_id"], "limit": 2}, headers=ah).json()
    assert [i["action"] for i in page["items"]] == ["role.grant", "user.login"]
    nxt = client.get("/api/v1/admin/audit", params={"target_id": farmer["user_id"], "limit": 2,
                                                    "cursor": page["next_cursor"]}, headers=ah).json()
    assert [i["action"] for i in nxt["items"]] == ["user.reactivate", "user.suspend"]
    types = [r[0] for r in db.execute("SELECT event_type FROM outbox_events ORDER BY seq")]
    assert types.count("identity.user.suspended.v1") == 2 and "identity.role.changed.v1" in types
    # FR-IDN-006: the moderator role can be removed again
    m = client.patch(f"/api/v1/admin/users/{farmer['user_id']}/roles", json={"revoke": ["moderator"]}, headers=ah)
    assert m.status_code == 200 and m.json()["roles"] == ["farmer"]


def test_delete_account(client, db):  # TC-IDN-008, BR-IDN-007
    farmer = register(client).json()
    h = auth(farmer["access_token"])
    wrong = client.request("DELETE", "/api/v1/users/me", json={"password": "nope-nope-1"}, headers=h)
    assert wrong.status_code == 403 and wrong.json()["error"]["code"] == "IDN_CONFIRMATION_FAILED"
    assert client.request("DELETE", "/api/v1/users/me", json={"password": PW}, headers=h).status_code == 202
    assert client.get("/api/v1/verifications/me", headers=h).status_code == 401
    assert login(client, "ravi@example.in").status_code == 401
    db.execute("UPDATE users SET deleted_at = now() - interval '8 days' WHERE status = 'DELETED'")
    async def run():
        async with client.app_state.sessionmaker() as s, s.begin():
            return await client.app_state.identity.anonymise_deleted(s)

    assert client.portal.call(run) == 1
    row = db.execute("SELECT display_name, mobile_e164 FROM users WHERE status = 'DELETED'").fetchone()
    assert row == ("Deleted user", None)
    assert db.execute("SELECT count(*) FROM credentials c JOIN users u ON u.id = c.user_id "
                      "WHERE u.status = 'DELETED'").fetchone()[0] == 0


def test_jwks_and_health(client):
    keys = client.get("/api/v1/auth/jwks.json").json()["keys"]
    assert keys[0]["crv"] == "Ed25519" and keys[0]["alg"] == "EdDSA"
    assert client.get("/health/ready").json()["ready"] is True


def test_community_sanction_becomes_timed_suspension(client, db):  # BR-COM-006, RC-007
    from agn_common.db import run_tx
    from app.consumers import moderation_handler

    farmer = register(client).json()
    handle = moderation_handler(client.app_state.identity)
    moderator = jwt.decode(admin_token(client), options={"verify_signature": False})["sub"]

    def deliver(sanction):
        env = {"id": str(uuid.uuid4()), "time": "2026-12-21T10:00:00Z", "source": "agronova/community-service",
               "data": {"target_type": "post", "target_id": str(uuid.uuid4()), "author_id": farmer["user_id"],
                        "action": "hide", "sanction": sanction, "moderator_id": moderator, "reason": "spam"}}

        async def go():
            async with client.app_state.sessionmaker() as s:
                await run_tx(s, lambda: handle(s, env))
        client.portal.call(go)

    deliver("warn")
    deliver("suspend_24h")
    rows = [r[0]["data"] for r in db.execute("SELECT payload FROM outbox_events WHERE event_type = "
                                             "'identity.user.suspended.v1' ORDER BY seq")]
    assert len(rows) == 1 and rows[0]["until"] == "2026-12-22T10:00:00Z" and rows[0]["status"] == "active"
    assert login(client, "ravi@example.in").status_code == 200  # sign-in still allowed
    actions = [r[0] for r in db.execute("SELECT action FROM audit_log WHERE target_id = %s ORDER BY occurred_at",
                                        (farmer["user_id"],))]
    assert "community.hide.warn" in actions and "community.hide.suspend_24h" in actions


def test_security_actions_are_audited_without_personal_data(client, db):  # BR-PLT-002, TC-PLT-005
    farmer = register(client).json()
    for _ in range(5):
        login(client, "ravi@example.in", "Wrong-pass-123", ip="10.0.0.9")
    login(client, "nobody@example.in", "Wrong-pass-123", ip="10.0.0.8")
    client.post("/api/v1/auth/logout", params={"all": "true"}, headers=auth(farmer["access_token"]))
    rows = db.execute("SELECT action, outcome, target_id, reason, correlation_id FROM audit_log "
                      "WHERE action LIKE 'user.%%' ORDER BY occurred_at").fetchall()
    mine = [(a, o) for a, o, t, _, _ in rows if t == farmer["user_id"]]
    assert mine.count(("user.login", "failure")) == 5 and ("user.lockout", "success") in mine
    assert ("user.logout_all", "success") in mine
    assert ("user.login", "failure", "unknown") in [(a, o, t) for a, o, t, _, _ in rows]
    assert all(r[4] for r in rows if r[0] == "user.login")  # correlation id recorded
    assert not any("example.in" in str(v) for r in rows for v in r)  # the typed identifier is never stored
