"""dealer-service domain logic: BR-DLR-001 … 004, Q-DLR-001 … 004 (AGN-DOC-04, AGN-DOC-10)."""
import json
import uuid
from datetime import UTC, date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from agn_common.errors import AgnError
from agn_common.ids import uuid7
from agn_common.logging import get_logger
from agn_common.outbox import add_event
from agn_common.resilience import record_fallback
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.settings import DealerSettings

SERVICE = "dealer-service"
IST = ZoneInfo("Asia/Kolkata")
CATEGORIES = ("seed", "fertiliser", "pesticide", "equipment")
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
log = get_logger(__name__)


def iso(dt: datetime | None) -> str | None:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z") if dt else None


def is_open(hours: dict[str, Any] | None, now: datetime | None = None) -> bool | None:
    """opening_hours = {"mon": [["09:00", "13:00"], ["15:00", "20:00"]], ...} in IST; None when not given."""
    if not hours:
        return None
    now = (now or datetime.now(IST)).astimezone(IST)
    hm = now.strftime("%H:%M")
    return any(start <= hm < end for start, end in hours.get(DAYS[now.weekday()], []))


def validate_hours(hours: dict[str, Any] | None) -> None:
    if hours is None:
        return
    for day, spans in hours.items():
        ok = day in DAYS and isinstance(spans, list) and all(
            isinstance(s, list) and len(s) == 2 and all(isinstance(t, str) and len(t) == 5 and t[2] == ":" for t in s)
            and s[0] < s[1] for s in spans)
        if not ok:
            raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": f"opening_hours.{day}", "reason": "INVALID_SPAN"}])


