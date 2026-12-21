"""Ingestion pipeline (AGN-DOC-17 §3–4): fetch → archive raw → validate (BR-MKT-001) → quarantine or upsert
(Q-MKT-001, BR-MKT-002) → series bookkeeping and events after commit → staleness (Q-MKT-008)."""
import gzip
import json
import pathlib
import statistics
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from agn_common.ids import uuid7
from agn_common.logging import get_logger
from agn_common.outbox import add_event
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.source import MarketSource

SERVICE = "market-data-service"
IST = ZoneInfo("Asia/Kolkata")
NAMES = json.loads((pathlib.Path(__file__).parent / "market_names.json").read_text())
log = get_logger(__name__)

UPSERT = text("""
WITH prev AS (
  SELECT id, trade_date, revision, min_price, max_price, modal_price, arrivals_tonnes FROM price_observations
  WHERE trade_date = :d AND market_id = :m AND commodity_id = :c AND variety = :v AND grade = :g),
up AS (
  INSERT INTO price_observations (trade_date, market_id, commodity_id, variety, grade, min_price, max_price,
                                  modal_price, arrivals_tonnes, source, run_id)
  VALUES (:d, :m, :c, :v, :g, :mn, :mx, :md, :ar, CAST(:src AS data_source), :run)
  ON CONFLICT (trade_date, market_id, commodity_id, variety, grade) DO UPDATE
    SET min_price = EXCLUDED.min_price, max_price = EXCLUDED.max_price, modal_price = EXCLUDED.modal_price,
        arrivals_tonnes = EXCLUDED.arrivals_tonnes, revision = price_observations.revision + 1,
        run_id = EXCLUDED.run_id, source = EXCLUDED.source
    WHERE (price_observations.min_price, price_observations.max_price, price_observations.modal_price,
           price_observations.arrivals_tonnes)
          IS DISTINCT FROM (EXCLUDED.min_price, EXCLUDED.max_price, EXCLUDED.modal_price, EXCLUDED.arrivals_tonnes)
  RETURNING id, trade_date, revision),
rev AS (
  INSERT INTO price_observation_revisions (observation_id, trade_date, revision, previous_values, run_id)
  SELECT p.id, p.trade_date, p.revision, jsonb_build_object('min', p.min_price, 'max', p.max_price,
         'modal', p.modal_price, 'arrivals', p.arrivals_tonnes), :run
  FROM prev p JOIN up u ON u.id = p.id RETURNING 1)
SELECT u.id, u.revision, NOT EXISTS (SELECT 1 FROM prev) AS inserted FROM up u""")
# Q-MKT-001 without FOR UPDATE in `prev` (RC-006): the locking CTE is evaluated after `up` has changed the row,
# skips it as self-updated, and no revision would be kept. ON CONFLICT DO UPDATE already locks the row, and runs
# are serialised (one RUNNING run, scheduler leader lock), so the snapshot read of the previous values is exact.

DAILY_VALUE = """round(sum(modal_price * coalesce(arrivals_tonnes, 1)) / sum(coalesce(arrivals_tonnes, 1)), 2)"""


def today_ist() -> date:
    return datetime.now(IST).date()


@dataclass
class RunStats:
    records_in: int = 0
    upserted: int = 0
    unchanged: int = 0
    quarantined: int = 0
    errors: list[str] = field(default_factory=list)


