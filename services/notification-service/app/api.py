"""REST endpoints API-14-001 … API-14-006 (AGN-DOC-06 §5.14)."""
from agn_common.auth import Principal, current_principal
from agn_common.db import get_session, run_tx
from agn_common.pagination import PageParams
from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.service import NotificationService

router = APIRouter(prefix="/api/v1")


def svc(request: Request) -> NotificationService:
    return request.app.state.notifications


class PreferencesIn(BaseModel):
    price_alert: bool | None = None
    reply: bool | None = None
    verification: bool | None = None
    diagnosis: bool | None = None
    message: bool | None = None
    moderation: bool | None = None
    security: bool | None = None


@router.get("/notifications")  # API-14-001
async def notifications(request: Request, unread_only: bool = False, page: PageParams = Depends(),
                        p: Principal = Depends(current_principal), session: AsyncSession = Depends(get_session)):
    return await svc(request).page(session, p.user_id, page.limit, page.cursor, unread_only)


@router.post("/notifications/read-all", status_code=204)  # API-14-003 (before the {id} route)
async def read_all(request: Request, p: Principal = Depends(current_principal),
                   session: AsyncSession = Depends(get_session)):
    await run_tx(session, lambda: svc(request).mark_read(session, p.user_id, None))
    return Response(status_code=204)


@router.post("/notifications/{notification_id}/read", status_code=204)  # API-14-002
async def read_one(notification_id: str, request: Request, p: Principal = Depends(current_principal),
                   session: AsyncSession = Depends(get_session)):
    await run_tx(session, lambda: svc(request).mark_read(session, p.user_id, notification_id))
    return Response(status_code=204)


@router.get("/notifications/unread-count")  # API-14-004
async def unread(request: Request, p: Principal = Depends(current_principal), session: AsyncSession = Depends(get_session)):
    return {"unread_count": await svc(request).unread_count(session, p.user_id)}


@router.get("/notification-preferences")  # API-14-005
async def preferences(request: Request, p: Principal = Depends(current_principal),
                      session: AsyncSession = Depends(get_session)):
    return await svc(request).preferences(session, p.user_id)


@router.put("/notification-preferences")  # API-14-006
async def set_preferences(body: PreferencesIn, request: Request, p: Principal = Depends(current_principal),
                          session: AsyncSession = Depends(get_session)):
    changes = {k: v for k, v in body.model_dump().items() if v is not None}
    return await run_tx(session, lambda: svc(request).set_preferences(session, p.user_id, changes))
