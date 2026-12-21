"""Listings (FR-DLR-001, BR-DLR-004), radius search and ranking (BR-DLR-001/002), inquiries (FR-MKT-016),
reviews and replies (BR-DLR-003, FR-DLR-009), identity events."""
import uuid
from datetime import UTC, date, datetime, timedelta

from agn_common.db import run_tx
from app.main import handlers

MANDYA = {"lat": 12.524, "lon": 76.895}


def uid() -> str:
    return str(uuid.uuid4())


def tx(client, fn):
    async def go():
        async with client.app_state.sessionmaker() as s:
            return await run_tx(s, lambda: fn(s))
    return client.portal.call(go)


def deliver(client, type_, data):
    h = handlers(client.app_state.dealers)
    tx(client, lambda s: h[type_](s, {"id": uid(), "time": datetime.now(UTC).isoformat(), "data": data}))


def verify(client, user, expiry, categories=("seed", "fertiliser")):
    deliver(client, "identity.verification.decided.v1", {
        "user_id": user, "application_id": uid(), "role": "dealer", "decision": "approved", "reason": "ok",
        "licence_expiry": expiry.isoformat(), "categories": list(categories)})


def shop(client, keys, user, name="Raita Agro Kendra", where=MANDYA, cats=("seed",), hours=None, district="KA-MDY"):
    r = client.put("/api/v1/dealers/me", headers=keys.headers(user, roles=["dealer"]), json={
        "shop_name": name, "address": "Main road, near APMC", "district_code": district, "location": where,
        "categories": list(cats), "opening_hours": hours, "licence_numbers": {"seed": "KA-SD-0001"}})
    assert r.status_code == 200, r.text
    return r.json()


def events(db, type_):
    return [r[0]["data"] for r in db.execute("SELECT payload FROM outbox_events WHERE event_type = %s ORDER BY seq",
                                             (type_,))]


def test_listing_and_verification_badge(client, keys):  # FR-DLR-001, BR-DLR-004, FR-DLR-002
    dealer = uid()
    assert client.get("/api/v1/dealers/me", headers=keys.headers(dealer, roles=["dealer"])).json()["listing"] is None
    verify(client, dealer, date.today() + timedelta(days=365))
    me = client.get("/api/v1/dealers/me", headers=keys.headers(dealer, roles=["dealer"])).json()
    assert me["verification"]["categories"] == ["fertiliser", "seed"]
    listing = shop(client, keys, dealer, cats=("seed", "fertiliser"))
    assert listing["verified"] is True and listing["location"]["lat"] == 12.524
    bad = client.put("/api/v1/dealers/me", headers=keys.headers(dealer, roles=["dealer"]), json={
        "shop_name": "X shop", "address": "Main road", "district_code": "KA-MDY", "location": MANDYA,
        "categories": ["equipment"]})
    assert bad.status_code == 422 and bad.json()["error"]["details"][0]["reason"] == "NOT_LICENSED"
    farmer_try = client.put("/api/v1/dealers/me", headers=keys.headers(roles=["farmer"]), json={})
    assert farmer_try.status_code in (403, 422)
    expired = uid()
    verify(client, expired, date.today() - timedelta(days=1))
    old = shop(client, keys, expired, name="Old licence shop")
    assert old["verified"] is False and old["verification"] == "expired"


def test_radius_ranking_and_filters(client, keys):  # BR-DLR-001, BR-DLR-002, FR-DLR-004, FR-DLR-003
    near, far, verified_far = uid(), uid(), uid()
    shop(client, keys, near, name="Near shop", where={"lat": 12.53, "lon": 76.90})                 # ~0.8 km
    shop(client, keys, far, name="Far shop", where={"lat": 12.60, "lon": 76.95})                   # ~10 km
    verify(client, verified_far, date.today() + timedelta(days=100))
    shop(client, keys, verified_far, name="Verified shop", where={"lat": 12.545, "lon": 76.915})   # ~3.2 km
    shop(client, keys, uid(), name="Mysuru shop", where={"lat": 12.30, "lon": 76.64}, district="KA-MYS")  # ~37 km
    h = keys.headers()
    r = client.get("/api/v1/dealers/search", params=MANDYA, headers=h).json()
    names = [i["shop_name"] for i in r["items"]]
    assert "Mysuru shop" not in names and all(i["distance_km"] <= 10 for i in r["items"])
    assert names[:2] == ["Verified shop", "Near shop"]  # 0.2 verified outweighs up to 4 km more at 10 km radius
    top = r["items"][0]
    expected = 0.5 * (1 - top["distance_km"] / 10) + 0.3 * (3.5 / 5) + 0.2
    assert abs(top["score"] - expected) < 0.001
    wide = client.get("/api/v1/dealers/search", params={**MANDYA, "radius_km": 50}, headers=h).json()
    assert "Mysuru shop" in [i["shop_name"] for i in wide["items"]]
    bad = client.get("/api/v1/dealers/search", params={**MANDYA, "radius_km": 15}, headers=h)
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "DLR_INVALID_RADIUS"
    by_district = client.get("/api/v1/dealers/search", params={"district": "KA-MDY"}, headers=h).json()
    assert by_district["origin"]["source"] == "district_centre" and by_district["items"]
    none = client.get("/api/v1/dealers/search", params={**MANDYA, "category": "equipment"}, headers=h).json()
    assert none["items"] == []


