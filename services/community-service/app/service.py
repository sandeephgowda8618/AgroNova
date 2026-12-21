"""community-service domain logic: BR-COM-001 … 006, Q-COM-001 … 008 (AGN-DOC-04, AGN-DOC-10)."""
import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from agn_common.errors import AgnError
from agn_common.ids import uuid7
from agn_common.logging import get_logger
from agn_common.outbox import add_event
from agn_common.pagination import encode_cursor
from agn_common.resilience import record_fallback
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.settings import CommunitySettings

SERVICE = "community-service"
IST = ZoneInfo("Asia/Kolkata")
LANGS = ("en", "hi", "kn", "te", "ta")
LINK = re.compile(r"(https?://|www\.)\S+|\b[\w-]+\.(com|in|net|org|co|io|info|xyz|ly)\b", re.I)
PLACEHOLDER = "[deleted]"
SANCTION_DURATION = {"SUSPEND_24H": timedelta(hours=24), "SUSPEND_7D": timedelta(days=7)}
LADDER = ["WARN", "SUSPEND_24H", "SUSPEND_7D", "ESCALATE"]
log = get_logger(__name__)


def iso(dt: datetime | None) -> str | None:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z") if dt else None


def day_start_ist() -> datetime:
    now = datetime.now(IST)
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


def limit_error(what: str, n: int) -> AgnError:
    return AgnError("COM_LIMIT_EXCEEDED", f"You can create {n} {what} a day. Try again tomorrow.", http_status=429,
                    rule="BR-COM-001")