class Ingestor:
    def __init__(self, maker: async_sessionmaker[AsyncSession]) -> None:
        self.maker = maker
        self._medians: dict[tuple[int, int, date], float | None] = {}

    # ------------------------------------------------------------------ validation (BR-MKT-001)
    async def _median_30d(self, session: AsyncSession, commodity_id: int, market_id: int, day: date) -> float | None:
        key = (commodity_id, market_id, day)
        if key not in self._medians:
            rows = (await session.execute(text(
                f"SELECT {DAILY_VALUE} AS v FROM price_observations WHERE commodity_id = :c AND market_id = :m "
                "AND trade_date >= :f AND trade_date < :d GROUP BY trade_date"),
                {"c": commodity_id, "m": market_id, "f": day - timedelta(days=30), "d": day})).scalars().all()
            self._medians[key] = statistics.median([float(v) for v in rows]) if rows else None
        return self._medians[key]

    async def check(self, session: AsyncSession, r: dict[str, Any]) -> tuple[str | None, int | None, int | None]:
        """Returns (failed_check, market_id, commodity_id)."""
        market_id = NAMES["markets"].get(f"{r['state']}|{r['market']}")
        commodity_id = NAMES["commodities"].get(r["commodity"])
        if not (r["trade_date"] and market_id and commodity_id and r["variety"] and r["grade"]) or \
                r["modal_price"] is None or r["min_price"] is None or r["max_price"] is None:
            return "KEY_MISSING", market_id, commodity_id
        if r["trade_date"] > today_ist():
            return "FUTURE_DATE", market_id, commodity_id
        if min(r["min_price"], r["modal_price"], r["max_price"]) <= 0:
            return "NON_POSITIVE_PRICE", market_id, commodity_id
        if not r["min_price"] <= r["modal_price"] <= r["max_price"]:
            return "MIN_MODAL_MAX_ORDER", market_id, commodity_id
        if r["arrivals_tonnes"] is not None and r["arrivals_tonnes"] < 0:
            return "NEGATIVE_ARRIVALS", market_id, commodity_id
        med = await self._median_30d(session, commodity_id, market_id, r["trade_date"])
        if med:
            if r["modal_price"] < 0.2 * med:
                return "OUTLIER_LOW", market_id, commodity_id
            if r["modal_price"] > 5 * med:
                return "OUTLIER_HIGH", market_id, commodity_id
        return None, market_id, commodity_id

    # ------------------------------------------------------------------ run
    async def start_run(self, kind: str, source: str, range_from: date, range_to: date,
                        requested_by: str | None) -> uuid.UUID:
        run_id = uuid7()
        async with self.maker() as s, s.begin():
            await s.execute(text(
                "INSERT INTO ingestion_runs (id, kind, source, status, range_from, range_to, requested_by, started_at) "
                "VALUES (:id, CAST(:k AS ingestion_kind), CAST(:s AS data_source), 'RUNNING', :f, :t, :by, now())"),
                {"id": run_id, "k": kind, "s": source, "f": range_from, "t": range_to,
                 "by": uuid.UUID(requested_by) if requested_by else None})
            if requested_by:  # BR-PLT-002: backfills and replays requested by an administrator are audited
                await add_event(s, "platform.audit.recorded.v1", SERVICE, requested_by, {
                    "actor_id": requested_by, "actor_role": "admin", "action": f"ingestion.{kind.lower()}",
                    "target_type": "ingestion_run", "target_id": str(run_id), "outcome": "success",
                    "reason": f"{source} {range_from.isoformat()}..{range_to.isoformat()}",
                    "occurred_at": _iso(datetime.now(UTC))})
        return run_id

    async def execute(self, run_id: uuid.UUID, source: MarketSource, range_from: date, range_to: date) -> RunStats:
        stats = RunStats()
        pairs = sorted({(k.split("|")[0], c) for k in NAMES["markets"] for c in NAMES["commodities"]})
        days: list[date | None]
        if source.name == "ARCHIVE":
            days = [None]
        else:
            days = [range_from + timedelta(days=i) for i in range((range_to - range_from).days + 1)]
        try:
            for state, commodity in pairs:
                for day in days:
                    try:
                        pages = await source.fetch(state=state, commodity=commodity, day=day)
                    except Exception as exc:  # one failing slice degrades the run to PARTIAL
                        stats.errors.append(f"{state}/{commodity}/{day}: {exc!r}"[:300])
                        log.warning("ingest_fetch_failed", state=state, commodity=commodity, error=repr(exc))
                        continue
                    for page in pages:
                        await self._load_page(run_id, source.name, page, range_from, range_to, stats)
            await self._finish(run_id, stats)
        except Exception as exc:
            async with self.maker() as s, s.begin():
                await s.execute(text("UPDATE ingestion_runs SET status = 'FAILED', finished_at = now(), error = :e, "
                                     "records_in = :ri, upserted = :u, unchanged = :un, quarantined = :q WHERE id = :id"),
                                {"e": repr(exc)[:1000], "id": run_id, "ri": stats.records_in, "u": stats.upserted,
                                 "un": stats.unchanged, "q": stats.quarantined})
            raise
        return stats

    async def _load_page(self, run_id, source_name, page, range_from, range_to, stats: RunStats) -> None:
        async with self.maker() as s, s.begin():
            await s.execute(text("INSERT INTO raw_payloads (id, run_id, request, response_gz) "
                                 "VALUES (:id, :run, CAST(:rq AS jsonb), :gz)"),
                            {"id": uuid7(), "run": run_id, "rq": json.dumps(page.request),
                             "gz": gzip.compress(page.raw)})
            for r in page.records:
                if r["trade_date"] and not range_from <= r["trade_date"] <= range_to and source_name == "ARCHIVE":
                    continue
                stats.records_in += 1
                failed, market_id, commodity_id = await self.check(s, r)
                if failed:
                    stats.quarantined += 1
                    await s.execute(text("INSERT INTO quarantine (id, run_id, raw, failed_check) "
                                         "VALUES (:id, :run, CAST(:raw AS jsonb), :f)"),
                                    {"id": uuid7(), "run": run_id, "raw": json.dumps(r["raw"], default=str), "f": failed})
                    continue
                row = (await s.execute(UPSERT, {
                    "d": r["trade_date"], "m": market_id, "c": commodity_id, "v": r["variety"][:60],
                    "g": r["grade"][:30], "mn": r["min_price"], "mx": r["max_price"], "md": r["modal_price"],
                    "ar": r["arrivals_tonnes"], "src": source_name, "run": run_id})).first()
                if row is None:
                    stats.unchanged += 1  # BR-MKT-002: unchanged value changes nothing
                else:
                    stats.upserted += 1
                    self._medians.pop((commodity_id, market_id, r["trade_date"] + timedelta(days=1)), None)

    async def _finish(self, run_id: uuid.UUID, stats: RunStats) -> None:
        async with self.maker() as s, s.begin():
            touched = (await s.execute(text(
                "SELECT commodity_id, market_id, array_agg(DISTINCT trade_date ORDER BY trade_date) AS dates "
                "FROM price_observations WHERE run_id = :run GROUP BY commodity_id, market_id"), {"run": run_id})).all()
            for t in touched:
                await self._series_bookkeeping(s, run_id, t.commodity_id, t.market_id, t.dates)
            status = "PARTIAL" if (stats.errors or stats.quarantined) else "SUCCEEDED"
            run = (await s.execute(text(
                "UPDATE ingestion_runs SET status = CAST(:st AS ingestion_run), finished_at = now(), records_in = :ri, "
                "upserted = :u, unchanged = :un, quarantined = :q, error = :e WHERE id = :id "
                "RETURNING source, started_at, finished_at"),
                {"st": status, "ri": stats.records_in, "u": stats.upserted, "un": stats.unchanged,
                 "q": stats.quarantined, "e": "; ".join(stats.errors)[:1000] or None, "id": run_id})).one()
            await add_event(s, "market.ingestion.completed.v1", SERVICE, str(run_id), {
                "run_id": str(run_id), "source": run.source.lower(), "status": status.lower(),
                "records_in": stats.records_in, "upserted": stats.upserted, "unchanged": stats.unchanged,
                "quarantined": stats.quarantined, "started_at": _iso(run.started_at),
                "finished_at": _iso(run.finished_at)})
            await mark_stale(s)

    async def _series_bookkeeping(self, s: AsyncSession, run_id, commodity_id: int, market_id: int,
                                  dates: list[date]) -> None:
        span = (await s.execute(text(
            "SELECT min(trade_date) AS f, max(trade_date) AS l, "
            "max(trade_date) FILTER (WHERE arrivals_tonnes IS NOT NULL) AS la, "
            "min(trade_date) FILTER (WHERE arrivals_tonnes IS NOT NULL) AS fa "
            "FROM price_observations WHERE commodity_id = :c AND market_id = :m"),
            {"c": commodity_id, "m": market_id})).one()
        series = (await s.execute(text("SELECT id, measure FROM series WHERE commodity_id = :c AND market_id = :m"),
                                  {"c": commodity_id, "m": market_id})).all()
        for sr in series:
            first, last = (span.f, span.l) if sr.measure == "MODAL" else (span.fa, span.la)
            await s.execute(text("UPDATE series SET first_date = :f, last_date = :l WHERE id = :id"),
                            {"f": first, "l": last, "id": sr.id})
        modal_id = next((sr.id for sr in series if sr.measure == "MODAL"), None)
        if modal_id is None:
            return
        latest = (await s.execute(text(
            f"SELECT trade_date, {DAILY_VALUE} AS modal, min(min_price) AS mn, max(max_price) AS mx, "
            "sum(arrivals_tonnes) AS ar FROM price_observations WHERE commodity_id = :c AND market_id = :m "
            "AND trade_date = :d GROUP BY trade_date"), {"c": commodity_id, "m": market_id, "d": span.l})).one()
        await add_event(s, "market.price.ingested.v1", SERVICE, modal_id, {
            "series_id": modal_id, "commodity_id": str(commodity_id), "market_id": str(market_id),
            "run_id": str(run_id), "trade_dates": [d.isoformat() for d in dates],
            "latest": {"trade_date": latest.trade_date.isoformat(), "modal": float(latest.modal),
                       "min": float(latest.mn), "max": float(latest.mx),
                       "arrivals_t": float(latest.ar) if latest.ar is not None else None}})


async def mark_stale(s: AsyncSession) -> None:
    """Q-MKT-008: stale after more than 2 trading days without data (Sundays and market holidays excluded)."""
    await s.execute(text("""
UPDATE series s SET is_stale = (
  SELECT count(*) FROM generate_series(s.last_date + 1, CAST(:today AS date), interval '1 day') d
  WHERE extract(dow FROM d) <> 0
    AND NOT EXISTS (SELECT 1 FROM market_holidays h WHERE h.market_id = s.market_id AND h.holiday_date = d::date)) > 2
WHERE s.last_date IS NOT NULL"""), {"today": today_ist()})


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")
