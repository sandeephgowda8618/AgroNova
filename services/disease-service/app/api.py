"""REST endpoints API-08-001 … API-08-010 (AGN-DOC-06 §5.8)."""
from typing import Literal

from agn_common.auth import Principal, current_principal, require_roles
from agn_common.db import get_session, run_tx
from agn_common.errors import AgnError, CommittingError
from agn_common.pagination import PageParams
from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.service import RETAKE, DiseaseService

router = APIRouter(prefix="/api/v1")
Lang = Literal["en", "hi", "kn", "te", "ta"]
ERRORS = {"UNSUPPORTED": ("DIS_UNSUPPORTED_IMAGE", "Use a JPEG or PNG photo up to 10 MB.", "BR-DIS-001"),
          "NOT_A_LEAF": ("DIS_NOT_A_LEAF", "This does not look like a leaf of a supported crop.", "BR-DIS-003")}


def svc(request: Request) -> DiseaseService:
    return request.app.state.disease


class DiagnoseIn(BaseModel):
    media_id: str
    crop_hint: Literal["tomato", "potato", "maize", "rice", "wheat"] | None = None


class LabelIn(BaseModel):
    class_code: str = Field(min_length=3, max_length=60)
    note: str | None = Field(None, max_length=500)


class ConsentIn(BaseModel):
    consented: bool


@router.post("/diagnoses")  # API-08-001
async def diagnose(body: DiagnoseIn, request: Request, language: Lang = "en", p: Principal = Depends(current_principal),
                   session: AsyncSession = Depends(get_session)):
    s = svc(request)
    created = await run_tx(session, lambda: s.create(session, p.user_id, body.media_id, body.crop_hint))
    did = created["diagnosis_id"]
    if created["queued"]:  # SD-04: worker completes it and notification-service tells the farmer
        return JSONResponse({"diagnosis_id": did, "status": "queued"}, status_code=202)

    async def run():
        r = await s.process(session, did, notify=False)
        state, reason = r.get("state"), r.get("reason")
        if state == "UNSUPPORTED" or reason == "NOT_A_LEAF":
            code, msg, rule = ERRORS["UNSUPPORTED" if state == "UNSUPPORTED" else "NOT_A_LEAF"]
            raise CommittingError(code, msg, rule=rule, details=[
                {"field": "image", "reason": reason or "unsupported_format", "diagnosis_id": did,
                 "tip": RETAKE.get("NOT_A_LEAF") if reason == "NOT_A_LEAF" else None}])
        if state == "REJECTED":
            raise CommittingError("DIS_POOR_QUALITY", "Please take the photo again.", rule="BR-DIS-002", details=[
                {"field": "image", "reason": reason, "diagnosis_id": did, "tip": RETAKE.get(reason)}])
        if reason == "NO_ACTIVE_MODEL":
            raise CommittingError("PLT_SERVICE_UNAVAILABLE", "Disease detection is temporarily unavailable.")
        return r
    await run_tx(session, run)
    result = await s.get(session, did, p.user_id, language)
    s.prefetch_audio(result, language)  # RC-041
    return JSONResponse(result, status_code=201)


@router.get("/diagnoses")  # API-08-002
async def history(request: Request, page: PageParams = Depends(), p: Principal = Depends(current_principal),
                  session: AsyncSession = Depends(get_session)):
    return await svc(request).history(session, p.user_id, page.limit, page.cursor)


@router.put("/diagnoses/training-consent")  # API-08-006 (before the {id} routes)
async def consent(body: ConsentIn, request: Request, p: Principal = Depends(current_principal),
                  session: AsyncSession = Depends(get_session)):
    return await run_tx(session, lambda: svc(request).set_consent(session, p.user_id, body.consented))


@router.get("/diagnoses/{diagnosis_id}")  # API-08-003
async def get(diagnosis_id: str, request: Request, language: Lang = "en", p: Principal = Depends(current_principal),
              session: AsyncSession = Depends(get_session)):
    return await svc(request).get(session, diagnosis_id, p.user_id, language)


@router.get("/diagnoses/{diagnosis_id}/guidance/audio")  # API-08-004
async def audio(diagnosis_id: str, request: Request, language: Lang = "en", part: int = Query(0, ge=0, le=200),
                p: Principal = Depends(current_principal), session: AsyncSession = Depends(get_session)):
    return await svc(request).guidance_audio(session, diagnosis_id, p.user_id, language, part)


@router.post("/diagnoses/{diagnosis_id}/labels", status_code=201)  # API-08-005
async def label(diagnosis_id: str, body: LabelIn, request: Request,
                p: Principal = Depends(require_roles("farmer", "expert")), session: AsyncSession = Depends(get_session)):
    return await run_tx(session, lambda: svc(request).label(session, p.user_id, list(p.roles), diagnosis_id,
                                                            body.class_code, body.note))


@router.delete("/diagnoses/{diagnosis_id}", status_code=204)  # API-08-007
async def delete(diagnosis_id: str, request: Request, p: Principal = Depends(current_principal),
                 session: AsyncSession = Depends(get_session)):
    await run_tx(session, lambda: svc(request).delete(session, p.user_id, diagnosis_id))
    return Response(status_code=204)


@router.get("/admin/disease-models")  # API-08-008
async def models(request: Request, _: Principal = Depends(require_roles("admin")),
                 session: AsyncSession = Depends(get_session)):
    return await svc(request).list_models(session)


@router.post("/admin/disease-models/rollback")  # API-08-010 (before {version})
async def rollback(request: Request, p: Principal = Depends(require_roles("admin")),
                   session: AsyncSession = Depends(get_session)):
    r = await run_tx(session, lambda: svc(request).rollback(session, p.user_id))
    await svc(request).refresh_model(session)
    return r


@router.post("/admin/disease-models/{version}/promote")  # API-08-009
async def promote(version: str, request: Request, p: Principal = Depends(require_roles("admin")),
                  session: AsyncSession = Depends(get_session)):
    r = await run_tx(session, lambda: svc(request).promote(session, p.user_id, version))
    await svc(request).refresh_model(session)
    return r


@router.get("/admin/disease-models/training-export")  # Q-DIS-005 (admin tooling for retraining)
async def export(request: Request, _: Principal = Depends(require_roles("admin")), limit: int = Query(10000, le=100000),
                 session: AsyncSession = Depends(get_session)):
    rows = await svc(request).training_export(session)
    if len(rows) > limit:
        raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "limit", "reason": "TOO_MANY"}])
    return {"items": rows}
