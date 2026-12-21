"""REST endpoints API-11-001 … API-11-016 (AGN-DOC-06 §5.11)."""
from typing import Literal

from agn_common.auth import Principal, current_principal, require_roles
from agn_common.db import get_session, run_tx
from agn_common.pagination import PageParams
from agn_common.resilience import extend_deadline_for_ai
from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.service import CommunityService

router = APIRouter(prefix="/api/v1")
Language = Literal["en", "hi", "kn", "te", "ta"]


def svc(request: Request) -> CommunityService:
    return request.app.state.community


def is_mod(p: Principal) -> bool:
    return bool({"moderator", "admin"} & set(p.roles))


class PostIn(BaseModel):
    title: str = Field(max_length=400)
    body: str = Field(max_length=20000)
    language: Language
    crop_codes: list[str] = Field(max_length=20)
    district_code: str | None = Field(None, max_length=8)
    image_media_ids: list[str] = Field(default_factory=list, max_length=20)


class PostPatch(BaseModel):
    title: str | None = Field(None, max_length=400)
    body: str | None = Field(None, max_length=20000)
    crop_codes: list[str] | None = Field(None, max_length=20)


class CommentIn(BaseModel):
    body: str = Field(max_length=8000)
    parent_id: str | None = None


class CommentPatch(BaseModel):
    body: str = Field(max_length=8000)


class VoteIn(BaseModel):
    target_type: Literal["post", "comment"]
    target_id: str
    value: Literal[-1, 0, 1]


class ReportIn(BaseModel):
    target_type: Literal["post", "comment", "message", "dealer"]
    target_id: str
    reason: Literal["spam", "abuse", "harassment", "misinformation", "illegal", "fraud", "other"]
    note: str | None = Field(None, max_length=1000)


class ActionIn(BaseModel):
    target_type: Literal["post", "comment", "message", "dealer"]
    target_id: str
    action: Literal["hide", "restore", "dismiss", "warn", "suspend_24h", "suspend_7d", "escalate"]
    reason: str = Field(min_length=3, max_length=1000)
    author_id: str | None = None  # required for message and dealer reports
    severe: bool = False


@router.post("/posts", status_code=201)  # API-11-001
async def create_post(body: PostIn, request: Request, p: Principal = Depends(current_principal),
                      session: AsyncSession = Depends(get_session)):
    return await run_tx(session, lambda: svc(request).create_post(
        session, p.user_id, body.title, body.body, body.language, body.crop_codes, body.district_code,
        body.image_media_ids))


@router.get("/posts")  # API-11-002
async def feed(request: Request, sort: Literal["new", "top", "unanswered"] = "new", crop: str | None = None,
               district: str | None = None, language: Language | None = None, page: PageParams = Depends(),
               p: Principal = Depends(current_principal), session: AsyncSession = Depends(get_session)):
    return await svc(request).feed(session, p.user_id, sort, crop, district, language, page.limit, page.cursor)


@router.get("/posts/search")  # API-11-003
async def search(request: Request, q: str = Query(min_length=2, max_length=200), limit: int = Query(20, ge=1, le=50),
                 p: Principal = Depends(current_principal), session: AsyncSession = Depends(get_session)):
    return await svc(request).search(session, p.user_id, q, limit)


@router.get("/posts/{post_id}")  # API-11-004
async def get_post(post_id: str, request: Request, p: Principal = Depends(current_principal),
                   session: AsyncSession = Depends(get_session)):
    return await svc(request).post(session, post_id, p.user_id, is_mod(p))


@router.patch("/posts/{post_id}")  # API-11-005
async def edit_post(post_id: str, body: PostPatch, request: Request, p: Principal = Depends(current_principal),
                    session: AsyncSession = Depends(get_session)):
    return await run_tx(session, lambda: svc(request).edit_post(session, p.user_id, post_id,
                                                                body.model_dump(exclude_none=True)))


