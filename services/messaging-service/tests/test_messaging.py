"""Permissions (BR-MSG-001/006), idempotent ordered send (FR-MSG-006), receipts (BR-MSG-005), windows (BR-MSG-003),
limits (BR-MSG-002/004), WebSocket delivery and resume (FR-MSG-004), experts (BR-MSG-008), voice notes (FR-MSG-011),
HasDealerReplied (Q-MSG-009), suspensions (BR-COM-006)."""
import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from agn_common.db import run_tx
from app.main import handlers


def uid() -> str:
    return str(uuid.uuid4())


def tx(client, fn):
    async def go():
        async with client.app_state.sessionmaker() as s:
            return await run_tx(s, lambda: fn(s))
    return client.portal.call(go)


def deliver(client, type_, data, time=None):
    h = handlers(client.app)
    tx(client, lambda s: h[type_](s, {"id": uid(), "time": time or datetime.now(UTC).isoformat(), "data": data}))


def person(client, roles=("farmer",), district=None, expertise=(), version=1):
    u = uid()
    deliver(client, "identity.role.changed.v1", {"user_id": u, "roles": list(roles), "status": "active",
                                                 "identity_version": version, "changed_by": uid(), "reason": "t"})
    if district or expertise:
        deliver(client, "profile.profile.updated.v1", {"user_id": u, "profile_version": 1, "language": "kn",
                                                       "state_code": (district or "KA-X")[:2], "district_code": district or "",
                                                       "crop_ids": [], "expertise_crop_ids": list(expertise)})
    return u


def H(keys, u, roles=("farmer",)):
    return keys.headers(u, roles=list(roles))


def open_direct(client, keys, a, b, roles=("farmer",)):
    return client.post("/api/v1/conversations", headers=H(keys, a, roles), json={"user_id": b})


def send(client, keys, user, conv, text="Leaves have brown spots", cmid=None, roles=("farmer",), **extra):
    body = {"client_message_id": cmid or uid(), "message_type": "text", "text": text, **extra}
    if extra.get("message_type") and extra["message_type"] != "text":
        body.pop("text", None) if "text" not in extra else None
    return client.post(f"/api/v1/conversations/{conv}/messages", headers=H(keys, user, roles), json=body)


def events(db, type_):
    return [r[0]["data"] for r in db.execute("SELECT payload FROM outbox_events WHERE event_type = %s ORDER BY seq",
                                             (type_,))]


def test_permission_matrix(client, keys):  # BR-MSG-001, FR-MSG-001
    farmer, farmer2, expert, dealer, dealer2, mod = (person(client, r) for r in (
        ["farmer"], ["farmer"], ["farmer", "expert"], ["dealer"], ["dealer"], ["moderator"]))
    assert open_direct(client, keys, farmer, farmer2).status_code == 201
    assert open_direct(client, keys, farmer, expert).status_code == 201
    assert open_direct(client, keys, expert, farmer2, ["farmer", "expert"]).status_code == 201
    no = open_direct(client, keys, dealer, farmer2, ["dealer"])  # dealer-only role, farmer has not started
    assert no.status_code == 403 and no.json()["error"]["code"] == "MSG_NOT_PERMITTED"
    started = open_direct(client, keys, farmer2, dealer2)
    assert started.status_code == 201
    back = open_direct(client, keys, dealer2, farmer2, ["dealer"])  # farmer started: same conversation
    assert back.status_code == 200 and back.json()["conversation_id"] == started.json()["conversation_id"]
    assert open_direct(client, keys, mod, dealer, ["moderator"]).status_code == 201
    assert open_direct(client, keys, farmer, uid()).status_code == 403  # unknown user: same neutral refusal


def test_idempotent_ordered_send_and_unread(client, keys, db):  # FR-MSG-006, FR-MSG-007, Q-MSG-003
    a, b = person(client), person(client)
    conv = open_direct(client, keys, a, b).json()["conversation_id"]
    cmid = uid()
    first = send(client, keys, a, conv, cmid=cmid)
    again = send(client, keys, a, conv, cmid=cmid)
    assert first.status_code == 201 and again.status_code == 200 and again.json()["message_id"] == first.json()["message_id"]
    for i in range(3):
        send(client, keys, b if i % 2 else a, conv, text=f"m{i}")
    seqs = [m["seq"] for m in client.get(f"/api/v1/conversations/{conv}/messages", headers=H(keys, a)).json()["items"]]
    assert seqs == [1, 2, 3, 4]
    lists = {u: client.get("/api/v1/conversations", headers=H(keys, u)).json()["items"][0]["unread"] for u in (a, b)}
    assert lists == {a: 0, b: 1}  # sending advances the sender's own read mark (Q-MSG-003)
    assert len(events(db, "messaging.message.sent.v1")) == 4
    sent = events(db, "messaging.message.sent.v1")[0]
    assert sent["recipient_ids"] == [b] and sent["offline_recipient_ids"] == [b]