class CommunityService:
    def __init__(self, settings: CommunitySettings, redis, translator=None) -> None:
        self.s, self.redis, self.translator = settings, redis, translator

    # ------------------------------------------------------------------ directory (identity/profile events)
    async def upsert_directory(self, session: AsyncSession, user_id: str, *, event_time: datetime,
                               roles: list[str] | None = None, status: str | None = None, language: str | None = None,
                               district_code: str | None = None, expertise: list[str] | None = None,
                               identity_version: int | None = None, profile_version: int | None = None) -> None:
        """Apply a directory change unless an equal or newer version was already applied (out-of-order safe)."""
        uid = uuid.UUID(user_id)
        await session.execute(text(
            "INSERT INTO user_directory (user_id, roles, status, language, source_event_time, created_at) "
            "VALUES (:u, '{}', 'ACTIVE', 'EN', :t, :t) ON CONFLICT (user_id) DO NOTHING"), {"u": uid, "t": event_time})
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
        """Content stays as [deleted] placeholders so threads keep their shape; votes and reports are removed."""
        uid = uuid.UUID(user_id)
        await session.execute(text("UPDATE posts SET title = CAST(:p AS text), body = CAST(:p AS text), "
                                   "image_media_ids = '{}', status = 'DELETED' "
                                   "WHERE author_id = :u"), {"u": uid, "p": PLACEHOLDER})
        await session.execute(text("UPDATE comments SET body = :p, status = 'DELETED' WHERE author_id = :u"),
                              {"u": uid, "p": PLACEHOLDER})
        await session.execute(text("DELETE FROM votes WHERE user_id = :u"), {"u": uid})
        await session.execute(text("DELETE FROM reports WHERE reporter_id = :u"), {"u": uid})
        await session.execute(text("UPDATE user_directory SET status = 'DELETED', expertise_crop_codes = '{}', "
                                   "district_code = NULL WHERE user_id = :u"), {"u": uid})

    async def _directory(self, session: AsyncSession, uid: uuid.UUID) -> Any:
        return (await session.execute(text("SELECT * FROM user_directory WHERE user_id = :u"), {"u": uid})).first()

    async def _require_can_post(self, session: AsyncSession, uid: uuid.UUID) -> None:
        """BR-COM-006: a 24-hour or 7-day sanction stops posting, commenting and voting until it ends."""
        row = await self._directory(session, uid)
        if row is not None and row.status in ("SUSPENDED", "DELETED"):
            raise AgnError("PLT_FORBIDDEN", "Your account is suspended.")
        until = await self.posting_suspended_until(session, uid)
        if until:
            raise AgnError("PLT_FORBIDDEN", f"You cannot post until {iso(until)} because of a moderation decision.",
                           rule="BR-COM-006", details=[{"field": "until", "reason": iso(until)}])

    async def posting_suspended_until(self, session: AsyncSession, uid: uuid.UUID) -> datetime | None:
        rows = (await session.execute(text(
            "SELECT action, created_at FROM moderation_actions WHERE author_id = :u "
            "AND action IN ('SUSPEND_24H', 'SUSPEND_7D') AND created_at > now() - interval '7 days'"), {"u": uid})).all()
        ends = [r.created_at + SANCTION_DURATION[r.action] for r in rows]
        live = [e for e in ends if e > datetime.now(UTC)]
        return max(live) if live else None

    # ------------------------------------------------------------------ posts (FR-COM-001, 008; BR-COM-001, 005)
    async def create_post(self, session: AsyncSession, author_id: str, title: str, body: str, language: str,
                          crop_codes: list[str], district_code: str | None, image_media_ids: list[str]) -> dict:
        uid = uuid.UUID(author_id)
        await self._require_can_post(session, uid)
        title, body = title.strip(), body.strip()
        problems = []
        if not self.s.title_min <= len(title) <= self.s.title_max:
            problems.append({"field": "title", "reason": "LENGTH_10_150"})
        if not 1 <= len(body) <= self.s.body_max:
            problems.append({"field": "body", "reason": "LENGTH_1_5000"})
        if not 1 <= len(set(crop_codes)) <= self.s.crop_tags_max:
            problems.append({"field": "crop_codes", "reason": "ONE_TO_FIVE_TAGS"})
        if len(image_media_ids) > self.s.images_max:
            problems.append({"field": "image_media_ids", "reason": "AT_MOST_4_IMAGES"})
        if problems:
            raise AgnError("COM_LIMIT_EXCEEDED", "Check the highlighted fields.", http_status=422, details=problems,
                           rule="BR-COM-001")
        await session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"post:{author_id}"})
        today = (await session.execute(text("SELECT count(*) FROM posts WHERE author_id = :u AND created_at >= :d"),
                                       {"u": uid, "d": day_start_ist()})).scalar()
        if today >= self.s.posts_per_day:
            raise limit_error("posts", self.s.posts_per_day)
        status = await self._hold_status(session, uid, f"{title} {body}", language)
        post_id = uuid7()
        await session.execute(text(
            "INSERT INTO posts (id, author_id, title, body, language, crop_codes, district_code, image_media_ids, status) "
            "VALUES (:id, :u, :t, :b, CAST(:l AS language), CAST(:c AS varchar[]), :d, CAST(:img AS uuid[]), "
            "CAST(:st AS community_content))"),
            {"id": post_id, "u": uid, "t": title, "b": body, "l": language.upper(), "c": sorted(set(crop_codes)),
             "d": district_code, "img": [str(uuid.UUID(m)) for m in image_media_ids], "st": status})
        return await self.post(session, str(post_id), author_id, is_moderator=False)

    async def _hold_status(self, session: AsyncSession, uid: uuid.UUID, content: str, language: str) -> str:
        """BR-COM-005: blocked terms, or a link from an account younger than 7 days, hold the post."""
        lowered = content.lower()
        terms = (await session.execute(text("SELECT term FROM blocked_terms"))).scalars().all()
        if any(re.search(rf"(?<!\w){re.escape(t.lower())}(?!\w)", lowered) for t in terms):
            return "HELD"
        if LINK.search(content):
            row = await self._directory(session, uid)
            joined = row.created_at if row else None
            if joined is None or joined > datetime.now(UTC) - timedelta(days=self.s.new_account_link_days):
                return "HELD"
        return "PUBLISHED"

    def _visible(self, alias: str = "p") -> str:
        return f"({alias}.status = 'PUBLISHED' OR ({alias}.status IN ('HELD', 'HIDDEN') AND {alias}.author_id = :viewer))"

    async def feed(self, session: AsyncSession, viewer: str, sort: str, crop: str | None, district: str | None,
                   language: str | None, limit: int, cursor: dict | None) -> dict[str, Any]:
        """FR-COM-004, Q-COM-001/002: keyset pagination so inserts cause no duplicates or gaps."""
        conds = ["p.status = 'PUBLISHED'"]
        params: dict[str, Any] = {"n": limit + 1, "viewer": uuid.UUID(viewer)}
        if crop:
            conds.append("p.crop_codes && CAST(:crop AS varchar[])")
            params["crop"] = [crop]
        if district:
            conds.append("p.district_code = :district")
            params["district"] = district
        if language:
            conds.append("p.language = CAST(:lang AS language)")
            params["lang"] = language.upper()
        if sort == "unanswered":
            conds.append("p.comment_count = 0")
        if sort == "top":
            order = "p.score DESC, p.created_at DESC, p.id DESC"
            if cursor:
                conds.append("(p.score, p.created_at, p.id) < (:cs, CAST(:ct AS timestamptz), CAST(:cid AS uuid))")
                params.update(cs=int(cursor["s"]), ct=_ts(cursor["t"]), cid=_uuid(cursor["id"]))
        else:
            order = "p.created_at DESC, p.id DESC"
            if cursor:
                conds.append("(p.created_at, p.id) < (CAST(:ct AS timestamptz), CAST(:cid AS uuid))")
                params.update(ct=_ts(cursor["t"]), cid=_uuid(cursor["id"]))
        rows = (await session.execute(text(
            f"SELECT p.*, {self._my_vote('POST', 'p')} FROM posts p WHERE {' AND '.join(conds)} ORDER BY {order} LIMIT :n"),
            params)).all()
        more = len(rows) > limit
        rows = rows[:limit]
        nxt = None
        if more:
            last = rows[-1]
            nxt = encode_cursor({"s": last.score, "t": last.created_at.isoformat(), "id": str(last.id)})
        return {"items": [post_json(r, summary=True) for r in rows], "next_cursor": nxt}

    def _my_vote(self, target: str, alias: str) -> str:
        return (f"(SELECT value FROM votes v WHERE v.user_id = :viewer AND v.target_type = '{target}' "
                f"AND v.target_id = {alias}.id) AS my_vote")

    async def search(self, session: AsyncSession, viewer: str, q: str, limit: int) -> dict[str, Any]:
        """FR-COM-005, Q-COM-003: 'simple' configuration works for every supported language and script."""
        rows = (await session.execute(text(
            f"SELECT p.*, ts_rank_cd(p.tsv, query) AS rank, {self._my_vote('POST', 'p')} "
            "FROM posts p, websearch_to_tsquery('simple', :q) query "
            "WHERE p.tsv @@ query AND p.status = 'PUBLISHED' ORDER BY rank DESC, p.created_at DESC LIMIT :n"),
            {"q": q, "n": limit, "viewer": uuid.UUID(viewer)})).all()
        return {"items": [post_json(r, summary=True) for r in rows]}

    async def post(self, session: AsyncSession, post_id: str, viewer: str, is_moderator: bool) -> dict[str, Any]:
        pid, vid = _uuid(post_id), uuid.UUID(viewer)
        vis = "TRUE" if is_moderator else self._visible()
        row = (await session.execute(text(
            f"SELECT p.*, {self._my_vote('POST', 'p')} FROM posts p WHERE p.id = :id AND p.status <> 'DELETED' AND {vis}"),
            {"id": pid, "viewer": vid})).first()
        if row is None:
            deleted = (await session.execute(text("SELECT 1 FROM posts WHERE id = :id AND status = 'DELETED'"),
                                             {"id": pid})).first()
            if not deleted:
                raise AgnError("PLT_NOT_FOUND")
            row = (await session.execute(text(f"SELECT p.*, {self._my_vote('POST', 'p')} FROM posts p WHERE p.id = :id"),
                                         {"id": pid, "viewer": vid})).one()
        cvis = "TRUE" if is_moderator else "(c.status IN ('PUBLISHED', 'DELETED') OR c.author_id = :viewer)"
        comments = (await session.execute(text(
            f"SELECT c.*, {self._my_vote('COMMENT', 'c')} FROM comments c WHERE c.post_id = :id AND {cvis} "
            "ORDER BY (c.verified_at IS NULL), c.verified_at, c.created_at"), {"id": pid, "viewer": vid})).all()
        top = [comment_json(c) for c in comments if c.parent_id is None]
        by_id = {c["comment_id"]: c for c in top}
        for c in comments:
            if c.parent_id is not None and str(c.parent_id) in by_id:
                by_id[str(c.parent_id)]["replies"].append(comment_json(c))
        return {**post_json(row), "comments": top}

    async def _own_editable(self, session: AsyncSession, table: str, item_id: uuid.UUID, user_id: str) -> Any:
        row = (await session.execute(text(f"SELECT * FROM {table} WHERE id = :id FOR UPDATE"), {"id": item_id})).first()
        if row is None or row.status == "DELETED":
            raise AgnError("PLT_NOT_FOUND")
        if str(row.author_id) != user_id:
            raise AgnError("PLT_FORBIDDEN", "You can only change your own content.")
        return row

    def _check_window(self, row) -> None:
        """BR-COM-003: edits within 30 minutes; content hidden by a moderator cannot be edited."""
        if row.status == "HIDDEN":
            raise AgnError("COM_EDIT_WINDOW_CLOSED", "Content hidden by a moderator cannot be edited.", rule="BR-COM-003")
        if row.created_at < datetime.now(UTC) - timedelta(minutes=self.s.edit_window_min):
            raise AgnError("COM_EDIT_WINDOW_CLOSED", "Posts and comments can be edited for 30 minutes after posting.",
                           rule="BR-COM-003")

    async def edit_post(self, session: AsyncSession, user_id: str, post_id: str, changes: dict[str, Any]) -> dict:
        pid = _uuid(post_id)
        row = await self._own_editable(session, "posts", pid, user_id)
        self._check_window(row)
        title = changes.get("title", row.title).strip()
        body = changes.get("body", row.body).strip()
        crops = changes.get("crop_codes", row.crop_codes)
        problems = []
        if not self.s.title_min <= len(title) <= self.s.title_max:
            problems.append({"field": "title", "reason": "LENGTH_10_150"})
        if not 1 <= len(body) <= self.s.body_max:
            problems.append({"field": "body", "reason": "LENGTH_1_5000"})
        if not 1 <= len(set(crops)) <= self.s.crop_tags_max:
            problems.append({"field": "crop_codes", "reason": "ONE_TO_FIVE_TAGS"})
        if problems:
            raise AgnError("COM_LIMIT_EXCEEDED", http_status=422, details=problems, rule="BR-COM-001")
        status = row.status
        if row.status == "PUBLISHED":  # an edit is checked again, so a held word cannot be added after publication
            status = await self._hold_status(session, uuid.UUID(user_id), f"{title} {body}", row.language.lower())
        await session.execute(text(
            "UPDATE posts SET title = :t, body = :b, crop_codes = CAST(:c AS varchar[]), status = "
            "CAST(:st AS community_content), edited_at = now(), updated_at = now() WHERE id = :id"),
            {"t": title, "b": body, "c": sorted(set(crops)), "st": status, "id": pid})
        await session.execute(text("DELETE FROM post_translations WHERE post_id = :id"), {"id": pid})
        return await self.post(session, post_id, user_id, is_moderator=False)

    async def delete_post(self, session: AsyncSession, user_id: str, post_id: str) -> None:
        """BR-COM-003: deletion any time; a post with comments becomes a [deleted] placeholder."""
        pid = _uuid(post_id)
        row = await self._own_editable(session, "posts", pid, user_id)
        if row.comment_count > 0:
            await session.execute(text("UPDATE posts SET title = CAST(:p AS text), body = CAST(:p AS text), "
                                       "image_media_ids = '{}', "
                                       "status = 'DELETED', updated_at = now() WHERE id = :id"),
                                  {"p": PLACEHOLDER, "id": pid})
        else:
            await session.execute(text("DELETE FROM votes WHERE target_type = 'POST' AND target_id = :id"), {"id": pid})
            await session.execute(text("DELETE FROM posts WHERE id = :id"), {"id": pid})

    async def translation(self, session: AsyncSession, post_id: str, viewer: str, lang: str) -> dict[str, Any]:
        """FR-COM-011: on-demand translation, cached per language; labelled as translated."""
        post = await self.post(session, post_id, viewer, is_moderator=False)
        if post["status"] == "deleted":
            raise AgnError("PLT_NOT_FOUND")
        if post["language"] == lang:
            return {"post_id": post_id, "language": lang, "title": post["title"], "body": post["body"],
                    "translated": False}
        cached = (await session.execute(text(
            "SELECT title, body, model_version FROM post_translations WHERE post_id = :id AND language = CAST(:l AS language)"),
            {"id": _uuid(post_id), "l": lang.upper()})).first()
        if cached:
            return {"post_id": post_id, "language": lang, "title": cached.title, "body": cached.body,
                    "translated": True, "source_language": post["language"], "model_version": cached.model_version}
        if self.translator is None:
            raise AgnError("PLT_SERVICE_UNAVAILABLE", "Translation is not available right now. Try again later.")
        try:
            t_title, version, _ = await self.translator(post["title"], post["language"], lang)
            t_body, version, _ = await self.translator(post["body"], post["language"], lang)
        except AgnError:
            record_fallback("community-service", "speech-language-service", "Translate")  # original text shown
            raise
        except Exception as exc:
            record_fallback("community-service", "speech-language-service", "Translate")
            log.warning("translate_failed", error=repr(exc))
            raise AgnError("PLT_SERVICE_UNAVAILABLE", "Translation is not available right now. Try again later.") from exc
        await session.execute(text(
            "INSERT INTO post_translations (post_id, language, title, body, model_version) "
            "VALUES (:id, CAST(:l AS language), :t, :b, :v) ON CONFLICT DO NOTHING"),
            {"id": _uuid(post_id), "l": lang.upper(), "t": t_title, "b": t_body, "v": version})
        return {"post_id": post_id, "language": lang, "title": t_title, "body": t_body, "translated": True,
                "source_language": post["language"], "model_version": version}

    # ------------------------------------------------------------------ comments (FR-COM-002, 009, 010)
    async def create_comment(self, session: AsyncSession, author_id: str, post_id: str, body: str,
                             parent_id: str | None) -> dict[str, Any]:
        uid, pid = uuid.UUID(author_id), _uuid(post_id)
        await self._require_can_post(session, uid)
        body = body.strip()
        if not 1 <= len(body) <= self.s.comment_max:
            raise AgnError("COM_LIMIT_EXCEEDED", "Comments are 1 to 2,000 characters.", http_status=422,
                           details=[{"field": "body", "reason": "LENGTH_1_2000"}], rule="BR-COM-001")
        post = (await session.execute(text("SELECT author_id, status FROM posts WHERE id = :id FOR UPDATE"),
                                      {"id": pid})).first()
        if post is None or post.status != "PUBLISHED":
            raise AgnError("PLT_NOT_FOUND")
        parent = None
        if parent_id:
            parent = (await session.execute(text("SELECT id, parent_id, author_id, status FROM comments "
                                                 "WHERE id = :id AND post_id = :p"), {"id": _uuid(parent_id), "p": pid})).first()
            if parent is None or parent.status in ("HIDDEN", "DELETED"):
                raise AgnError("PLT_NOT_FOUND")
            if parent.parent_id is not None:  # one level of nesting: reply to the top-level comment
                parent = (await session.execute(text("SELECT id, parent_id, author_id, status FROM comments WHERE id = :id"),
                                                {"id": parent.parent_id})).one()
        await session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"comment:{author_id}"})
        today = (await session.execute(text("SELECT count(*) FROM comments WHERE author_id = :u AND created_at >= :d"),
                                       {"u": uid, "d": day_start_ist()})).scalar()
        if today >= self.s.comments_per_day:
            raise limit_error("comments", self.s.comments_per_day)
        cid = uuid7()
        await session.execute(text("INSERT INTO comments (id, post_id, parent_id, author_id, body) "
                                   "VALUES (:id, :p, :parent, :u, :b)"),
                              {"id": cid, "p": pid, "parent": parent.id if parent else None, "u": uid, "b": body})
        await session.execute(text("UPDATE posts SET comment_count = comment_count + 1 WHERE id = :p"), {"p": pid})
        data = {"comment_id": str(cid), "post_id": str(pid), "author_id": author_id,
                "post_author_id": str(post.author_id)}
        if parent:
            data.update(parent_id=str(parent.id), parent_author_id=str(parent.author_id))
        await add_event(session, "community.comment.created.v1", SERVICE, str(pid), data)
        row = (await session.execute(text("SELECT c.*, NULL::smallint AS my_vote FROM comments c WHERE id = :id"),
                                     {"id": cid})).one()
        return comment_json(row)

    async def edit_comment(self, session: AsyncSession, user_id: str, comment_id: str, body: str) -> dict:
        cid = _uuid(comment_id)
        row = await self._own_editable(session, "comments", cid, user_id)
        self._check_window(row)
        body = body.strip()
        if not 1 <= len(body) <= self.s.comment_max:
            raise AgnError("COM_LIMIT_EXCEEDED", http_status=422, details=[{"field": "body", "reason": "LENGTH_1_2000"}],
                           rule="BR-COM-001")
        await session.execute(text("UPDATE comments SET body = :b, edited_at = now(), updated_at = now() WHERE id = :id"),
                              {"b": body, "id": cid})
        r = (await session.execute(text("SELECT c.*, NULL::smallint AS my_vote FROM comments c WHERE id = :id"),
                                   {"id": cid})).one()
        return comment_json(r)

    async def delete_comment(self, session: AsyncSession, user_id: str, comment_id: str) -> None:
        cid = _uuid(comment_id)
        row = await self._own_editable(session, "comments", cid, user_id)
        replies = (await session.execute(text("SELECT count(*) FROM comments WHERE parent_id = :id"), {"id": cid})).scalar()
        if replies:
            await session.execute(text("UPDATE comments SET body = :p, status = 'DELETED', updated_at = now() "
                                       "WHERE id = :id"), {"p": PLACEHOLDER, "id": cid})
        else:
            await session.execute(text("DELETE FROM votes WHERE target_type = 'COMMENT' AND target_id = :id"), {"id": cid})
            await session.execute(text("DELETE FROM comments WHERE id = :id"), {"id": cid})
            await session.execute(text("UPDATE posts SET comment_count = greatest(comment_count - 1, 0) WHERE id = :p"),
                                  {"p": row.post_id})
        if row.verified_by is not None:
            await session.execute(text("UPDATE posts SET verified_count = greatest(verified_count - 1, 0) WHERE id = :p"),
                                  {"p": row.post_id})
            await session.execute(text("UPDATE comments SET verified_by = NULL, verified_at = NULL WHERE id = :id"),
                                  {"id": cid})

    # ------------------------------------------------------------------ votes (FR-COM-003, BR-COM-002, Q-COM-004)
    async def vote(self, session: AsyncSession, user_id: str, target_type: str, target_id: str, value: int) -> dict:
        uid, tid = uuid.UUID(user_id), _uuid(target_id)
        table = "posts" if target_type == "post" else "comments"
        target = (await session.execute(text(f"SELECT author_id, status FROM {table} WHERE id = :id FOR UPDATE"),
                                        {"id": tid})).first()
        if target is None or target.status != "PUBLISHED":
            raise AgnError("PLT_NOT_FOUND")
        if target.author_id == uid:
            raise AgnError("COM_SELF_VOTE", "You cannot vote on your own content.", rule="BR-COM-002")
        await self._require_can_post(session, uid)
        tt = target_type.upper()
        old = (await session.execute(text("SELECT value FROM votes WHERE user_id = :u AND target_type = "
                                          "CAST(:tt AS vote_target) AND target_id = :t"),
                                     {"u": uid, "tt": tt, "t": tid})).scalar()
        if value == 0 or value == old:  # voting the same way again removes the vote
            new = None
            await session.execute(text("DELETE FROM votes WHERE user_id = :u AND target_type = CAST(:tt AS vote_target) "
                                       "AND target_id = :t"), {"u": uid, "tt": tt, "t": tid})
        else:
            new = value
            await session.execute(text(
                "INSERT INTO votes (user_id, target_type, target_id, value) VALUES (:u, CAST(:tt AS vote_target), :t, :v) "
                "ON CONFLICT (user_id, target_type, target_id) DO UPDATE SET value = EXCLUDED.value, updated_at = now()"),
                {"u": uid, "tt": tt, "t": tid, "v": value})
        score = (await session.execute(text(f"UPDATE {table} SET score = score + :d WHERE id = :id RETURNING score"),
                                       {"d": (new or 0) - (old or 0), "id": tid})).scalar()
        return {"target_type": target_type, "target_id": target_id, "my_vote": new, "score": score}

    # ------------------------------------------------------------------ verification (FR-COM-006, BR-COM-004, Q-COM-008)
    async def verify(self, session: AsyncSession, expert_id: str, comment_id: str) -> dict[str, Any]:
        eid, cid = uuid.UUID(expert_id), _uuid(comment_id)
        c = (await session.execute(text("SELECT post_id, author_id, status, verified_by FROM comments WHERE id = :id"),
                                   {"id": cid})).first()
        if c is None or c.status != "PUBLISHED":
            raise AgnError("PLT_NOT_FOUND")
        if c.author_id == eid:
            raise AgnError("COM_VERIFY_FORBIDDEN", "You cannot verify your own answer.", rule="BR-COM-004")
        post = (await session.execute(text("SELECT author_id, verified_count, status FROM posts WHERE id = :p FOR UPDATE"),
                                      {"p": c.post_id})).one()
        if c.verified_by is not None:
            raise AgnError("PLT_CONFLICT", "This answer is already verified.")
        if post.verified_count >= self.s.verify_max_per_post:
            raise AgnError("COM_VERIFY_FORBIDDEN", "A post can have at most 3 verified answers.", rule="BR-COM-004")
        done = (await session.execute(text(
            "UPDATE comments SET verified_by = :e, verified_at = now() WHERE id = :c AND post_id = :p "
            "AND author_id <> :e AND verified_by IS NULL RETURNING id"), {"e": eid, "c": cid, "p": c.post_id})).first()
        if done is None:
            raise AgnError("PLT_CONFLICT")
        await session.execute(text("UPDATE posts SET verified_count = verified_count + 1 WHERE id = :p"), {"p": c.post_id})
        await add_event(session, "community.answer.verified.v1", SERVICE, str(c.post_id), {
            "comment_id": comment_id, "post_id": str(c.post_id), "expert_id": expert_id,
            "post_author_id": str(post.author_id), "comment_author_id": str(c.author_id)})
        return {"comment_id": comment_id, "verified_by": expert_id, "post_id": str(c.post_id)}

    async def revoke_verification(self, session: AsyncSession, user_id: str, is_moderator: bool, comment_id: str) -> None:
        cid = _uuid(comment_id)
        c = (await session.execute(text("SELECT post_id, verified_by FROM comments WHERE id = :id FOR UPDATE"),
                                   {"id": cid})).first()
        if c is None or c.verified_by is None:
            raise AgnError("PLT_NOT_FOUND")
        if not is_moderator and str(c.verified_by) != user_id:
            raise AgnError("PLT_FORBIDDEN", "Only the verifying expert or a moderator can revoke this verification.")
        await session.execute(text("UPDATE comments SET verified_by = NULL, verified_at = NULL WHERE id = :id"), {"id": cid})
        await session.execute(text("UPDATE posts SET verified_count = greatest(verified_count - 1, 0) WHERE id = :p"),
                              {"p": c.post_id})

    # ------------------------------------------------------------------ reports (FR-COM-007, BR-COM-005, Q-COM-005)
    async def report(self, session: AsyncSession, reporter_id: str, target_type: str, target_id: str, reason: str,
                     note: str | None) -> dict[str, Any]:
        uid, tid, tt = uuid.UUID(reporter_id), _uuid(target_id), target_type.upper()
        if tt in ("POST", "COMMENT"):
            table = "posts" if tt == "POST" else "comments"
            target = (await session.execute(text(f"SELECT author_id, status FROM {table} WHERE id = :id FOR UPDATE"),
                                            {"id": tid})).first()
            if target is None or target.status == "DELETED":
                raise AgnError("PLT_NOT_FOUND")
            if target.author_id == uid:
                raise AgnError("PLT_VALIDATION_FAILED", "You cannot report your own content.")
        await session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"report:{reporter_id}"})
        today = (await session.execute(text("SELECT count(*) FROM reports WHERE reporter_id = :u AND created_at >= :d"),
                                       {"u": uid, "d": day_start_ist()})).scalar()
        if today >= self.s.reports_per_day:
            raise AgnError("COM_LIMIT_EXCEEDED", "You can send 20 reports a day.", http_status=429, rule="BR-COM-005")
        rid = uuid7()
        inserted = (await session.execute(text(
            "INSERT INTO reports (id, reporter_id, target_type, target_id, reason, note) "
            "VALUES (:id, :u, CAST(:tt AS report_target), :t, :r, :n) ON CONFLICT DO NOTHING RETURNING id"),
            {"id": rid, "u": uid, "tt": tt, "t": tid, "r": reason, "n": note})).first()
        if inserted is None:
            raise AgnError("COM_ALREADY_REPORTED", "You have already reported this.", rule="BR-COM-005")
        hidden = False
        if tt in ("POST", "COMMENT"):
            n = (await session.execute(text(
                "SELECT count(DISTINCT reporter_id) FROM reports WHERE target_type = CAST(:tt AS report_target) "
                "AND target_id = :t AND created_at > now() - interval '24 hours'"), {"tt": tt, "t": tid})).scalar()
            if n >= self.s.autohide_reports:
                table = "posts" if tt == "POST" else "comments"
                res = await session.execute(text(f"UPDATE {table} SET status = 'HIDDEN' WHERE id = :id "
                                                 "AND status = 'PUBLISHED'"), {"id": tid})
                hidden = res.rowcount > 0
        return {"report_id": str(rid), "status": "open", "auto_hidden": hidden}

    # ------------------------------------------------------------------ moderation (UC-COM-07, BR-COM-006)
    async def queue(self, session: AsyncSession, limit: int) -> list[dict[str, Any]]:
        """Q-COM-006 grouped by target: open reports with counts and reasons, and held posts."""
        rows = (await session.execute(text(
            "SELECT 'report' AS kind, target_type::text AS target_type, target_id, min(created_at) AS created_at, "
            "count(*) AS reports, array_agg(DISTINCT reason) AS reasons FROM reports WHERE status = 'OPEN' "
            "GROUP BY target_type, target_id "
            "UNION ALL SELECT 'held', 'POST', id, created_at, 0, '{}'::varchar[] FROM posts WHERE status = 'HELD' "
            "ORDER BY created_at LIMIT :n"), {"n": limit})).all()
        items = []
        for r in rows:
            item = {"kind": r.kind, "target_type": r.target_type.lower(), "target_id": str(r.target_id),
                    "created_at": iso(r.created_at), "reports": r.reports, "reasons": list(r.reasons or [])}
            if r.target_type in ("POST", "COMMENT"):
                table = "posts" if r.target_type == "POST" else "comments"
                cols = "title, body" if table == "posts" else "NULL AS title, body"
                c = (await session.execute(text(f"SELECT author_id, status, {cols} FROM {table} WHERE id = :id"),
                                           {"id": r.target_id})).first()
                if c:
                    item.update(author_id=str(c.author_id), status=c.status.lower(), title=c.title, body=c.body[:500])
            items.append(item)
        return items

    async def act(self, session: AsyncSession, moderator_id: str, target_type: str, target_id: str, action: str,
                  reason: str, author_id: str | None, severe: bool) -> dict[str, Any]:
        mid, tid, tt, action = uuid.UUID(moderator_id), _uuid(target_id), target_type.upper(), action.upper()
        table = {"POST": "posts", "COMMENT": "comments"}.get(tt)
        content = None
        if table:
            content = (await session.execute(text(f"SELECT author_id, status FROM {table} WHERE id = :id FOR UPDATE"),
                                             {"id": tid})).first()
            if content is None or content.status == "DELETED":
                raise AgnError("PLT_NOT_FOUND")
            author = content.author_id
        elif author_id:
            author = uuid.UUID(author_id)
        else:
            raise AgnError("PLT_VALIDATION_FAILED", "Name the author of the reported message or dealer.",
                           details=[{"field": "author_id", "reason": "REQUIRED"}])
        if author == mid:
            raise AgnError("PLT_FORBIDDEN", "You cannot moderate your own content.")

        if action in ("HIDE", "RESTORE") and table is None:
            raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "action", "reason": "CONTENT_ACTIONS_ONLY"}])
        if action == "HIDE" and content.status == "HIDDEN" or action == "RESTORE" and content.status == "PUBLISHED":
            raise AgnError("PLT_CONFLICT", "Someone has already acted on this item. Refresh the queue.")
        if action in ("SUSPEND_24H", "SUSPEND_7D", "ESCALATE") and not severe:
            step = await self._ladder_step(session, author)
            if LADDER.index(action) > LADDER.index(step):
                raise AgnError("PLT_VALIDATION_FAILED", f"The next step for this author is {step.lower()}. Skipping "
                               "steps needs a severe violation with a reason.", rule="BR-COM-006",
                               details=[{"field": "severe", "reason": "REQUIRED_TO_SKIP"}])
        if severe and len(reason.strip()) < 10:
            raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "reason", "reason": "REASON_REQUIRED"}])

        sanction = None
        if action == "HIDE":  # an upheld violation: the ladder decides the sanction
            sanction = await self._ladder_step(session, author)
            await session.execute(text(f"UPDATE {table} SET status = 'HIDDEN', updated_at = now() WHERE id = :id"),
                                  {"id": tid})
        elif action == "RESTORE":
            await session.execute(text(f"UPDATE {table} SET status = 'PUBLISHED', updated_at = now() WHERE id = :id"),
                                  {"id": tid})
        elif action in ("WARN", "SUSPEND_24H", "SUSPEND_7D", "ESCALATE"):
            sanction = action
        resolved = {"HIDE": "UPHELD", "WARN": "UPHELD", "SUSPEND_24H": "UPHELD", "SUSPEND_7D": "UPHELD",
                    "ESCALATE": "UPHELD", "DISMISS": "DISMISSED", "RESTORE": "DISMISSED"}[action]
        res = await session.execute(text(
            "UPDATE reports SET status = CAST(:s AS report_status), updated_at = now() "
            "WHERE target_type = CAST(:tt AS report_target) AND target_id = :t AND status = 'OPEN'"),
            {"s": resolved, "tt": tt, "t": tid})
        if action == "DISMISS" and res.rowcount == 0:
            raise AgnError("PLT_CONFLICT", "There are no open reports for this item.")
        # One row per decision. A HIDE is an upheld violation and is recorded as the sanction it earned, so
        # Q-COM-007 counts each violation once and posting suspensions are read from the same rows.
        await session.execute(text(
            "INSERT INTO moderation_actions (id, moderator_id, target_type, target_id, author_id, action, reason) "
            "VALUES (:id, :m, CAST(:tt AS report_target), :t, :a, CAST(:act AS moderation_action), :r)"),
            {"id": uuid7(), "m": mid, "tt": tt, "t": tid, "a": author,
             "act": sanction if action == "HIDE" and sanction else action, "r": reason})
        data = {"target_type": tt.lower(), "target_id": target_id, "author_id": str(author), "action": action.lower(),
                "moderator_id": moderator_id, "reason": reason}
        if sanction:
            data["sanction"] = sanction.lower()
        await add_event(session, "community.content.moderated.v1", SERVICE, str(author), data)
        return {"action": action.lower(), "sanction": sanction.lower() if sanction else None,
                "target_type": tt.lower(), "target_id": target_id, "author_id": str(author)}

    async def _ladder_step(self, session: AsyncSession, author: uuid.UUID) -> str:
        """Q-COM-007: upheld violations in the rolling 90 days pick the next ladder step."""
        n = (await session.execute(text(
            "SELECT count(*) FROM moderation_actions WHERE author_id = :a AND created_at > now() - "
            "make_interval(days => :w) AND action IN ('HIDE', 'WARN', 'SUSPEND_24H', 'SUSPEND_7D', 'ESCALATE')"),
            {"a": author, "w": self.s.sanction_window_days})).scalar()
        return LADDER[min(n, len(LADDER) - 1)]


