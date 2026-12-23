"""SVC-10 forecasting-service (AGN-DOC-17 §6–§11): series registry, training runs, per-series selection and
publication (Q-MKT-011), dealer demand signals (Q-MKT-012, Q-MKT-013) and drift-triggered retraining."""
import asyncio
import gc
import hashlib
import json
import math
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
from agn_common.errors import AgnError
from agn_common.logging import get_logger
from agn_common.outbox import add_event
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import pipeline
from app.settings import ForecastSettings

log = get_logger(__name__)
SERVICE = "forecasting-service"
RUN_LOCK = 7_310_001  # advisory lock: one active training run (API-10-002 → PLT_CONFLICT)
KIND_EVENT = {"PRICE": "price", "ARRIVAL": "arrival", "DEMAND": "demand"}
UNIT = {"PRICE": "Rs/quintal", "ARRIVAL": "tonnes", "DEMAND": "inquiries"}

# (series_id, granularity, from, to, measure) → [(period ISO date, value or None)]
SeriesFetcher = Callable[[str, str, date, date, str], Awaitable[list[tuple[str, float | None]]]]


WEATHER_MEASURES = ("rain", "temp_max", "et0", "soil_moisture")  # RC-039, market-data-service GetSeries measures


def iso(d: datetime | None) -> str | None:
    return d.astimezone(UTC).isoformat().replace("+00:00", "Z") if d else None


def last_full_week(today: date) -> date:
    """Monday of the last complete ISO week."""
    return today - timedelta(days=today.weekday() + 7)


def last_full_month(today: date) -> date:
    first = today.replace(day=1)
    return (first - timedelta(days=1)).replace(day=1)


