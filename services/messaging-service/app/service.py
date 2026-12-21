"""messaging-service domain logic: BR-MSG-001 … 006, 008; Q-MSG-001 … 009, 013 (AGN-DOC-04, AGN-DOC-10)."""
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from agn_common.errors import AgnError
from agn_common.ids import uuid7
from agn_common.logging import get_logger
from agn_common.outbox import add_event
from agn_common.resilience import record_fallback
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.settings import MessagingSettings

SERVICE = "messaging-service"
TYPES = ("text", "image", "voice", "diagnosis_share", "dealer_card")
log = get_logger(__name__)
Frames = list[tuple[str, str, list[str], dict[str, Any]]]


def iso(dt: datetime | None) -> str | None:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z") if dt else None


def not_permitted() -> AgnError:
    """BR-MSG-001/006: one neutral refusal, so a block is never revealed."""
    return AgnError("MSG_NOT_PERMITTED", "You can't message this person.", rule="BR-MSG-001")


def direct_key(a: str, b: str) -> str:
    x, y = sorted([str(uuid.UUID(a)), str(uuid.UUID(b))])
    return f"{x}:{y}"


def may_start(sender_roles: set[str], recipient_roles: set[str], farmer_started: bool) -> bool:
    """BR-MSG-001 matrix (roles are lower-case; a user may hold several)."""
    if sender_roles & {"moderator", "admin"}:
        return True
    if "farmer" in sender_roles and recipient_roles & {"farmer", "expert", "dealer"}:
        return True
    if "expert" in sender_roles and recipient_roles & {"farmer", "expert"}:
        return True
    if "dealer" in sender_roles and "farmer" in recipient_roles and farmer_started:
        return True
    return False