def _ts(value: str) -> datetime:
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "cursor", "reason": "INVALID"}]) from exc


def _uuid(value: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError as exc:
        raise AgnError("PLT_NOT_FOUND") from exc


def post_json(r, summary: bool = False) -> dict[str, Any]:
    deleted = r.status == "DELETED"
    body = r.body if not summary else (r.body[:280] + ("…" if len(r.body) > 280 else ""))
    return {"post_id": str(r.id), "author_id": None if deleted else str(r.author_id), "title": r.title, "body": body,
            "language": r.language.lower(), "crop_codes": list(r.crop_codes), "district_code": r.district_code,
            "image_media_ids": [str(m) for m in r.image_media_ids], "status": r.status.lower(), "score": r.score,
            "comment_count": r.comment_count, "verified_count": r.verified_count, "edited": r.edited_at is not None,
            "created_at": iso(r.created_at), "my_vote": getattr(r, "my_vote", None)}


def comment_json(r) -> dict[str, Any]:
    deleted = r.status == "DELETED"
    return {"comment_id": str(r.id), "post_id": str(r.post_id), "parent_id": str(r.parent_id) if r.parent_id else None,
            "author_id": None if deleted else str(r.author_id), "body": r.body, "status": r.status.lower(),
            "score": r.score, "verified": r.verified_by is not None,
            "verified_by": str(r.verified_by) if r.verified_by else None, "verified_at": iso(r.verified_at),
            "edited": r.edited_at is not None, "created_at": iso(r.created_at), "my_vote": getattr(r, "my_vote", None),
            "replies": []}
