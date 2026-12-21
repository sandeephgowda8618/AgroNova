"""BR-MSG-007 (one per source event, collapse, preferences, always-on types), FR-MSG-013/014/015, FR-COM-009,
localisation, account deletion."""
import uuid
from datetime import UTC, datetime

from agn_common.db import run_tx
from app.main import handlers


def uid() -> str:
    return str(uuid.uuid4())


def deliver(client, type_, data, event_id=None):
    h = handlers(client.app_state.notifications)
    env = {"id": event_id or uid(), "time": datetime.now(UTC).isoformat(), "data": data}

    async def go():
        async with client.app_state.sessionmaker() as s:
            await run_tx(s, lambda: h[type_](s, env))
    client.portal.call(go)
    return env["id"]


def items(client, keys, user):
    return client.get("/api/v1/notifications", headers=keys.headers(user)).json()["items"]


def events(db):
    return [r[0]["data"] for r in db.execute("SELECT payload FROM outbox_events WHERE event_type = "
                                             "'notification.notification.created.v1' ORDER BY seq")]


def alert(user, price=2050.0):
    return {"alert_id": uid(), "user_id": user, "series_id": "tomato:KA-hubli:modal", "direction": "above",
            "threshold": 2000.0, "price": price, "trade_date": "2026-12-21"}


def test_price_alert_once_per_event_and_badge(client, keys, db):  # BR-MSG-007, FR-MSG-013/015
    user = uid()
    eid = deliver(client, "market.alert.triggered.v1", alert(user))
    deliver(client, "market.alert.triggered.v1", alert(user), event_id=eid)  # same source event: dropped
    got = items(client, keys, user)
    assert len(got) == 1 and got[0]["type"] == "price_alert"
    assert got[0]["title"] == "Tomato price above ₹2,000" and "Hubli (KA)" in got[0]["body"]
    assert client.get("/api/v1/notifications/unread-count", headers=keys.headers(user)).json() == {"unread_count": 1}
    created = events(db)
    assert len(created) == 1 and created[0]["unread_count"] == 1 and created[0]["link"].startswith("/market")
    assert client.post(f"/api/v1/notifications/{got[0]['notification_id']}/read",
                       headers=keys.headers(user)).status_code == 204
    assert client.get("/api/v1/notifications/unread-count", headers=keys.headers(user)).json()["unread_count"] == 0
    assert client.post(f"/api/v1/notifications/{got[0]['notification_id']}/read",
                       headers=keys.headers(uid())).status_code == 404


def test_message_notifications_collapse_per_conversation(client, keys):  # Q-MSG-010
    user, online, conv = uid(), uid(), uid()

    def message():
        return {"message_id": uid(), "conversation_id": conv, "seq": 1, "sender_id": uid(), "type": "text",
                "recipient_ids": [user, online], "offline_recipient_ids": [user]}

    for _ in range(3):
        deliver(client, "messaging.message.sent.v1", message())
    got = items(client, keys, user)
    assert len(got) == 1 and got[0]["count"] == 3 and got[0]["body"] == "3 new message(s)"
    assert items(client, keys, online) == []  # connected recipients are not notified
    client.post("/api/v1/notifications/read-all", headers=keys.headers(user))
    deliver(client, "messaging.message.sent.v1", message())
    got = items(client, keys, user)
    assert [n["count"] for n in got] == [1, 3]  # a new unread item after the old one was read


def test_community_recipients(client, keys):  # FR-COM-009
    post_author, parent_author, commenter, expert = uid(), uid(), uid(), uid()
    deliver(client, "community.comment.created.v1", {"comment_id": uid(), "post_id": uid(), "author_id": commenter,
                                                     "post_author_id": post_author, "parent_id": uid(),
                                                     "parent_author_id": parent_author})
    assert items(client, keys, post_author)[0]["title"] == "New answer on your post"
    assert items(client, keys, parent_author)[0]["title"] == "New reply to your comment"
    assert items(client, keys, commenter) == []  # no notification for your own comment
    deliver(client, "community.answer.verified.v1", {"comment_id": uid(), "post_id": uid(), "expert_id": expert,
                                                     "post_author_id": post_author, "comment_author_id": commenter})
    assert items(client, keys, commenter)[0]["type"] == "verification"
    assert len(items(client, keys, post_author)) == 2


