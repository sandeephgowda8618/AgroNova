"""Posts and limits (BR-COM-001/003/005), feeds (FR-COM-004/005), votes (BR-COM-002), verification (BR-COM-004),
reports and auto-hide (BR-COM-005), moderation ladder (BR-COM-006), translation (FR-COM-011), directory events."""
import uuid
from datetime import UTC, datetime, timedelta

from agn_common.db import run_tx


def uid() -> str:
    return str(uuid.uuid4())


def new_post(client, keys, author=None, title="Tomato leaves turning yellow", body="Lower leaves yellow with spots.",
             crops=("tomato",), language="en", **extra):
    r = client.post("/api/v1/posts", headers=keys.headers(author or uid()),
                    json={"title": title, "body": body, "language": language, "crop_codes": list(crops), **extra})
    return r


def tx(client, fn):
    async def go():
        async with client.app_state.sessionmaker() as s:
            return await run_tx(s, lambda: fn(s))
    return client.portal.call(go)


def events(db, type_):
    return [r[0]["data"] for r in db.execute("SELECT payload FROM outbox_events WHERE event_type = %s ORDER BY seq",
                                             (type_,))]


def register(client, user_id, days_ago=30):
    when = datetime.now(UTC) - timedelta(days=days_ago)
    tx(client, lambda s: client.app_state.community.upsert_directory(
        s, user_id, event_time=when, roles=["farmer"], status="active", language="en", identity_version=1))


def test_post_limits_and_daily_rate(client, keys, db):  # BR-COM-001, FR-COM-001
    author = uid()
    assert new_post(client, keys, author).status_code == 201
    short = new_post(client, keys, author, title="Help")
    assert short.status_code == 422 and short.json()["error"]["code"] == "COM_LIMIT_EXCEEDED"
    many = new_post(client, keys, author, crops=["tomato", "onion", "rice", "maize", "wheat", "potato"])
    assert many.json()["error"]["details"][0]["field"] == "crop_codes"
    imgs = new_post(client, keys, author, image_media_ids=[uid() for _ in range(5)])
    assert imgs.status_code == 422
    for _ in range(9):
        assert new_post(client, keys, author).status_code == 201
    over = new_post(client, keys, author)
    assert over.status_code == 429 and over.json()["error"]["rule"] == "BR-COM-001"


def test_holds_for_blocked_terms_and_new_account_links(client, keys, db):  # BR-COM-005, FR-COM-008
    db.execute("INSERT INTO blocked_terms (id, term, language, created_by) VALUES (%s, 'scamseed', 'EN', %s)",
               (uid(), uid()))
    held = new_post(client, keys, body="Buy scamseed now")
    assert held.json()["status"] == "held"
    newbie, veteran = uid(), uid()
    register(client, newbie, days_ago=2)
    register(client, veteran, days_ago=30)
    assert new_post(client, keys, newbie, body="See www.example.com for prices").json()["status"] == "held"
    assert new_post(client, keys, veteran, body="See www.example.com for prices").json()["status"] == "published"
    feed = client.get("/api/v1/posts", headers=keys.headers()).json()["items"]
    assert len(feed) == 1  # held posts are not in feeds
    q = client.get("/api/v1/moderation/queue", headers=keys.headers(roles=["moderator"])).json()["items"]
    assert {i["kind"] for i in q} == {"held"} and len(q) == 2


def test_feed_keyset_has_no_duplicates_during_inserts(client, keys):  # FR-COM-004
    for i in range(5):
        new_post(client, keys, title=f"Maize question number {i}", crops=["maize"])
    h = keys.headers()
    first = client.get("/api/v1/posts", params={"limit": 2}, headers=h).json()
    new_post(client, keys, title="A newer maize question", crops=["maize"])  # inserted while paging
    seen = [p["post_id"] for p in first["items"]]
    cursor = first["next_cursor"]
    while cursor:
        page = client.get("/api/v1/posts", params={"limit": 2, "cursor": cursor}, headers=h).json()
        seen += [p["post_id"] for p in page["items"]]
        cursor = page["next_cursor"]
    assert len(seen) == len(set(seen)) == 5
    rice = client.get("/api/v1/posts", params={"crop": "rice"}, headers=h).json()["items"]
    assert rice == []


