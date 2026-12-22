"""REST endpoints API-04-001 … API-04-009 (AGN-DOC-06 §5.4); API-04-005 streams Server-Sent Events (§6.1)."""
from typing import Literal

from agn_common.auth import Principal, current_principal, require_roles
from agn_common.db import get_session, run_tx
from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.service import AssistantService

router = APIRouter(prefix="/api/v1")
Lang = Literal["en", "hi", "kn", "te", "ta"]


def svc(request: Request) -> AssistantService:
    return request.app.state.assistant


class SessionIn(BaseModel):
    language: Lang | None = None


class AskIn(BaseModel):
    text: str | None = Field(None, min_length=1, max_length=1000)
    media_id: str | None = Field(None, pattern=r"^[0-9a-fA-F-]{36}$")
    language: Lang | None = None
    confirmed: bool = False  # the farmer confirmed (or edited) a low-confidence transcript (BR-VOX-002)

    @model_validator(mode="after")
    def one_input(self):
        if bool(self.text) == bool(self.media_id):
            raise ValueError("send exactly one of text or media_id")
        return self


class RatingIn(BaseModel):
    helpful: bool
    reason: str | None = Field(None, max_length=500)


class CorrectionIn(BaseModel):
    turn_id: str = Field(pattern=r"^[0-9a-fA-F-]{36}$")
    note: str = Field(min_length=10, max_length=4000)
    source_references: str | None = Field(None, max_length=2000)


@router.post("/assistant/sessions", status_code=201)  # API-04-001
async def create(request: Request, body: SessionIn | None = None, p: Principal = Depends(current_principal),
                 session: AsyncSession = Depends(get_session)):
    s = svc(request)
    return await run_tx(session, lambda: s.create_session(session, p.user_id, body.language if body else None))


@router.get("/assistant/sessions")  # API-04-002
async def sessions(request: Request, limit: int = Query(50, ge=1, le=100), p: Principal = Depends(current_principal),
                   session: AsyncSession = Depends(get_session)):
    return {"items": await svc(request).list_sessions(session, p.user_id, limit)}


@router.get("/assistant/sessions/{session_id}")  # API-04-003
async def get(session_id: str, request: Request, p: Principal = Depends(current_principal),
              session: AsyncSession = Depends(get_session)):
    return await svc(request).get_session(session, session_id, p.user_id)


@router.delete("/assistant/sessions/{session_id}", status_code=204)  # API-04-004
async def delete(session_id: str, request: Request, p: Principal = Depends(current_principal),
                 session: AsyncSession = Depends(get_session)):
    s = svc(request)
    await run_tx(session, lambda: s.delete_session(session, session_id, p.user_id))
    return Response(status_code=204)


@router.post("/assistant/sessions/{session_id}/ask")  # API-04-005
async def ask(session_id: str, body: AskIn, request: Request, p: Principal = Depends(current_principal),
              session: AsyncSession = Depends(get_session)):
    s = svc(request)
    req = await s.prepare(session, session_id, p.user_id, body.text, body.media_id, body.language, body.confirmed)
    await session.close()
    return StreamingResponse(s.ask(req), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/assistant/turns/{turn_id}/audio")  # API-04-006
async def audio(turn_id: str, request: Request, part: int = Query(0, ge=0, le=200),
                p: Principal = Depends(current_principal), session: AsyncSession = Depends(get_session)):
    # one short chunk at a time; the response's `parts` tells the client how many to play (AGN-DOC-15 §8, RC-035)
    return await svc(request).audio(session, turn_id, p.user_id, part)


@router.post("/assistant/turns/{turn_id}/rating", status_code=204)  # API-04-007
async def rate(turn_id: str, body: RatingIn, request: Request, p: Principal = Depends(current_principal),
               session: AsyncSession = Depends(get_session)):
    s = svc(request)
    await run_tx(session, lambda: s.rate(session, turn_id, p.user_id, body.helpful, body.reason))
    return Response(status_code=204)


@router.get("/admin/assistant/low-rated")  # API-04-008
async def low_rated(request: Request, _: Principal = Depends(require_roles("expert", "admin")),
                    session: AsyncSession = Depends(get_session)):
    return {"items": await svc(request).low_rated(session)}


@router.post("/admin/assistant/corrections", status_code=201)  # API-04-009
async def correct(body: CorrectionIn, request: Request, p: Principal = Depends(require_roles("expert")),
                  session: AsyncSession = Depends(get_session)):
    s = svc(request)
    return await run_tx(session, lambda: s.correct(session, p.user_id, body.turn_id, body.note, body.source_references))