class DealerService:
    def __init__(self, settings: DealerSettings, reply_checker=None) -> None:
        self.s, self.reply_checker = settings, reply_checker

    # ------------------------------------------------------------------ own listing (FR-DLR-001, BR-DLR-004)
    async def me(self, session: AsyncSession, user_id: str) -> dict[str, Any]:
        row = await self._by_user(session, user_id)
        if row is None:
            ver = await self._verification(session, user_id)
            return {"listing": None, "verification": ver}
        return await self.listing(session, str(row.id), owner_view=True)

    async def _by_user(self, session: AsyncSession, user_id: str):
        return (await session.execute(text("SELECT * FROM dealers WHERE user_id = :u"), {"u": uuid.UUID(user_id)})).first()

    async def _verification(self, session: AsyncSession, user_id: str) -> dict[str, Any] | None:
        v = (await session.execute(text("SELECT * FROM dealer_verifications WHERE user_id = :u"),
                                   {"u": uuid.UUID(user_id)})).first()
        if v is None:
            return None
        return {"decision": v.decision, "licence_expiry": v.licence_expiry.isoformat() if v.licence_expiry else None,
                "categories": sorted(c.lower() for c in v.categories)}

    async def upsert_me(self, session: AsyncSession, user_id: str, body: dict[str, Any]) -> dict[str, Any]:
        uid = uuid.UUID(user_id)
        district = (await session.execute(text("SELECT 1 FROM district_centroids WHERE district_code = :d"),
                                          {"d": body["district_code"]})).first()
        if district is None:
            raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "district_code", "reason": "NOT_IN_CATALOGUE"}])
        validate_hours(body.get("opening_hours"))
        ver = (await session.execute(text("SELECT licence_expiry, categories FROM dealer_verifications WHERE user_id = :u "
                                          "AND decision = 'approved'"), {"u": uid})).first()
        cats = sorted(set(body["categories"]))
        verified_cats = {c.lower() for c in ver.categories} if ver else set()
        if verified_cats and not set(cats) <= verified_cats:  # BR-IDN-005: one licence per category
            raise AgnError("PLT_VALIDATION_FAILED", "List only the categories your verified licences cover.",
                           details=[{"field": "categories", "reason": "NOT_LICENSED",
                                     "allowed": sorted(verified_cats)}])
        params = {"u": uid, "name": body["shop_name"].strip(), "addr": body["address"].strip(),
                  "d": body["district_code"], "lat": body["location"]["lat"], "lon": body["location"]["lon"],
                  "hours": json.dumps(body.get("opening_hours")) if body.get("opening_hours") is not None else None,
                  "photos": [str(uuid.UUID(m)) for m in body.get("photo_media_ids", [])],
                  "lic": json.dumps(body.get("licence_numbers", {})), "exp": ver.licence_expiry if ver else None}
        row = (await session.execute(text(
            "INSERT INTO dealers (id, user_id, shop_name, address, district_code, location, opening_hours, photo_media_ids, "
            "licence_numbers, verification_expires_at) VALUES (:id, :u, :name, :addr, :d, "
            "ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography, CAST(:hours AS jsonb), CAST(:photos AS uuid[]), "
            "CAST(:lic AS jsonb), :exp) "
            "ON CONFLICT (user_id) DO UPDATE SET shop_name = EXCLUDED.shop_name, address = EXCLUDED.address, "
            "district_code = EXCLUDED.district_code, location = EXCLUDED.location, opening_hours = EXCLUDED.opening_hours, "
            "photo_media_ids = EXCLUDED.photo_media_ids, licence_numbers = EXCLUDED.licence_numbers, updated_at = now(), "
            "row_version = dealers.row_version + 1 RETURNING id"), {"id": uuid7(), **params})).one()
        await session.execute(text("DELETE FROM dealer_categories WHERE dealer_id = :id"), {"id": row.id})
        for c in cats:
            await session.execute(text("INSERT INTO dealer_categories (dealer_id, category) "
                                       "VALUES (:id, CAST(:c AS dealer_category))"), {"id": row.id, "c": c.upper()})
        return await self.listing(session, str(row.id), owner_view=True)

    async def listing(self, session: AsyncSession, dealer_id: str, owner_view: bool = False) -> dict[str, Any]:
        row = (await session.execute(text(
            "SELECT d.*, ST_Y(d.location::geometry) AS lat, ST_X(d.location::geometry) AS lon, "
            "(SELECT array_agg(c.category ORDER BY c.category) FROM dealer_categories c WHERE c.dealer_id = d.id) AS cats "
            "FROM dealers d WHERE d.id = :id"), {"id": _uuid(dealer_id)})).first()
        if row is None or (row.status != "ACTIVE" and not owner_view):
            raise AgnError("PLT_NOT_FOUND")
        return dealer_json(row)

    # ------------------------------------------------------------------ search (FR-DLR-003/004/005, Q-DLR-001/002)
    async def search(self, session: AsyncSession, lat: float | None, lon: float | None, district: str | None,
                     radius_km: int | None, category: str | None, open_now: bool) -> dict[str, Any]:
        radius = radius_km or self.s.radius_default_km
        if radius not in self.s.radius_options_km:
            raise AgnError("DLR_INVALID_RADIUS", "Choose 5, 10, 25 or 50 km.", rule="BR-DLR-001",
                           details=[{"field": "radius_km", "reason": "ALLOWED_5_10_25_50"}])
        origin = "location"
        if lat is None or lon is None:
            if not district:
                raise AgnError("PLT_VALIDATION_FAILED", "Share your location or set your district.",
                               details=[{"field": "lat", "reason": "LOCATION_OR_DISTRICT_REQUIRED"}])
            c = (await session.execute(text(  # Q-DLR-002
                "SELECT ST_Y(centroid::geometry) AS lat, ST_X(centroid::geometry) AS lon FROM district_centroids "
                "WHERE district_code = :d"), {"d": district})).first()
            if c is None:
                raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "district", "reason": "NOT_IN_CATALOGUE"}])
            lat, lon, origin = c.lat, c.lon, "district_centre"
        rows = (await session.execute(text("""
WITH o AS (SELECT ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography AS g)
SELECT d.*, ST_Y(d.location::geometry) AS lat, ST_X(d.location::geometry) AS lon,
       (SELECT array_agg(c.category ORDER BY c.category) FROM dealer_categories c WHERE c.dealer_id = d.id) AS cats,
       ST_Distance(d.location, o.g) / 1000 AS km,
       0.5 * (1 - ST_Distance(d.location, o.g) / (:r * 1000.0)) + 0.3 * (d.bayes_rating / 5)
       + 0.2 * (coalesce(d.verification_expires_at >= CAST(:today AS date), false))::int AS score
FROM dealers d, o
WHERE d.status = 'ACTIVE' AND ST_DWithin(d.location, o.g, :r * 1000)
  AND (CAST(:cat AS dealer_category) IS NULL OR EXISTS (SELECT 1 FROM dealer_categories c WHERE c.dealer_id = d.id
       AND c.category = CAST(:cat AS dealer_category)))
ORDER BY score DESC, km LIMIT 50"""), {"lat": lat, "lon": lon, "r": radius, "today": date_ist(),
                                       "cat": category.upper() if category else None})).all()  # Q-DLR-001
        items = []
        for r in rows:
            item = {**dealer_json(r), "distance_km": round(r.km, 2), "score": round(float(r.score), 4)}
            if open_now and item["open_now"] is not True:
                continue
            items.append(item)
        return {"origin": {"lat": lat, "lon": lon, "source": origin}, "radius_km": radius, "items": items}

    # ------------------------------------------------------------------ inquiries (FR-DLR-007, FR-MKT-016)
    async def inquiry(self, session: AsyncSession, farmer_id: str, dealer_id: str, category: str) -> dict[str, Any]:
        d = (await session.execute(text(
            "SELECT d.id, d.user_id, d.district_code, d.status, EXISTS (SELECT 1 FROM dealer_categories c "
            "WHERE c.dealer_id = d.id AND c.category = CAST(:c AS dealer_category)) AS sells FROM dealers d WHERE d.id = :id"),
            {"id": _uuid(dealer_id), "c": category.upper()})).first()
        if d is None or d.status != "ACTIVE":
            raise AgnError("PLT_NOT_FOUND")
        if str(d.user_id) == farmer_id:
            raise AgnError("PLT_FORBIDDEN", "You cannot contact your own shop.")
        if not d.sells:
            raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "category", "reason": "NOT_SOLD_HERE"}])
        iid = uuid7()
        now = datetime.now(UTC)
        await session.execute(text(
            "INSERT INTO inquiries (id, dealer_id, farmer_id, category, district_code, created_at) "
            "VALUES (:id, :d, :f, CAST(:c AS dealer_category), :dc, :t)"),
            {"id": iid, "d": d.id, "f": uuid.UUID(farmer_id), "c": category.upper(), "dc": d.district_code, "t": now})
        # Demand is counted in the dealer's district: where the input is bought (FR-MKT-016, Q-MKT-012).
        await add_event(session, "dealer.inquiry.recorded.v1", SERVICE, str(d.id), {
            "inquiry_id": str(iid), "dealer_id": str(d.id), "farmer_id": farmer_id, "category": category,
            "district_code": d.district_code, "occurred_at": iso(now)})
        return {"inquiry_id": str(iid), "dealer_id": str(d.id), "dealer_user_id": str(d.user_id)}

    # ------------------------------------------------------------------ reviews (FR-DLR-006, 009; BR-DLR-003)
    async def reviews(self, session: AsyncSession, dealer_id: str, limit: int, before: datetime | None) -> dict:
        await self.listing(session, dealer_id)
        rows = (await session.execute(text(  # Q-DLR-004 with a keyset cursor
            "SELECT r.*, rr.text AS reply, rr.created_at AS replied_at FROM reviews r "
            "LEFT JOIN review_replies rr ON rr.review_id = r.id WHERE r.dealer_id = :d "
            "AND (CAST(:b AS timestamptz) IS NULL OR r.created_at < :b) ORDER BY r.created_at DESC LIMIT :n"),
            {"d": _uuid(dealer_id), "b": before, "n": limit + 1})).all()
        more = len(rows) > limit
        rows = rows[:limit]
        return {"items": [review_json(r) for r in rows],
                "next_cursor": iso(rows[-1].created_at) if more else None}

    async def create_review(self, session: AsyncSession, farmer_id: str, dealer_id: str, rating: int,
                            text_: str | None) -> dict[str, Any]:
        d = (await session.execute(text("SELECT id, user_id, status FROM dealers WHERE id = :id FOR UPDATE"),
                                   {"id": _uuid(dealer_id)})).first()
        if d is None or d.status != "ACTIVE":
            raise AgnError("PLT_NOT_FOUND")
        if str(d.user_id) == farmer_id:
            raise AgnError("DLR_REVIEW_NOT_ELIGIBLE", "Dealers cannot review their own shop.", rule="BR-DLR-003")
        existing = (await session.execute(text("SELECT id FROM reviews WHERE dealer_id = :d AND farmer_id = :f"),
                                          {"d": d.id, "f": uuid.UUID(farmer_id)})).scalar()
        if existing:
            raise AgnError("DLR_REVIEW_NOT_ELIGIBLE", "You have already reviewed this dealer. You can edit your review.",
                           rule="BR-DLR-003", details=[{"field": "review_id", "reason": str(existing)}])
        if self.reply_checker is None:
            raise AgnError("PLT_SERVICE_UNAVAILABLE")
        try:
            replied = await self.reply_checker(farmer_id, str(d.user_id))
        except AgnError:
            record_fallback("dealer-service", "messaging-service", "HasDealerReplied")  # fail closed (BR-DLR-004)
            raise
        except Exception as exc:
            record_fallback("dealer-service", "messaging-service", "HasDealerReplied")
            log.warning("has_dealer_replied_failed", error=repr(exc))
            raise AgnError("PLT_SERVICE_UNAVAILABLE", "We could not check your conversation. Try again.") from exc
        if not replied:
            raise AgnError("DLR_REVIEW_NOT_ELIGIBLE", "You can review a dealer after they have replied to you in a "
                           "conversation.", rule="BR-DLR-003")
        rid = uuid7()
        await session.execute(text("INSERT INTO reviews (id, dealer_id, farmer_id, rating, text) "
                                   "VALUES (:id, :d, :f, :r, :t)"),
                              {"id": rid, "d": d.id, "f": uuid.UUID(farmer_id), "r": rating, "t": text_})
        await self._rate(session, d.id, rating, 1)  # Q-DLR-003
        await add_event(session, "dealer.review.created.v1", SERVICE, str(d.id), {
            "review_id": str(rid), "dealer_id": str(d.id), "farmer_id": farmer_id, "rating": rating,
            "dealer_user_id": str(d.user_id)})
        return await self._review(session, rid)

    async def _rate(self, session: AsyncSession, dealer_id: uuid.UUID, delta_sum: int, delta_count: int) -> None:
        await session.execute(text(
            "UPDATE dealers SET rating_sum = rating_sum + :s, rating_count = rating_count + :c, "
            "bayes_rating = round((CAST(:w AS numeric) * CAST(:m AS numeric) + rating_sum + :s) "
            "/ (CAST(:w AS numeric) + rating_count + :c), 2) WHERE id = :id"),
            {"s": delta_sum, "c": delta_count, "id": dealer_id, "w": self.s.prior_weight, "m": self.s.prior_mean})

    async def _review(self, session: AsyncSession, rid: uuid.UUID) -> dict[str, Any]:
        r = (await session.execute(text("SELECT r.*, rr.text AS reply, rr.created_at AS replied_at FROM reviews r "
                                        "LEFT JOIN review_replies rr ON rr.review_id = r.id WHERE r.id = :id"),
                                   {"id": rid})).one()
        return review_json(r)

    async def edit_review(self, session: AsyncSession, farmer_id: str, review_id: str, rating: int | None,
                          text_: str | None, clear_text: bool) -> dict[str, Any]:
        rid = _uuid(review_id)
        r = (await session.execute(text("SELECT * FROM reviews WHERE id = :id FOR UPDATE"), {"id": rid})).first()
        if r is None:
            raise AgnError("PLT_NOT_FOUND")
        if str(r.farmer_id) != farmer_id:
            raise AgnError("PLT_FORBIDDEN", "You can only edit your own review.")
        new_rating = rating if rating is not None else r.rating
        new_text = None if clear_text else (text_ if text_ is not None else r.text)
        await session.execute(text("UPDATE reviews SET rating = :r, text = :t, edited_at = now(), updated_at = now() "
                                   "WHERE id = :id"), {"r": new_rating, "t": new_text, "id": rid})
        if new_rating != r.rating:
            await session.execute(text("SELECT 1 FROM dealers WHERE id = :d FOR UPDATE"), {"d": r.dealer_id})
            await self._rate(session, r.dealer_id, new_rating - r.rating, 0)
        return await self._review(session, rid)

    async def reply(self, session: AsyncSession, dealer_user_id: str, review_id: str, text_: str) -> dict[str, Any]:
        rid = _uuid(review_id)
        r = (await session.execute(text("SELECT r.id, d.user_id FROM reviews r JOIN dealers d ON d.id = r.dealer_id "
                                        "WHERE r.id = :id"), {"id": rid})).first()
        if r is None:
            raise AgnError("PLT_NOT_FOUND")
        if str(r.user_id) != dealer_user_id:
            raise AgnError("PLT_FORBIDDEN", "You can only reply to reviews of your own shop.")
        done = (await session.execute(text("INSERT INTO review_replies (review_id, text) VALUES (:id, :t) "
                                           "ON CONFLICT DO NOTHING RETURNING review_id"), {"id": rid, "t": text_})).first()
        if done is None:
            raise AgnError("PLT_CONFLICT", "You have already replied to this review.")
        return await self._review(session, rid)

    # ------------------------------------------------------------------ identity events
    async def on_verification(self, session: AsyncSession, data: dict[str, Any], event_time: datetime) -> None:
        """BR-DLR-004: verification is current until the licence expiry recorded at verification."""
        if data["role"] != "dealer":
            return
        uid = uuid.UUID(data["user_id"])
        expiry = date.fromisoformat(data["licence_expiry"]) if data.get("licence_expiry") else None
        cats = [c.upper() for c in data.get("categories", []) if c in CATEGORIES]
        await session.execute(text(
            "INSERT INTO dealer_verifications (user_id, application_id, decision, licence_expiry, categories, decided_at) "
            "VALUES (:u, :a, :d, :x, CAST(:c AS dealer_category[]), :t) ON CONFLICT (user_id) DO UPDATE SET "
            "application_id = EXCLUDED.application_id, decision = EXCLUDED.decision, licence_expiry = EXCLUDED.licence_expiry, "
            "categories = EXCLUDED.categories, decided_at = EXCLUDED.decided_at, updated_at = now() "
            "WHERE dealer_verifications.decided_at <= EXCLUDED.decided_at"),
            {"u": uid, "a": uuid.UUID(data["application_id"]), "d": data["decision"], "x": expiry, "c": cats,
             "t": event_time})
        if data["decision"] == "approved":
            await session.execute(text("UPDATE dealers SET verification_expires_at = :x, status = 'ACTIVE' "
                                       "WHERE user_id = :u"), {"x": expiry, "u": uid})

    async def on_roles(self, session: AsyncSession, data: dict[str, Any], event_time: datetime) -> None:
        uid = uuid.UUID(data["user_id"])
        await session.execute(text(
            "INSERT INTO user_directory (user_id, roles, status, language, identity_version, source_event_time) "
            "VALUES (:u, CAST(:r AS user_role[]), CAST(:s AS account), 'EN', :v, :t) ON CONFLICT (user_id) DO UPDATE SET "
            "roles = EXCLUDED.roles, status = EXCLUDED.status, identity_version = EXCLUDED.identity_version, "
            "source_event_time = EXCLUDED.source_event_time, updated_at = now() "
            "WHERE user_directory.identity_version < EXCLUDED.identity_version"),
            {"u": uid, "r": [r.upper() for r in data["roles"]], "s": data["status"].upper(), "v": data["identity_version"],
             "t": event_time})
        listed = "dealer" in data["roles"] and data["status"] == "active"
        await session.execute(text("UPDATE dealers SET status = CAST(:s AS dealer_status) WHERE user_id = :u"),
                              {"s": "ACTIVE" if listed else "HIDDEN", "u": uid})

    async def on_user_deleted(self, session: AsyncSession, user_id: str) -> None:
        uid = uuid.UUID(user_id)
        await session.execute(text("UPDATE dealers SET status = 'HIDDEN', photo_media_ids = '{}', licence_numbers = '{}', "
                                   "opening_hours = NULL, address = '', shop_name = '[deleted]' WHERE user_id = :u"),
                              {"u": uid})
        await session.execute(text("UPDATE reviews SET text = NULL WHERE farmer_id = :u"), {"u": uid})
        await session.execute(text("DELETE FROM dealer_verifications WHERE user_id = :u"), {"u": uid})
        await session.execute(text("UPDATE user_directory SET status = 'DELETED' WHERE user_id = :u"), {"u": uid})


