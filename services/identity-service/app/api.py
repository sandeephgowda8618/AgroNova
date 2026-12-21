"""REST endpoints API-02-001 … API-02-016 (AGN-DOC-06 §5.2)."""
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal, TypeVar

from agn_common.auth import Principal, current_principal, require_roles
from agn_common.db import get_session
from agn_common.errors import AgnError
from agn_common.idempotency import IdempotencyStore
from agn_common.ids import uuid7
from agn_common.pagination import Page, PageParams, encode_cursor
from fastapi import APIRouter, Cookie, Depends, Header, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.identifiers import normalise_email, normalise_mobile, split_identifier
from app.service import CommittingError, IdentityService, IssuedTokens

router = APIRouter(prefix="/api/v1")
REFRESH_COOKIE = "agn_refresh"
T = TypeVar("T")
Language = Literal["en", "hi", "kn", "te", "ta"]


def svc(request: Request) -> IdentityService:
    return request.app.state.identity


async def tx(session: AsyncSession, fn: Callable[[], Awaitable[T]]) -> T:
    """Run fn in one transaction. CommittingError keeps its side effects; any other error rolls back."""
    try:
        result = await fn()
        await session.commit()
        return result
    except CommittingError:
        await session.commit()
        raise
    except BaseException:
        await session.rollback()
        raise


# ---------------------------------------------------------------- schemas
class RegisterIn(BaseModel):
    mobile: str | None = Field(None, max_length=20)
    email: str | None = Field(None, max_length=254)
    password: str = Field(min_length=1, max_length=128)
    display_name: str = Field(min_length=1, max_length=80)
    language: Language = "en"


class LoginIn(BaseModel):
    identifier: str = Field(min_length=3, max_length=254, description="Mobile number or email")
    password: str = Field(min_length=1, max_length=128)
    device_label: str | None = Field(None, max_length=80)


class RefreshIn(BaseModel):
    refresh_token: str | None = None


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "Bearer"
    expires_in: int
    refresh_token: str
    user_id: str
    roles: list[str]


class ResetRequestIn(BaseModel):
    identifier: str = Field(min_length=3, max_length=254)


class ResetConfirmIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    new_password: str = Field(min_length=1, max_length=128)


class DeleteAccountIn(BaseModel):
    password: str = Field(min_length=1, max_length=128)


class VerificationIn(BaseModel):
    role: Literal["expert", "dealer"]
    evidence: dict[str, Any]
    document_media_ids: list[str] = Field(default_factory=list, max_length=3)
    licence_expiry: date | None = None


class DecisionIn(BaseModel):
    decision: Literal["approved", "rejected"]
    reason: str = Field(min_length=3, max_length=1000)
    version: int | None = None


class RolesIn(BaseModel):
    grant: list[Literal["moderator"]] = Field(default_factory=list)
    revoke: list[Literal["moderator"]] = Field(default_factory=list)
    reason: str | None = Field(None, max_length=500)


class SuspensionIn(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)
    until: datetime | None = None


def _token_response(tokens: IssuedTokens, request: Request, status: int = 200) -> JSONResponse:
    body = TokenOut(access_token=tokens.access_token, expires_in=tokens.expires_in, refresh_token=tokens.refresh_token,
                    user_id=tokens.user_id, roles=tokens.roles).model_dump()
    resp = JSONResponse(body, status_code=status)
    s = request.app.state.settings
    resp.set_cookie(REFRESH_COOKIE, tokens.refresh_token, max_age=s.refresh_ttl_s, httponly=True,
                    secure=s.refresh_cookie_secure, samesite="strict", path="/api/v1/auth")
    return resp


def _client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for")
    return fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "unknown")


# ---------------------------------------------------------------- auth
@router.post("/auth/register", status_code=201, response_model=TokenOut, tags=["auth"])
async def register(body: RegisterIn, request: Request, session: AsyncSession = Depends(get_session)):
    """API-02-001 · FR-IDN-001 · UC-IDN-01. New accounts get the Farmer role and are signed in."""
    mobile, email = normalise_mobile(body.mobile), normalise_email(body.email)
    s = svc(request)

    async def run():
        uid = await s.register(session, mobile=mobile, email=email, password=body.password,
                               display_name=body.display_name.strip(), language=body.language)
        return await s._issue(session, uid, family_id=uuid7(), device_label=None)

    return _token_response(await tx(session, run), request, 201)


