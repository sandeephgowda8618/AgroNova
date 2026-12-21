"""REST endpoints API-10-001 … API-10-003 (AGN-DOC-06 §5.10), administrators only."""
from typing import Literal

from agn_common.auth import Principal, require_roles
from agn_common.db import get_session, run_tx
from agn_common.resilience import start_detached
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.service import ForecastService

router = APIRouter(prefix="/api/v1/admin/forecasting")
Admin = Depends(require_roles("admin"))


def svc(request: Request) -> ForecastService:
    return request.app.state.forecast


class RunIn(BaseModel):
    series_ids: list[str] | None = Field(None, max_length=200)


@router.get("/runs")  # API-10-001
async def runs(request: Request, limit: int = Query(50, ge=1, le=200), _: Principal = Admin,
               session: AsyncSession = Depends(get_session)):
    return {"items": await svc(request).list_runs(session, limit)}


@router.post("/runs")  # API-10-002 (UC-MKT-07)
async def trigger(request: Request, body: RunIn | None = None, _: Principal = Admin,
                  session: AsyncSession = Depends(get_session)):
    s = svc(request)
    ids = body.series_ids if body else None
    run = await run_tx(session, lambda: s.start_run(session, "MANUAL", ids))
    if request.app.state.settings.environment != "test":  # tests drive execute_run directly
        task = start_detached(s.execute_run(run["run_id"], ids))  # not bound by this request's deadline
        s.tasks.add(task)
        task.add_done_callback(s.tasks.discard)
    return JSONResponse(run, status_code=202)


@router.get("/series/{series_id}/selection")  # API-10-003 (FR-MKT-010)
async def selection(series_id: str, request: Request, granularity: Literal["weekly", "monthly"] = "weekly",
                    _: Principal = Admin, session: AsyncSession = Depends(get_session)):
    return await svc(request).selection(session, series_id, granularity)