def add_periods(start: date, n: int, granularity: str) -> date:
    if granularity == "WEEKLY":
        return start + timedelta(weeks=n)
    m = start.month - 1 + n
    return date(start.year + m // 12, m % 12 + 1, 1)


def demand_series_id(district: str, category: str) -> str:
    return f"demand:{district}:{category.lower()}"


class ForecastService:
    def __init__(self, s: ForecastSettings, maker: async_sessionmaker, fetch: SeriesFetcher) -> None:
        self.s, self.maker, self.fetch = s, maker, fetch
        self._chronos: pipeline.Chronos | None = None
        self._chronos_tried = False
        self.tasks: set[asyncio.Task] = set()

    # ------------------------------------------------------------------ registry (events)
    async def on_price_ingested(self, session: AsyncSession, envelope: dict[str, Any]) -> None:
        """A price series and its arrivals sibling become in scope (FR-MKT-009)."""
        sid = envelope["data"]["series_id"]
        crop, market, _ = sid.split(":")
        for series_id, kind in ((f"{crop}:{market}:modal", "PRICE"), (f"{crop}:{market}:arrivals", "ARRIVAL")):
            await session.execute(text(
                "INSERT INTO series_registry (series_id, kind, classification, classified_at) "
                "VALUES (:s, CAST(:k AS forecast_kind), 'REGULAR', now()) ON CONFLICT (series_id) DO NOTHING"),
                {"s": series_id, "k": kind})

    async def on_inquiry(self, session: AsyncSession, envelope: dict[str, Any]) -> None:
        """Q-MKT-012: count a dealer inquiry into weekly demand (FR-MKT-016)."""
        d = envelope["data"]
        at = datetime.fromisoformat(d["occurred_at"].replace("Z", "+00:00"))
        await session.execute(text(
            "INSERT INTO demand_signals (district_code, category, week_start, inquiry_count) "
            "VALUES (:d, CAST(:c AS dealer_category), date_trunc('week', CAST(:t AS timestamptz))::date, 1) "
            "ON CONFLICT (district_code, category, week_start) DO UPDATE SET inquiry_count = "
            "demand_signals.inquiry_count + 1, updated_at = now()"),
            {"d": d["district_code"], "c": d["category"].upper(), "t": at})
        await session.execute(text(
            "INSERT INTO series_registry (series_id, kind, classification, classified_at) "
            "VALUES (:s, 'DEMAND', 'INTERMITTENT', now()) ON CONFLICT (series_id) DO NOTHING"),
            {"s": demand_series_id(d["district_code"], d["category"].upper())})

    async def zero_share(self, session: AsyncSession, district: str, category: str) -> float:
        """Q-MKT-013."""
        return float((await session.execute(text(
            "SELECT avg((coalesce(s.inquiry_count, 0) = 0)::int) AS zero_share FROM generate_series("
            "date_trunc('week', current_date)::date - 103 * 7, date_trunc('week', current_date)::date, interval '7 days') w "
            "LEFT JOIN demand_signals s ON s.week_start = w::date AND s.district_code = :d "
            "AND s.category = CAST(:c AS dealer_category)"), {"d": district, "c": category.upper()})).scalar())

    # ------------------------------------------------------------------ runs (API-10-001, 002)
    async def start_run(self, session: AsyncSession, trigger: str, series_ids: list[str] | None = None) -> dict:
        await session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": RUN_LOCK})
        active = (await session.execute(text(
            "SELECT id FROM training_runs WHERE status IN ('CREATED', 'RUNNING') LIMIT 1"))).scalar()
        if active:
            raise AgnError("PLT_CONFLICT", "A training run is already in progress.",
                           details=[{"field": "run_id", "reason": str(active)}])
        if series_ids:
            known = {r[0] for r in await session.execute(text(
                "SELECT series_id FROM series_registry WHERE series_id = ANY(:s)"), {"s": series_ids})}
            missing = [s for s in series_ids if s not in known]
            if missing:
                raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "series_ids", "reason": "UNKNOWN",
                                                                  "value": ",".join(missing[:5])}])
        run_id = uuid.uuid4()
        await session.execute(text(
            "INSERT INTO training_runs (id, trigger) VALUES (:i, CAST(:t AS training_trigger))"),
            {"i": run_id, "t": trigger})
        return {"run_id": str(run_id), "status": "created", "trigger": trigger.lower(), "series_ids": series_ids}

    async def list_runs(self, session: AsyncSession, limit: int = 50) -> list[dict]:
        rows = await session.execute(text(
            "SELECT * FROM training_runs ORDER BY created_at DESC LIMIT :n"), {"n": limit})
        return [{"run_id": str(r.id), "trigger": r.trigger.lower(), "status": r.status.lower(),
                 "series_count": r.series_count, "started_at": iso(r.started_at), "finished_at": iso(r.finished_at),
                 "error": json.loads(r.error) if r.error else None, "created_at": iso(r.created_at)} for r in rows]

    def chronos(self) -> pipeline.Chronos | None:
        if not self._chronos_tried:
            self._chronos_tried = True
            path = Path(self.s.model_store) / "chronos-bolt-small" / "current"
            if self.s.chronos_enabled and (path / "config.json").exists():
                try:
                    self._chronos = pipeline.Chronos(str(path))
                except Exception as exc:
                    log.warning("chronos_unavailable", error=repr(exc))
        return self._chronos

    def chronos_version(self) -> str:
        try:
            m = json.loads((Path(self.s.model_store) / "chronos-bolt-small" / "current" / "MANIFEST.json").read_text())
            return f"chronos-bolt-small@{m.get('version', '1.0.0')}"
        except (OSError, ValueError):
            return "chronos-bolt-small"

    async def history(self, series_id: str, kind: str, granularity: str, today: date) -> tuple[list, list[float | None]]:
        if kind == "DEMAND":
            _, district, category = series_id.split(":")
            end = last_full_week(today)
            async with self.maker() as session:
                rows = {r.week_start: r.inquiry_count for r in await session.execute(text(
                    "SELECT week_start, inquiry_count FROM demand_signals WHERE district_code = :d "
                    "AND category = CAST(:c AS dealer_category)"), {"d": district, "c": category.upper()})}
            if not rows:
                return [], []
            periods, cur = [], min(rows)
            while cur <= end:  # inquiries are observed by AgroNova itself: a week with none is a true zero
                periods.append(cur)
                cur += timedelta(weeks=1)
            return [p.isoformat() for p in periods], [float(rows.get(p, 0)) for p in periods]
        end = last_full_week(today) if granularity == "WEEKLY" else last_full_month(today)
        start = (end - timedelta(weeks=self.s.history_weeks) if granularity == "WEEKLY"
                 else add_periods(end, -(self.s.history_weeks // 52) * 12, "MONTHLY"))
        measure = "modal" if kind == "PRICE" else "arrivals"
        points = await self.fetch(series_id, granularity.lower(), start, end + timedelta(days=6 if granularity == "WEEKLY"
                                                                                           else 27), measure)
        points = [p for p in points if date.fromisoformat(p[0]) <= end]
        return [p[0] for p in points], [p[1] for p in points]

    async def weather(self, series_id: str, gran: str, periods: list[str]) -> np.ndarray | None:
        """RC-039: rain, highest temperature, evaporation and topsoil moisture at the series' market for each period and
        the next one (n + 1 rows; NaN where missing), from market-data-service GetSeries; None when there is none."""
        if not self.s.weather_enabled or not periods:
            return None
        last = date.fromisoformat(periods[-1])
        to = add_periods(last, 1, gran) + timedelta(days=6 if gran == "WEEKLY" else 27)
        cols = []
        try:
            for measure in WEATHER_MEASURES:
                pts = dict(await self.fetch(series_id, gran.lower(), date.fromisoformat(periods[0]), to, measure))
                nxt = add_periods(last, 1, gran).isoformat()
                cols.append([np.nan if pts.get(p) is None else float(pts[p]) for p in [*periods, nxt]])
        except Exception as exc:  # weather is an enrichment: without it the series still forecasts
            log.warning("weather_unavailable", series_id=series_id, error=repr(exc)[:200])
            return None
        w = np.array(cols, float).T
        return w if np.isfinite(w).any() else None

    @staticmethod
    def input_hash(gran: str, periods: list[str], values: list[float | None], version: str, window: int) -> str:
        """Fingerprint of the latest observations (RC-039): unchanged means no valid new record since the last run."""
        body = json.dumps([gran, version, periods[-window:], [None if v is None else round(v, 4) for v in values[-window:]]])
        return hashlib.sha256(body.encode()).hexdigest()

    async def _remember(self, series_id: str, gran: str, digest: str, regime: str | None, outcome: str) -> None:
        async with self.maker() as session, session.begin():
            await session.execute(text(
                "INSERT INTO series_inputs (series_id, granularity, input_hash, regime, outcome) "
                "VALUES (:s, CAST(:g AS granularity), :h, :r, :o) ON CONFLICT (series_id, granularity) DO UPDATE SET "
                "input_hash = EXCLUDED.input_hash, regime = EXCLUDED.regime, outcome = EXCLUDED.outcome, updated_at = now()"),
                {"s": series_id, "g": gran, "h": digest, "r": regime, "o": outcome})

    async def _unchanged(self, series_id: str, gran: str, digest: str) -> bool:
        async with self.maker() as session:
            return bool((await session.execute(text(
                "SELECT 1 FROM series_inputs i WHERE i.series_id = :s AND i.granularity = CAST(:g AS granularity) "
                "AND i.input_hash = :h AND (i.outcome <> 'published' OR EXISTS (SELECT 1 FROM forecasts f WHERE "
                "f.series_id = i.series_id AND f.granularity = i.granularity AND f.is_current))"),
                {"s": series_id, "g": gran, "h": digest})).scalar())

    async def execute_run(self, run_id: str, series_ids: list[str] | None = None, today: date | None = None,
                          incremental: bool = False) -> str:
        """FR-MKT-009 … 013: every in-scope series and granularity is backtested, selected and published. An
        incremental run (RC-039) recomputes only series whose latest observations changed since their last run."""
        today = today or datetime.now(UTC).date()
        rid = uuid.UUID(run_id)
        async with self.maker() as session, session.begin():
            await session.execute(text(
                "UPDATE training_runs SET status = 'RUNNING', started_at = now() WHERE id = :i"), {"i": rid})
            q = "SELECT series_id, kind FROM series_registry"
            rows = list(await session.execute(text(q + (" WHERE series_id = ANY(:s)" if series_ids else "")
                                                   + " ORDER BY series_id"), {"s": series_ids} if series_ids else {}))
        work = []
        for r in rows:
            work.append((r.series_id, r.kind, "WEEKLY"))
            if r.kind == "PRICE" and self.s.monthly_prices:
                work.append((r.series_id, r.kind, "MONTHLY"))
        chronos = None
        published, skipped, failed, unchanged = 0, [], [], 0
        for series_id, kind, gran in work:
            digest = None
            try:
                periods, values = await self.history(series_id, kind, gran, today)
                digest = self.input_hash(gran, periods, values, self.s.pipeline_version, self.s.input_hash_window)
                if incremental and await self._unchanged(series_id, gran, digest):
                    unchanged += 1
                    continue
                if chronos is None and kind != "DEMAND":
                    chronos = await asyncio.to_thread(self.chronos)
                weather = await self.weather(series_id, gran, periods) if kind == "PRICE" else None
                result = await asyncio.to_thread(pipeline.run_series, values, kind, gran,
                                                 chronos if kind != "DEMAND" else None, None, weather)
                await self.publish(rid, series_id, kind, gran, periods, values, result)
                await self._remember(series_id, gran, digest, result.report.get("regime"), "published")
                published += 1
            except ValueError as exc:
                reason = str(exc)
                if reason.startswith(("INSUFFICIENT_HISTORY", "STALE")):  # BR-MKT-003: no forecast, said plainly
                    skipped.append({"series_id": series_id, "granularity": gran.lower(), "reason": reason[:200]})
                    async with self.maker() as session, session.begin():  # a forecast from earlier data is not kept
                        await session.execute(text(
                            "UPDATE forecasts SET is_current = false WHERE series_id = :s "
                            "AND granularity = CAST(:g AS granularity) AND is_current"), {"s": series_id, "g": gran})
                    if digest:
                        await self._remember(series_id, gran, digest, reason.split(":")[0], "skipped")
                else:
                    failed.append({"series_id": series_id, "granularity": gran.lower(), "reason": reason[:200]})
            except Exception as exc:
                log.warning("series_failed", series_id=series_id, granularity=gran, error=repr(exc))
                failed.append({"series_id": series_id, "granularity": gran.lower(), "reason": repr(exc)[:200]})
        if self._chronos is not None:  # RC-039: model weights are not kept between runs
            self._chronos, self._chronos_tried = None, False
            gc.collect()
        status = "FAILED" if failed and not published else ("PARTIAL" if failed else "SUCCEEDED")
        notes = ({"published": published, "skipped": skipped, "failed": failed, "unchanged": unchanged}
                 if skipped or failed or unchanged else None)
        async with self.maker() as session, session.begin():
            await session.execute(text(
                "UPDATE training_runs SET status = CAST(:st AS training_run), finished_at = now(), series_count = :n, "
                "error = :e WHERE id = :i"),
                {"st": status, "n": published, "e": json.dumps(notes) if notes else None, "i": rid})
        self.log_mlflow(run_id, today, published, skipped, failed)
        log.info("training_run_done", run_id=run_id, status=status, published=published, skipped=len(skipped),
                 failed=len(failed), unchanged=unchanged)
        return status

    async def publish(self, run_id: uuid.UUID, series_id: str, kind: str, gran: str, periods: list[str],
                      values: list[float | None], r: pipeline.Result) -> None:
        last = date.fromisoformat(periods[-1])
        horizon = [{"step": i + 1, "period": add_periods(last, i + 1, gran).isoformat(),
                    "mean": round(float(r.point[i]), 2),
                    **{k: round(float(v[i]), 2) for k, v in r.bands.items()}} for i in range(len(r.point))]
        version = self.chronos_version() if r.model == "chronos" else f"forecast-pipeline@{self.s.pipeline_version}"
        mlflow_run = f"run-{run_id.hex[:12]}"
        trained_at = datetime.now(UTC)
        report = {**r.report, "mape": None if r.mape is None else round(r.mape, 4),
                  "explanation": pipeline.explain(series_id, r.model, r.mase, r.baseline, trained_at.strftime("%d %b %Y"),
                                                  horizon, UNIT[kind], "weeks" if gran == "WEEKLY" else "months")}
        async with self.maker() as session, session.begin():
            await session.execute(text(
                "UPDATE series_registry SET classification = CAST(:c AS series_class), history_weeks = :h, "
                "classified_at = now() WHERE series_id = :s"),
                {"c": "INTERMITTENT" if r.report["intermittent"] else "REGULAR", "s": series_id,
                 "h": r.report["training"]["periods"] if gran == "WEEKLY" else r.report["training"]["periods"] * 52 // 12})
            for b in r.backtests:  # every model's backtest is recorded (FR-MKT-010)
                await session.execute(text(
                    "INSERT INTO backtests (id, run_id, series_id, granularity, model, folds, mase, mape, coverage80, error) "
                    "VALUES (:i, :r, :s, CAST(:g AS granularity), :m, :f, :mase, :mape, :cov, :e)"),
                    {"i": uuid.uuid4(), "r": run_id, "s": series_id, "g": gran, "m": b.model, "f": b.folds,
                     "mase": None if math.isinf(b.mase) else b.mase, "mape": b.mape,
                     "cov": b.coverage80 if b.model == r.model else None, "e": b.error})
            sel = uuid.uuid4()
            await session.execute(text(
                "INSERT INTO model_selections (id, run_id, series_id, granularity, chosen_model, mase, baseline, report) "
                "VALUES (:i, :r, :s, CAST(:g AS granularity), :m, :mase, :b, CAST(:rep AS jsonb))"),
                {"i": sel, "r": run_id, "s": series_id, "g": gran, "m": r.model, "mase": r.mase, "b": r.baseline,
                 "rep": json.dumps(report)})
            # Q-MKT-011: new current forecast, previous one superseded, in one transaction
            await session.execute(text(
                "UPDATE forecasts SET is_current = false WHERE series_id = :s AND granularity = CAST(:g AS granularity) "
                "AND is_current"), {"s": series_id, "g": gran})
            await session.execute(text(
                "INSERT INTO forecasts (id, series_id, granularity, selection_id, status, model_version, mlflow_run_id, "
                "horizon, is_current, published_at) VALUES (:i, :s, CAST(:g AS granularity), :sel, CAST(:st AS forecast), "
                ":v, :ml, CAST(:h AS jsonb), true, :t)"),
                {"i": uuid.uuid4(), "s": series_id, "g": gran, "sel": sel, "st": "BASELINE" if r.baseline else "PUBLISHED",
                 "v": version, "ml": mlflow_run, "h": json.dumps(horizon), "t": trained_at})
            await add_event(session, "forecast.forecast.published.v1", SERVICE, series_id, {
                "series_id": series_id, "kind": KIND_EVENT[kind], "granularity": gran.lower(), "model": r.model,
                "model_version": version, "trained_at": iso(trained_at), "mase": round(r.mase, 4),
                "baseline": r.baseline, "horizon": horizon})

    def log_mlflow(self, run_id: str, today: date, published: int, skipped: list, failed: list) -> None:
        if not self.s.mlflow_tracking_uri:
            return
        try:
            import mlflow
            mlflow.set_tracking_uri(self.s.mlflow_tracking_uri)
            mlflow.set_experiment("forecasting")
            with mlflow.start_run(run_name=f"run-{run_id[:8]}"):
                mlflow.log_params({"run_id": run_id, "snapshot": today.isoformat(),
                                   "pipeline_version": self.s.pipeline_version})
                mlflow.log_metrics({"published": published, "skipped": len(skipped), "failed": len(failed)})
        except Exception as exc:
            log.warning("mlflow_failed", error=repr(exc))

    # ------------------------------------------------------------------ report (API-10-003)
    async def selection(self, session: AsyncSession, series_id: str, granularity: str) -> dict:
        sel = (await session.execute(text(
            "SELECT * FROM model_selections WHERE series_id = :s AND granularity = CAST(:g AS granularity) "
            "ORDER BY created_at DESC LIMIT 1"), {"s": series_id, "g": granularity.upper()})).first()
        if sel is None:
            raise AgnError("PLT_NOT_FOUND", "No selection report exists for this series.")
        bts = await session.execute(text(
            "SELECT model, folds, mase, mape, coverage80, error FROM backtests WHERE run_id = :r AND series_id = :s "
            "AND granularity = CAST(:g AS granularity) ORDER BY mase NULLS LAST"),
            {"r": sel.run_id, "s": series_id, "g": granularity.upper()})
        fc = (await session.execute(text(
            "SELECT status, model_version, horizon, published_at FROM forecasts WHERE selection_id = :i"),
            {"i": sel.id})).first()
        return {"series_id": series_id, "granularity": granularity.lower(), "run_id": str(sel.run_id),
                "chosen_model": sel.chosen_model, "mase": round(sel.mase, 4), "baseline": sel.baseline,
                "report": sel.report, "created_at": iso(sel.created_at),
                "backtests": [{"model": b.model, "folds": b.folds, "mase": b.mase and round(b.mase, 4),
                               "mape": b.mape and round(b.mape, 4), "coverage80": b.coverage80, "error": b.error}
                              for b in bts],
                "forecast": fc and {"status": fc.status.lower(), "model_version": fc.model_version,
                                    "published_at": iso(fc.published_at), "horizon": fc.horizon}}

    # ------------------------------------------------------------------ drift (FR-MKT-013, BR-MKT-007)
    async def drifted(self, today: date | None = None) -> list[dict]:
        """Current weekly forecasts whose last 4 observed weeks have MAPE above the backtest MAPE by > 50 %, and whose
        series was not retrained in the last day."""
        today = today or datetime.now(UTC).date()
        end = last_full_week(today)
        async with self.maker() as session:
            rows = list(await session.execute(text(
                "SELECT f.series_id, r.kind, f.horizon, s.report, s.created_at FROM forecasts f "
                "JOIN model_selections s ON s.id = f.selection_id JOIN series_registry r ON r.series_id = f.series_id "
                "WHERE f.is_current AND f.granularity = 'WEEKLY' AND r.kind <> 'DEMAND'")))
        out = []
        for r in rows:
            due = [h for h in r.horizon if date.fromisoformat(h["period"]) <= end]
            if len(due) < 4 or r.created_at > datetime.now(UTC) - timedelta(days=1):
                continue
            due = due[-4:]
            first, last = date.fromisoformat(due[0]["period"]), date.fromisoformat(due[-1]["period"])
            points = dict(await self.fetch(r.series_id, "weekly", first, last + timedelta(days=6),
                                           "modal" if r.kind == "PRICE" else "arrivals"))
            pairs = [(points.get(h["period"]), h["mean"]) for h in due if points.get(h["period"]) is not None]
            if len(pairs) < 4:
                continue
            hit, mape = pipeline.drift([a for a, _ in pairs], [f for _, f in pairs], r.report.get("mape"))
            if hit:
                out.append({"series_id": r.series_id, "mape_4w": mape, "backtest_mape": r.report.get("mape")})
        return out

    async def retrain_drifted(self, today: date | None = None) -> str | None:
        hits = await self.drifted(today)
        if not hits:
            return None
        log.info("drift_detected", series=[h["series_id"] for h in hits])
        try:
            async with self.maker() as session, session.begin():
                run = await self.start_run(session, "DRIFT", [h["series_id"] for h in hits])
        except AgnError:
            return None  # a run is already active; the next daily check retries
        await self.execute_run(run["run_id"], [h["series_id"] for h in hits], today)
        return run["run_id"]
