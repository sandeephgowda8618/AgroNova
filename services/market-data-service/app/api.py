"""REST endpoints API-09-001 … API-09-013 (AGN-DOC-06 §5.9)."""
from datetime import date, timedelta
from typing import Literal

from agn_common.auth import Principal, current_principal, require_roles
from agn_common.db import get_session, run_tx
from agn_common.errors import AgnError
from agn_common.resilience import start_detached
from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.ingest import Ingestor, today_ist
from app.service import MarketService, RawPayloadSource

router = APIRouter(prefix="/api/v1")
Lat = Query(None, ge=6.0, le=37.5)
Lon = Query(None, ge=68.0, le=97.5)


def svc(request: Request) -> MarketService:
    return request.app.state.market


@router.get("/markets")  # API-09-001
async def markets(request: Request, lat: float | None = Lat, lon: float | None = Lon, commodity: str | None = None,
                  _: Principal = Depends(current_principal), session: AsyncSession = Depends(get_session)):
    return {"items": await svc(request).markets(session, lat, lon, commodity)}


@router.get("/markets/{market}/weather")  # RC-038: weather beside the prices (Open-Meteo)
async def market_weather(request: Request, market: str, days: int = Query(90, ge=7, le=3650),
                         _: Principal = Depends(current_principal), session: AsyncSession = Depends(get_session)):
    return await request.app.state.covariates.weather(session, market, days, today_ist())


@router.get("/markets/{market}/soil")  # RC-038: topsoil profile at the market (SoilGrids)
async def market_soil(request: Request, market: str, _: Principal = Depends(current_principal),
                      session: AsyncSession = Depends(get_session)):
    return await request.app.state.covariates.soil(session, market)


@router.get("/commodities/{commodity}/production")  # RC-038: area, production and yield (DES)
async def commodity_production(request: Request, commodity: str, state: str | None = Query(None, max_length=60),
                               market: str | None = Query(None, max_length=60),
                               _: Principal = Depends(current_principal), session: AsyncSession = Depends(get_session)):
    return await request.app.state.covariates.production(session, commodity, state, market)


@router.get("/commodities")  # API-09-002
async def commodities(request: Request, _: Principal = Depends(current_principal),
                      session: AsyncSession = Depends(get_session)):
    return {"items": await svc(request).commodities(session)}


@router.get("/prices/latest")  # API-09-003
async def latest(request: Request, commodity: str, market: str | None = None, lat: float | None = Lat,
                 lon: float | None = Lon, _: Principal = Depends(current_principal),
                 session: AsyncSession = Depends(get_session)):
    return await svc(request).latest(session, commodity, market, lat, lon)


@router.get("/prices/history")  # API-09-004
async def history(request: Request, commodity: str, market: str,
                  granularity: Literal["daily", "weekly", "monthly"] = "daily",
                  date_from: date | None = Query(None, alias="from"), date_to: date | None = Query(None, alias="to"),
                  _: Principal = Depends(current_principal), session: AsyncSession = Depends(get_session)):
    to = date_to or today_ist()
    frm = date_from or to - timedelta(days={"daily": 90, "weekly": 365, "monthly": 3 * 365}[granularity])
    return await svc(request).history(session, commodity, market, frm, to, granularity)


@router.get("/prices/compare")  # API-09-005
async def compare(request: Request, commodity: str, sort: Literal["price", "distance"] = "price",
                  lat: float | None = Lat, lon: float | None = Lon, _: Principal = Depends(current_principal),
                  session: AsyncSession = Depends(get_session)):
    return await svc(request).compare(session, commodity, sort, lat, lon)


@router.get("/forecasts")  # API-09-006
async def forecasts(request: Request, series_id: str = Query(max_length=80),
                    granularity: Literal["weekly", "monthly"] = "weekly", _: Principal = Depends(current_principal),
                    session: AsyncSession = Depends(get_session)):
    return await svc(request).forecast(session, series_id, granularity)


