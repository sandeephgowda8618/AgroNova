"""notification-service: BR-MSG-007 de-duplication, collapse and preferences; Q-MSG-010 … 012."""
import uuid
from datetime import UTC, date, datetime
from typing import Any

from agn_common.errors import AgnError
from agn_common.ids import uuid7
from agn_common.logging import get_logger
from agn_common.outbox import add_event
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.settings import NotificationSettings
from app.templates import CROP, DURATION, ROLE, inr, render

SERVICE = "notification-service"
TYPES = ("price_alert", "reply", "verification", "diagnosis", "message", "moderation", "security")
ALWAYS_ON = ("moderation", "security")  # BR-MSG-007: cannot be disabled
log = get_logger(__name__)


def iso(dt: datetime | None) -> str | None:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z") if dt else None


def market_label(code: str) -> str:
    state, _, name = code.partition("-")
    return f"{name.replace('_', ' ').title()} ({state})" if name else code


class NotificationService:
    def __init__(self, settings: NotificationSettings, redis) -> None:
        self.s, self.redis = settings, redis

    # ------------------------------------------------------------------ core create (BR-MSG-007)
    async def _language(self, session: AsyncSession, uid: uuid.UUID) -> str:
        lang = (await session.execute(text("SELECT language FROM user_directory WHERE user_id = :u"), {"u": uid})).scalar()
        return lang.lower() if lang else "en"

    async def _enabled(self, session: AsyncSession, uid: uuid.UUID, ntype: str) -> bool:
        if ntype in ALWAYS_ON:
            return True
        row = (await session.execute(text("SELECT enabled FROM notification_preferences WHERE user_id = :u "
                                          "AND type = CAST(:t AS notification_type)"),
                                     {"u": uid, "t": ntype.upper()})).scalar()
        return row is None or row

    async def notify(self, session: AsyncSession, user_id: str, ntype: str, template: str, link: str,
                     source_event_id: str, collapse_key: str | None = None, **values: Any) -> dict[str, Any] | None:
        """One notification per (user, source event); message notifications collapse per conversation."""
        uid = uuid.UUID(user_id)
        status = (await session.execute(text("SELECT status FROM user_directory WHERE user_id = :u"), {"u": uid})).scalar()
        if status == "DELETED" or not await self._enabled(session, uid, ntype):
            return None
        lang = await self._language(session, uid)
        if collapse_key:  # Q-MSG-010
            values.setdefault("count", 1)
            title, body = render(template, lang, **values)
            row = (await session.execute(text(
                "INSERT INTO notifications (id, user_id, type, title, body, link, collapse_key, source_event_id) "
                "VALUES (:id, :u, CAST(:t AS notification_type), :title, :body, :link, :ck, :src) "
                "ON CONFLICT (user_id, collapse_key) WHERE read_at IS NULL AND collapse_key IS NOT NULL "
                "DO UPDATE SET count = notifications.count + 1, updated_at = now() RETURNING *"),
                {"id": uuid7(), "u": uid, "t": ntype.upper(), "title": title, "body": body, "link": link,
                 "ck": collapse_key, "src": uuid.UUID(source_event_id)})).one()
            if row.count > 1:  # body shows the collapsed count in the reader's language
                _, body = render(template, lang, **{**values, "count": row.count})
                row = (await session.execute(text("UPDATE notifications SET body = :b WHERE id = :id RETURNING *"),
                                             {"b": body, "id": row.id})).one()
        else:
            title, body = render(template, lang, **values)
            row = (await session.execute(text(
                "INSERT INTO notifications (id, user_id, type, title, body, link, source_event_id) "
                "VALUES (:id, :u, CAST(:t AS notification_type), :title, :body, :link, :src) "
                "ON CONFLICT (user_id, source_event_id) DO NOTHING RETURNING *"),
                {"id": uuid7(), "u": uid, "t": ntype.upper(), "title": title, "body": body, "link": link,
                 "src": uuid.UUID(source_event_id)})).first()
            if row is None:
                return None  # duplicate source event dropped
        unread = (await session.execute(text("SELECT count(*) FROM notifications WHERE user_id = :u AND read_at IS NULL"),
                                        {"u": uid})).scalar()
        await add_event(session, "notification.notification.created.v1", SERVICE, user_id, {
            "notification_id": str(row.id), "user_id": user_id, "type": ntype, "title": row.title, "body": row.body,
            "link": row.link, "created_at": iso(row.created_at), "unread_count": unread})
        await self._drop_cache(user_id)
        return notification_json(row)

    async def _drop_cache(self, user_id: str) -> None:
        try:
            await self.redis.delete(f"agn:notification:unread:{user_id}")
        except Exception:
            pass

    # ------------------------------------------------------------------ event → notification mapping
    async def on_alert(self, session: AsyncSession, env: dict[str, Any]) -> None:
        d = env["data"]
        crop, market, _ = d["series_id"].split(":")
        lang = await self._language(session, uuid.UUID(d["user_id"]))
        day = date.fromisoformat(d["trade_date"]).strftime("%d %b")
        await self.notify(session, d["user_id"], "price_alert", f"price_{d['direction']}",
                          f"/market?crop={crop}&market={market}", env["id"],
                          crop=CROP.get(crop, {}).get(lang, crop.title()), threshold=inr(d["threshold"]),
                          price=inr(d["price"]), market=market_label(market), date=day)

    async def on_comment(self, session: AsyncSession, env: dict[str, Any]) -> None:
        d = env["data"]
        link = f"/community/posts/{d['post_id']}#comment-{d['comment_id']}"
        if d.get("parent_author_id") and d["parent_author_id"] != d["author_id"]:
            await self.notify(session, d["parent_author_id"], "reply", "reply_to_comment", link, env["id"])
        if d["post_author_id"] != d["author_id"] and d["post_author_id"] != d.get("parent_author_id"):
            await self.notify(session, d["post_author_id"], "reply", "answer_on_post", link, env["id"])

    async def on_verified(self, session: AsyncSession, env: dict[str, Any]) -> None:
        d = env["data"]
        link = f"/community/posts/{d['post_id']}#comment-{d['comment_id']}"
        await self.notify(session, d["comment_author_id"], "verification", "answer_verified", link, env["id"])
        if d["post_author_id"] != d["comment_author_id"]:
            await self.notify(session, d["post_author_id"], "verification", "post_answer_verified", link, env["id"])

    async def on_moderated(self, session: AsyncSession, env: dict[str, Any]) -> None:
        d = env["data"]
        action, sanction, reason = d["action"], d.get("sanction"), d.get("reason") or ""
        lang = await self._language(session, uuid.UUID(d["author_id"]))
        link = "/community/guidelines"
        # One notification per event (uq user + source event): the sanction message carries the most information.
        if sanction in DURATION:
            await self.notify(session, d["author_id"], "moderation", "sanction_suspend", link, env["id"],
                              duration=DURATION[sanction][lang], reason=reason)
        elif sanction == "warn":
            await self.notify(session, d["author_id"], "moderation", "sanction_warn", link, env["id"], reason=reason)
        elif action == "hide":
            await self.notify(session, d["author_id"], "moderation", "content_hidden", link, env["id"], reason=reason)
        elif action == "restore":
            await self.notify(session, d["author_id"], "moderation", "content_restored", link, env["id"])

    async def on_verification(self, session: AsyncSession, env: dict[str, Any]) -> None:
        d = env["data"]
        lang = await self._language(session, uuid.UUID(d["user_id"]))
        role = ROLE.get(d["role"], {}).get(lang, d["role"])
        key = "verification_approved" if d["decision"] == "approved" else "verification_rejected"
        await self.notify(session, d["user_id"], "verification", key, "/profile/verification", env["id"], role=role,
                          reason=d.get("reason") or "")

    async def on_diagnosis(self, session: AsyncSession, env: dict[str, Any]) -> None:
        d = env["data"]
        key = "diagnosis_rejected" if d["outcome"] == "rejected" else "diagnosis_ready"
        await self.notify(session, d["user_id"], "diagnosis", key, f"/diagnoses/{d['diagnosis_id']}", env["id"])

    async def on_message(self, session: AsyncSession, env: dict[str, Any]) -> None:
        """Only recipients without a live connection are notified (RC-010); one unread item per conversation."""
        d = env["data"]
        for uid in d["offline_recipient_ids"]:
            await self.notify(session, uid, "message", "new_message", f"/messages/{d['conversation_id']}", env["id"],
                              collapse_key=f"conv:{d['conversation_id']}")

    async def on_review(self, session: AsyncSession, env: dict[str, Any]) -> None:
        d = env["data"]
        if not d.get("dealer_user_id"):
            return  # producers before RC-011 did not name the dealer user
        await self.notify(session, d["dealer_user_id"], "reply", "new_review", f"/dealers/{d['dealer_id']}#reviews",
                          env["id"], rating=d["rating"])

    # ------------------------------------------------------------------ directory
    async def upsert_language(self, session: AsyncSession, user_id: str, language: str, version: int,
                              event_time: datetime) -> None:
        await session.execute(text(
            "INSERT INTO user_directory (user_id, language, profile_version, source_event_time) "
            "VALUES (:u, CAST(:l AS language), :v, :t) ON CONFLICT (user_id) DO UPDATE SET language = EXCLUDED.language, "
            "profile_version = EXCLUDED.profile_version, source_event_time = EXCLUDED.source_event_time, updated_at = now() "
            "WHERE user_directory.profile_version < EXCLUDED.profile_version"),
            {"u": uuid.UUID(user_id), "l": language.upper(), "v": version, "t": event_time})

    async def on_user_deleted(self, session: AsyncSession, user_id: str) -> None:
        uid = uuid.UUID(user_id)
        await session.execute(text("DELETE FROM notifications WHERE user_id = :u"), {"u": uid})
        await session.execute(text("DELETE FROM notification_preferences WHERE user_id = :u"), {"u": uid})
        await session.execute(text(
            "INSERT INTO user_directory (user_id, status, language, source_event_time) VALUES (:u, 'DELETED', 'EN', now()) "
            "ON CONFLICT (user_id) DO UPDATE SET status = 'DELETED', updated_at = now()"), {"u": uid})
        await self._drop_cache(user_id)

    # ------------------------------------------------------------------ API (API-14-001 … 006)
    async def page(self, session: AsyncSession, user_id: str, limit: int, cursor: dict | None,
                   unread_only: bool) -> dict[str, Any]:
        params: dict[str, Any] = {"u": uuid.UUID(user_id), "n": limit + 1}
        cond = ""
        if cursor:
            cond = " AND (created_at, id) < (CAST(:t AS timestamptz), CAST(:id AS uuid))"
            try:
                params.update(t=datetime.fromisoformat(cursor["t"]), id=uuid.UUID(cursor["id"]))
            except (KeyError, ValueError) as exc:
                raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "cursor", "reason": "INVALID"}]) from exc
        if unread_only:
            cond += " AND read_at IS NULL"
        rows = (await session.execute(text(  # Q-MSG-012
            f"SELECT * FROM notifications WHERE user_id = :u{cond} ORDER BY created_at DESC, id DESC LIMIT :n"),
            params)).all()
        more = len(rows) > limit
        rows = rows[:limit]
        from agn_common.pagination import encode_cursor
        nxt = encode_cursor({"t": rows[-1].created_at.isoformat(), "id": str(rows[-1].id)}) if more else None
        return {"items": [notification_json(r) for r in rows], "next_cursor": nxt}

    async def mark_read(self, session: AsyncSession, user_id: str, notification_id: str | None) -> None:
        if notification_id is None:
            await session.execute(text("UPDATE notifications SET read_at = now(), updated_at = now() "
                                       "WHERE user_id = :u AND read_at IS NULL"), {"u": uuid.UUID(user_id)})
        else:
            try:
                nid = uuid.UUID(notification_id)
            except ValueError as exc:
                raise AgnError("PLT_NOT_FOUND") from exc
            res = await session.execute(text("UPDATE notifications SET read_at = coalesce(read_at, now()), "
                                             "updated_at = now() WHERE id = :id AND user_id = :u"),
                                        {"id": nid, "u": uuid.UUID(user_id)})
            if res.rowcount == 0:
                raise AgnError("PLT_NOT_FOUND")
        await self._drop_cache(user_id)

    async def unread_count(self, session: AsyncSession, user_id: str) -> int:
        key = f"agn:notification:unread:{user_id}"
        try:
            cached = await self.redis.get(key)
            if cached is not None:
                return int(cached)
        except Exception:
            pass
        n = (await session.execute(text("SELECT count(*) FROM notifications WHERE user_id = :u AND read_at IS NULL"),
                                   {"u": uuid.UUID(user_id)})).scalar()  # Q-MSG-011
        try:
            await self.redis.set(key, n, ex=self.s.unread_cache_s)
        except Exception:
            pass
        return n

    async def preferences(self, session: AsyncSession, user_id: str) -> dict[str, Any]:
        rows = dict((await session.execute(text(
            "SELECT lower(type::text), enabled FROM notification_preferences WHERE user_id = :u"),
            {"u": uuid.UUID(user_id)})).all())
        return {"items": [{"type": t, "enabled": True if t in ALWAYS_ON else rows.get(t, True),
                           "can_disable": t not in ALWAYS_ON} for t in TYPES]}

    async def set_preferences(self, session: AsyncSession, user_id: str, changes: dict[str, bool]) -> dict[str, Any]:
        bad = [t for t, on in changes.items() if t in ALWAYS_ON and not on]
        if bad:
            raise AgnError("PLT_VALIDATION_FAILED", "Moderation and security notifications cannot be turned off.",
                           rule="BR-MSG-007", details=[{"field": t, "reason": "ALWAYS_ON"} for t in bad])
        for t, on in changes.items():
            if t in ALWAYS_ON:
                continue
            await session.execute(text(
                "INSERT INTO notification_preferences (user_id, type, enabled) VALUES (:u, CAST(:t AS notification_type), :e) "
                "ON CONFLICT (user_id, type) DO UPDATE SET enabled = EXCLUDED.enabled, updated_at = now()"),
                {"u": uuid.UUID(user_id), "t": t.upper(), "e": on})
        return await self.preferences(session, user_id)

    async def purge(self, session: AsyncSession) -> int:
        res = await session.execute(text("DELETE FROM notifications WHERE created_at < now() - make_interval(days => :d)"),
                                    {"d": self.s.retention_days})
        return res.rowcount


def notification_json(r) -> dict[str, Any]:
    return {"notification_id": str(r.id), "type": r.type.lower(), "title": r.title, "body": r.body, "link": r.link,
            "count": r.count, "read": r.read_at is not None, "created_at": iso(r.created_at),
            "updated_at": iso(r.updated_at)}
