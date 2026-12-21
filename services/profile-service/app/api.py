"""REST endpoints API-03-001 … API-03-005 (AGN-DOC-06 §5.3)."""
import uuid
from typing import Literal

from agn_common.auth import Principal, current_principal
from agn_common.db import get_session
from agn_common.errors import AgnError
from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.service import LANGS, ProfileService

router = APIRouter(prefix="/api/v1")
Language = Literal["en", "hi", "kn", "te", "ta"]


def svc(request: Request) -> ProfileService:
    return request.app.state.profiles


def request_lang(accept_language: str | None, lang: str | None = None) -> str:
    """Accept-Language (en, hi, kn, te, ta); first supported tag wins (AGN-DOC-06 §3)."""
    if lang in LANGS:
        return lang
    for part in (accept_language or "").split(","):
        tag = part.split(";")[0].strip().lower()[:2]
        if tag in LANGS:
            return tag
    return "en"


class Location(BaseModel):
    lat: float = Field(ge=6.0, le=37.5)  # India bounding box
    lon: float = Field(ge=68.0, le=97.5)


class ProfilePatch(BaseModel):
    display_name: str | None = Field(None, min_length=1, max_length=80)
    language: Language | None = None
    district_code: str | None = Field(None, max_length=8)
    location: Location | None = None
    share_exact_location: bool | None = None
    land_size_acres: float | None = Field(None, ge=0, le=100000)
    crop_codes: list[str] | None = Field(None, max_length=20)
    expertise_crop_codes: list[str] | None = Field(None, max_length=20)

    @field_validator("display_name")
    @classmethod
    def strip(cls, v: str | None) -> str | None:
        return v.strip() if v else v


def _etag(version: int) -> str:
    return f'W/"{version}"'


def _parse_if_match(value: str | None) -> int | None:
    if not value:
        return None
    try:
        return int(value.strip().removeprefix("W/").strip('"'))
    except ValueError as exc:
        raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "If-Match", "reason": "INVALID"}]) from exc


@router.get("/profiles/me", tags=["profiles"])
async def get_me(request: Request, p: Principal = Depends(current_principal),
                 session: AsyncSession = Depends(get_session)):
    """API-03-001 · FR-IDN-004."""
    prof = await svc(request).get_own(session, p.user_id)
    return JSONResponse(prof, headers={"ETag": _etag(prof["version"])})


@router.patch("/profiles/me", tags=["profiles"])
async def patch_me(body: ProfilePatch, request: Request, p: Principal = Depends(current_principal),
                   session: AsyncSession = Depends(get_session), if_match: str | None = Header(None)):
    """API-03-002 · FR-IDN-004/005 · UC-IDN-03. If-Match guards against lost updates (AGN-DOC-06 §3)."""
    changes = body.model_dump(exclude_unset=True)
    if "location" in changes and changes["location"] is not None:
        changes["location"] = body.location.model_dump()  # type: ignore[union-attr]
    for nullable_off in ("display_name", "language", "share_exact_location"):
        if nullable_off in changes and changes[nullable_off] is None:
            raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": nullable_off, "reason": "NOT_NULLABLE"}])
    async with session.begin():
        prof = await svc(request).update_own(session, p.user_id, changes, _parse_if_match(if_match))
    return JSONResponse(prof, headers={"ETag": _etag(prof["version"])})


@router.get("/profiles/{user_id}", tags=["profiles"])
async def get_public(user_id: uuid.UUID, request: Request, _: Principal = Depends(current_principal),
                     session: AsyncSession = Depends(get_session),
                     accept_language: str | None = Header(None)):
    """API-03-003 · NFR-PLT-SEC-008: district-level location unless the user opts in."""
    return await svc(request).get_public(session, str(user_id), request_lang(accept_language))


@router.get("/catalogue/crops", tags=["catalogue"])
async def crops(request: Request, session: AsyncSession = Depends(get_session),
                accept_language: str | None = Header(None), lang: Language | None = None):
    """API-03-004."""
    return {"items": await svc(request).crops(session, request_lang(accept_language, lang))}


@router.get("/catalogue/districts", tags=["catalogue"])
async def districts(request: Request, session: AsyncSession = Depends(get_session),
                    state: str | None = Query(None, max_length=4), accept_language: str | None = Header(None),
                    lang: Language | None = None):
    """API-03-005."""
    return {"items": await svc(request).districts(session, request_lang(accept_language, lang), state)}