class AlertIn(BaseModel):
    commodity: str = Field(max_length=30)
    market: str = Field(max_length=40)
    direction: Literal["above", "below"]
    threshold: float = Field(gt=0, lt=1_000_000)


class AlertPatch(BaseModel):
    direction: Literal["above", "below"] | None = None
    threshold: float | None = Field(None, gt=0, lt=1_000_000)
    renew: bool = False


@router.get("/alerts")  # API-09-007
async def list_alerts(request: Request, p: Principal = Depends(require_roles("farmer")),
                      session: AsyncSession = Depends(get_session)):
    return {"items": await svc(request).list_alerts(session, p.user_id)}


@router.post("/alerts", status_code=201)  # API-09-008
async def create_alert(body: AlertIn, request: Request, p: Principal = Depends(require_roles("farmer")),
                       session: AsyncSession = Depends(get_session)):
    return await run_tx(session, lambda: svc(request).create_alert(
        session, p.user_id, body.commodity, body.market, body.direction, body.threshold))


@router.patch("/alerts/{alert_id}")  # API-09-009
async def patch_alert(alert_id: str, body: AlertPatch, request: Request,
                      p: Principal = Depends(require_roles("farmer")), session: AsyncSession = Depends(get_session)):
    return await run_tx(session, lambda: svc(request).update_alert(
        session, p.user_id, alert_id, body.model_dump(exclude_none=True)))


@router.delete("/alerts/{alert_id}", status_code=204)  # API-09-010
async def delete_alert(alert_id: str, request: Request, p: Principal = Depends(require_roles("farmer")),
                       session: AsyncSession = Depends(get_session)):
    await run_tx(session, lambda: svc(request).delete_alert(session, p.user_id, alert_id))
    return Response(status_code=204)


@router.get("/admin/ingestion/runs")  # API-09-011
async def runs(request: Request, limit: int = Query(50, ge=1, le=200), _: Principal = Depends(require_roles("admin")),
               session: AsyncSession = Depends(get_session)):
    return {"items": await svc(request).runs(session, limit)}


class ReplayIn(BaseModel):
    kind: Literal["backfill", "replay"] = "replay"
    date_from: date = Field(alias="from")
    date_to: date = Field(alias="to")
    source: Literal["raw", "api"] = "raw"


@router.post("/admin/ingestion/replays", status_code=202)  # API-09-012
async def replay(body: ReplayIn, request: Request, p: Principal = Depends(require_roles("admin")),
                 session: AsyncSession = Depends(get_session)):
    if body.date_to < body.date_from or body.date_to > today_ist() or (body.date_to - body.date_from).days > 366 * 8:
        raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "to", "reason": "INVALID_RANGE"}])
    if await svc(request).running(session):
        raise AgnError("PLT_CONFLICT", "An ingestion run is in progress. Try again when it finishes.")
    app = request.app
    if body.source == "api":
        source = app.state.source_factory()
        if source is None:
            raise AgnError("PLT_DEPENDENCY_UNAVAILABLE", "The market data source is not configured.")
    else:
        source = RawPayloadSource(app.state.sessionmaker, body.date_from, body.date_to)
    ingestor = Ingestor(app.state.sessionmaker)
    run_id = await ingestor.start_run(body.kind.upper(), source.name, body.date_from, body.date_to, p.user_id)
    task = start_detached(ingestor.execute(run_id, source, body.date_from, body.date_to))  # outlives the request
    app.state.tasks.add(task)
    task.add_done_callback(app.state.tasks.discard)
    return {"run_id": str(run_id), "status": "running"}


@router.get("/admin/ingestion/quarantine")  # API-09-013
async def quarantine(request: Request, run_id: str | None = None, limit: int = Query(100, ge=1, le=500),
                     _: Principal = Depends(require_roles("admin")), session: AsyncSession = Depends(get_session)):
    return {"items": await svc(request).quarantine(session, run_id, limit)}