def test_search_in_any_script(client, keys):  # FR-COM-005
    new_post(client, keys, title="ಟೊಮೆಟೊ ಎಲೆ ಹಳದಿ ಆಗುತ್ತಿದೆ", body="ಎಲೆಗಳಲ್ಲಿ ಕಲೆಗಳು", language="kn")
    new_post(client, keys, title="Late blight on potato field", body="Dark lesions", crops=["potato"])
    h = keys.headers()
    kn = client.get("/api/v1/posts/search", params={"q": "ಟೊಮೆಟೊ"}, headers=h).json()["items"]
    en = client.get("/api/v1/posts/search", params={"q": "blight"}, headers=h).json()["items"]
    assert len(kn) == 1 and kn[0]["language"] == "kn" and len(en) == 1


def test_comments_nesting_events_and_placeholders(client, keys, db):  # FR-COM-002, 009, 010, FR-COM-010
    author, a, b = uid(), uid(), uid()
    post = new_post(client, keys, author).json()
    c1 = client.post(f"/api/v1/posts/{post['post_id']}/comments", headers=keys.headers(a), json={"body": "Spray copper"})
    assert c1.status_code == 201
    c1 = c1.json()
    r1 = client.post(f"/api/v1/posts/{post['post_id']}/comments", headers=keys.headers(b),
                     json={"body": "Which dose?", "parent_id": c1["comment_id"]}).json()
    r2 = client.post(f"/api/v1/posts/{post['post_id']}/comments", headers=keys.headers(a),
                     json={"body": "2 g per litre", "parent_id": r1["comment_id"]}).json()
    assert r2["parent_id"] == c1["comment_id"]  # one level of nesting
    created = events(db, "community.comment.created.v1")
    assert len(created) == 3 and created[1]["parent_author_id"] == a and created[0]["post_author_id"] == author
    full = client.get(f"/api/v1/posts/{post['post_id']}", headers=keys.headers()).json()
    assert len(full["comments"]) == 1 and len(full["comments"][0]["replies"]) == 2 and full["comment_count"] == 3
    assert client.delete(f"/api/v1/comments/{c1['comment_id']}", headers=keys.headers(b)).status_code == 403
    assert client.delete(f"/api/v1/comments/{c1['comment_id']}", headers=keys.headers(a)).status_code == 204
    full = client.get(f"/api/v1/posts/{post['post_id']}", headers=keys.headers()).json()
    assert full["comments"][0]["body"] == "[deleted]" and full["comments"][0]["author_id"] is None
    assert client.delete(f"/api/v1/posts/{post['post_id']}", headers=keys.headers(author)).status_code == 204
    shown = client.get(f"/api/v1/posts/{post['post_id']}", headers=keys.headers()).json()
    assert shown["status"] == "deleted" and shown["title"] == "[deleted]"
    lone = new_post(client, keys, author).json()
    client.delete(f"/api/v1/posts/{lone['post_id']}", headers=keys.headers(author))
    assert client.get(f"/api/v1/posts/{lone['post_id']}", headers=keys.headers()).status_code == 404


def test_edit_window(client, keys, db):  # BR-COM-003, FR-COM-010
    author = uid()
    post = new_post(client, keys, author).json()
    ok = client.patch(f"/api/v1/posts/{post['post_id']}", headers=keys.headers(author),
                      json={"body": "Lower leaves yellow; now upper too."})
    assert ok.status_code == 200 and ok.json()["edited"] is True
    db.execute("UPDATE posts SET created_at = now() - interval '31 minutes'")
    late = client.patch(f"/api/v1/posts/{post['post_id']}", headers=keys.headers(author), json={"body": "again"})
    assert late.status_code == 409 and late.json()["error"]["code"] == "COM_EDIT_WINDOW_CLOSED"


def test_votes_once_toggle_and_no_self_vote(client, keys):  # BR-COM-002, FR-COM-003
    author, voter = uid(), uid()
    post = new_post(client, keys, author).json()

    def vote(user, value):
        return client.put("/api/v1/votes", headers=keys.headers(user),
                          json={"target_type": "post", "target_id": post["post_id"], "value": value})

    assert vote(voter, 1).json()["score"] == 1
    assert vote(voter, 1).json() == {"target_type": "post", "target_id": post["post_id"], "my_vote": None, "score": 0}
    assert vote(voter, -1).json()["score"] == -1
    assert vote(voter, 1).json()["score"] == 1
    self_vote = vote(author, 1)
    assert self_vote.status_code == 403 and self_vote.json()["error"]["code"] == "COM_SELF_VOTE"