@router.post("/auth/login", response_model=TokenOut, tags=["auth"])
async def login(body: LoginIn, request: Request, session: AsyncSession = Depends(get_session)):
    """API-02-002 · FR-IDN-002 · BR-IDN-006."""
    mobile, email = split_identifier(body.identifier)
    tokens = await tx(session, lambda: svc(request).login(
        session, mobile=mobile, email=email, password=body.password, ip=_client_ip(request),
        device_label=body.device_label))
    return _token_response(tokens, request)


@router.post("/auth/refresh", response_model=TokenOut, tags=["auth"])
async def refresh(request: Request, body: RefreshIn | None = None, session: AsyncSession = Depends(get_session),
                  agn_refresh: str | None = Cookie(None)):
    """API-02-003 · BR-IDN-003: single use, rotated; reuse revokes the family."""
    token = (body.refresh_token if body else None) or agn_refresh
    if not token:
        raise AgnError("PLT_UNAUTHENTICATED")
    return _token_response(await tx(session, lambda: svc(request).refresh(session, token)), request)


@router.post("/auth/logout", status_code=204, tags=["auth"])
async def logout(request: Request, all: bool = Query(False), p: Principal = Depends(current_principal),
                 session: AsyncSession = Depends(get_session)):
    """API-02-004."""
    await tx(session, lambda: svc(request).logout(session, p.user_id, p.session_id, all))
    resp = Response(status_code=204)
    resp.delete_cookie(REFRESH_COOKIE, path="/api/v1/auth")
    return resp


RESET_ACK = {"message": "If an account exists for this mobile number or email, we have sent a reset link."}


@router.post("/auth/password-reset/request", status_code=202, tags=["auth"])
async def reset_request(body: ResetRequestIn, request: Request, session: AsyncSession = Depends(get_session)):
    """API-02-005 · BR-IDN-004: identical answer whether or not the account exists."""
    try:
        mobile, email = split_identifier(body.identifier)
    except AgnError:
        return RESET_ACK
    created = await tx(session, lambda: svc(request).request_reset(session, mobile, email))
    if created:
        token, address = created
        s = request.app.state.settings
        await request.app.state.mailer.send_reset(address, f"{s.reset_link_base}?token={token}")
    return RESET_ACK


@router.post("/auth/password-reset/confirm", status_code=204, tags=["auth"])
async def reset_confirm(body: ResetConfirmIn, request: Request, session: AsyncSession = Depends(get_session)):
    """API-02-006."""
    await tx(session, lambda: svc(request).confirm_reset(session, body.token, body.new_password))
    return Response(status_code=204)


@router.get("/auth/jwks.json", tags=["auth"])
async def jwks(request: Request):
    """API-02-007 · public signing keys for the gateway and services."""
    return JSONResponse(request.app.state.keys.jwks(), headers={"Cache-Control": "public, max-age=600"})


@router.delete("/users/me", status_code=202, tags=["users"])
async def delete_me(body: DeleteAccountIn, request: Request, p: Principal = Depends(current_principal),
                    session: AsyncSession = Depends(get_session)):
    """API-02-008 · BR-IDN-007: deletion completes within 7 days."""
    await tx(session, lambda: svc(request).delete_own_account(session, p.user_id, body.password))
    return {"status": "deletion_scheduled"}


# ---------------------------------------------------------------- verification
@router.post("/verifications", status_code=201, tags=["verification"])
async def apply(body: VerificationIn, request: Request, p: Principal = Depends(require_roles("farmer")),
                session: AsyncSession = Depends(get_session),
                idempotency_key: str | None = Header(None, alias="Idempotency-Key")):
    """API-02-009 · FR-IDN-003 · BR-IDN-005."""
    store = IdempotencyStore(request.app.state.redis_rl, "identity")

    async def run():
        res = await tx(session, lambda: svc(request).apply_for_verification(
            session, p.user_id, body.role, body.evidence, body.document_media_ids, body.licence_expiry))
        return 201, res

    status, result = await store.run(p.user_id, idempotency_key, body.model_dump(mode="json"), run)
    return JSONResponse(result, status_code=status)