def test_receipts_move_forward_only(client, keys):  # BR-MSG-005, FR-MSG-005
    a, b = person(client), person(client)
    conv = open_direct(client, keys, a, b).json()["conversation_id"]
    for i in range(3):
        send(client, keys, a, conv, text=f"m{i}")
    assert client.post(f"/api/v1/conversations/{conv}/read", headers=H(keys, b), json={"up_to_seq": 2}).status_code == 204
    client.post(f"/api/v1/conversations/{conv}/read", headers=H(keys, b), json={"up_to_seq": 1})  # ignored
    items = client.get(f"/api/v1/conversations/{conv}/messages", headers=H(keys, a)).json()["items"]
    assert [m["receipt"]["state"] for m in items] == ["read", "read", "sent"]
    assert client.get("/api/v1/conversations", headers=H(keys, b)).json()["items"][0]["unread"] == 1


def test_history_cursor_without_gaps(client, keys):  # FR-MSG-008
    a, b = person(client), person(client)
    conv = open_direct(client, keys, a, b).json()["conversation_id"]
    for i in range(7):
        send(client, keys, a, conv, text=f"m{i}")
    seen, before = [], None
    while True:
        params = {"limit": 3, **({"before_seq": before} if before else {})}
        page = client.get(f"/api/v1/conversations/{conv}/messages", headers=H(keys, b), params=params).json()
        seen = [m["seq"] for m in page["items"]] + seen
        before = page["next_before_seq"]
        if not before:
            break
    assert seen == list(range(1, 8))


def test_edit_and_delete_windows(client, keys, db):  # BR-MSG-003, FR-MSG-009
    a, b = person(client), person(client)
    conv = open_direct(client, keys, a, b).json()["conversation_id"]
    m = send(client, keys, a, conv).json()
    e = client.patch(f"/api/v1/messages/{m['message_id']}", headers=H(keys, a), json={"text": "Leaves have dark spots"})
    assert e.status_code == 200 and e.json()["status"] == "edited"
    assert db.execute("SELECT previous_text FROM message_edits").fetchone()[0] == "Leaves have brown spots"
    assert client.patch(f"/api/v1/messages/{m['message_id']}", headers=H(keys, b), json={"text": "x"}).status_code == 403
    db.execute("UPDATE messages SET sent_at = now() - interval '16 minutes'")
    late = client.patch(f"/api/v1/messages/{m['message_id']}", headers=H(keys, a), json={"text": "again"})
    assert late.status_code == 409 and late.json()["error"]["code"] == "MSG_WINDOW_CLOSED"
    assert client.delete(f"/api/v1/messages/{m['message_id']}", headers=H(keys, b), params={"scope": "me"}).status_code == 204
    assert client.get(f"/api/v1/conversations/{conv}/messages", headers=H(keys, b)).json()["items"] == []
    assert len(client.get(f"/api/v1/conversations/{conv}/messages", headers=H(keys, a)).json()["items"]) == 1
    assert client.delete(f"/api/v1/messages/{m['message_id']}", headers=H(keys, a),
                         params={"scope": "everyone"}).status_code == 204
    shown = client.get(f"/api/v1/conversations/{conv}/messages", headers=H(keys, a)).json()["items"][0]
    assert shown["tombstone"] is True and shown["content"] == {}
    m2 = send(client, keys, a, conv).json()
    db.execute("UPDATE messages SET sent_at = now() - interval '61 minutes' WHERE id = %s", (m2["message_id"],))
    old = client.delete(f"/api/v1/messages/{m2['message_id']}", headers=H(keys, a), params={"scope": "everyone"})
    assert old.status_code == 409