class MessagingService:
    def __init__(self, settings: MessagingSettings, redis_rl, hub, transcriber=None, translator=None,
                 signer=None) -> None:
        self.s, self.redis_rl, self.hub = settings, redis_rl, hub
        self.transcriber, self.translator, self.signer = transcriber, translator, signer

    # ------------------------------------------------------------------ directory (identity/profile events)
    async def upsert_directory(self, session: AsyncSession, user_id: str, *, event_time: datetime,
                               roles: list[str] | None = None, status: str | None = None, language: str | None = None,
                               district_code: str | None = None, expertise: list[str] | None = None,
                               identity_version: int | None = None, profile_version: int | None = None,
                               suspended_until: datetime | None = None, clear_suspension: bool = False) -> None:
        uid = uuid.UUID(user_id)
        await session.execute(text(
            "INSERT INTO user_directory (user_id, roles, status, language, source_event_time) "
            "VALUES (:u, '{}', 'ACTIVE', 'EN', :t) ON CONFLICT (user_id) DO NOTHING"), {"u": uid, "t": event_time})
        sets, params = [], {"u": uid, "t": event_time}
        if identity_version is not None:
            cond = "identity_version < :iv"
            params["iv"] = identity_version
            sets.append("identity_version = :iv")
            if roles is not None:
                sets.append("roles = CAST(:roles AS user_role[])")
                params["roles"] = [r.upper() for r in roles]
            if status is not None:
                sets.append("status = CAST(:st AS account)")
                params["st"] = status.upper()
            if suspended_until is not None or clear_suspension:
                sets.append("messaging_suspended_until = :su")
                params["su"] = suspended_until
        else:
            cond = "profile_version < :pv"
            params["pv"] = profile_version or 0
            sets.append("profile_version = :pv")
            if district_code is not None:
                sets.append("district_code = :d")
                params["d"] = district_code or None
            if expertise is not None:
                sets.append("expertise_crop_codes = CAST(:ex AS varchar[])")
                params["ex"] = expertise
        if language is not None:
            sets.append("language = CAST(:lang AS language)")
            params["lang"] = language.upper()
        await session.execute(text(f"UPDATE user_directory SET {', '.join(sets)}, source_event_time = "
                                   f"GREATEST(source_event_time, :t), updated_at = now() WHERE user_id = :u AND {cond}"),
                              params)

    async def on_user_deleted(self, session: AsyncSession, user_id: str) -> None:
        """BR-IDN-007: content erased, tombstones keep conversations readable for the other side."""
        uid = uuid.UUID(user_id)
        await session.execute(text("UPDATE messages SET text = NULL, media_id = NULL, card = NULL, transcript = NULL, "
                                   "status = 'DELETED' WHERE sender_id = :u"), {"u": uid})
        await session.execute(text("UPDATE participants SET left_at = now() WHERE user_id = :u AND left_at IS NULL"),
                              {"u": uid})
        await session.execute(text("DELETE FROM blocks WHERE blocker_id = :u OR blocked_id = :u"), {"u": uid})
        await session.execute(text("DELETE FROM message_hidden WHERE user_id = :u"), {"u": uid})
        await session.execute(text("UPDATE user_directory SET status = 'DELETED', district_code = NULL, "
                                   "expertise_crop_codes = '{}' WHERE user_id = :u"), {"u": uid})

    async def _people(self, session: AsyncSession, ids: list[uuid.UUID]) -> dict[str, Any]:
        rows = (await session.execute(text("SELECT * FROM user_directory WHERE user_id = ANY(:ids)"), {"ids": ids})).all()
        return {str(r.user_id): r for r in rows}

    @staticmethod
    def _roles(row, fallback: list[str]) -> set[str]:
        return {r.lower() for r in row.roles} if row is not None and row.roles else {r.lower() for r in fallback}

    async def _require_can_send(self, session: AsyncSession, user_id: str) -> None:
        row = (await session.execute(text("SELECT status, messaging_suspended_until FROM user_directory "
                                          "WHERE user_id = :u"), {"u": uuid.UUID(user_id)})).first()
        if row is None:
            return
        if row.status in ("SUSPENDED", "DELETED"):
            raise AgnError("PLT_FORBIDDEN", "Your account is suspended.")
        if row.messaging_suspended_until and row.messaging_suspended_until > datetime.now(UTC):
            raise AgnError("PLT_FORBIDDEN", f"You cannot send messages until {iso(row.messaging_suspended_until)}.",
                           rule="BR-COM-006")

    async def _blocked_either_way(self, session: AsyncSession, a: uuid.UUID, b: uuid.UUID) -> bool:
        return bool((await session.execute(text(
            "SELECT 1 FROM blocks WHERE (blocker_id = :a AND blocked_id = :b) OR (blocker_id = :b AND blocked_id = :a)"),
            {"a": a, "b": b})).first())

    # ------------------------------------------------------------------ conversations (FR-MSG-001, 002, 007)
    async def get_or_create_direct(self, session: AsyncSession, user_id: str, roles: list[str], other_id: str,
                                   context: dict[str, Any] | None) -> tuple[dict[str, Any], bool]:
        me, other = uuid.UUID(user_id), uuid.UUID(other_id)
        if me == other:
            raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "user_id", "reason": "SELF"}])
        key = direct_key(user_id, other_id)
        existing = (await session.execute(text("SELECT id, created_by FROM conversations WHERE direct_key = :k"),
                                          {"k": key})).first()
        people = await self._people(session, [me, other])
        target = people.get(other_id)
        if target is None or target.status in ("DELETED",) or await self._blocked_either_way(session, me, other):
            raise not_permitted()
        await self._require_can_send(session, user_id)
        if existing is None:
            farmer_started = False  # a dealer may only answer a farmer who opened the conversation
            if not may_start(self._roles(people.get(user_id), roles), self._roles(target, []), farmer_started):
                raise not_permitted()
            cid = uuid7()
            row = (await session.execute(text(  # Q-MSG-001
                "INSERT INTO conversations (id, kind, direct_key, created_by, context) "
                "VALUES (:id, 'DIRECT', :k, :u, CAST(:ctx AS jsonb)) ON CONFLICT (direct_key) DO NOTHING RETURNING id"),
                {"id": cid, "k": key, "u": me, "ctx": _json(context)})).first()
            if row is not None:
                for uid_, role in ((me, "OWNER"), (other, "MEMBER")):
                    await session.execute(text("INSERT INTO participants (conversation_id, user_id, role) "
                                               "VALUES (:c, :u, CAST(:r AS participant_role))"),
                                          {"c": cid, "u": uid_, "r": role})
                return await self.conversation(session, user_id, str(cid)), True
            existing = (await session.execute(text("SELECT id, created_by FROM conversations WHERE direct_key = :k"),
                                              {"k": key})).one()
        # Existing conversation: rejoin if this user had left (e.g. after deleting it from their list).
        await session.execute(text("UPDATE participants SET left_at = NULL WHERE conversation_id = :c AND user_id = :u"),
                              {"c": existing.id, "u": me})
        return await self.conversation(session, user_id, str(existing.id)), False

    async def create_group(self, session: AsyncSession, owner_id: str, title: str, member_ids: list[str],
                           admin_ids: list[str]) -> dict[str, Any]:
        owner = uuid.UUID(owner_id)
        members = list(dict.fromkeys(uuid.UUID(m) for m in member_ids if uuid.UUID(m) != owner))
        admins = list(dict.fromkeys(uuid.UUID(a) for a in admin_ids if uuid.UUID(a) != owner))
        if len(members) + 1 > self.s.group_max_participants:
            raise AgnError("MSG_GROUP_LIMIT", f"A group can have up to {self.s.group_max_participants} people.",
                           rule="BR-MSG-002")
        if len(admins) > self.s.group_max_admins or not set(admins) <= set(members):
            raise AgnError("MSG_GROUP_LIMIT", "A group can have up to 3 admins, chosen from its members.",
                           rule="BR-MSG-002")
        await self._require_can_send(session, owner_id)
        people = await self._people(session, members)
        if any(str(m) not in people or people[str(m)].status == "DELETED" for m in members):
            raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "participant_ids", "reason": "UNKNOWN_USER"}])
        await self._check_group_quota(session, [owner, *members])
        cid = uuid7()
        await session.execute(text("INSERT INTO conversations (id, kind, title, created_by) VALUES (:id, 'GROUP', :t, :u)"),
                              {"id": cid, "t": title.strip(), "u": owner})
        for uid_, role in [(owner, "OWNER")] + [(m, "ADMIN" if m in admins else "MEMBER") for m in members]:
            await session.execute(text("INSERT INTO participants (conversation_id, user_id, role) "
                                       "VALUES (:c, :u, CAST(:r AS participant_role))"), {"c": cid, "u": uid_, "r": role})
        return await self.conversation(session, owner_id, str(cid))

    async def _check_group_quota(self, session: AsyncSession, users: list[uuid.UUID]) -> None:
        full = (await session.execute(text(
            "SELECT p.user_id FROM participants p JOIN conversations c ON c.id = p.conversation_id "
            "WHERE c.kind = 'GROUP' AND p.left_at IS NULL AND p.user_id = ANY(:u) GROUP BY p.user_id "
            "HAVING count(*) >= :n"), {"u": users, "n": self.s.groups_per_user})).scalars().all()
        if full:
            raise AgnError("MSG_GROUP_LIMIT", "Someone you added is already in 20 groups.", rule="BR-MSG-002",
                           details=[{"field": "participant_ids", "reason": "GROUP_QUOTA", "user_id": str(u)} for u in full])

    async def update_participants(self, session: AsyncSession, actor_id: str, is_admin: bool, conversation_id: str,
                                  add: list[str], remove: list[str], make_admin: list[str],
                                  revoke_admin: list[str]) -> dict[str, Any]:
        cid, actor = _uuid(conversation_id), uuid.UUID(actor_id)
        conv = (await session.execute(text("SELECT kind FROM conversations WHERE id = :c FOR UPDATE"), {"c": cid})).first()
        if conv is None or conv.kind != "GROUP":
            raise AgnError("PLT_NOT_FOUND")
        me = (await session.execute(text("SELECT role FROM participants WHERE conversation_id = :c AND user_id = :u "
                                         "AND left_at IS NULL"), {"c": cid, "u": actor})).first()
        if not is_admin and me is None:  # AGN-DOC-20 §5.2: a group the caller cannot see is not found
            raise AgnError("PLT_NOT_FOUND")
        if not is_admin and me.role not in ("OWNER", "ADMIN"):
            raise AgnError("PLT_FORBIDDEN", "Only the group owner or admins can change participants.")
        owner = (await session.execute(text("SELECT user_id FROM participants WHERE conversation_id = :c "
                                            "AND role = 'OWNER'"), {"c": cid})).scalar()
        for r in remove:
            ru = uuid.UUID(r)
            if ru == owner:
                raise AgnError("PLT_FORBIDDEN", "The owner cannot be removed.")
            await session.execute(text("UPDATE participants SET left_at = now(), role = 'MEMBER' "
                                       "WHERE conversation_id = :c AND user_id = :u"), {"c": cid, "u": ru})
        new = [uuid.UUID(a) for a in add]
        if new:
            people = await self._people(session, new)
            if any(str(n) not in people or people[str(n)].status == "DELETED" for n in new):
                raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "add", "reason": "UNKNOWN_USER"}])
            await self._check_group_quota(session, new)
            for n in new:
                await session.execute(text(
                    "INSERT INTO participants (conversation_id, user_id, role) VALUES (:c, :u, 'MEMBER') "
                    "ON CONFLICT (conversation_id, user_id) DO UPDATE SET left_at = NULL, joined_at = now(), "
                    "last_read_seq = (SELECT last_seq FROM conversations WHERE id = :c), "
                    "last_delivered_seq = (SELECT last_seq FROM conversations WHERE id = :c)"), {"c": cid, "u": n})
        for a in make_admin:
            await session.execute(text("UPDATE participants SET role = 'ADMIN' WHERE conversation_id = :c AND user_id = :u "
                                       "AND role = 'MEMBER' AND left_at IS NULL"), {"c": cid, "u": uuid.UUID(a)})
        for a in revoke_admin:
            await session.execute(text("UPDATE participants SET role = 'MEMBER' WHERE conversation_id = :c "
                                       "AND user_id = :u AND role = 'ADMIN'"), {"c": cid, "u": uuid.UUID(a)})
        counts = (await session.execute(text(
            "SELECT count(*) FILTER (WHERE left_at IS NULL) AS n, count(*) FILTER (WHERE left_at IS NULL AND role = 'ADMIN') "
            "AS admins FROM participants WHERE conversation_id = :c"), {"c": cid})).one()
        if counts.n > self.s.group_max_participants or counts.admins > self.s.group_max_admins:
            raise AgnError("MSG_GROUP_LIMIT", "A group can have up to 50 people and 3 admins.", rule="BR-MSG-002")
        return await self.conversation(session, actor_id, conversation_id, allow_admin=is_admin)

    async def _participant(self, session: AsyncSession, cid: uuid.UUID, user_id: str, allow_admin: bool = False):
        row = (await session.execute(text("SELECT * FROM participants WHERE conversation_id = :c AND user_id = :u "
                                          "AND left_at IS NULL"), {"c": cid, "u": uuid.UUID(user_id)})).first()
        if row is None and not allow_admin:  # AGN-DOC-20 §5.2: 404, so conversation ids cannot be probed
            raise AgnError("PLT_NOT_FOUND")
        return row

    async def conversation(self, session: AsyncSession, user_id: str, conversation_id: str,
                           allow_admin: bool = False) -> dict[str, Any]:
        cid = _uuid(conversation_id)
        me = await self._participant(session, cid, user_id, allow_admin)
        c = (await session.execute(text("SELECT * FROM conversations WHERE id = :c"), {"c": cid})).one()
        parts = (await session.execute(text("SELECT user_id, role FROM participants WHERE conversation_id = :c "
                                            "AND left_at IS NULL ORDER BY joined_at"), {"c": cid})).all()
        return {"conversation_id": str(c.id), "kind": c.kind.lower(), "title": c.title, "context": c.context,
                "participants": [{"user_id": str(p.user_id), "role": p.role.lower()} for p in parts],
                "last_seq": c.last_seq, "last_message_at": iso(c.last_message_at),
                "unread": max(0, c.last_seq - me.last_read_seq) if me else 0, "created_at": iso(c.created_at)}

    async def list_conversations(self, session: AsyncSession, user_id: str, limit: int) -> list[dict[str, Any]]:
        """Q-MSG-006 with the last message preview and the other person in direct conversations."""
        rows = (await session.execute(text(
            "SELECT c.id, c.kind, c.title, c.last_message_at, c.last_seq, greatest(c.last_seq - p.last_read_seq, 0) AS unread, "
            "(SELECT o.user_id FROM participants o WHERE o.conversation_id = c.id AND o.user_id <> :u LIMIT 1) AS other, "
            "(SELECT json_build_object('type', lower(m.type::text), 'text', CASE WHEN m.status = 'DELETED' THEN NULL "
            "  ELSE left(m.text, 120) END, 'sender_id', m.sender_id, 'deleted', m.status = 'DELETED') FROM messages m "
            "  WHERE m.conversation_id = c.id ORDER BY m.seq DESC LIMIT 1) AS last "
            "FROM participants p JOIN conversations c ON c.id = p.conversation_id "
            "WHERE p.user_id = :u AND p.left_at IS NULL ORDER BY c.last_message_at DESC NULLS LAST, c.created_at DESC "
            "LIMIT :n"), {"u": uuid.UUID(user_id), "n": limit})).all()
        return [{"conversation_id": str(r.id), "kind": r.kind.lower(), "title": r.title,
                 "other_user_id": str(r.other) if r.kind == "DIRECT" and r.other else None,
                 "last_message_at": iso(r.last_message_at), "last_seq": r.last_seq, "unread": r.unread,
                 "last_message": r.last} for r in rows]

    # ------------------------------------------------------------------ messages (FR-MSG-003, 004, 006, 008)
    async def send(self, session: AsyncSession, user_id: str, roles: list[str], conversation_id: str,
                   client_message_id: str, message_type: str, text_: str | None, media_id: str | None,
                   card: dict[str, Any] | None) -> tuple[dict[str, Any], bool, Frames]:
        cid, me = _uuid(conversation_id), uuid.UUID(user_id)
        try:
            cmid = uuid.UUID(client_message_id)
        except ValueError as exc:
            raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "client_message_id", "reason": "UUID"}]) from exc
        dup = (await session.execute(text(  # Q-MSG-002: a retry returns the stored message, nothing new
            "SELECT * FROM messages WHERE conversation_id = :c AND sender_id = :u AND client_message_id = :m"),
            {"c": cid, "u": me, "m": cmid})).first()
        if dup is not None:
            return message_json(dup), False, []
        await self._participant(session, cid, user_id)
        await self._require_can_send(session, user_id)
        self._validate(message_type, text_, media_id, card)
        conv = (await session.execute(text("SELECT kind FROM conversations WHERE id = :c"), {"c": cid})).one()
        recipients = [str(r) for r in (await session.execute(text(
            "SELECT user_id FROM participants WHERE conversation_id = :c AND user_id <> :u AND left_at IS NULL"),
            {"c": cid, "u": me})).scalars().all()]
        if conv.kind == "DIRECT":
            if not recipients or await self._blocked_either_way(session, me, uuid.UUID(recipients[0])):
                raise not_permitted()  # BR-MSG-006
        await self._rate_limit(user_id)
        row = (await session.execute(text(  # Q-MSG-003
            "WITH c AS (UPDATE conversations SET last_seq = last_seq + 1, last_message_at = now() WHERE id = :c "
            "RETURNING last_seq), "
            "m AS (INSERT INTO messages (id, conversation_id, seq, sender_id, client_message_id, type, text, media_id, card) "
            "SELECT :id, :c, c.last_seq, :u, :m, CAST(:t AS message_type), :txt, :media, CAST(:card AS jsonb) FROM c "
            "ON CONFLICT (conversation_id, sender_id, client_message_id) DO NOTHING RETURNING *), "
            "s AS (UPDATE participants SET last_read_seq = greatest(last_read_seq, (SELECT seq FROM m)), "
            "last_delivered_seq = greatest(last_delivered_seq, (SELECT seq FROM m)) "
            "WHERE conversation_id = :c AND user_id = :u AND EXISTS (SELECT 1 FROM m)) SELECT * FROM m"),
            {"id": uuid7(), "c": cid, "u": me, "m": cmid, "t": message_type.upper(), "txt": text_,
             "media": uuid.UUID(media_id) if media_id else None, "card": _json(card)})).first()
        if row is None:  # concurrent retry won the race
            dup = (await session.execute(text("SELECT * FROM messages WHERE conversation_id = :c AND sender_id = :u "
                                              "AND client_message_id = :m"), {"c": cid, "u": me, "m": cmid})).one()
            return message_json(dup), False, []
        visible_to = await self._not_blocking(session, me, recipients) if conv.kind == "GROUP" else recipients
        online = await self.hub.online(recipients) if self.hub else set()
        data = {"message_id": str(row.id), "conversation_id": str(cid), "seq": row.seq, "sender_id": user_id,
                "type": message_type, "recipient_ids": visible_to,
                "offline_recipient_ids": [r for r in visible_to if r not in online]}
        if media_id:
            data["media_id"] = media_id
        await add_event(session, "messaging.message.sent.v1", SERVICE, str(cid), data)
        msg = message_json(row)
        frame = {"type": "message", **{k: msg[k] for k in ("message_id", "conversation_id", "seq", "sender_id",
                                                           "message_type", "content", "sent_at")}}
        return msg, True, [("conv", str(cid), visible_to + [user_id], frame)]

    async def _not_blocking(self, session: AsyncSession, sender: uuid.UUID, recipients: list[str]) -> list[str]:
        """BR-MSG-006: in shared groups a blocker does not see the blocked user's messages."""
        blockers = {str(b) for b in (await session.execute(text(
            "SELECT blocker_id FROM blocks WHERE blocked_id = :s"), {"s": sender})).scalars().all()}
        return [r for r in recipients if r not in blockers]

    def _validate(self, mtype: str, text_: str | None, media_id: str | None, card: dict | None) -> None:
        """BR-MSG-004: text ≤ 4,000 characters, one attachment per message."""
        if mtype not in TYPES:
            raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "message_type", "reason": "UNKNOWN"}])
        if text_ is not None and len(text_) > self.s.text_max:
            raise AgnError("MSG_LIMIT_EXCEEDED", "Messages can be up to 4,000 characters.", rule="BR-MSG-004",
                           details=[{"field": "text", "reason": "MAX_4000"}])
        needs = {"text": ("text",), "image": ("media_id",), "voice": ("media_id",),
                 "diagnosis_share": ("card",), "dealer_card": ("card",)}[mtype]
        given = {"text": bool(text_ and text_.strip()), "media_id": bool(media_id), "card": bool(card)}
        if not all(given[n] for n in needs) or (mtype in ("text", "diagnosis_share", "dealer_card") and media_id):
            raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": needs[0], "reason": "REQUIRED_FOR_TYPE"}])
        if media_id:
            uuid.UUID(media_id)
        if mtype == "diagnosis_share" and not (card or {}).get("diagnosis_id"):
            raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "card.diagnosis_id", "reason": "REQUIRED"}])
        if mtype == "dealer_card" and not (card or {}).get("dealer_id"):
            raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "card.dealer_id", "reason": "REQUIRED"}])

    @staticmethod
    def rate_window() -> int:
        """Current one-minute window for the BR-MSG-004 counter."""
        return int(time.time() // 60)

    async def _rate_limit(self, user_id: str) -> None:
        key = f"agn:messaging:rate:{user_id}:{self.rate_window()}"
        try:
            n = await self.redis_rl.incr(key)
            if n == 1:
                await self.redis_rl.expire(key, 60)
        except Exception:
            return  # fail open: the limit protects against floods, not a correctness rule
        if n > self.s.rate_per_minute:
            raise AgnError("MSG_LIMIT_EXCEEDED", "You're sending messages too quickly. Wait a moment.",
                           http_status=429, rule="BR-MSG-004", headers={"Retry-After": "60"})

    async def history(self, session: AsyncSession, user_id: str, conversation_id: str, before_seq: int | None,
                      after_seq: int | None, limit: int, lang: str | None = None) -> dict[str, Any]:
        """Q-MSG-004 (scroll back) and Q-MSG-005 (resume); hidden-for-me and blocked group senders filtered."""
        cid = _uuid(conversation_id)
        me = await self._participant(session, cid, user_id)
        uid = uuid.UUID(user_id)
        filters = ("AND NOT EXISTS (SELECT 1 FROM message_hidden h WHERE h.user_id = :u AND h.message_id = m.id) "
                   "AND (c.kind = 'DIRECT' OR NOT EXISTS (SELECT 1 FROM blocks b WHERE b.blocker_id = :u "
                   "AND b.blocked_id = m.sender_id))")
        if after_seq is not None:
            rows = (await session.execute(text(
                f"SELECT m.* FROM messages m JOIN conversations c ON c.id = m.conversation_id WHERE m.conversation_id = :c "
                f"AND m.seq > :s {filters} ORDER BY m.seq LIMIT :n"), {"c": cid, "s": after_seq, "u": uid,
                                                                       "n": limit})).all()
        else:
            rows = (await session.execute(text(
                f"SELECT m.* FROM messages m JOIN conversations c ON c.id = m.conversation_id WHERE m.conversation_id = :c "
                f"AND m.seq < :s {filters} ORDER BY m.seq DESC LIMIT :n"),
                {"c": cid, "s": before_seq or 2**62, "u": uid, "n": limit})).all()
            rows = list(reversed(rows))
        others = (await session.execute(text(
            "SELECT user_id, last_delivered_seq, last_read_seq FROM participants WHERE conversation_id = :c "
            "AND user_id <> :u AND left_at IS NULL"), {"c": cid, "u": uid})).all()
        items = []
        for r in rows:
            m = message_json(r)
            if r.sender_id == uid:
                m["receipt"] = receipt_for(r.seq, others)
            if r.media_id and self.signer:
                m["content"]["media_url"] = await self._signed(str(r.media_id))
            if lang and r.transcript and r.transcript_language and r.transcript_language.lower() != lang:
                m["content"]["transcript_translation"] = await self._translate(r.transcript,
                                                                               r.transcript_language.lower(), lang)
            items.append(m)
        older = items[0]["seq"] if items and after_seq is None and len(rows) == limit else None
        return {"items": items, "next_before_seq": older, "last_read_seq": me.last_read_seq}

    async def _signed(self, media_id: str) -> str | None:
        try:
            return await self.signer(media_id)
        except Exception as exc:  # the client can retry; the message itself is still shown
            record_fallback("messaging-service", "media-service", "GetSignedUrl")
            log.warning("signed_url_failed", error=repr(exc))
            return None

    async def _translate(self, text_: str, source: str, target: str) -> str | None:
        if self.translator is None:
            return None
        try:
            translated, _version, _pivot = await self.translator(text_, source, target)
            return translated
        except Exception as exc:
            record_fallback("messaging-service", "speech-language-service", "Translate")
            log.warning("translate_failed", error=repr(exc))
            return None

    # ------------------------------------------------------------------ edit / delete (FR-MSG-009, BR-MSG-003)
    async def edit(self, session: AsyncSession, user_id: str, message_id: str, new_text: str) -> tuple[dict, Frames]:
        m = await self._own_message(session, user_id, message_id)
        if m.type != "TEXT" or m.status == "DELETED":
            raise AgnError("PLT_CONFLICT", "Only text messages can be edited.")
        if m.sent_at < datetime.now(UTC) - timedelta(minutes=self.s.edit_window_min):
            raise AgnError("MSG_WINDOW_CLOSED", "Messages can be edited for 15 minutes.", rule="BR-MSG-003")
        if len(new_text) > self.s.text_max or not new_text.strip():
            raise AgnError("MSG_LIMIT_EXCEEDED", rule="BR-MSG-004", details=[{"field": "text", "reason": "LENGTH"}])
        await session.execute(text("INSERT INTO message_edits (id, message_id, previous_text) VALUES (:id, :m, :t)"),
                              {"id": uuid7(), "m": m.id, "t": m.text or ""})
        row = (await session.execute(text("UPDATE messages SET text = :t, status = 'EDITED', edited_at = now(), "
                                          "updated_at = now() WHERE id = :m RETURNING *"), {"t": new_text, "m": m.id})).one()
        frame = {"type": "message_updated", "message_id": str(m.id), "conversation_id": str(m.conversation_id),
                 "edited_text": new_text, "edited_at": iso(row.edited_at)}
        return message_json(row), [("conv", str(m.conversation_id), await self._audience(session, m), frame)]

    async def delete(self, session: AsyncSession, user_id: str, message_id: str, scope: str) -> Frames:
        mid = _uuid(message_id)
        if scope == "me":  # always allowed, for any message the user can see
            m = (await session.execute(text("SELECT conversation_id FROM messages WHERE id = :m"), {"m": mid})).first()
            if m is None:
                raise AgnError("PLT_NOT_FOUND")
            await self._participant(session, m.conversation_id, user_id)
            await session.execute(text("INSERT INTO message_hidden (user_id, message_id) VALUES (:u, :m) "
                                       "ON CONFLICT DO NOTHING"), {"u": uuid.UUID(user_id), "m": mid})
            return []
        m = await self._own_message(session, user_id, message_id)
        if m.status == "DELETED":
            return []
        if m.sent_at < datetime.now(UTC) - timedelta(minutes=self.s.delete_all_window_min):
            raise AgnError("MSG_WINDOW_CLOSED", "Messages can be deleted for everyone within 60 minutes.",
                           rule="BR-MSG-003")
        await session.execute(text("UPDATE messages SET status = 'DELETED', text = NULL, media_id = NULL, card = NULL, "
                                   "transcript = NULL, updated_at = now() WHERE id = :m"), {"m": m.id})
        frame = {"type": "message_updated", "message_id": str(m.id), "conversation_id": str(m.conversation_id),
                 "tombstone": True}
        return [("conv", str(m.conversation_id), await self._audience(session, m), frame)]

    async def _own_message(self, session: AsyncSession, user_id: str, message_id: str):
        m = (await session.execute(text("SELECT * FROM messages WHERE id = :m FOR UPDATE"), {"m": _uuid(message_id)})).first()
        if m is None:
            raise AgnError("PLT_NOT_FOUND")
        if str(m.sender_id) != user_id:
            seen = (await session.execute(text(
                "SELECT 1 FROM participants WHERE conversation_id = :c AND user_id = :u AND left_at IS NULL"),
                {"c": m.conversation_id, "u": uuid.UUID(user_id)})).first()
            if seen is None:  # AGN-DOC-20 §5.2: a message the caller cannot see is not found
                raise AgnError("PLT_NOT_FOUND")
            raise AgnError("PLT_FORBIDDEN", "You can only change your own messages.")
        return m

    async def _audience(self, session: AsyncSession, m) -> list[str]:
        return [str(u) for u in (await session.execute(text(
            "SELECT user_id FROM participants WHERE conversation_id = :c AND left_at IS NULL"),
            {"c": m.conversation_id})).scalars().all()]

    # ------------------------------------------------------------------ receipts (FR-MSG-005, BR-MSG-005, Q-MSG-007)
    async def receipt(self, session: AsyncSession, user_id: str, conversation_id: str, up_to_seq: int,
                      state: str) -> Frames:
        cid = _uuid(conversation_id)
        p = await self._participant(session, cid, user_id)
        last = (await session.execute(text("SELECT last_seq FROM conversations WHERE id = :c"), {"c": cid})).scalar()
        seq = min(up_to_seq, last)
        if state == "read":
            moved = seq > p.last_read_seq
            sql = ("UPDATE participants SET last_read_seq = greatest(last_read_seq, :s), "
                   "last_delivered_seq = greatest(last_delivered_seq, :s) WHERE conversation_id = :c AND user_id = :u")
        else:
            moved = seq > p.last_delivered_seq
            sql = ("UPDATE participants SET last_delivered_seq = greatest(last_delivered_seq, :s) "
                   "WHERE conversation_id = :c AND user_id = :u")
        if not moved:
            return []  # lower or equal state: ignored (BR-MSG-005)
        await session.execute(text(sql), {"s": seq, "c": cid, "u": uuid.UUID(user_id)})
        senders = [str(s) for s in (await session.execute(text(
            "SELECT DISTINCT p.user_id FROM participants p WHERE p.conversation_id = :c AND p.left_at IS NULL "
            "AND p.user_id <> :u"), {"c": cid, "u": uuid.UUID(user_id)})).scalars().all()]
        frame = {"type": "receipt", "conversation_id": conversation_id, "user_id": user_id, "state": state,
                 "up_to_seq": seq}
        return [("conv", conversation_id, senders, frame)]

    async def missed(self, session: AsyncSession, user_id: str, cursors: dict[str, int]) -> list[dict[str, Any]]:
        """hello: messages after each cursor (or after the delivered watermark), in order per conversation."""
        uid = uuid.UUID(user_id)
        parts = (await session.execute(text(
            "SELECT p.conversation_id, p.last_delivered_seq, c.last_seq FROM participants p "
            "JOIN conversations c ON c.id = p.conversation_id WHERE p.user_id = :u AND p.left_at IS NULL"),
            {"u": uid})).all()
        frames = []
        for p in parts:
            since = cursors.get(str(p.conversation_id), p.last_delivered_seq)
            if since >= p.last_seq:
                continue
            page = await self.history(session, user_id, str(p.conversation_id), None, since, 500)
            frames += [{"type": "message", **{k: m[k] for k in ("message_id", "conversation_id", "seq", "sender_id",
                                                                "message_type", "content", "sent_at")}}
                       for m in page["items"]]
        return frames

    # ------------------------------------------------------------------ blocks (FR-MSG-010)
    async def block(self, session: AsyncSession, user_id: str, other_id: str, on: bool) -> None:
        me, other = uuid.UUID(user_id), _uuid(other_id)
        if me == other:
            raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "user_id", "reason": "SELF"}])
        if on:
            await session.execute(text("INSERT INTO blocks (blocker_id, blocked_id) VALUES (:a, :b) ON CONFLICT DO NOTHING"),
                                  {"a": me, "b": other})
        else:
            await session.execute(text("DELETE FROM blocks WHERE blocker_id = :a AND blocked_id = :b"), {"a": me, "b": other})

    # ------------------------------------------------------------------ experts (BR-MSG-008, API-13-010)
    async def expert_suggestions(self, session: AsyncSession, user_id: str, crop: str,
                                 district: str | None) -> list[dict[str, Any]]:
        me = uuid.UUID(user_id)
        if district is None:
            district = (await session.execute(text("SELECT district_code FROM user_directory WHERE user_id = :u"),
                                              {"u": me})).scalar()
        state = district.split("-")[0] if district else None
        rows = (await session.execute(text(
            "SELECT u.user_id, u.district_code, u.expertise_crop_codes, u.median_first_reply_s, "
            ":crop = ANY(u.expertise_crop_codes) AS crop_match, u.district_code = :d AS same_district, "
            "split_part(u.district_code, '-', 1) = :st AS same_state FROM user_directory u "
            "WHERE 'EXPERT' = ANY(u.roles) AND u.status = 'ACTIVE' AND u.user_id <> :u "
            "AND NOT EXISTS (SELECT 1 FROM blocks b WHERE (b.blocker_id = :u AND b.blocked_id = u.user_id) "
            "OR (b.blocker_id = u.user_id AND b.blocked_id = :u)) "
            "ORDER BY crop_match DESC, same_district DESC NULLS LAST, same_state DESC NULLS LAST, "
            "u.median_first_reply_s ASC NULLS LAST, u.user_id LIMIT :n"),
            {"crop": crop, "d": district, "st": state, "u": me, "n": self.s.expert_suggestions})).all()
        return [{"user_id": str(r.user_id), "district_code": r.district_code, "expertise": list(r.expertise_crop_codes),
                 "crop_match": r.crop_match, "same_district": bool(r.same_district),
                 "median_first_reply_s": r.median_first_reply_s} for r in rows]

    async def refresh_reply_times(self, session: AsyncSession) -> int:
        """Q-MSG-013 nightly for every verified expert; stored for ranking, never on the request path."""
        experts = (await session.execute(text("SELECT user_id FROM user_directory WHERE 'EXPERT' = ANY(roles) "
                                              "AND status = 'ACTIVE'"))).scalars().all()
        for e in experts:
            median = (await session.execute(text("""
SELECT extract(epoch FROM percentile_cont(0.5) WITHIN GROUP (ORDER BY reply - asked)) AS s
FROM (SELECT (SELECT min(m.sent_at) FROM messages m WHERE m.conversation_id = p.conversation_id
              AND m.sender_id <> :e AND m.sent_at > now() - interval '30 days') AS asked,
             (SELECT min(r.sent_at) FROM messages r WHERE r.conversation_id = p.conversation_id
              AND r.sender_id = :e AND r.sent_at > now() - interval '30 days') AS reply
      FROM participants p WHERE p.user_id = :e AND p.left_at IS NULL) t WHERE reply > asked"""), {"e": e})).scalar()
            await session.execute(text("UPDATE user_directory SET median_first_reply_s = :s WHERE user_id = :e"),
                                  {"s": int(median) if median is not None else None, "e": e})
        return len(experts)

    async def purge_edit_history(self, session: AsyncSession) -> None:
        await session.execute(text("DELETE FROM message_edits WHERE edited_at < now() - make_interval(days => :d)"),
                              {"d": self.s.edit_history_days})

    # ------------------------------------------------------------------ dealer review eligibility (Q-MSG-009)
    async def has_dealer_replied(self, session: AsyncSession, farmer_id: str, dealer_user_id: str) -> bool:
        return bool((await session.execute(text(
            "SELECT EXISTS (SELECT 1 FROM conversations c JOIN messages m ON m.conversation_id = c.id "
            "WHERE c.direct_key = :k AND m.sender_id = :d AND m.status <> 'DELETED')"),
            {"k": direct_key(farmer_id, dealer_user_id), "d": uuid.UUID(dealer_user_id)})).scalar())

    # ------------------------------------------------------------------ voice notes (FR-MSG-011)
    async def transcribe(self, session: AsyncSession, data: dict[str, Any]) -> None:
        """Worker for messaging.message.sent.v1: voice notes are transcribed through speech-language-service."""
        if data["type"] != "voice" or not data.get("media_id") or self.transcriber is None:
            return
        row = (await session.execute(text("SELECT transcript, status FROM messages WHERE id = :m"),
                                     {"m": uuid.UUID(data["message_id"])})).first()
        if row is None or row.transcript or row.status == "DELETED":
            return
        text_, language, confidence = await self.transcriber(data["media_id"])
        lang = language if language in ("en", "hi", "kn", "te", "ta") else None
        await session.execute(text("UPDATE messages SET transcript = :t, transcript_language = CAST(:l AS language) "
                                   "WHERE id = :m"), {"t": text_, "l": lang.upper() if lang else None,
                                                      "m": uuid.UUID(data["message_id"])})
        await add_event(session, "messaging.message.transcribed.v1", SERVICE, data["conversation_id"], {
            "message_id": data["message_id"], "conversation_id": data["conversation_id"], "transcript": text_,
            "language": language, "confidence": confidence})

    async def transcript_frames(self, session: AsyncSession, data: dict[str, Any]) -> Frames:
        to = [str(u) for u in (await session.execute(text(
            "SELECT user_id FROM participants WHERE conversation_id = :c AND left_at IS NULL"),
            {"c": uuid.UUID(data["conversation_id"])})).scalars().all()]
        frame = {"type": "transcript", "message_id": data["message_id"], "transcript": data["transcript"],
                 "language": data["language"]}
        return [("conv", data["conversation_id"], to, frame)]


