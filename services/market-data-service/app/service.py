"""market-data-service read side, alerts and admin views (API-09-001 … 013)."""
import gzip
import json
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from agn_common.errors import AgnError
from agn_common.ids import uuid7
from agn_common.logging import get_logger
from agn_common.outbox import add_event
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.ingest import DAILY_VALUE, NAMES, SERVICE, today_ist
from app.settings import MarketSettings
from app.source import SourcePage, normalise

log = get_logger(__name__)
UNIT = "INR/quintal"
ATTRIBUTION = "Source: AGMARKNET via data.gov.in (GODL-India) and India Data Portal (ODC-By)."
MODEL_NAMES = {"seasonal_naive": "repeating last year's pattern", "arima": "ARIMA", "sarima": "seasonal ARIMA",
               "sarimax": "SARIMAX with yearly seasonality", "holt_winters": "Holt-Winters smoothing",
               "lightgbm": "LightGBM", "xgboost": "XGBoost", "chronos_bolt": "Chronos-Bolt",
               "croston": "Croston", "sba": "Syntetos-Boylan", "tsb": "TSB"}


def iso(dt: datetime | None) -> str | None:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z") if dt else None


def pct(new: float | None, old: float | None) -> float | None:
    return round((new - old) / old * 100, 2) if new is not None and old else None