def test_preferences_and_always_on(client, keys):  # FR-MSG-014, BR-MSG-007
    user = uid()
    h = keys.headers(user)
    prefs = client.get("/api/v1/notification-preferences", headers=h).json()["items"]
    assert {p["type"]: p["can_disable"] for p in prefs}["moderation"] is False
    off = client.put("/api/v1/notification-preferences", headers=h, json={"price_alert": False})
    assert {p["type"]: p["enabled"] for p in off.json()["items"]}["price_alert"] is False
    deliver(client, "market.alert.triggered.v1", alert(user))
    assert items(client, keys, user) == []
    bad = client.put("/api/v1/notification-preferences", headers=h, json={"moderation": False})
    assert bad.status_code == 422 and bad.json()["error"]["rule"] == "BR-MSG-007"
    deliver(client, "community.content.moderated.v1", {"target_type": "post", "target_id": uid(), "author_id": user,
                                                       "action": "hide", "sanction": "suspend_24h",
                                                       "moderator_id": uid(), "reason": "spam links"})
    got = items(client, keys, user)
    assert got[0]["type"] == "moderation" and got[0]["title"] == "Posting paused for 24 hours"


def test_localised_by_profile_language(client, keys):  # AGN-DOC-02 §3 languages
    user = uid()
    deliver(client, "profile.profile.updated.v1", {"user_id": user, "profile_version": 1, "language": "kn",
                                                   "state_code": "KA", "district_code": "KA-MDY", "crop_ids": [],
                                                   "expertise_crop_ids": []})
    deliver(client, "market.alert.triggered.v1", alert(user, price=125000))
    n = items(client, keys, user)[0]
    assert n["title"] == "ಟೊಮೆಟೊ ಬೆಲೆ ₹2,000 ಮೀರಿದೆ" and "₹1,25,000" in n["body"]
    deliver(client, "identity.verification.decided.v1", {"user_id": user, "application_id": uid(), "role": "expert",
                                                         "decision": "approved", "reason": "ok"})
    assert items(client, keys, user)[0]["title"] == "ನೀವು ಈಗ ಪರಿಶೀಲಿತ ತಜ್ಞ"


def test_diagnosis_review_and_pagination(client, keys):  # FR-MSG-013
    farmer, dealer = uid(), uid()
    deliver(client, "disease.diagnosis.completed.v1", {"diagnosis_id": uid(), "user_id": farmer, "outcome": "rejected",
                                                       "model_version": "1.0"})
    assert items(client, keys, farmer)[0]["title"] == "We could not read your photo"
    deliver(client, "dealer.review.created.v1", {"review_id": uid(), "dealer_id": uid(), "farmer_id": farmer,
                                                 "rating": 4, "dealer_user_id": dealer})
    assert "4 out of 5" in items(client, keys, dealer)[0]["body"]
    for _ in range(5):
        deliver(client, "market.alert.triggered.v1", alert(farmer))
    h = keys.headers(farmer)
    first = client.get("/api/v1/notifications", headers=h, params={"limit": 4}).json()
    second = client.get("/api/v1/notifications", headers=h, params={"limit": 4, "cursor": first["next_cursor"]}).json()
    ids = [n["notification_id"] for n in first["items"] + second["items"]]
    assert len(ids) == len(set(ids)) == 6 and second["next_cursor"] is None


def test_account_deletion_erases(client, keys, db):  # BR-IDN-007
    user = uid()
    deliver(client, "market.alert.triggered.v1", alert(user))
    deliver(client, "identity.user.deleted.v1", {"user_id": user})
    assert db.execute("SELECT count(*) FROM notifications WHERE user_id = %s", (user,)).fetchone()[0] == 0
    deliver(client, "market.alert.triggered.v1", alert(user))  # late event for a deleted account: dropped
    assert db.execute("SELECT count(*) FROM notifications WHERE user_id = %s", (user,)).fetchone()[0] == 0