def receipt_for(seq: int, others) -> dict[str, Any]:
    """BR-MSG-005: sent → delivered → read; in groups delivered-to-all and read-by-count."""
    delivered = sum(1 for o in others if o.last_delivered_seq >= seq)
    read = sum(1 for o in others if o.last_read_seq >= seq)
    n = len(others)
    state = "read" if n and read == n else "delivered" if n and delivered == n else "sent"
    return {"state": state, "delivered_count": delivered, "read_count": read, "recipients": n}


def message_json(r) -> dict[str, Any]:
    deleted = r.status == "DELETED"
    content: dict[str, Any] = {}
    if not deleted:
        content = {"text": r.text, "media_id": str(r.media_id) if r.media_id else None, "card": r.card}
        if r.transcript:
            content.update(transcript=r.transcript,
                           transcript_language=r.transcript_language.lower() if r.transcript_language else None)
    return {"message_id": str(r.id), "conversation_id": str(r.conversation_id), "seq": r.seq,
            "sender_id": str(r.sender_id), "client_message_id": str(r.client_message_id),
            "message_type": r.type.lower(), "content": content, "status": r.status.lower(),
            "tombstone": deleted, "sent_at": iso(r.sent_at), "edited_at": iso(r.edited_at)}


def _json(value: Any) -> str | None:
    import json

    return json.dumps(value) if value is not None else None


def _uuid(value: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except ValueError as exc:
        raise AgnError("PLT_NOT_FOUND") from exc
