"""agronova.market.v1.MarketData servicer (AGN-DOC-06 §7): GetLatestPrice for the assistant, GetSeries for training."""
from datetime import date

from agn_common.errors import AgnError
from agn_common.grpc import raise_grpc
from agn_proto.agronova.market.v1 import market_pb2 as pb
from agn_proto.agronova.market.v1 import market_pb2_grpc as pbg
from sqlalchemy import text

from app.ingest import DAILY_VALUE
from app.service import ATTRIBUTION, UNIT

# RC-039 weather measures for GetSeries: (aggregate over the period, daily column)
WEATHER = {"rain": ("sum", "coalesce(rain_mm, precipitation_mm)"), "temp_max": ("avg", "temp_max_c"),
           "et0": ("sum", "et0_mm"), "soil_moisture": ("avg", "soil_moisture_0_7")}


class MarketServicer(pbg.MarketDataServicer):
    def __init__(self, app) -> None:
        self.app = app

    async def GetLatestPrice(self, request, context):
        market = self.app.state.market
        try:
            async with self.app.state.sessionmaker() as s:
                c = await market.commodity(s, str(request.commodity_id))
                which = request.WhichOneof("where")
                if which == "market_id":
                    market_id = (await market.market(s, request.market_id)).id
                elif which == "district_code":
                    row = (await s.execute(text(
                        "SELECT m.id FROM markets m JOIN series sr ON sr.market_id = m.id AND sr.commodity_id = :c "
                        "WHERE m.in_scope ORDER BY (m.district_code = :d) DESC, sr.last_date DESC NULLS LAST LIMIT 1"),
                        {"c": c.id, "d": request.district_code})).first()
                    if row is None:
                        raise AgnError("PLT_NOT_FOUND")
                    market_id = row.id
                else:
                    raise AgnError("PLT_VALIDATION_FAILED")
                latest = await market.latest_for(s, c, market_id)
        except AgnError as exc:
            await raise_grpc(context, exc)
            return
        if not latest or not latest.get("trade_date"):
            await raise_grpc(context, AgnError("PLT_NOT_FOUND", "No price data for this market yet."))
            return
        return pb.LatestPrice(modal=latest["modal"], min=latest["min"], max=latest["max"], unit=UNIT,
                              arrivals_t=latest["arrivals_t"] or 0.0, trade_date=latest["trade_date"],
                              stale=latest["stale"], source=ATTRIBUTION, market_id=latest["market"]["code"])

    async def _weather_series(self, market_code: str, measure: str, frm: date, to: date, trunc: str, step: str):
        """RC-039: weather at the market over the same periods as its prices. A day uses ERA5 where it has arrived
        and the Open-Meteo forecast otherwise (the latest days and the days ahead)."""
        agg, col = WEATHER[measure]
        async with self.app.state.sessionmaker() as s:
            rows = await s.execute(text(
                f"WITH d AS (SELECT DISTINCT ON (day) day, {col} AS v FROM weather_daily w JOIN markets m "
                "ON m.id = w.market_id WHERE m.code = :mc AND day BETWEEN :f AND :t "
                "ORDER BY day, (kind = 'observed') DESC), "
                f"a AS (SELECT date_trunc('{trunc}', day)::date AS period, {agg}(v) AS v, count(v) AS n FROM d GROUP BY 1), "
                f"periods AS (SELECT g::date AS period FROM generate_series(date_trunc('{trunc}', CAST(:f AS date)), "
                f"CAST(:t AS date), interval '{step}') g) "
                "SELECT p.period, a.v FROM periods p LEFT JOIN a USING (period) ORDER BY p.period"),
                {"mc": market_code, "f": frm, "t": to})
            for r in rows:
                yield pb.Point(period=r.period.isoformat(), value=float(r.v) if r.v is not None else 0.0,
                               observed=r.v is not None)

    async def GetSeries(self, request, context):
        """Q-MKT-003 export: daily, weekly (ISO) or monthly aggregates; observed=false marks a missing period."""
        gran = request.granularity or "weekly"
        trunc = {"daily": "day", "weekly": "week", "monthly": "month"}.get(gran)
        step = {"daily": "1 day", "weekly": "7 days", "monthly": "1 month"}.get(gran)
        try:
            crop, market_code, measure = request.series_id.split(":")
            if trunc is None:
                raise ValueError
            frm = date.fromisoformat(request.from_date)
            to = date.fromisoformat(request.to_date)
        except ValueError:
            await raise_grpc(context, AgnError("PLT_VALIDATION_FAILED"))
            return
        measure = request.measure or measure
        if measure in WEATHER:
            async for point in self._weather_series(market_code, measure, frm, to, trunc, step):
                yield point
            return
        value = ("round(sum(modal * coalesce(ar, 1)) / sum(coalesce(ar, 1)), 2)" if measure == "modal"
                 else "CASE WHEN sum(n_ar) > 0 THEN sum(ar) END")
        async with self.app.state.sessionmaker() as s:
            rows = await s.execute(text(
                f"WITH d AS (SELECT trade_date, {DAILY_VALUE} AS modal, sum(arrivals_tonnes) AS ar, "
                "count(arrivals_tonnes) AS n_ar FROM price_observations p JOIN commodities c ON c.id = p.commodity_id "
                "JOIN markets m ON m.id = p.market_id WHERE c.crop_code = :crop AND m.code = :mc "
                "AND trade_date BETWEEN :f AND :t GROUP BY trade_date), "
                f"agg AS (SELECT date_trunc('{trunc}', trade_date)::date AS period, {value} AS v FROM d GROUP BY 1), "
                f"periods AS (SELECT g::date AS period FROM generate_series(date_trunc('{trunc}', CAST(:f AS date)), "
                f"CAST(:t AS date), interval '{step}') g) "
                "SELECT p.period, a.v FROM periods p LEFT JOIN agg a USING (period) ORDER BY p.period"),
                {"crop": crop, "mc": market_code, "f": frm, "t": to})
            for r in rows:
                yield pb.Point(period=r.period.isoformat(), value=float(r.v) if r.v is not None else 0.0,
                               observed=r.v is not None)
