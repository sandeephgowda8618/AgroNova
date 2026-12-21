"""REST endpoints API-15-001 … API-15-004 (AGN-DOC-06 §5.15)."""
import uuid

from agn_common.auth import Principal, current_principal
from agn_common.db import get_session, run_tx
from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.service import MediaService

router = APIRouter(prefix="/api/v1/media", tags=["media"])


def svc(request: Request) -> MediaService:
    return request.app.state.media


class StartUploadIn(BaseModel):
    purpose: str = Field(max_length=40, description="diagnosis_image, community_image, message_image, voice_note, "
                         "assistant_audio, verification_document, knowledge_document, dealer_photo")
    content_type: str = Field(max_length=60)
    size: int = Field(gt=0)


@router.post("/uploads", status_code=201)
async def start(body: StartUploadIn, request: Request, p: Principal = Depends(current_principal),
                session: AsyncSession = Depends(get_session)):
    """API-15-001: returns a presigned PUT URL for the file."""
    return await run_tx(session, lambda: svc(request).start_upload(session, p.user_id, body.purpose.lower(),
                                                                    body.content_type.lower(), body.size))


@router.post("/uploads/{upload_id}/complete")
async def complete(upload_id: uuid.UUID, request: Request, p: Principal = Depends(current_principal),
                   session: AsyncSession = Depends(get_session)):
    """API-15-002: validate by content, re-encode images without EXIF, store; returns media_id."""
    return await run_tx(session, lambda: svc(request).complete_upload(session, p.user_id, str(upload_id)))


@router.get("/{media_id}")
async def read(media_id: uuid.UUID, request: Request, p: Principal = Depends(current_principal),
               session: AsyncSession = Depends(get_session)):
    """API-15-003: 302 to a 10-minute signed URL (attachment, nosniff)."""
    url = await svc(request).signed_url_for_user(session, str(media_id), p.user_id, p.roles)
    return RedirectResponse(url, status_code=302, headers={"Cache-Control": "private, no-store",
                                                           "X-Content-Type-Options": "nosniff"})


@router.delete("/{media_id}", status_code=204)
async def delete(media_id: uuid.UUID, request: Request, p: Principal = Depends(current_principal),
                 session: AsyncSession = Depends(get_session)):
    """API-15-004."""
    await run_tx(session, lambda: svc(request).delete(session, str(media_id), p.user_id, p.roles))
    return Response(status_code=204)