def test_expert_verification_rules(client, keys, db):  # BR-COM-004, FR-COM-006
    post = new_post(client, keys).json()
    expert, other_expert = uid(), uid()
    answers = [client.post(f"/api/v1/posts/{post['post_id']}/comments", headers=keys.headers(uid()),
                           json={"body": f"Answer {i}"}).json()["comment_id"] for i in range(4)]
    own = client.post(f"/api/v1/posts/{post['post_id']}/comments", headers=keys.headers(expert, roles=["expert"]),
                      json={"body": "My answer"}).json()["comment_id"]
    eh = keys.headers(expert, roles=["expert"])
    farmer_try = client.post(f"/api/v1/comments/{answers[0]}/verification", headers=keys.headers())
    assert farmer_try.status_code == 403 and farmer_try.json()["error"]["code"] == "COM_VERIFY_FORBIDDEN"
    assert client.post(f"/api/v1/comments/{own}/verification", headers=eh).json()["error"]["code"] == "COM_VERIFY_FORBIDDEN"
    for a in answers[:3]:
        assert client.post(f"/api/v1/comments/{a}/verification", headers=eh).status_code == 201
    fourth = client.post(f"/api/v1/comments/{answers[3]}/verification", headers=eh)
    assert fourth.status_code == 403 and fourth.json()["error"]["rule"] == "BR-COM-004"
    assert len(events(db, "community.answer.verified.v1")) == 3
    full = client.get(f"/api/v1/posts/{post['post_id']}", headers=keys.headers()).json()
    assert [c["verified"] for c in full["comments"][:3]] == [True] * 3  # verified answers pinned first
    oh = keys.headers(other_expert, roles=["expert"])
    assert client.delete(f"/api/v1/comments/{answers[0]}/verification", headers=oh).status_code == 403
    assert client.delete(f"/api/v1/comments/{answers[0]}/verification", headers=eh).status_code == 204
    assert client.post(f"/api/v1/comments/{answers[3]}/verification", headers=oh).status_code == 201


def test_reports_autohide_and_limits(client, keys):  # BR-COM-005, FR-COM-007
    author = uid()
    post = new_post(client, keys, author).json()
    body = {"target_type": "post", "target_id": post["post_id"], "reason": "spam"}
    reporters = [uid() for _ in range(3)]
    assert client.post("/api/v1/reports", headers=keys.headers(reporters[0]), json=body).json()["auto_hidden"] is False
    dup = client.post("/api/v1/reports", headers=keys.headers(reporters[0]), json=body)
    assert dup.status_code == 409 and dup.json()["error"]["code"] == "COM_ALREADY_REPORTED"
    client.post("/api/v1/reports", headers=keys.headers(reporters[1]), json=body)
    third = client.post("/api/v1/reports", headers=keys.headers(reporters[2]), json=body).json()
    assert third["auto_hidden"] is True
    assert client.get(f"/api/v1/posts/{post['post_id']}", headers=keys.headers()).status_code == 404
    assert client.get(f"/api/v1/posts/{post['post_id']}", headers=keys.headers(author)).json()["status"] == "hidden"
    mod = client.get(f"/api/v1/posts/{post['post_id']}", headers=keys.headers(roles=["moderator"]))
    assert mod.status_code == 200
    busy = uid()
    for _ in range(20):
        client.post("/api/v1/reports", headers=keys.headers(busy),
                    json={"target_type": "dealer", "target_id": uid(), "reason": "fraud"})
    over = client.post("/api/v1/reports", headers=keys.headers(busy),
                       json={"target_type": "dealer", "target_id": uid(), "reason": "fraud"})
    assert over.status_code == 429


