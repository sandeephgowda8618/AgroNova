"""REST endpoints API-12-001 … API-12-009 (AGN-DOC-06 §5.12)."""
from datetime import datetime
from typing import Literal

from agn_common.auth import Principal, current_principal, require_roles
from agn_common.db import get_session, run_tx
from agn_common.errors import AgnError
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.service import DealerService

router = APIRouter(prefix="/api/v1")
Category = Literal["seed", "fertiliser", "pesticide", "equipment"]


def svc(request: Request) -> DealerService:
    return request.app.state.dealers


class Location(BaseModel):
    lat: float = Field(ge=6.0, le=37.5)
    lon: float = Field(ge=68.0, le=97.5)


class DealerIn(BaseModel):
    shop_name: str = Field(min_length=2, max_length=120)
    address: str = Field(min_length=5, max_length=500)
    district_code: str = Field(max_length=8)
    location: Location
    categories: list[Category] = Field(min_length=1, max_length=4)
    opening_hours: dict[str, list[list[str]]] | None = None
    photo_media_ids: list[str] = Field(default_factory=list, max_length=6)
    licence_numbers: dict[Category, str] = Field(default_factory=dict)


class ReviewIn(BaseModel):
    rating: int = Field(ge=1, le=5)
    text: str | None = Field(None, max_length=1000)

    @field_validator("text")
    @classmethod
    def blank_is_none(cls, v: str | None) -> str | None:
        return v.strip() or None if v is not None else None


class ReviewPatch(BaseModel):
    rating: int | None = Field(None, ge=1, le=5)
    text: str | None = Field(None, max_length=1000)
    clear_text: bool = False


class ReplyIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


class InquiryIn(BaseModel):
    category: Category


@router.get("/dealers/search")  # API-12-001
async def search(request: Request, lat: float | None = Query(None, ge=6.0, le=37.5),
                 lon: float | None = Query(None, ge=68.0, le=97.5), district: str | None = Query(None, max_length=8),
                 radius_km: int | None = None, category: Category | None = None, open_now: bool = False,
                 _: Principal = Depends(current_principal), session: AsyncSession = Depends(get_session)):
    return await svc(request).search(session, lat, lon, district, radius_km, category, open_now)


@router.get("/dealers/me")  # API-12-003
async def me(request: Request, p: Principal = Depends(require_roles("dealer")),
             session: AsyncSession = Depends(get_session)):
    return await svc(request).me(session, p.user_id)


@router.put("/dealers/me")  # API-12-004
async def put_me(body: DealerIn, request: Request, p: Principal = Depends(require_roles("dealer")),
                 session: AsyncSession = Depends(get_session)):
    if "dealer" not in p.roles:  # administrators pass role checks but do not own shops
        raise AgnError("PLT_FORBIDDEN")
    return await run_tx(session, lambda: svc(request).upsert_me(session, p.user_id, body.model_dump()))


@router.get("/dealers/{dealer_id}")  # API-12-002
async def get_dealer(dealer_id: str, request: Request, _: Principal = Depends(current_principal),
                     session: AsyncSession = Depends(get_session)):
    return await svc(request).listing(session, dealer_id)


@router.post("/dealers/{dealer_id}/inquiries", status_code=201)  # API-12-005
async def inquiry(dealer_id: str, body: InquiryIn, request: Request, p: Principal = Depends(require_roles("farmer")),
                  session: AsyncSession = Depends(get_session)):
    return await run_tx(session, lambda: svc(request).inquiry(session, p.user_id, dealer_id, body.category))


@router.get("/dealers/{dealer_id}/reviews")  # API-12-006
async def reviews(dealer_id: str, request: Request, limit: int = Query(20, ge=1, le=100), cursor: str | None = None,
                  _: Principal = Depends(current_principal), session: AsyncSession = Depends(get_session)):
    try:
        before = datetime.fromisoformat(cursor.replace("Z", "+00:00")) if cursor else None
    except ValueError as exc:
        raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "cursor", "reason": "INVALID"}]) from exc
    return await svc(request).reviews(session, dealer_id, limit, before)


@router.post("/dealers/{dealer_id}/reviews", status_code=201)  # API-12-007
async def create_review(dealer_id: str, body: ReviewIn, request: Request, p: Principal = Depends(require_roles("farmer")),
                        session: AsyncSession = Depends(get_session)):
    return await run_tx(session, lambda: svc(request).create_review(session, p.user_id, dealer_id, body.rating,
                                                                    body.text))


@router.patch("/reviews/{review_id}")  # API-12-008
async def edit_review(review_id: str, body: ReviewPatch, request: Request,
                      p: Principal = Depends(require_roles("farmer")), session: AsyncSession = Depends(get_session)):
    return await run_tx(session, lambda: svc(request).edit_review(session, p.user_id, review_id, body.rating,
                                                                  body.text, body.clear_text))


@router.post("/reviews/{review_id}/reply", status_code=201)  # API-12-009
async def reply(review_id: str, body: ReplyIn, request: Request, p: Principal = Depends(require_roles("dealer")),
                session: AsyncSession = Depends(get_session)):
    return await run_tx(session, lambda: svc(request).reply(session, p.user_id, review_id, body.text))
