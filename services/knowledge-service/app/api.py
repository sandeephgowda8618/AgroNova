"""REST endpoints API-05-001 … API-05-005 (AGN-DOC-06 §5.5); administrators only."""
from datetime import date
from typing import Literal

from agn_common.auth import Principal, require_roles
from agn_common.db import get_session, run_tx
from agn_common.pagination import PageParams
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.service import KnowledgeService

router = APIRouter(prefix="/api/v1/admin/knowledge")
admin = require_roles("admin")


def svc(request: Request) -> KnowledgeService:
    return request.app.state.knowledge


class DocumentIn(BaseModel):
    title: str = Field(min_length=3, max_length=300)
    publisher: str = Field(min_length=2, max_length=200)
    source_url: str | None = Field(None, max_length=500)
    language: Literal["en", "hi", "kn", "te", "ta"]
    crop_ids: list[str] = Field(min_length=1, max_length=20)
    disease_codes: list[str] = Field(default_factory=list, max_length=30)
    publication_date: date
    licence: str = Field(min_length=2, max_length=200)
    media_id: str


class RetireIn(BaseModel):
    reason: str | None = Field(None, max_length=300)


@router.post("/documents", status_code=202)  # API-05-001
async def add(body: DocumentIn, request: Request, p: Principal = Depends(admin),
              session: AsyncSession = Depends(get_session)):
    doc = await run_tx(session, lambda: svc(request).add_document(session, p.user_id, body.model_dump()))
    return JSONResponse(doc, status_code=202)


@router.get("/documents")  # API-05-002
async def documents(request: Request, status: str | None = None, page: PageParams = Depends(), _: Principal = Depends(admin),
                    session: AsyncSession = Depends(get_session)):
    return await svc(request).list(session, status, page.limit, page.cursor)


@router.get("/documents/{document_id}")  # API-05-003
async def document(document_id: str, request: Request, _: Principal = Depends(admin),
                   session: AsyncSession = Depends(get_session)):
    return await svc(request).get(session, document_id)


@router.post("/documents/{document_id}/retire")  # API-05-004
async def retire(document_id: str, request: Request, body: RetireIn | None = None, p: Principal = Depends(admin),
                 session: AsyncSession = Depends(get_session)):
    reason = body.reason if body else None
    return await run_tx(session, lambda: svc(request).retire(session, p.user_id, document_id, reason))


@router.post("/reindex", status_code=202)  # API-05-005
async def reindex(request: Request, p: Principal = Depends(admin), session: AsyncSession = Depends(get_session)):
    result = await run_tx(session, lambda: svc(request).start_reindex(session, p.user_id))
    return JSONResponse(result, status_code=202)