class MarketService:
    def __init__(self, settings: MarketSettings, redis) -> None:
        self.s, self.redis = settings, redis

    # ------------------------------------------------------------------ catalogue lookups
    async def commodity(self, session: AsyncSession, ref: str) -> Any:
        row = (await session.execute(text(
            "SELECT id, crop_code, name FROM commodities WHERE crop_code = :r OR CAST(id AS text) = :r"),
            {"r": ref.lower()})).first()
        if row is None:
            raise AgnError("PLT_VALIDATION_FAILED", "Choose a commodity from the list.",
                           details=[{"field": "commodity", "reason": "NOT_IN_CATALOGUE"}])
        return row

    async def market(self, session: AsyncSession, ref: str) -> Any:
        row = (await session.execute(text(
            "SELECT id, code, name, district_code FROM markets WHERE code = :r OR CAST(id AS text) = :r"),
            {"r": ref})).first()
        if row is None:
            raise AgnError("PLT_VALIDATION_FAILED", "Choose a market from the list.",
                           details=[{"field": "market", "reason": "NOT_IN_CATALOGUE"}])
        return row

    async def markets(self, session: AsyncSession, lat: float | None, lon: float | None,
                      commodity: str | None) -> list[dict[str, Any]]:
        """API-09-001; with lat/lon ordered by distance (Q-MKT-005)."""
        params: dict[str, Any] = {"lat": lat, "lon": lon}
        cond = ""
        if commodity:
            params["c"] = (await self.commodity(session, commodity)).id
            cond = "AND EXISTS (SELECT 1 FROM series s WHERE s.market_id = m.id AND s.commodity_id = :c)"
        dist = ("ST_Distance(m.location, ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography) / 1000"
                if lat is not None and lon is not None else "NULL")
        rows = await session.execute(text(
            f"SELECT m.id, m.code, m.name, m.district_code, ST_Y(m.location::geometry) AS lat, "
            f"ST_X(m.location::geometry) AS lon, m.completeness, {dist} AS km, "
            "(SELECT array_agg(DISTINCT c.crop_code) FROM series s JOIN commodities c ON c.id = s.commodity_id "
            " WHERE s.market_id = m.id) AS crops "
            f"FROM markets m WHERE m.in_scope {cond} ORDER BY km NULLS LAST, m.code"), params)
        return [{"market_id": r.id, "code": r.code, "name": r.name, "district_code": r.district_code,
                 "location": {"lat": r.lat, "lon": r.lon}, "distance_km": round(r.km, 1) if r.km is not None else None,
                 "commodities": sorted(r.crops or []), "completeness": float(r.completeness) if r.completeness else None,
                 "provisional": r.completeness is None} for r in rows]

    async def commodities(self, session: AsyncSession) -> list[dict[str, Any]]:
        rows = await session.execute(text("SELECT id, crop_code, name FROM commodities ORDER BY crop_code"))
        return [{"commodity_id": r.id, "crop_code": r.crop_code, "agmarknet_name": r.name, "unit": UNIT} for r in rows]

    # ------------------------------------------------------------------ latest (FR-MKT-005, 014)
    async def latest(self, session: AsyncSession, commodity_ref: str, market_ref: str | None, lat: float | None,
                     lon: float | None, limit: int = 3) -> dict[str, Any]:
        c = await self.commodity(session, commodity_ref)
        if market_ref:
            market_ids = [(await self.market(session, market_ref)).id]
        elif lat is not None and lon is not None:
            market_ids = [m["market_id"] for m in await self.markets(session, lat, lon, c.crop_code)][:limit]
        else:
            raise AgnError("PLT_VALIDATION_FAILED", "Choose a market or share your location.",
                           details=[{"field": "market", "reason": "MARKET_OR_LOCATION_REQUIRED"}])
        items = [await self.latest_for(session, c, mid) for mid in market_ids]
        return {"items": [i for i in items if i], "unit": UNIT, "attribution": ATTRIBUTION}

    async def latest_for(self, session: AsyncSession, c, market_id: int) -> dict[str, Any] | None:
        m = (await session.execute(text("SELECT id, code, name FROM markets WHERE id = :m"), {"m": market_id})).one()
        s = (await session.execute(text(
            "SELECT id, last_date, is_stale FROM series WHERE commodity_id = :c AND market_id = :m AND measure = 'MODAL'"),
            {"c": c.id, "m": market_id})).first()
        rows = (await session.execute(text(  # Q-MKT-002
            f"SELECT trade_date, {DAILY_VALUE} AS modal, min(min_price) AS mn, max(max_price) AS mx, "
            "sum(arrivals_tonnes) AS ar FROM price_observations WHERE commodity_id = :c AND market_id = :m "
            "AND trade_date >= CAST(:since AS date) GROUP BY trade_date ORDER BY trade_date DESC LIMIT 10"),
            {"c": c.id, "m": market_id, "since": today_ist() - timedelta(days=21)})).all()
        if not rows:
            if s is None or s.last_date is None:
                return {"series_id": s.id if s else None, "market": {"code": m.code, "name": m.name},
                        "crop_code": c.crop_code, "trade_date": None, "stale": True, "last_date": None}
            rows = (await session.execute(text(
                f"SELECT trade_date, {DAILY_VALUE} AS modal, min(min_price) AS mn, max(max_price) AS mx, "
                "sum(arrivals_tonnes) AS ar FROM price_observations WHERE commodity_id = :c AND market_id = :m "
                "GROUP BY trade_date ORDER BY trade_date DESC LIMIT 10"), {"c": c.id, "m": market_id})).all()
        cur = rows[0]
        prev_day = rows[1] if len(rows) > 1 else None
        week_ago = next((r for r in rows if r.trade_date <= cur.trade_date - timedelta(days=7)), None)
        modal = float(cur.modal)
        return {
            "series_id": s.id if s else None, "market": {"code": m.code, "name": m.name}, "crop_code": c.crop_code,
            "trade_date": cur.trade_date.isoformat(), "modal": modal, "min": float(cur.mn), "max": float(cur.mx),
            "arrivals_t": float(cur.ar) if cur.ar is not None else None, "unit": UNIT,
            "change_day_pct": pct(modal, float(prev_day.modal) if prev_day else None),
            "change_week_pct": pct(modal, float(week_ago.modal) if week_ago else None),
            "stale": bool(s.is_stale) if s else False,
            "last_date": s.last_date.isoformat() if s and s.last_date else cur.trade_date.isoformat(),
        }

    # ------------------------------------------------------------------ history (FR-MKT-006, Q-MKT-003)
    async def history(self, session: AsyncSession, commodity_ref: str, market_ref: str, date_from: date,
                      date_to: date, granularity: str) -> dict[str, Any]:
        if date_to < date_from or (date_to - date_from).days > 366 * 10:
            raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "from", "reason": "INVALID_RANGE"}])
        c, m = await self.commodity(session, commodity_ref), await self.market(session, market_ref)
        trunc = {"daily": "day", "weekly": "week", "monthly": "month"}[granularity]
        rows = await session.execute(text(
            f"WITH d AS (SELECT trade_date, {DAILY_VALUE} AS modal, sum(arrivals_tonnes) AS ar, "
            "count(arrivals_tonnes) AS n_ar FROM price_observations WHERE commodity_id = :c AND market_id = :m "
            "AND trade_date BETWEEN :f AND :t GROUP BY trade_date) "
            f"SELECT date_trunc('{trunc}', trade_date)::date AS period, "
            "round(sum(modal * coalesce(ar, 1)) / sum(coalesce(ar, 1)), 2) AS modal, "
            "CASE WHEN sum(n_ar) > 0 THEN sum(ar) END AS arrivals, count(*) AS trading_days "
            "FROM d GROUP BY 1 ORDER BY 1"), {"c": c.id, "m": m.id, "f": date_from, "t": date_to})
        return {"series_id": f"{c.crop_code}:{m.code}:modal", "granularity": granularity, "unit": UNIT,
                "points": [{"period": r.period.isoformat(), "modal": float(r.modal),
                            "arrivals_t": float(r.arrivals) if r.arrivals is not None else None,
                            "trading_days": r.trading_days} for r in rows],
                "attribution": ATTRIBUTION}

    # ------------------------------------------------------------------ compare (FR-MKT-007, Q-MKT-004/005)
    async def compare(self, session: AsyncSession, commodity_ref: str, sort: str, lat: float | None,
                      lon: float | None) -> dict[str, Any]:
        c = await self.commodity(session, commodity_ref)
        if sort == "distance" and (lat is None or lon is None):
            raise AgnError("PLT_VALIDATION_FAILED", "Share your location to sort by distance.",
                           details=[{"field": "lat", "reason": "REQUIRED_FOR_DISTANCE"}])
        markets = await self.markets(session, lat, lon, c.crop_code)
        items = []
        for m in markets:
            latest = await self.latest_for(session, c, m["market_id"])
            if latest and latest.get("trade_date"):
                items.append({**latest, "distance_km": m["distance_km"]})
        key = (lambda i: (i["distance_km"] is None, i["distance_km"])) if sort == "distance" else \
            (lambda i: -i["modal"])
        return {"crop_code": c.crop_code, "sort": sort, "items": sorted(items, key=key), "unit": UNIT,
                "attribution": ATTRIBUTION}

    # ------------------------------------------------------------------ forecasts (FR-MKT-009, 011, 012)
    async def forecast(self, session: AsyncSession, series_id: str, granularity: str, lang: str = "en") -> dict:
        key = f"agn:market:forecast:{series_id}:{granularity}"
        try:
            if cached := await self.redis.get(key):
                return json.loads(cached)
        except Exception:
            pass
        row = (await session.execute(text(  # Q-MKT-010
            "SELECT model, model_version, trained_at, mase, baseline, horizon FROM forecasts_read "
            "WHERE series_id = :s AND granularity = CAST(:g AS granularity)"),
            {"s": series_id, "g": granularity.upper()})).first()
        if row is None:
            raise AgnError("PLT_NOT_FOUND", "No forecast is available for this market yet.")
        outdated = row.trained_at < datetime.now(UTC) - timedelta(days=self.s.forecast_outdated_days)
        out = {"series_id": series_id, "granularity": granularity, "model": row.model,
               "model_version": row.model_version, "trained_at": iso(row.trained_at), "mase": round(row.mase, 3),
               "baseline": row.baseline, "outdated": outdated, "unit": UNIT if series_id.endswith(":modal") else "tonnes",
               "horizon": row.horizon, "explanation": explain(row.model, row.mase, row.baseline, row.trained_at,
                                                              granularity, outdated)}
        try:
            await self.redis.set(key, json.dumps(out), ex=3600)
        except Exception:
            pass
        return out

    async def on_forecast_published(self, session: AsyncSession, envelope: dict[str, Any]) -> None:
        d = envelope["data"]
        exists = (await session.execute(text("SELECT 1 FROM series WHERE id = :s"), {"s": d["series_id"]})).first()
        if not exists:  # demand series live only in forecasting-service
            return
        await session.execute(text(
            "INSERT INTO forecasts_read (series_id, granularity, model, model_version, trained_at, mase, baseline, "
            "horizon, source_event_id) VALUES (:s, CAST(:g AS granularity), :m, :v, :t, :mase, :b, CAST(:h AS jsonb), :e) "
            "ON CONFLICT (series_id, granularity) DO UPDATE SET model = EXCLUDED.model, model_version = "
            "EXCLUDED.model_version, trained_at = EXCLUDED.trained_at, mase = EXCLUDED.mase, baseline = EXCLUDED.baseline, "
            "horizon = EXCLUDED.horizon, source_event_id = EXCLUDED.source_event_id, updated_at = now() "
            "WHERE forecasts_read.trained_at <= EXCLUDED.trained_at"),
            {"s": d["series_id"], "g": d["granularity"].upper(), "m": d["model"], "v": d["model_version"],
             "t": datetime.fromisoformat(d["trained_at"].replace("Z", "+00:00")), "mase": d["mase"],
             "b": d["baseline"], "h": json.dumps(d["horizon"]), "e": uuid.UUID(envelope["id"])})
        try:
            await self.redis.delete(f"agn:market:forecast:{d['series_id']}:{d['granularity'].lower()}")
        except Exception:
            pass

    # ------------------------------------------------------------------ alerts (FR-MKT-008, BR-MKT-004)
    async def list_alerts(self, session: AsyncSession, user_id: str) -> list[dict[str, Any]]:
        rows = await session.execute(text(
            "SELECT a.*, s.commodity_id, m.code AS market_code, c.crop_code FROM alerts a JOIN series s ON s.id = a.series_id "
            "JOIN markets m ON m.id = s.market_id JOIN commodities c ON c.id = s.commodity_id "
            "WHERE a.user_id = :u AND a.status <> 'DELETED' ORDER BY a.created_at DESC"), {"u": uuid.UUID(user_id)})
        return [alert_json(r) for r in rows]

    async def create_alert(self, session: AsyncSession, user_id: str, commodity_ref: str, market_ref: str,
                           direction: str, threshold: float) -> dict[str, Any]:
        c, m = await self.commodity(session, commodity_ref), await self.market(session, market_ref)
        series_id = (await session.execute(text(
            "SELECT id FROM series WHERE commodity_id = :c AND market_id = :m AND measure = 'MODAL'"),
            {"c": c.id, "m": m.id})).scalar()
        if series_id is None:
            raise AgnError("PLT_VALIDATION_FAILED", "Prices for this crop are not tracked at this market.",
                           details=[{"field": "market", "reason": "NO_SERIES"}])
        uid = uuid.UUID(user_id)
        await session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:u))"), {"u": user_id})  # serialise per user
        armed = (await session.execute(text(
            "SELECT count(*) FROM alerts WHERE user_id = :u AND status IN ('ARMED', 'TRIGGERED') AND expires_at > now()"),
            {"u": uid})).scalar()
        if armed >= self.s.alert_max_per_user:
            raise AgnError("MKT_ALERT_LIMIT", f"You can keep up to {self.s.alert_max_per_user} price alerts. "
                           "Delete one to add another.", http_status=409, rule="BR-MKT-004")
        alert_id = uuid7()
        await session.execute(text(
            "INSERT INTO alerts (id, user_id, series_id, direction, threshold, expires_at) "
            "VALUES (:id, :u, :s, CAST(:d AS alert_direction), :t, now() + make_interval(days => :days))"),
            {"id": alert_id, "u": uid, "s": series_id, "d": direction.upper(), "t": threshold,
             "days": self.s.alert_expiry_days})
        return await self._alert(session, alert_id)

    async def _alert(self, session: AsyncSession, alert_id: uuid.UUID) -> dict[str, Any]:
        r = (await session.execute(text(
            "SELECT a.*, m.code AS market_code, c.crop_code FROM alerts a JOIN series s ON s.id = a.series_id "
            "JOIN markets m ON m.id = s.market_id JOIN commodities c ON c.id = s.commodity_id WHERE a.id = :i"),
            {"i": alert_id})).one()
        return alert_json(r)

    async def update_alert(self, session: AsyncSession, user_id: str, alert_id: str, changes: dict[str, Any]) -> dict:
        aid = uuid.UUID(alert_id)
        row = (await session.execute(text("SELECT user_id, status FROM alerts WHERE id = :i FOR UPDATE"),
                                     {"i": aid})).first()
        if row is None or str(row.user_id) != user_id or row.status == "DELETED":
            raise AgnError("PLT_NOT_FOUND")
        sets = ["status = 'ARMED'", "triggered_at = NULL"]  # an edit or renewal re-arms the alert
        params: dict[str, Any] = {"i": aid}
        if "threshold" in changes:
            sets.append("threshold = :t")
            params["t"] = changes["threshold"]
        if "direction" in changes:
            sets.append("direction = CAST(:d AS alert_direction)")
            params["d"] = changes["direction"].upper()
        if changes.get("renew") or row.status == "EXPIRED":
            sets.append("expires_at = now() + make_interval(days => :days)")
            params["days"] = self.s.alert_expiry_days
        await session.execute(text(f"UPDATE alerts SET {', '.join(sets)}, updated_at = now() WHERE id = :i"), params)
        return await self._alert(session, aid)

    async def delete_alert(self, session: AsyncSession, user_id: str, alert_id: str) -> None:
        res = await session.execute(text("UPDATE alerts SET status = 'DELETED' WHERE id = :i AND user_id = :u "
                                         "AND status <> 'DELETED'"), {"i": uuid.UUID(alert_id), "u": uuid.UUID(user_id)})
        if res.rowcount == 0:
            raise AgnError("PLT_NOT_FOUND")

    async def on_price_ingested(self, session: AsyncSession, envelope: dict[str, Any]) -> int:
        """Worker for market.price.ingested.v1: latest-price cache, alert crossings (Q-MKT-006/007), expiry."""
        d = envelope["data"]
        series_id, latest = d["series_id"], d["latest"]
        price = Decimal(str(latest["modal"]))
        crop, market_code, _ = series_id.split(":")
        try:
            await self.redis.hset(f"agn:market:latest:{crop}:{market_code}", mapping={
                k: ("" if v is None else str(v)) for k, v in latest.items()})
            await self.redis.expire(f"agn:market:latest:{crop}:{market_code}", 26 * 3600)
        except Exception:
            pass
        await session.execute(text("UPDATE alerts SET status = 'EXPIRED' WHERE series_id = :s "
                                   "AND status IN ('ARMED', 'TRIGGERED') AND expires_at <= now()"), {"s": series_id})
        triggered = (await session.execute(text(  # Q-MKT-006
            "UPDATE alerts SET status = 'TRIGGERED', triggered_at = now(), last_price = :p, updated_at = now() "
            "WHERE series_id = :s AND status = 'ARMED' AND expires_at > now() "
            "AND ((direction = 'ABOVE' AND :p >= threshold) OR (direction = 'BELOW' AND :p <= threshold)) "
            "RETURNING id, user_id, direction, threshold"), {"s": series_id, "p": price})).all()
        for a in triggered:
            await add_event(session, "market.alert.triggered.v1", SERVICE, str(a.user_id), {
                "alert_id": str(a.id), "user_id": str(a.user_id), "series_id": series_id,
                "direction": a.direction.lower(), "threshold": float(a.threshold), "price": float(price),
                "trade_date": latest["trade_date"]})
        h = self.s.alert_hysteresis
        await session.execute(text(  # Q-MKT-007: re-arm after moving back past the threshold by 2%
            "UPDATE alerts SET status = 'ARMED', last_price = :p, updated_at = now() WHERE series_id = :s "
            "AND status = 'TRIGGERED' AND ((direction = 'ABOVE' AND :p < threshold * (1 - CAST(:h AS numeric))) "
            "OR (direction = 'BELOW' AND :p > threshold * (1 + CAST(:h AS numeric))))"), {"s": series_id, "p": price, "h": h})
        await session.execute(text("UPDATE alerts SET last_price = :p WHERE series_id = :s AND status = 'TRIGGERED'"),
                              {"s": series_id, "p": price})
        return len(triggered)

    # ------------------------------------------------------------------ admin (FR-MKT-001, 003, 015)
    async def runs(self, session: AsyncSession, limit: int) -> list[dict[str, Any]]:
        rows = await session.execute(text("SELECT * FROM ingestion_runs ORDER BY created_at DESC LIMIT :n"), {"n": limit})
        return [{"run_id": str(r.id), "kind": r.kind.lower(), "source": r.source.lower(), "status": r.status.lower(),
                 "range_from": r.range_from.isoformat(), "range_to": r.range_to.isoformat(), "records_in": r.records_in,
                 "upserted": r.upserted, "unchanged": r.unchanged, "quarantined": r.quarantined,
                 "started_at": iso(r.started_at), "finished_at": iso(r.finished_at),
                 "duration_s": (r.finished_at - r.started_at).total_seconds() if r.finished_at and r.started_at else None,
                 "error": r.error} for r in rows]

    async def quarantine(self, session: AsyncSession, run_id: str | None, limit: int) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"n": limit}
        cond = "resolved_at IS NULL"
        if run_id:
            cond += " AND run_id = :r"
            params["r"] = uuid.UUID(run_id)
        rows = await session.execute(text(  # Q-MKT-009
            f"SELECT id, run_id, failed_check, raw, created_at FROM quarantine WHERE {cond} ORDER BY created_at LIMIT :n"),
            params)
        return [{"id": str(r.id), "run_id": str(r.run_id), "failed_check": r.failed_check, "raw": r.raw,
                 "created_at": iso(r.created_at)} for r in rows]

    async def running(self, session: AsyncSession) -> bool:
        return bool((await session.execute(text(
            "SELECT 1 FROM ingestion_runs WHERE status = 'RUNNING' AND started_at > now() - interval '2 hours'"))).first())