def test_moderation_ladder_and_posting_suspension(client, keys, db):  # BR-COM-006, UC-COM-07
    author, moderator = uid(), uid()
    mh = keys.headers(moderator, roles=["moderator"])

    def hide_new_post():
        post = new_post(client, keys, author).json()
        return client.post("/api/v1/moderation/actions", headers=mh, json={
            "target_type": "post", "target_id": post["post_id"], "action": "hide", "reason": "spam link"})

    first = hide_new_post().json()
    assert first["sanction"] == "warn"
    again = client.post("/api/v1/moderation/actions", headers=mh, json={
        "target_type": "post", "target_id": first["target_id"], "action": "hide", "reason": "spam"})
    assert again.status_code == 409
    assert hide_new_post().json()["sanction"] == "suspend_24h"
    blocked = new_post(client, keys, author)
    assert blocked.status_code == 403 and blocked.json()["error"]["rule"] == "BR-COM-006"
    db.execute("UPDATE moderation_actions SET created_at = created_at - interval '25 hours'")
    assert hide_new_post().json()["sanction"] == "suspend_7d"
    db.execute("UPDATE moderation_actions SET created_at = created_at - interval '8 days'")
    assert hide_new_post().json()["sanction"] == "escalate"
    moderated = events(db, "community.content.moderated.v1")
    assert [e.get("sanction") for e in moderated] == ["warn", "suspend_24h", "suspend_7d", "escalate"]
    skip = client.post("/api/v1/moderation/actions", headers=mh, json={
        "target_type": "message", "target_id": uid(), "author_id": uid(), "action": "suspend_7d", "reason": "threats"})
    assert skip.status_code == 422  # skipping steps needs severe=true
    severe = client.post("/api/v1/moderation/actions", headers=mh, json={
        "target_type": "message", "target_id": uid(), "author_id": uid(), "action": "suspend_7d",
        "reason": "threatened another farmer", "severe": True})
    assert severe.status_code == 201
    assert client.post("/api/v1/moderation/actions", headers=keys.headers(), json={
        "target_type": "post", "target_id": uid(), "action": "hide", "reason": "x"}).status_code == 403


def test_translation_cached_and_degrades(client, keys):  # FR-COM-011
    post = new_post(client, keys).json()
    h = keys.headers()
    t = client.get(f"/api/v1/posts/{post['post_id']}/translation", params={"lang": "kn"}, headers=h).json()
    assert t["translated"] is True and t["title"].startswith("[kn]") and t["source_language"] == "en"
    client.get(f"/api/v1/posts/{post['post_id']}/translation", params={"lang": "kn"}, headers=h)
    assert client.app_state.translator.calls == 2  # title + body once; second request served from cache
    client.app_state.translator.down = True
    down = client.get(f"/api/v1/posts/{post['post_id']}/translation", params={"lang": "hi"}, headers=h)
    assert down.status_code == 503 and down.json()["error"]["code"] == "PLT_SERVICE_UNAVAILABLE"


def test_directory_events_are_version_ordered_and_deletion(client, keys, db):  # AGN-DOC-11 idempotent consumer
    from app.main import handlers

    user = uid()
    h = handlers(client.app_state.community)

    def apply(type_, data, time="2026-12-21T10:00:00Z"):
        tx(client, lambda s: h[type_](s, {"id": uid(), "time": time, "data": data}))

    apply("identity.role.changed.v1", {"user_id": user, "roles": ["farmer", "expert"], "status": "active",
                                       "identity_version": 3, "changed_by": uid(), "reason": "verified"})
    apply("identity.user.registered.v1", {"user_id": user, "roles": ["farmer"], "status": "active", "language": "kn",
                                          "identity_version": 1, "registered_at": "2026-12-01T00:00:00Z"})
    apply("profile.profile.updated.v1", {"user_id": user, "profile_version": 2, "language": "kn", "state_code": "KA",
                                         "district_code": "KA-MDY", "crop_ids": ["rice"], "expertise_crop_ids": ["rice"]})
    row = db.execute("SELECT roles, district_code, expertise_crop_codes FROM user_directory WHERE user_id = %s",
                     (user,)).fetchone()
    assert "EXPERT" in str(row[0]) and row[1:] == ("KA-MDY", ["rice"])  # older registered event did not undo v3
    post = new_post(client, keys, user).json()
    apply("identity.user.deleted.v1", {"user_id": user})
    shown = client.get(f"/api/v1/posts/{post['post_id']}", headers=keys.headers()).json()
    assert shown["title"] == "[deleted]" and shown["author_id"] is None


def test_messages_and_dealer_listings_can_be_reported_to_moderators(client, keys):  # FR-MSG-012, FR-DLR-008
    message_id, dealer_id = uid(), uid()
    for target_type, target_id in (("message", message_id), ("dealer", dealer_id)):
        r = client.post("/api/v1/reports", headers=keys.headers(uid()),
                        json={"target_type": target_type, "target_id": target_id, "reason": "abuse"})
        assert r.status_code == 201, r.text
    queue = client.get("/api/v1/moderation/queue", headers=keys.headers(roles=["moderator"])).json()["items"]
    seen = {(i["target_type"], i["target_id"]) for i in queue}
    assert {("message", message_id), ("dealer", dealer_id)} <= seen
    assert client.get("/api/v1/moderation/queue", headers=keys.headers()).status_code == 403