@router.delete("/posts/{post_id}", status_code=204)  # API-11-006
async def delete_post(post_id: str, request: Request, p: Principal = Depends(current_principal),
                      session: AsyncSession = Depends(get_session)):
    await run_tx(session, lambda: svc(request).delete_post(session, p.user_id, post_id))
    return Response(status_code=204)


@router.get("/posts/{post_id}/translation", dependencies=[Depends(extend_deadline_for_ai)])  # API-11-007, AI-backed
async def translation(post_id: str, request: Request, lang: Language, p: Principal = Depends(current_principal),
                      session: AsyncSession = Depends(get_session)):
    return await run_tx(session, lambda: svc(request).translation(session, post_id, p.user_id, lang))


@router.post("/posts/{post_id}/comments", status_code=201)  # API-11-008
async def comment(post_id: str, body: CommentIn, request: Request, p: Principal = Depends(current_principal),
                  session: AsyncSession = Depends(get_session)):
    return await run_tx(session, lambda: svc(request).create_comment(session, p.user_id, post_id, body.body,
                                                                     body.parent_id))


@router.patch("/comments/{comment_id}")  # API-11-009
async def edit_comment(comment_id: str, body: CommentPatch, request: Request, p: Principal = Depends(current_principal),
                       session: AsyncSession = Depends(get_session)):
    return await run_tx(session, lambda: svc(request).edit_comment(session, p.user_id, comment_id, body.body))


@router.delete("/comments/{comment_id}", status_code=204)  # API-11-010
async def delete_comment(comment_id: str, request: Request, p: Principal = Depends(current_principal),
                         session: AsyncSession = Depends(get_session)):
    await run_tx(session, lambda: svc(request).delete_comment(session, p.user_id, comment_id))
    return Response(status_code=204)


@router.put("/votes")  # API-11-011
async def vote(body: VoteIn, request: Request, p: Principal = Depends(current_principal),
               session: AsyncSession = Depends(get_session)):
    return await run_tx(session, lambda: svc(request).vote(session, p.user_id, body.target_type, body.target_id,
                                                           body.value))


@router.post("/comments/{comment_id}/verification", status_code=201)  # API-11-012
async def verify(comment_id: str, request: Request, p: Principal = Depends(current_principal),
                 session: AsyncSession = Depends(get_session)):
    if "expert" not in p.roles:  # BR-COM-004: a current Expert verification (administrators are not experts)
        from agn_common.errors import AgnError
        raise AgnError("COM_VERIFY_FORBIDDEN", "Only verified experts can verify answers.", rule="BR-COM-004")
    return await run_tx(session, lambda: svc(request).verify(session, p.user_id, comment_id))


@router.delete("/comments/{comment_id}/verification", status_code=204)  # API-11-013
async def revoke(comment_id: str, request: Request, p: Principal = Depends(require_roles("expert", "moderator")),
                 session: AsyncSession = Depends(get_session)):
    await run_tx(session, lambda: svc(request).revoke_verification(session, p.user_id, is_mod(p), comment_id))
    return Response(status_code=204)


@router.post("/reports", status_code=201)  # API-11-014
async def report(body: ReportIn, request: Request, p: Principal = Depends(current_principal),
                 session: AsyncSession = Depends(get_session)):
    return await run_tx(session, lambda: svc(request).report(session, p.user_id, body.target_type, body.target_id,
                                                             body.reason, body.note))


@router.get("/moderation/queue")  # API-11-015
async def queue(request: Request, limit: int = Query(50, ge=1, le=200), _: Principal = Depends(require_roles("moderator")),
                session: AsyncSession = Depends(get_session)):
    return {"items": await svc(request).queue(session, limit)}


@router.post("/moderation/actions", status_code=201)  # API-11-016
async def act(body: ActionIn, request: Request, p: Principal = Depends(require_roles("moderator")),
              session: AsyncSession = Depends(get_session)):
    return await run_tx(session, lambda: svc(request).act(session, p.user_id, body.target_type, body.target_id,
                                                          body.action, body.reason, body.author_id, body.severe))
