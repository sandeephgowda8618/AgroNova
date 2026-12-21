"""identity-service use cases (UC-IDN-01..08). SQL follows the AGN-DOC-10 catalogue (Q-IDN-*).

Every state change that other services care about writes an outbox event in the same transaction (AGN-DOC-18).
Wire enums are lower_snake_case; database enums are UPPER_CASE (AGN-DOC-06 §3).
"""
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from agn_common.errors import AgnError, CommittingError
from agn_common.ids import uuid7
from agn_common.logging import get_logger, request_id_var
from agn_common.outbox import add_event
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app import passwords
from app.keys import KeyRing
from app.settings import IdentitySettings
from app.tokens import issue_access_token, new_opaque_token, token_hash

SERVICE = "identity-service"
log = get_logger(__name__)


def now() -> datetime:
    return datetime.now(UTC)


def parse_ts(value: str) -> datetime:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "cursor", "reason": "INVALID"}]) from exc


def iso(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


@dataclass
class IssuedTokens:
    access_token: str
    refresh_token: str
    expires_in: int
    user_id: str
    roles: list[str]
    session_id: str


class IdentityService:
    def __init__(self, settings: IdentitySettings, keys: KeyRing, redis_rl) -> None:
        self.s, self.keys, self.redis = settings, keys, redis_rl

    # ------------------------------------------------------------------ helpers
    async def roles_of(self, session: AsyncSession, user_id: uuid.UUID) -> list[str]:
        rows = await session.execute(  # Q-IDN-005
            text("SELECT role FROM role_assignments WHERE user_id = :u AND revoked_at IS NULL"), {"u": user_id})
        return sorted(r.role.lower() for r in rows)

    async def audit(self, session: AsyncSession, *, actor_id: uuid.UUID | None, actor_role: str | None, action: str,
                    target_type: str, target_id: str, outcome: str = "success", reason: str | None = None,
                    source_service: str = SERVICE, occurred_at: datetime | None = None,
                    event_id: uuid.UUID | None = None) -> None:
        """BR-PLT-002: append-only audit trail (identity-service owns audit_log)."""
        await session.execute(text(
            "INSERT INTO audit_log (id, actor_id, actor_role, action, target_type, target_id, outcome, reason, "
            "correlation_id, source_service, occurred_at) VALUES (:id, :a, CAST(:ar AS user_role), :act, :tt, :ti, "
            ":o, :r, :c, :src, :t)"),
            {"id": event_id or uuid7(), "a": actor_id, "ar": actor_role.upper() if actor_role else None, "act": action,
             "tt": target_type, "ti": str(target_id), "o": outcome, "r": reason, "c": request_id_var.get(),
             "src": source_service, "t": occurred_at or now()})

    async def _user_state_event(self, session: AsyncSession, event: str, user_id: uuid.UUID, **extra: Any) -> None:
        row = (await session.execute(text("SELECT status, row_version FROM users WHERE id = :u"), {"u": user_id})).one()
        data = {"user_id": str(user_id), "roles": await self.roles_of(session, user_id), "status": row.status.lower(),
                "identity_version": row.row_version, **extra}
        await add_event(session, event, SERVICE, str(user_id), data)

    async def _bump_version(self, session: AsyncSession, user_id: uuid.UUID) -> None:
        await session.execute(text("UPDATE users SET row_version = row_version + 1 WHERE id = :u"), {"u": user_id})

    async def _revoke_access(self, user_id: uuid.UUID | None = None, session_id: str | None = None) -> None:
        """AGN-DOC-20 §4.4: make live access tokens fail at once (gateway and services check these keys)."""
        try:
            if user_id is not None:
                await self.redis.set(f"agn:identity:revoked:user:{user_id}", 1, ex=self.s.access_ttl_s)
            if session_id is not None:
                await self.redis.set(f"agn:identity:revoked:sid:{session_id}", 1, ex=self.s.access_ttl_s)
        except Exception as exc:  # degrade: refresh tokens are still revoked in the database
            log.error("revocation_cache_unavailable", error=repr(exc))

    # ------------------------------------------------------------------ UC-IDN-01 register
    async def register(self, session: AsyncSession, *, mobile: str | None, email: str | None, password: str,
                       display_name: str, language: str) -> uuid.UUID:
        if not (mobile or email):
            raise AgnError("PLT_VALIDATION_FAILED", "Enter a mobile number or an email address.",
                           details=[{"field": "mobile", "reason": "REQUIRED_ONE_OF"}])
        passwords.enforce_policy(password, mobile, email)
        existing = (await session.execute(  # Q-IDN-001 (deleted accounts keep identifiers until anonymised)
            text("SELECT id FROM users WHERE email = CAST(:e AS citext) OR mobile_e164 = :m"),
            {"e": email, "m": mobile})).first()
        if existing:
            raise AgnError("IDN_DUPLICATE_ACCOUNT", "An account with this mobile number or email already exists. "
                           "Log in or reset your password.", http_status=409, rule="BR-IDN-001")
        user_id = uuid7()
        await session.execute(text(
            "INSERT INTO users (id, mobile_e164, email, display_name, preferred_language) "
            "VALUES (:id, :m, :e, :n, CAST(:l AS language))"),
            {"id": user_id, "m": mobile, "e": email, "n": display_name, "l": language.upper()})
        await session.execute(text("INSERT INTO credentials (user_id, password_hash) VALUES (:u, :h)"),
                              {"u": user_id, "h": passwords.hash_password(password)})
        await session.execute(text("INSERT INTO role_assignments (id, user_id, role) VALUES (:id, :u, 'FARMER')"),
                              {"id": uuid7(), "u": user_id})
        await self._user_state_event(session, "identity.user.registered.v1", user_id,
                                     language=language.lower(), registered_at=iso(now()), display_name=display_name)
        await self.audit(session, actor_id=user_id, actor_role="farmer", action="user.register",
                         target_type="user", target_id=str(user_id))
        return user_id

    # ------------------------------------------------------------------ UC-IDN-02 login
    async def _check_ip_block(self, ip: str) -> None:
        try:
            count = int(await self.redis.get(f"agn:identity:lockout:ip:{ip}") or 0)
        except Exception:
            return
        if count >= self.s.lockout_ip_attempts:
            ttl = max(int(await self.redis.ttl(f"agn:identity:lockout:ip:{ip}")), 1)
            raise AgnError("IDN_ACCOUNT_LOCKED", f"Too many failed attempts. Try again in {ttl // 60 + 1} minutes.",
                           http_status=423, rule="BR-IDN-006", headers={"Retry-After": str(ttl)})

    async def _record_ip_failure(self, ip: str) -> None:
        key = f"agn:identity:lockout:ip:{ip}"
        try:
            n = await self.redis.incr(key)
            if n == 1:
                await self.redis.expire(key, self.s.lockout_window_s)
        except Exception as exc:
            log.warning("ip_lockout_counter_unavailable", error=repr(exc))

    async def login(self, session: AsyncSession, *, mobile: str | None, email: str | None, password: str,
                    ip: str, device_label: str | None) -> IssuedTokens:
        await self._check_ip_block(ip)
        user = (await session.execute(text(  # Q-IDN-001
            "SELECT u.id, u.status, u.locked_until, u.failed_login_count, c.password_hash FROM users u "
            "LEFT JOIN credentials c ON c.user_id = u.id WHERE u.email = CAST(:e AS citext) OR u.mobile_e164 = :m"),
            {"e": email, "m": mobile})).first()
        t = now()
        if user is not None and user.locked_until is not None and user.locked_until > t:
            wait = int((user.locked_until - t).total_seconds())
            raise AgnError("IDN_ACCOUNT_LOCKED", f"Account locked after failed attempts. Try again in "
                           f"{wait // 60 + 1} minutes.", http_status=423, rule="BR-IDN-006",
                           headers={"Retry-After": str(max(wait, 1))})
        ok = passwords.verify_password(user.password_hash if user else None, password)
        if not ok or user is None or user.status in ("DELETED",):
            await self._record_ip_failure(ip)
            known = user is not None and user.status != "DELETED"
            if known:
                if user.locked_until is not None and user.locked_until <= t:  # lock expired: start a new window
                    await session.execute(text("UPDATE users SET failed_login_count = 0, locked_until = NULL "
                                               "WHERE id = :u"), {"u": user.id})
                locked = (await session.execute(text(  # Q-IDN-002
                    "UPDATE users SET failed_login_count = failed_login_count + 1, locked_until = CASE WHEN "
                    "failed_login_count + 1 >= :n THEN now() + make_interval(secs => :w) ELSE locked_until END "
                    "WHERE id = :u RETURNING locked_until"), {"u": user.id, "n": self.s.lockout_account_attempts,
                                                             "w": self.s.lockout_window_s})).scalar()
            # BR-PLT-002: failures are audited without the identifier that was typed (no personal data)
            await self.audit(session, actor_id=user.id if known else None, actor_role=None, action="user.login",
                             target_type="user", target_id=str(user.id) if known else "unknown", outcome="failure",
                             reason="bad_credentials")
            if known and locked is not None and locked > t:
                await self.audit(session, actor_id=None, actor_role=None, action="user.lockout", target_type="user",
                                 target_id=str(user.id), reason="BR-IDN-006")
            raise CommittingError("PLT_UNAUTHENTICATED", "The mobile number, email or password is not correct.")
        if user.status == "SUSPENDED":
            raise AgnError("PLT_FORBIDDEN", "This account is suspended. Contact support.")
        await session.execute(text("UPDATE users SET failed_login_count = 0, locked_until = NULL WHERE id = :u"),
                              {"u": user.id})
        if passwords.needs_rehash(user.password_hash):
            await session.execute(text("UPDATE credentials SET password_hash = :h WHERE user_id = :u"),
                                  {"h": passwords.hash_password(password), "u": user.id})
        await self._enforce_session_limit(session, user.id)
        await self.audit(session, actor_id=user.id, actor_role=None, action="user.login", target_type="user",
                         target_id=str(user.id))
        return await self._issue(session, user.id, family_id=uuid7(), device_label=device_label)

    async def _enforce_session_limit(self, session: AsyncSession, user_id: uuid.UUID) -> None:
        """BR-IDN-003: at most 5 active sessions (token families); a sixth login revokes the oldest."""
        families = (await session.execute(text(
            "SELECT family_id, min(created_at) AS started FROM refresh_tokens WHERE user_id = :u AND revoked_at IS NULL "
            "AND used_at IS NULL AND expires_at > now() GROUP BY family_id ORDER BY started"), {"u": user_id})).all()
        excess = len(families) - (self.s.max_sessions - 1)
        for fam in families[:max(excess, 0)]:
            await session.execute(text("UPDATE refresh_tokens SET revoked_at = now() WHERE family_id = :f "
                                       "AND revoked_at IS NULL"), {"f": fam.family_id})
            await self._revoke_access(session_id=str(fam.family_id))

    async def _issue(self, session: AsyncSession, user_id: uuid.UUID, *, family_id: uuid.UUID,
                     device_label: str | None) -> IssuedTokens:
        refresh = new_opaque_token()
        await session.execute(text(
            "INSERT INTO refresh_tokens (id, user_id, family_id, token_hash, expires_at, device_label) "
            "VALUES (:id, :u, :f, :h, now() + make_interval(secs => :ttl), :d)"),
            {"id": uuid7(), "u": user_id, "f": family_id, "h": token_hash(refresh), "ttl": self.s.refresh_ttl_s,
             "d": device_label})
        roles = await self.roles_of(session, user_id)
        access = issue_access_token(self.keys, issuer=self.s.jwt_issuer, audience=self.s.jwt_audience,
                                    user_id=str(user_id), roles=roles, session_id=str(family_id),
                                    ttl_s=self.s.access_ttl_s)
        return IssuedTokens(access, refresh, self.s.access_ttl_s, str(user_id), roles, str(family_id))

    # ------------------------------------------------------------------ refresh / logout
    async def refresh(self, session: AsyncSession, refresh_token: str) -> IssuedTokens:
        h = token_hash(refresh_token)
        row = (await session.execute(text(  # Q-IDN-003
            "UPDATE refresh_tokens SET used_at = now() WHERE token_hash = :h AND used_at IS NULL AND revoked_at IS NULL "
            "AND expires_at > now() RETURNING user_id, family_id, device_label"), {"h": h})).first()
        if row is None:
            known = (await session.execute(text(
                "SELECT family_id, used_at, revoked_at FROM refresh_tokens WHERE token_hash = :h"), {"h": h})).first()
            if known is not None and known.used_at is not None:
                await session.execute(text(  # Q-IDN-004: reuse revokes the whole family
                    "UPDATE refresh_tokens SET revoked_at = now() WHERE family_id = :f AND revoked_at IS NULL"),
                    {"f": known.family_id})
                await self._revoke_access(session_id=str(known.family_id))
                raise CommittingError("IDN_TOKEN_REUSED", "Please sign in again.", http_status=401, rule="BR-IDN-003")
            raise AgnError("IDN_TOKEN_EXPIRED", "Your session has expired. Please sign in again.", http_status=401,
                           rule="BR-IDN-003")
        status = (await session.execute(text("SELECT status FROM users WHERE id = :u"), {"u": row.user_id})).scalar()
        if status != "ACTIVE":
            raise AgnError("PLT_UNAUTHENTICATED")
        return await self._issue(session, row.user_id, family_id=row.family_id, device_label=row.device_label)

    async def logout(self, session: AsyncSession, user_id: str, session_id: str, everywhere: bool) -> None:
        if everywhere:
            await session.execute(text("UPDATE refresh_tokens SET revoked_at = now() WHERE user_id = :u "
                                       "AND revoked_at IS NULL"), {"u": uuid.UUID(user_id)})
            await self._revoke_access(user_id=uuid.UUID(user_id))
            await self.audit(session, actor_id=uuid.UUID(user_id), actor_role=None, action="user.logout_all",
                             target_type="user", target_id=user_id)
        else:
            await session.execute(text("UPDATE refresh_tokens SET revoked_at = now() WHERE family_id = :f "
                                       "AND user_id = :u AND revoked_at IS NULL"),
                                  {"f": uuid.UUID(session_id), "u": uuid.UUID(user_id)})
            await self._revoke_access(session_id=session_id)

    # ------------------------------------------------------------------ UC-IDN-06 password reset
    async def request_reset(self, session: AsyncSession, mobile: str | None, email: str | None) -> tuple[str, str] | None:
        """Returns (token, delivery address) when a token was created; the HTTP answer is the same either way."""
        user = (await session.execute(text(
            "SELECT id, email, mobile_e164 FROM users WHERE (email = CAST(:e AS citext) OR mobile_e164 = :m) "
            "AND status IN ('ACTIVE', 'LOCKED')"), {"e": email, "m": mobile})).first()
        if user is None:
            passwords.verify_password(None, "timing")  # equalise timing with the found path
            return None
        key = f"agn:identity:reset:{user.id}"
        try:
            n = await self.redis.incr(key)
            if n == 1:
                await self.redis.expire(key, 3600)
        except Exception:
            n = 1
        if n > self.s.reset_max_per_hour:
            return None  # BR-IDN-004: silently capped; response unchanged
        await session.execute(text("UPDATE password_reset_tokens SET used_at = now() WHERE user_id = :u "
                                   "AND used_at IS NULL"), {"u": user.id})  # newest token only
        token = new_opaque_token()
        await session.execute(text(
            "INSERT INTO password_reset_tokens (id, user_id, token_hash, expires_at) "
            "VALUES (:id, :u, :h, now() + make_interval(secs => :ttl))"),
            {"id": uuid7(), "u": user.id, "h": token_hash(token), "ttl": self.s.reset_ttl_s})
        return token, (user.email or user.mobile_e164)

    async def confirm_reset(self, session: AsyncSession, token: str, new_password: str) -> None:
        row = (await session.execute(text(
            "UPDATE password_reset_tokens SET used_at = now() WHERE token_hash = :h AND used_at IS NULL "
            "AND expires_at > now() RETURNING user_id"), {"h": token_hash(token)})).first()
        if row is None:
            raise AgnError("IDN_RESET_TOKEN_INVALID", "This reset link has expired or was already used. "
                           "Request a new one.", http_status=400, rule="BR-IDN-004")
        u = (await session.execute(text("SELECT mobile_e164, email FROM users WHERE id = :u"),
                                   {"u": row.user_id})).one()
        passwords.enforce_policy(new_password, u.mobile_e164, u.email)
        await session.execute(text("UPDATE credentials SET password_hash = :h, password_changed_at = now() "
                                   "WHERE user_id = :u"), {"h": passwords.hash_password(new_password), "u": row.user_id})
        await session.execute(text("UPDATE users SET failed_login_count = 0, locked_until = NULL WHERE id = :u"),
                              {"u": row.user_id})
        await session.execute(text("UPDATE refresh_tokens SET revoked_at = now() WHERE user_id = :u "
                                   "AND revoked_at IS NULL"), {"u": row.user_id})
        await self._revoke_access(user_id=row.user_id)
        await self.audit(session, actor_id=row.user_id, actor_role=None, action="user.password_reset",
                         target_type="user", target_id=str(row.user_id))

    # ------------------------------------------------------------------ UC-IDN-08 delete own account
    async def delete_own_account(self, session: AsyncSession, user_id: str, password: str) -> None:
        uid = uuid.UUID(user_id)
        stored = (await session.execute(text("SELECT password_hash FROM credentials WHERE user_id = :u"),
                                        {"u": uid})).scalar()
        if not passwords.verify_password(stored, password):
            raise AgnError("IDN_CONFIRMATION_FAILED", "The password is not correct. Your account was not deleted.",
                           http_status=403, rule="BR-IDN-007")
        await session.execute(text("UPDATE users SET status = 'DELETED', deleted_at = now(), "
                                   "row_version = row_version + 1 WHERE id = :u"), {"u": uid})
        await session.execute(text("UPDATE refresh_tokens SET revoked_at = now() WHERE user_id = :u "
                                   "AND revoked_at IS NULL"), {"u": uid})
        version = (await session.execute(text("SELECT row_version FROM users WHERE id = :u"), {"u": uid})).scalar()
        await add_event(session, "identity.user.deleted.v1", SERVICE, user_id,
                        {"user_id": user_id, "identity_version": version, "deleted_at": iso(now())})
        await self.audit(session, actor_id=uid, actor_role=None, action="user.delete", target_type="user",
                         target_id=user_id)
        await self._revoke_access(user_id=uid)

    async def anonymise_deleted(self, session: AsyncSession) -> int:
        """BR-IDN-007: within 7 days remove credentials and identifiers; the user row stays as 'Deleted user'."""
        rows = (await session.execute(text(
            "UPDATE users SET mobile_e164 = NULL, email = CAST('deleted+' || id::text || '@invalid' AS citext), "
            "display_name = 'Deleted user', row_version = row_version + 1 WHERE status = 'DELETED' "
            "AND deleted_at < now() - make_interval(days => :d) AND display_name <> 'Deleted user' RETURNING id"),
            {"d": self.s.delete_completion_days})).all()
        for r in rows:
            await session.execute(text("DELETE FROM credentials WHERE user_id = :u"), {"u": r.id})
            await session.execute(text("DELETE FROM refresh_tokens WHERE user_id = :u"), {"u": r.id})
            await session.execute(text("DELETE FROM password_reset_tokens WHERE user_id = :u"), {"u": r.id})
        return len(rows)

    # ------------------------------------------------------------------ UC-IDN-07 roles and suspension
    async def change_moderator_role(self, session: AsyncSession, admin_id: str, user_id: str, grant: bool,
                                    reason: str | None) -> list[str]:
        """FR-IDN-006: administrators grant or remove Moderator. Other roles change only through verification."""
        uid = uuid.UUID(user_id)
        await self._require_user(session, uid)
        if grant:
            await session.execute(text(
                "INSERT INTO role_assignments (id, user_id, role, granted_by) VALUES (:id, :u, 'MODERATOR', :a) "
                "ON CONFLICT (user_id, role) WHERE revoked_at IS NULL DO NOTHING"),
                {"id": uuid7(), "u": uid, "a": uuid.UUID(admin_id)})
        else:
            await session.execute(text("UPDATE role_assignments SET revoked_at = now() WHERE user_id = :u "
                                       "AND role = 'MODERATOR' AND revoked_at IS NULL"), {"u": uid})
        await self._bump_version(session, uid)
        await self._user_state_event(session, "identity.role.changed.v1", uid, changed_by=admin_id,
                                     reason=reason or ("grant moderator" if grant else "remove moderator"))
        await self.audit(session, actor_id=uuid.UUID(admin_id), actor_role="admin",
                         action="role.grant" if grant else "role.revoke", target_type="user", target_id=user_id,
                         reason=reason)
        return await self.roles_of(session, uid)

    async def _require_user(self, session: AsyncSession, uid: uuid.UUID):
        row = (await session.execute(text("SELECT id, status FROM users WHERE id = :u"), {"u": uid})).first()
        if row is None or row.status == "DELETED":
            raise AgnError("PLT_NOT_FOUND")
        return row

    async def set_suspension(self, session: AsyncSession, admin_id: str, user_id: str, suspended: bool,
                             reason: str | None, until: datetime | None = None) -> None:
        uid = uuid.UUID(user_id)
        if user_id == admin_id:
            raise AgnError("PLT_FORBIDDEN", "Administrators cannot suspend themselves.")
        row = await self._require_user(session, uid)
        if suspended and "admin" in await self.roles_of(session, uid):
            raise AgnError("PLT_FORBIDDEN", "Remove the administrator role before suspending this user.")
        if suspended == (row.status == "SUSPENDED"):
            return
        await session.execute(text("UPDATE users SET status = CAST(:s AS account), row_version = row_version + 1 "
                                   "WHERE id = :u"), {"s": "SUSPENDED" if suspended else "ACTIVE", "u": uid})
        if suspended:
            await session.execute(text("UPDATE refresh_tokens SET revoked_at = now() WHERE user_id = :u "
                                       "AND revoked_at IS NULL"), {"u": uid})
            await self._revoke_access(user_id=uid)
        extra: dict[str, Any] = {"suspended": suspended, "reason": reason or ""}
        if until:
            extra["until"] = iso(until)
        await self._user_state_event(session, "identity.user.suspended.v1", uid, **extra)
        await self.audit(session, actor_id=uuid.UUID(admin_id), actor_role="admin",
                         action="user.suspend" if suspended else "user.reactivate", target_type="user",
                         target_id=user_id, reason=reason)

    async def posting_suspension(self, session: AsyncSession, user_id: str, until: datetime, reason: str) -> None:
        """BR-COM-006 timed sanction: account stays ACTIVE (sign-in allowed); consumers block posting and messaging
        until `until`."""
        uid = uuid.UUID(user_id)
        row = (await session.execute(text("SELECT status FROM users WHERE id = :u"), {"u": uid})).first()
        if row is None or row.status == "DELETED":
            return
        await self._bump_version(session, uid)
        await self._user_state_event(session, "identity.user.suspended.v1", uid, suspended=True, until=iso(until),
                                     reason=reason)

    # ------------------------------------------------------------------ UC-IDN-04/05 verification
    @staticmethod
    def validate_evidence(role: str, evidence: dict[str, Any], media_ids: list[str]) -> None:
        """BR-IDN-005: what each applicant must provide."""
        problems = []
        if not 1 <= len(media_ids) <= 3:
            problems.append({"field": "document_media_ids", "reason": "ONE_TO_THREE_DOCUMENTS"})
        if role == "expert":
            if not (evidence.get("qualification") or evidence.get("employer")):
                problems.append({"field": "evidence.qualification", "reason": "QUALIFICATION_OR_EMPLOYER_REQUIRED"})
            if not evidence.get("identity_proof"):
                problems.append({"field": "evidence.identity_proof", "reason": "REQUIRED"})
        elif role == "dealer":
            licences = evidence.get("licences") or []
            if not licences or not all(lic.get("category") in ("seed", "fertiliser", "pesticide", "equipment")
                                       and lic.get("number") for lic in licences):
                problems.append({"field": "evidence.licences", "reason": "LICENCE_PER_CATEGORY_REQUIRED"})
            if not evidence.get("shop_address"):
                problems.append({"field": "evidence.shop_address", "reason": "REQUIRED"})
        if problems:
            raise AgnError("IDN_EVIDENCE_INVALID", "Some required documents or details are missing.",
                           http_status=422, details=problems, rule="BR-IDN-005")

    async def apply_for_verification(self, session: AsyncSession, user_id: str, role: str, evidence: dict[str, Any],
                                     media_ids: list[str], licence_expiry: date | None) -> dict[str, Any]:
        uid = uuid.UUID(user_id)
        self.validate_evidence(role, evidence, media_ids)
        if role in await self.roles_of(session, uid):
            raise AgnError("PLT_CONFLICT", f"You already have the {role} role.")
        last = (await session.execute(text(
            "SELECT status, decided_at FROM verification_applications WHERE user_id = :u AND role_requested = "
            "CAST(:r AS verification_role) ORDER BY created_at DESC LIMIT 1"), {"u": uid, "r": role.upper()})).first()
        if last is not None and last.status == "REJECTED" and last.decided_at is not None and \
                last.decided_at > now() - timedelta(days=self.s.reapply_after_days):
            retry = last.decided_at + timedelta(days=self.s.reapply_after_days)
            raise AgnError("PLT_CONFLICT", f"You can apply again after {retry:%d %b %Y}.", rule="BR-IDN-005")
        app_id = uuid7()
        try:
            async with session.begin_nested():
                await session.execute(text(
                    "INSERT INTO verification_applications (id, user_id, role_requested, evidence, document_media_ids, "
                    "licence_expiry) VALUES (:id, :u, CAST(:r AS verification_role), CAST(:e AS jsonb), "
                    "CAST(:m AS uuid[]), :x)"),
                    {"id": app_id, "u": uid, "r": role.upper(), "e": json.dumps(evidence),
                     "m": [str(uuid.UUID(m)) for m in media_ids], "x": licence_expiry})
        except Exception as exc:
            if "uq_verification_applications_1" in str(exc):
                raise AgnError("PLT_CONFLICT", "You already have an application waiting for review.") from exc
            raise
        await self.audit(session, actor_id=uid, actor_role="farmer", action="verification.apply",
                         target_type="verification_application", target_id=str(app_id))
        return await self.get_application(session, app_id)

    async def get_application(self, session: AsyncSession, app_id: uuid.UUID) -> dict[str, Any]:
        r = (await session.execute(text("SELECT * FROM verification_applications WHERE id = :i"), {"i": app_id})).one()
        return application_json(r)

    async def my_applications(self, session: AsyncSession, user_id: str) -> list[dict[str, Any]]:
        rows = await session.execute(text("SELECT * FROM verification_applications WHERE user_id = :u "
                                          "ORDER BY created_at DESC"), {"u": uuid.UUID(user_id)})
        return [application_json(r) for r in rows]

    async def pending_queue(self, session: AsyncSession, limit: int, after: tuple[str, str] | None):
        params: dict[str, Any] = {"n": limit + 1}
        cond = ""
        if after:
            cond = "AND (created_at, id) > (CAST(:t AS timestamptz), CAST(:i AS uuid))"
            params.update(t=parse_ts(after[0]), i=uuid.UUID(after[1]))
        rows = (await session.execute(text(  # Q-IDN-006, keyset
            f"SELECT * FROM verification_applications WHERE status = 'PENDING' {cond} "
            "ORDER BY created_at, id LIMIT :n"), params)).all()
        return [application_json(r) for r in rows[:limit]], len(rows) > limit

    async def decide(self, session: AsyncSession, admin_id: str, app_id: str, approve: bool, reason: str,
                     expected_version: int | None = None) -> dict[str, Any]:
        aid = uuid.UUID(app_id)
        row = (await session.execute(text("SELECT * FROM verification_applications WHERE id = :i FOR UPDATE"),
                                     {"i": aid})).first()
        if row is None:
            raise AgnError("PLT_NOT_FOUND")
        if row.status != "PENDING" or (expected_version is not None and row.row_version != expected_version):
            raise AgnError("PLT_CONFLICT", "This application was already decided.")
        if str(row.user_id) == admin_id:
            raise AgnError("PLT_FORBIDDEN", "You cannot decide your own application.")
        await session.execute(text(
            "UPDATE verification_applications SET status = CAST(:s AS verification_application), decided_by = :a, "
            "decision_reason = :r, decided_at = now(), row_version = row_version + 1 WHERE id = :i"),
            {"s": "APPROVED" if approve else "REJECTED", "a": uuid.UUID(admin_id), "r": reason, "i": aid})
        role = row.role_requested.lower()
        data: dict[str, Any] = {"user_id": str(row.user_id), "application_id": app_id, "role": role,
                                "decision": "approved" if approve else "rejected", "reason": reason}
        if approve:
            await session.execute(text(
                "INSERT INTO role_assignments (id, user_id, role, granted_by) VALUES (:id, :u, CAST(:r AS user_role), :a) "
                "ON CONFLICT (user_id, role) WHERE revoked_at IS NULL DO NOTHING"),
                {"id": uuid7(), "u": row.user_id, "r": row.role_requested, "a": uuid.UUID(admin_id)})
            await self._bump_version(session, row.user_id)
            if row.licence_expiry:
                data["licence_expiry"] = row.licence_expiry.isoformat()
            if role == "dealer":
                data["categories"] = sorted({lic["category"] for lic in (row.evidence or {}).get("licences", [])})
            await self._user_state_event(session, "identity.role.changed.v1", row.user_id, changed_by=admin_id,
                                         reason=f"verification approved: {role}")
        await add_event(session, "identity.verification.decided.v1", SERVICE, str(row.user_id), data)
        await self.audit(session, actor_id=uuid.UUID(admin_id), actor_role="admin",
                         action="verification.approve" if approve else "verification.reject",
                         target_type="verification_application", target_id=app_id, reason=reason)
        return await self.get_application(session, aid)

    # ------------------------------------------------------------------ audit query (FR-IDN-010)
    async def query_audit(self, session: AsyncSession, *, actor_id: str | None, target_type: str | None,
                          target_id: str | None, since: datetime, limit: int, before: tuple[str, str] | None):
        conds, params = ["occurred_at >= :since"], {"since": since, "n": limit + 1}
        if actor_id:
            conds.append("actor_id = :a")
            params["a"] = uuid.UUID(actor_id)
        if target_type:
            conds.append("target_type = :tt")
            params["tt"] = target_type
        if target_id:
            conds.append("target_id = :ti")
            params["ti"] = target_id
        if before:
            conds.append("(occurred_at, id) < (CAST(:bt AS timestamptz), CAST(:bi AS uuid))")
            params.update(bt=parse_ts(before[0]), bi=uuid.UUID(before[1]))
        rows = (await session.execute(text(  # Q-IDN-007 generalised; partition-pruned by occurred_at
            "SELECT id, actor_id, actor_role, action, target_type, target_id, outcome, reason, correlation_id, "
            f"source_service, occurred_at FROM audit_log WHERE {' AND '.join(conds)} "
            "ORDER BY occurred_at DESC, id DESC LIMIT :n"), params)).all()
        items = [{"id": str(r.id), "actor_id": str(r.actor_id) if r.actor_id else None,
                  "actor_role": r.actor_role.lower() if r.actor_role else None, "action": r.action,
                  "target_type": r.target_type, "target_id": r.target_id, "outcome": r.outcome, "reason": r.reason,
                  "correlation_id": r.correlation_id, "source_service": r.source_service,
                  "occurred_at": iso(r.occurred_at)} for r in rows[:limit]]
        return items, len(rows) > limit

    # ------------------------------------------------------------------ bootstrap
    async def ensure_admin(self, session: AsyncSession, email: str, password: str) -> None:
        exists = (await session.execute(text("SELECT id FROM users WHERE email = CAST(:e AS citext)"),
                                        {"e": email})).first()
        if exists:
            return
        uid = await self.register(session, mobile=None, email=email, password=password, display_name="Administrator",
                                  language="en")
        await session.execute(text("INSERT INTO role_assignments (id, user_id, role) VALUES (:id, :u, 'ADMIN')"),
                              {"id": uuid7(), "u": uid})
        await self._bump_version(session, uid)
        await self._user_state_event(session, "identity.role.changed.v1", uid, changed_by="system",
                                     reason="bootstrap administrator")


def application_json(r) -> dict[str, Any]:
    return {
        "id": str(r.id), "user_id": str(r.user_id), "role": r.role_requested.lower(), "status": r.status.lower(),
        "evidence": r.evidence, "document_media_ids": [str(m) for m in r.document_media_ids],
        "licence_expiry": r.licence_expiry.isoformat() if r.licence_expiry else None,
        "decision_reason": r.decision_reason, "decided_at": iso(r.decided_at) if r.decided_at else None,
        "created_at": iso(r.created_at), "version": r.row_version,
    }