def date_ist() -> date:
    return datetime.now(IST).date()


def _uuid(value: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError as exc:
        raise AgnError("PLT_NOT_FOUND") from exc


def dealer_json(r) -> dict[str, Any]:
    exp = r.verification_expires_at
    verified = bool(exp and exp >= date_ist())
    return {"dealer_id": str(r.id), "user_id": str(r.user_id), "shop_name": r.shop_name, "address": r.address,
            "district_code": r.district_code, "location": {"lat": r.lat, "lon": r.lon},
            "categories": [c.lower() for c in (r.cats or [])], "opening_hours": r.opening_hours,
            "open_now": is_open(r.opening_hours), "photo_media_ids": [str(m) for m in r.photo_media_ids],
            "licence_numbers": r.licence_numbers, "verified": verified,
            "verification": "current" if verified else ("expired" if exp else "none"),
            "verification_expires_at": exp.isoformat() if exp else None,
            "rating": {"bayes": float(r.bayes_rating), "count": r.rating_count,
                       "mean": round(r.rating_sum / r.rating_count, 2) if r.rating_count else None},
            "status": r.status.lower()}


def review_json(r) -> dict[str, Any]:
    return {"review_id": str(r.id), "dealer_id": str(r.dealer_id), "farmer_id": str(r.farmer_id), "rating": r.rating,
            "text": r.text, "edited": r.edited_at is not None, "created_at": iso(r.created_at),
            "reply": {"text": r.reply, "created_at": iso(r.replied_at)} if r.reply else None}