def test_open_now_filter(client, keys):  # FR-DLR-004
    always = {d: [["00:00", "23:59"]] for d in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")}
    shop(client, keys, uid(), name="Open shop", hours=always)
    shop(client, keys, uid(), name="Closed shop", hours={})
    items = client.get("/api/v1/dealers/search", params={**MANDYA, "open_now": True}, headers=keys.headers()).json()["items"]
    assert [i["shop_name"] for i in items] == ["Open shop"]


def test_inquiry_event_for_demand(client, keys, db):  # FR-DLR-007, FR-MKT-016
    dealer = uid()
    listing = shop(client, keys, dealer)
    farmer = uid()
    r = client.post(f"/api/v1/dealers/{listing['dealer_id']}/inquiries", headers=keys.headers(farmer),
                    json={"category": "seed"})
    assert r.status_code == 201 and r.json()["dealer_user_id"] == dealer
    ev = events(db, "dealer.inquiry.recorded.v1")
    assert len(ev) == 1 and ev[0]["district_code"] == "KA-MDY" and ev[0]["category"] == "seed"
    no = client.post(f"/api/v1/dealers/{listing['dealer_id']}/inquiries", headers=keys.headers(farmer),
                     json={"category": "pesticide"})
    assert no.status_code == 422


def test_review_eligibility_once_and_bayes(client, keys, db):  # BR-DLR-003, BR-DLR-002, FR-DLR-006
    dealer, farmer = uid(), uid()
    listing = shop(client, keys, dealer)
    path = f"/api/v1/dealers/{listing['dealer_id']}/reviews"
    early = client.post(path, headers=keys.headers(farmer), json={"rating": 5, "text": "Good seed"})
    assert early.status_code == 403 and early.json()["error"]["code"] == "DLR_REVIEW_NOT_ELIGIBLE"
    client.app_state.reply_checker.replied.add((farmer, dealer))
    ok = client.post(path, headers=keys.headers(farmer), json={"rating": 5, "text": "Good seed"})
    assert ok.status_code == 201, ok.text
    again = client.post(path, headers=keys.headers(farmer), json={"rating": 4})
    assert again.status_code == 403 and again.json()["error"]["details"][0]["reason"] == ok.json()["review_id"]
    got = client.get(f"/api/v1/dealers/{listing['dealer_id']}", headers=keys.headers()).json()
    assert got["rating"]["bayes"] == round((5 * 3.5 + 5) / 6, 2) and got["rating"]["count"] == 1
    edit = client.patch(f"/api/v1/reviews/{ok.json()['review_id']}", headers=keys.headers(farmer), json={"rating": 2})
    assert edit.status_code == 200 and edit.json()["edited"] is True
    got = client.get(f"/api/v1/dealers/{listing['dealer_id']}", headers=keys.headers()).json()
    assert got["rating"]["bayes"] == round((5 * 3.5 + 2) / 6, 2)
    other = client.patch(f"/api/v1/reviews/{ok.json()['review_id']}", headers=keys.headers(uid()), json={"rating": 1})
    assert other.status_code == 403
    assert events(db, "dealer.review.created.v1")[0]["rating"] == 5
    self_review = client.post(path, headers=keys.headers(dealer, roles=["farmer", "dealer"]), json={"rating": 5})
    assert self_review.status_code == 403
    client.app_state.reply_checker.down = True
    down = client.post(path, headers=keys.headers(uid()), json={"rating": 3})
    assert down.status_code == 503


def test_dealer_reply_once(client, keys):  # FR-DLR-009
    dealer, farmer = uid(), uid()
    listing = shop(client, keys, dealer)
    client.app_state.reply_checker.replied.add((farmer, dealer))
    review = client.post(f"/api/v1/dealers/{listing['dealer_id']}/reviews", headers=keys.headers(farmer),
                         json={"rating": 4}).json()
    dh = keys.headers(dealer, roles=["dealer"])
    assert client.post(f"/api/v1/reviews/{review['review_id']}/reply", headers=keys.headers(uid(), roles=["dealer"]),
                       json={"text": "Thanks"}).status_code == 403
    r = client.post(f"/api/v1/reviews/{review['review_id']}/reply", headers=dh, json={"text": "Thank you, come again"})
    assert r.status_code == 201 and r.json()["reply"]["text"] == "Thank you, come again"
    assert client.post(f"/api/v1/reviews/{review['review_id']}/reply", headers=dh, json={"text": "x"}).status_code == 409
    page = client.get(f"/api/v1/dealers/{listing['dealer_id']}/reviews", headers=keys.headers()).json()
    assert page["items"][0]["reply"]["text"] == "Thank you, come again"


def test_role_removal_and_deletion_hide_listing(client, keys):
    dealer = uid()
    listing = shop(client, keys, dealer)
    deliver(client, "identity.role.changed.v1", {"user_id": dealer, "roles": ["farmer"], "status": "active",
                                                 "identity_version": 5, "changed_by": uid(), "reason": "revoked"})
    assert client.get(f"/api/v1/dealers/{listing['dealer_id']}", headers=keys.headers()).status_code == 404
    deliver(client, "identity.role.changed.v1", {"user_id": dealer, "roles": ["farmer", "dealer"], "status": "active",
                                                 "identity_version": 6, "changed_by": uid(), "reason": "restored"})
    assert client.get(f"/api/v1/dealers/{listing['dealer_id']}", headers=keys.headers()).status_code == 200
    deliver(client, "identity.user.deleted.v1", {"user_id": dealer})
    assert client.get(f"/api/v1/dealers/{listing['dealer_id']}", headers=keys.headers()).status_code == 404