class RawPayloadSource:
    """Replay a date range from archived responses (FR-MKT-015): no source call needed."""

    name = "API"

    def __init__(self, maker, range_from: date, range_to: date) -> None:
        self.maker, self.range_from, self.range_to = maker, range_from, range_to
        self._records: list[dict[str, Any]] | None = None

    async def _load(self) -> list[dict[str, Any]]:
        if self._records is None:
            recs: list[dict[str, Any]] = []
            async with self.maker() as s:
                rows = await s.execute(text("SELECT response_gz FROM raw_payloads ORDER BY fetched_at"))
                for (gz,) in rows:
                    try:
                        body = json.loads(gzip.decompress(gz))
                    except ValueError:
                        continue  # archive CSVs are replayed through ArchiveCsvSource
                    items = body.get("records", body) if isinstance(body, dict) else body
                    recs.extend(normalise(r) for r in items if isinstance(r, dict))
            latest: dict[tuple, dict[str, Any]] = {}  # newest archived value per natural key (BR-MKT-002)
            for r in recs:
                if r["trade_date"] and self.range_from <= r["trade_date"] <= self.range_to:
                    latest[(r["trade_date"], r["state"], r["market"], r["commodity"], r["variety"], r["grade"])] = r
            self._records = list(latest.values())
        return self._records

    async def fetch(self, *, state: str, commodity: str, day: date | None) -> list[SourcePage]:
        recs = [r for r in await self._load() if r["state"] == state and r["commodity"] == commodity
                and (day is None or r["trade_date"] == day)]
        return [SourcePage(request={"replay": True, "state": state, "commodity": commodity, "day": str(day)},
                           raw=json.dumps([r["raw"] for r in recs], default=str).encode(), records=recs)] if recs else []