@router.get("/verifications/me", tags=["verification"])
async def my_verifications(request: Request, p: Principal = Depends(current_principal),
                           session: AsyncSession = Depends(get_session)):
    """API-02-010."""
    return {"items": await svc(request).my_applications(session, p.user_id)}


@router.get("/admin/verifications", response_model=Page[dict], tags=["admin"])
async def queue(request: Request, page: PageParams = Depends(), _: Principal = Depends(require_roles("admin")),
                session: AsyncSession = Depends(get_session)):
    """API-02-011: pending queue, oldest first."""
    after = (page.cursor["t"], page.cursor["id"]) if page.cursor else None
    items, more = await svc(request).pending_queue(session, page.limit, after)
    nxt = encode_cursor({"t": items[-1]["created_at"], "id": items[-1]["id"]}) if more else None
    return Page(items=items, next_cursor=nxt)


@router.post("/admin/verifications/{application_id}/decision", tags=["admin"])
async def decide(application_id: uuid.UUID, body: DecisionIn, request: Request,
                 p: Principal = Depends(require_roles("admin")), session: AsyncSession = Depends(get_session)):
    """API-02-012 · FR-IDN-003 · UC-IDN-05."""
    return await tx(session, lambda: svc(request).decide(
        session, p.user_id, str(application_id), body.decision == "approved", body.reason, body.version))


# ---------------------------------------------------------------- admin users
@router.patch("/admin/users/{user_id}/roles", tags=["admin"])
async def change_roles(user_id: uuid.UUID, body: RolesIn, request: Request,
                       p: Principal = Depends(require_roles("admin")), session: AsyncSession = Depends(get_session)):
    """API-02-013 · FR-IDN-006: grant or remove Moderator."""
    if not (body.grant or body.revoke) or set(body.grant) & set(body.revoke):
        raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "grant", "reason": "NOTHING_TO_CHANGE"}])
    roles = await tx(session, lambda: svc(request).change_moderator_role(
        session, p.user_id, str(user_id), bool(body.grant), body.reason))
    return {"user_id": str(user_id), "roles": roles}


@router.post("/admin/users/{user_id}/suspension", tags=["admin"])
async def suspend(user_id: uuid.UUID, body: SuspensionIn, request: Request,
                  p: Principal = Depends(require_roles("admin")), session: AsyncSession = Depends(get_session)):
    """API-02-014 · FR-IDN-009: tokens rejected immediately."""
    await tx(session, lambda: svc(request).set_suspension(session, p.user_id, str(user_id), True, body.reason,
                                                          body.until))
    return {"user_id": str(user_id), "status": "suspended"}


@router.delete("/admin/users/{user_id}/suspension", status_code=204, tags=["admin"])
async def reactivate(user_id: uuid.UUID, request: Request, p: Principal = Depends(require_roles("admin")),
                     session: AsyncSession = Depends(get_session)):
    """API-02-015."""
    await tx(session, lambda: svc(request).set_suspension(session, p.user_id, str(user_id), False, "reactivated"))
    return Response(status_code=204)


@router.get("/admin/audit", response_model=Page[dict], tags=["admin"])
async def audit(request: Request, page: PageParams = Depends(), actor_id: uuid.UUID | None = None,
                target_type: str | None = Query(None, max_length=40), target_id: str | None = Query(None, max_length=80),
                since: datetime | None = None, _: Principal = Depends(require_roles("admin")),
                session: AsyncSession = Depends(get_session)):
    """API-02-016 · FR-IDN-010 · BR-PLT-002."""
    since = since or datetime.now(UTC) - timedelta(days=30)
    before = (page.cursor["t"], page.cursor["id"]) if page.cursor else None
    items, more = await svc(request).query_audit(session, actor_id=str(actor_id) if actor_id else None,
                                                 target_type=target_type, target_id=target_id, since=since,
                                                 limit=page.limit, before=before)
    nxt = encode_cursor({"t": items[-1]["occurred_at"], "id": items[-1]["id"]}) if more else None
    return Page(items=items, next_cursor=nxt)