def test_limits_types_and_rate(client, keys, monkeypatch):  # BR-MSG-004, FR-MSG-003
    from app.service import MessagingService

    monkeypatch.setattr(MessagingService, "rate_window", staticmethod(lambda: 30_000_000))  # one fixed window
    a, b = person(client), person(client)
    conv = open_direct(client, keys, a, b).json()["conversation_id"]
    long = send(client, keys, a, conv, text="x" * 4001)
    assert long.status_code == 422 and long.json()["error"]["code"] == "MSG_LIMIT_EXCEEDED"
    card = client.post(f"/api/v1/conversations/{conv}/messages", headers=H(keys, a), json={
        "client_message_id": uid(), "message_type": "dealer_card", "card": {"dealer_id": uid(), "shop_name": "Raita"}})
    assert card.status_code == 201 and card.json()["content"]["card"]["shop_name"] == "Raita"
    # FR-DIS-008: a diagnosis is shared as a card that names the diagnosis and carries its image
    share = client.post(f"/api/v1/conversations/{conv}/messages", headers=H(keys, a), json={
        "client_message_id": uid(), "message_type": "diagnosis_share",
        "card": {"diagnosis_id": uid(), "top_class": "TOMATO__LATE_BLIGHT", "confidence": 0.91, "media_id": uid()}})
    assert share.status_code == 201 and share.json()["content"]["card"]["top_class"] == "TOMATO__LATE_BLIGHT"
    no_id = client.post(f"/api/v1/conversations/{conv}/messages", headers=H(keys, a), json={
        "client_message_id": uid(), "message_type": "diagnosis_share", "card": {"top_class": "x"}})
    assert no_id.status_code == 422
    bad = client.post(f"/api/v1/conversations/{conv}/messages", headers=H(keys, a), json={
        "client_message_id": uid(), "message_type": "image"})
    assert bad.status_code == 422
    for i in range(28):  # the two cards above were messages 1 and 2 of 30 this minute
        assert send(client, keys, a, conv, text=f"r{i}").status_code == 201
    flood = send(client, keys, a, conv, text="too many")
    assert flood.status_code == 429 and flood.json()["error"]["rule"] == "BR-MSG-004"


def test_blocking(client, keys):  # BR-MSG-006, FR-MSG-010
    a, b, c = person(client), person(client), person(client, ["farmer", "expert"])
    conv = open_direct(client, keys, a, b).json()["conversation_id"]
    send(client, keys, b, conv, text="hello")
    assert client.put(f"/api/v1/blocks/{b}", headers=H(keys, a)).status_code == 204
    refused = send(client, keys, b, conv)
    assert refused.status_code == 403 and refused.json()["error"]["code"] == "MSG_NOT_PERMITTED"
    assert open_direct(client, keys, b, a).status_code == 403
    assert len(client.get(f"/api/v1/conversations/{conv}/messages", headers=H(keys, a)).json()["items"]) == 1  # history kept
    group = client.post("/api/v1/conversations/groups", headers=H(keys, c, ["expert"]),
                        json={"title": "Tomato growers", "participant_ids": [a, b]}).json()["conversation_id"]
    send(client, keys, b, group, text="from b")
    send(client, keys, c, group, text="from expert", roles=["expert"])
    seen_by_a = [m["content"]["text"] for m in client.get(f"/api/v1/conversations/{group}/messages",
                                                          headers=H(keys, a)).json()["items"]]
    assert seen_by_a == ["from expert"]
    client.delete(f"/api/v1/blocks/{b}", headers=H(keys, a))
    assert send(client, keys, b, conv).status_code == 201


def test_group_limits(client, keys):  # BR-MSG-002, FR-MSG-002
    expert = person(client, ["farmer", "expert"])
    members = [person(client) for _ in range(49)]
    eh = H(keys, expert, ["expert"])
    too_many = client.post("/api/v1/conversations/groups", headers=eh,
                           json={"title": "Big", "participant_ids": members + [person(client)]})
    assert too_many.status_code == 409 and too_many.json()["error"]["code"] == "MSG_GROUP_LIMIT"
    admins = client.post("/api/v1/conversations/groups", headers=eh,
                         json={"title": "Admins", "participant_ids": members[:5], "admin_ids": members[:4]})
    assert admins.status_code == 409
    g = client.post("/api/v1/conversations/groups", headers=eh,
                    json={"title": "Full", "participant_ids": members, "admin_ids": members[:3]})
    assert g.status_code == 201 and len(g.json()["participants"]) == 50
    gid = g.json()["conversation_id"]
    extra = client.patch(f"/api/v1/conversations/{gid}/participants", headers=eh, json={"add": [person(client)]})
    assert extra.status_code == 409
    farmer_try = client.post("/api/v1/conversations/groups", headers=H(keys, members[0]),
                             json={"title": "Nope", "participant_ids": [members[1]]})
    assert farmer_try.status_code == 403
    member_patch = client.patch(f"/api/v1/conversations/{gid}/participants", headers=H(keys, members[10], ["expert"]),
                                json={"remove": [members[11]]})
    assert member_patch.status_code == 403
    busy = person(client)
    for i in range(20):
        client.post("/api/v1/conversations/groups", headers=eh, json={"title": f"G{i}", "participant_ids": [busy]})
    full = client.post("/api/v1/conversations/groups", headers=eh, json={"title": "21st", "participant_ids": [busy]})
    assert full.status_code == 409