def explain(model: str, mase: float, baseline: bool, trained_at: datetime, granularity: str, outdated: bool) -> str:
    """FR-MKT-012: plain-language explanation shown with every forecast."""
    unit = "weeks" if granularity == "weekly" else "months"
    when = trained_at.astimezone(UTC).strftime("%d %b %Y")
    if baseline:
        text_ = (f"No model beat simply repeating last year's pattern in testing, so this forecast follows last "
                 f"year's prices for the same {unit[:-1]}. Updated {when}.")
    else:
        better = max(0, round((1 - mase) * 100))
        text_ = (f"Forecast by {MODEL_NAMES.get(model, model)}, trained on {when}. In tests on past data its errors "
                 f"were about {better}% smaller than repeating last year's pattern. The shaded bands show where the "
                 f"price is likely to fall: 80% and 95% of the time.")
    if outdated:
        text_ += " This forecast is more than 14 days old; treat it with caution."
    return text_


def alert_json(r) -> dict[str, Any]:
    return {"alert_id": str(r.id), "series_id": r.series_id, "crop_code": r.crop_code, "market_code": r.market_code,
            "direction": r.direction.lower(), "threshold": float(r.threshold), "status": r.status.lower(),
            "last_price": float(r.last_price) if r.last_price is not None else None,
            "triggered_at": iso(r.triggered_at), "expires_at": iso(r.expires_at), "unit": UNIT}


__all__ = ["MarketService", "RawPayloadSource", "NAMES"]