def test_websocket_delivery_receipts_and_resume(client, keys):  # FR-MSG-004/005, AGN-DOC-06 §6.2
    a, b = person(client), person(client)
    conv = open_direct(client, keys, a, b).json()["conversation_id"]
    with client.websocket_connect(f"/ws?token={keys.token(a)}") as wa, \
            client.websocket_connect(f"/ws?token={keys.token(b)}") as wb:
        cmid = uid()
        wa.send_text(json.dumps({"type": "send", "client_message_id": cmid, "conversation_id": conv,
                                 "message_type": "text", "text": "Leaves have brown spots"}))
        ack = json.loads(wa.receive_text())
        assert ack["type"] == "ack" and ack["client_message_id"] == cmid and ack["seq"] == 1
        echo = json.loads(wa.receive_text())  # the sender's other devices get the message too
        assert echo["type"] == "message"
        got = json.loads(wb.receive_text())
        assert got["type"] == "message" and got["content"]["text"] == "Leaves have brown spots" and got["seq"] == 1
        wb.send_text(json.dumps({"type": "read", "conversation_id": conv, "up_to_seq": 1}))
        receipt = json.loads(wa.receive_text())
        assert receipt == {"type": "receipt", "conversation_id": conv, "user_id": b, "state": "read", "up_to_seq": 1}
        wa.send_text(json.dumps({"type": "send", "client_message_id": uid(), "conversation_id": conv,
                                 "message_type": "text", "text": "x" * 4001}))
        err = json.loads(wa.receive_text())
        assert err["type"] == "error" and err["code"] == "MSG_LIMIT_EXCEEDED"
        wa.send_text('{"type":"ping"}')
        assert json.loads(wa.receive_text()) == {"type": "pong"}
    send(client, keys, a, conv, text="while b was offline")
    send(client, keys, a, conv, text="second offline message")
    with client.websocket_connect(f"/ws?token={keys.token(b)}") as wb:
        wb.send_text(json.dumps({"type": "hello", "cursors": {conv: 1}}))
        missed = [json.loads(wb.receive_text()) for _ in range(2)]
        assert [m["seq"] for m in missed] == [2, 3] and missed[0]["content"]["text"] == "while b was offline"


def test_websocket_rejects_bad_token(client):
    from starlette.websockets import WebSocketDisconnect

    with pytest.raises(WebSocketDisconnect) as e, client.websocket_connect("/ws?token=nope") as ws:
        ws.receive_text()
    assert e.value.code == 4401


def test_presence_marks_online_recipients(client, keys, db):  # offline_recipient_ids for notifications
    a, b = person(client), person(client)
    conv = open_direct(client, keys, a, b).json()["conversation_id"]
    with client.websocket_connect(f"/ws?token={keys.token(b)}") as wb:
        send(client, keys, a, conv)
        wb.receive_text()
    assert events(db, "messaging.message.sent.v1")[-1]["offline_recipient_ids"] == []


def test_expert_suggestions_order(client, keys):  # BR-MSG-008
    farmer = person(client, district="KA-MDY")
    far_expert = person(client, ["farmer", "expert"], district="MH-NSK", expertise=["tomato"])
    near_expert = person(client, ["farmer", "expert"], district="KA-MDY", expertise=["tomato"])
    state_expert = person(client, ["farmer", "expert"], district="KA-MYS", expertise=["tomato"])
    other_crop = person(client, ["farmer", "expert"], district="KA-MDY", expertise=["rice"])
    person(client, ["farmer"], district="KA-MDY", expertise=["tomato"])  # not an expert
    items = client.get("/api/v1/experts/suggestions", params={"crop": "tomato"}, headers=H(keys, farmer)).json()["items"]
    assert [i["user_id"] for i in items] == [near_expert, state_expert, far_expert, other_crop]


def test_voice_note_transcription_and_translation(client, keys, db):  # FR-MSG-011
    a, b = person(client), person(client)
    conv = open_direct(client, keys, a, b).json()["conversation_id"]
    media = uid()
    r = client.post(f"/api/v1/conversations/{conv}/messages", headers=H(keys, a),
                    json={"client_message_id": uid(), "message_type": "voice", "media_id": media})
    assert r.status_code == 201
    sent = events(db, "messaging.message.sent.v1")[-1]
    deliver(client, "messaging.message.sent.v1", sent)
    deliver(client, "messaging.message.sent.v1", sent)  # redelivery: transcribed once
    assert client.speech.transcribed == [media]
    assert events(db, "messaging.message.transcribed.v1")[0]["language"] == "kn"
    item = client.get(f"/api/v1/conversations/{conv}/messages", headers=H(keys, b), params={"lang": "en"}).json()["items"][0]
    assert item["content"]["transcript"] == "ಎಲೆಗಳಲ್ಲಿ ಕಂದು ಕಲೆಗಳು"
    assert item["content"]["transcript_translation"].startswith("[en]")


def test_has_dealer_replied(client, keys):  # BR-DLR-003, Q-MSG-009
    farmer, dealer = person(client), person(client, ["farmer", "dealer"])
    conv = open_direct(client, keys, farmer, dealer).json()["conversation_id"]
    send(client, keys, farmer, conv, text="Do you have maize seed?")

    def replied():
        async def go():
            async with client.app_state.sessionmaker() as s:
                return await client.app_state.messaging.has_dealer_replied(s, farmer, dealer)
        return client.portal.call(go)

    assert replied() is False
    send(client, keys, dealer, conv, text="Yes, come by", roles=["dealer"])
    assert replied() is True


def test_timed_suspension_blocks_sending(client, keys):  # BR-COM-006, RC-007
    a, b = person(client), person(client)
    conv = open_direct(client, keys, a, b).json()["conversation_id"]
    until = (datetime.now(UTC) + timedelta(hours=24)).isoformat()
    deliver(client, "identity.user.suspended.v1", {"user_id": a, "roles": ["farmer"], "status": "active",
                                                   "identity_version": 2, "suspended": True, "until": until,
                                                   "reason": "suspend_24h"})
    blocked = send(client, keys, a, conv)
    assert blocked.status_code == 403 and blocked.json()["error"]["rule"] == "BR-COM-006"
    deliver(client, "identity.user.suspended.v1", {"user_id": a, "roles": ["farmer"], "status": "active",
                                                   "identity_version": 3, "suspended": False, "reason": "lifted"})
    assert send(client, keys, a, conv).status_code == 201


@pytest.fixture
async def grpc_messaging(client):
    from agn_common.db import make_engine, make_sessionmaker
    from agn_common.grpc import ServiceIdentity, grpc_server
    from agn_proto.agronova.messaging.v1 import messaging_pb2_grpc as pbg
    from app.grpc_api import MessagingServicer
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key = Ed25519PrivateKey.generate()
    pubs = {n: key.public_key() for n in ("messaging-service", "dealer-service", "community-service")}
    server = grpc_server(ServiceIdentity("messaging-service", key, pubs))
    engine = make_engine(client.app_state.settings.database_url)

    class _App:
        class state:
            messaging = client.app_state.messaging
            sessionmaker = make_sessionmaker(engine)

    pbg.add_MessagingServicer_to_server(MessagingServicer(_App), server)
    port = server.add_insecure_port("127.0.0.1:0")
    await server.start()
    yield key, pubs, port
    await server.stop(0)
    await engine.dispose()


async def test_grpc_has_dealer_replied_contract(client, grpc_messaging):  # call table: dealer-service only
    from agn_common.grpc import ServiceClient, ServiceIdentity
    from agn_proto.agronova.messaging.v1 import messaging_pb2 as pb
    from agn_proto.agronova.messaging.v1 import messaging_pb2_grpc as pbg

    key, pubs, port = grpc_messaging
    dealer_svc = ServiceClient(ServiceIdentity("dealer-service", key, pubs), "messaging-service", f"127.0.0.1:{port}",
                               pbg.MessagingStub)
    r = await dealer_svc.call("HasDealerReplied", pb.HasDealerRepliedRequest(farmer_id=uid(), dealer_id=uid()))
    assert r.replied is False
    with pytest.raises(RuntimeError, match="not in the call table"):
        ServiceClient(ServiceIdentity("community-service", key, pubs), "messaging-service", f"127.0.0.1:{port}",
                      pbg.MessagingStub)
