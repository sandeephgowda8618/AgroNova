"""Weather, soil and crop statistics beside the prices (RC-038; Optimization and Data Set guidance §8).

* Weather: Open-Meteo (CC-BY 4.0). ERA5 reanalysis history (archive-api, about 5 days behind) and the 16-day forecast
  (api.open-meteo.com) at each in-scope market's coordinates. Free tier: < 600 calls/min, 5,000/hour, 10,000/day,
  where a request over 10 variables or 2 weeks counts as several calls; the daily refresh asks for 16 forecast days
  and 14 history days per market with 10 variables, about 2-3 calls each, ~80 calls a day for the catalogue.
* Soil: ISRIC SoilGrids v2.0 (CC-BY 4.0), mean topsoil properties, fetched once per market (fair use ~5 calls/min).
* Crop statistics: DES area/production/yield, loaded from downloaded files (tools/data_fetch.py).

    python -m app.covariates load /datasets/crop_forecasting      # one-off backfill from the downloaded files
"""
from __future__ import annotations

import asyncio
import csv
import json
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import httpx
from agn_common.logging import get_logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

log = get_logger(__name__)
UA = {"User-Agent": "AgroNova-market-data/1.0"}
ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"
FORECAST = "https://api.open-meteo.com/v1/forecast"
SOILGRIDS = "https://rest.isric.org/soilgrids/v2.0/properties/query"
DAILY = {"temperature_2m_max": "temp_max_c", "temperature_2m_min": "temp_min_c", "precipitation_sum": "precipitation_mm",
         "rain_sum": "rain_mm", "precipitation_hours": "precipitation_h", "et0_fao_evapotranspiration": "et0_mm",
         "shortwave_radiation_sum": "radiation_mj_m2", "wind_speed_10m_max": "wind_max_kmh"}
# hourly soil moisture, averaged per day; names differ between the two APIs (Open-Meteo docs, read 2026-12-22)
SOIL_HOURLY = {"archive": ["soil_moisture_0_to_7cm", "soil_moisture_7_to_28cm"],
               "forecast": ["soil_moisture_3_to_9cm", "soil_moisture_9_to_27cm"]}
COLUMNS = list(DAILY.values()) + ["soil_moisture_0_7", "soil_moisture_7_28"]
SOIL_PROPS = ["phh2o", "soc", "nitrogen", "cec", "clay", "sand", "silt", "bdod"]
SOIL_DEPTHS = ["0-5cm", "5-15cm", "15-30cm"]
SOIL_OFFSETS = [(0, 0)] + [(r * a, r * b) for r in (0.036, 0.072) for a, b in ((1, 0), (-1, 0), (0, 1), (0, -1))]
ATTRIBUTION = {"weather": "Weather data by Open-Meteo.com (CC BY 4.0), ERA5 reanalysis by ECMWF/Copernicus",
               "soil": "SoilGrids 2.0 by ISRIC — World Soil Information (CC BY 4.0)",
               "statistics": "Directorate of Economics and Statistics, Ministry of Agriculture & Farmers Welfare; "
                             "district figures via data.gov.in (Government Open Data Licence – India)"}

UPSERT_WEATHER = text(f"""
INSERT INTO weather_daily (market_id, day, kind, {", ".join(COLUMNS)}, source, fetched_at)
VALUES (:market_id, :day, :kind, {", ".join(":" + c for c in COLUMNS)}, :source, now())
ON CONFLICT (market_id, day, kind) DO UPDATE SET
  {", ".join(f"{c} = EXCLUDED.{c}" for c in COLUMNS)}, source = EXCLUDED.source, fetched_at = now()
""")


def daily_rows(market_id: int, data: dict, kind: str, source: str, soil_vars: list[str]) -> list[dict]:
    """Open-Meteo response → one row per day (hourly soil moisture averaged into the day)."""
    daily = data.get("daily") or {}
    hourly = data.get("hourly") or {}
    soil: dict[str, list[list[float]]] = {}
    for i, t in enumerate(hourly.get("time") or []):
        acc = soil.setdefault(t[:10], [[], []])
        for j, v in enumerate(soil_vars):
            x = (hourly.get(v) or [None] * (i + 1))[i]
            if x is not None:
                acc[j].append(x)
    rows = []
    for i, day in enumerate(daily.get("time") or []):
        row: dict[str, Any] = {"market_id": market_id, "day": date.fromisoformat(day), "kind": kind, "source": source}
        for api_name, col in DAILY.items():
            row[col] = (daily.get(api_name) or [None] * (i + 1))[i]
        sm = soil.get(day, [[], []])
        row["soil_moisture_0_7"] = round(sum(sm[0]) / len(sm[0]), 4) if sm[0] else None
        row["soil_moisture_7_28"] = round(sum(sm[1]) / len(sm[1]), 4) if sm[1] else None
        if any(row[c] is not None for c in COLUMNS):
            rows.append(row)
    return rows


class Covariates:
    def __init__(self, maker: async_sessionmaker[AsyncSession], http: httpx.AsyncClient | None = None) -> None:
        self.maker = maker
        self.http = http

    def _client(self) -> httpx.AsyncClient:
        return self.http or httpx.AsyncClient(headers=UA, timeout=60, follow_redirects=True)

    async def markets(self, session: AsyncSession) -> list[dict]:
        rows = (await session.execute(text(
            "SELECT id, code, name, ST_Y(location::geometry) AS lat, ST_X(location::geometry) AS lon "
            "FROM markets WHERE in_scope AND location IS NOT NULL ORDER BY id"))).mappings().all()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------ refresh (daily job)
    async def refresh(self, today: date, history_days: int = 14) -> dict[str, int]:
        """The 16-day forecast and the latest reanalysis days for every market; soil where missing."""
        async with self.maker() as session:
            markets = await self.markets(session)
            have_soil = {r[0] for r in (await session.execute(text("SELECT market_id FROM soil_profiles"))).all()}
        stats = {"forecast_days": 0, "observed_days": 0, "soil": 0, "failed": 0}
        client = self._client()
        try:
            for m in markets:
                try:
                    fc = await self._get(client, FORECAST, {
                        "latitude": m["lat"], "longitude": m["lon"], "daily": ",".join(DAILY),
                        "hourly": ",".join(SOIL_HOURLY["forecast"]), "forecast_days": 16, "timezone": "Asia/Kolkata"})
                    ob = await self._get(client, ARCHIVE, {
                        "latitude": m["lat"], "longitude": m["lon"], "daily": ",".join(DAILY),
                        "hourly": ",".join(SOIL_HOURLY["archive"]), "timezone": "Asia/Kolkata",
                        "start_date": (today - timedelta(days=history_days + 6)).isoformat(),
                        "end_date": (today - timedelta(days=6)).isoformat()})
                    rows = (daily_rows(m["id"], fc, "forecast", "open-meteo:forecast", SOIL_HOURLY["forecast"]),
                            daily_rows(m["id"], ob, "observed", "open-meteo:era5", SOIL_HOURLY["archive"]))
                    async with self.maker() as session, session.begin():
                        # past forecast days stay as the nowcast for ERA5's ~5-day delay; a month on they go
                        await session.execute(text("DELETE FROM weather_daily WHERE market_id = :m AND kind = "
                                                   "'forecast' AND day < :d"), {"m": m["id"], "d": today - timedelta(days=30)})
                        for batch in rows:
                            if batch:
                                await session.execute(UPSERT_WEATHER, batch)
                    stats["forecast_days"] += len(rows[0])
                    stats["observed_days"] += len(rows[1])
                    if m["id"] not in have_soil:
                        await self.fetch_soil(client, m)
                        stats["soil"] += 1
                        await asyncio.sleep(13)  # SoilGrids fair use
                except Exception as exc:  # noqa: BLE001 - one market failing does not stop the rest
                    stats["failed"] += 1
                    log.warning("covariates_market_failed", market=m["code"], error=repr(exc)[:200])
        finally:
            if self.http is None:
                await client.aclose()
        return stats

    async def _get(self, client: httpx.AsyncClient, url: str, params: Any) -> dict:
        for attempt in range(3):
            r = await client.get(url, params=params)
            if r.status_code == 429 or r.status_code >= 500:
                await asyncio.sleep(10 * (attempt + 1))
                continue
            r.raise_for_status()
            return r.json()
        r.raise_for_status()
        return r.json()

    async def fetch_soil(self, client: httpx.AsyncClient, m: dict) -> None:
        """SoilGrids masks built-up land, and a market sits in town: walk out ~4 km, then ~8 km, to farmland."""
        props: dict = {}
        for i, (dlat, dlon) in enumerate(SOIL_OFFSETS):
            if i:
                await asyncio.sleep(13)  # fair use
            at = (round(m["lat"] + dlat, 4), round(m["lon"] + dlon, 4))
            params = [("lon", at[1]), ("lat", at[0]), ("value", "mean")]
            params += [("property", p) for p in SOIL_PROPS] + [("depth", d) for d in SOIL_DEPTHS]
            props = soil_properties(await self._get(client, SOILGRIDS, params))
            if (props.get("phh2o") or {}).get("0-5cm") is not None:
                props["sampled_at"] = {"lat": at[0], "lon": at[1]}
                break
        await self.store_soil(m["id"], props)

    async def store_soil(self, market_id: int, props: dict) -> None:
        async with self.maker() as session, session.begin():
            await session.execute(text(
                "INSERT INTO soil_profiles (market_id, properties, source) VALUES (:m, CAST(:p AS jsonb), 'soilgrids:v2.0') "
                "ON CONFLICT (market_id) DO UPDATE SET properties = EXCLUDED.properties, fetched_at = now()"),
                {"m": market_id, "p": json.dumps(props)})

    # ------------------------------------------------------------------ reads (API)
    async def weather(self, session: AsyncSession, market_code: str, days: int, today: date) -> dict:
        m = await self._market(session, market_code)
        rows = (await session.execute(text(f"""
            SELECT day, kind, {", ".join(COLUMNS)} FROM weather_daily
            WHERE market_id = :m AND ((kind = 'observed' AND day >= :frm) OR (kind = 'forecast' AND day >= :today))
            ORDER BY day, kind"""), {"m": m["id"], "frm": today - timedelta(days=days), "today": today})).mappings().all()
        observed = [_row(r) for r in rows if r["kind"] == "observed"]
        forecast = [_row(r) for r in rows if r["kind"] == "forecast"]
        last30 = [r for r in observed if r["day"] >= (today - timedelta(days=36)).isoformat()]
        normal = await self._normal(session, m["id"], today)
        summary = {
            "rain_last_30d_mm": round(sum(r["rain_mm"] or 0 for r in last30), 1) if last30 else None,
            "rain_normal_30d_mm": normal,
            "rain_next_16d_mm": round(sum(r["precipitation_mm"] or 0 for r in forecast), 1) if forecast else None,
            "et0_next_16d_mm": round(sum(r["et0_mm"] or 0 for r in forecast), 1) if forecast else None,
            "hot_days_next_16d": sum(1 for r in forecast if (r["temp_max_c"] or 0) >= 35),
        }
        return {"market": {"code": m["code"], "name": m["name"]}, "observed": observed, "forecast": forecast,
                "summary": summary, "attribution": ATTRIBUTION["weather"]}

    async def _normal(self, session: AsyncSession, market_id: int, today: date) -> float | None:
        """Mean rain over the same 30-day window in earlier years (the history held, 2016 on)."""
        r = (await session.execute(text("""
            SELECT avg(total) FROM (
              SELECT extract(year FROM day) AS y, sum(rain_mm) AS total FROM weather_daily
              WHERE market_id = :m AND kind = 'observed' AND day < :start
                AND (extract(doy FROM day) BETWEEN extract(doy FROM CAST(:start AS date))
                                               AND extract(doy FROM CAST(:start AS date)) + 29)
              GROUP BY 1 HAVING count(*) >= 25) t"""),
            {"m": market_id, "start": today - timedelta(days=36)})).scalar()
        return round(float(r), 1) if r is not None else None

    async def soil(self, session: AsyncSession, market_code: str) -> dict:
        m = await self._market(session, market_code)
        row = (await session.execute(text("SELECT properties, fetched_at FROM soil_profiles WHERE market_id = :m"),
                                     {"m": m["id"]})).first()
        if row is None:
            from agn_common.errors import AgnError
            raise AgnError("PLT_NOT_FOUND", "No soil data for this market yet.")
        return {"market": {"code": m["code"], "name": m["name"]}, "properties": row[0],
                "summary": soil_summary(row[0]), "attribution": ATTRIBUTION["soil"]}

    async def production(self, session: AsyncSession, commodity: str, state: str | None = None,
                         market: str | None = None) -> dict:
        """National rows; with a state, that state's district rows too. With a market, its own district's rows
        (named in the response) — the district APY files use names, the platform uses district codes."""
        district = None
        if market:
            m = (await session.execute(text("SELECT district_code FROM markets WHERE code = :c OR id::text = :c"),
                                       {"c": market})).scalar()
            state, district = APY_DISTRICTS.get(m or "", (state, None))
        rows = (await session.execute(text("""
            SELECT s.crop, s.season, s.year, s.scope, s.state, s.district, s.area_kha, s.production_kt, s.yield_kg_ha
            FROM crop_statistics s JOIN commodities c ON c.id = s.commodity_id
            WHERE (lower(c.name) = lower(:c) OR c.id::text = :c OR lower(c.crop_code) = lower(:c))
              AND (s.scope = 'national' OR (s.scope = 'district' AND lower(s.state) = lower(:st)
                                             AND (:d = '' OR upper(s.district) = upper(:d))))
            ORDER BY s.scope, s.season, s.year, s.district"""),
            {"c": commodity, "st": state or "", "d": district or ""})).mappings().all()
        return {"commodity": commodity, "state": state, "district": district,
                "items": [{k: (float(v) if hasattr(v, "is_finite") else v) for k, v in r.items()} for r in rows],
                "attribution": ATTRIBUTION["statistics"]}

    async def _market(self, session: AsyncSession, code: str) -> dict:
        row = (await session.execute(text("SELECT id, code, name FROM markets WHERE code = :c OR id::text = :c"),
                                     {"c": code})).mappings().first()
        if row is None:
            from agn_common.errors import AgnError
            raise AgnError("PLT_NOT_FOUND", "Unknown market.")
        return dict(row)


# Market district code → (state, district name as spelt in the data.gov.in district-wise APY files). Madanapalli's
# Annamayya district was carved out of Chittoor in 2022, after the APY series ends; Delhi has no district APY rows.
APY_DISTRICTS = {
    "AP-ANM": ("Andhra Pradesh", "CHITTOOR"), "BR-PRN": ("Bihar", "PURNIA"), "GJ-RJT": ("Gujarat", "RAJKOT"),
    "HR-KNL": ("Haryana", "KARNAL"), "KA-BLU": ("Karnataka", "BENGALURU URBAN"), "KA-BGM": ("Karnataka", "BELGAUM"),
    "KA-CKB": ("Karnataka", "CHIKBALLAPUR"), "KA-DVG": ("Karnataka", "DAVANGERE"), "KA-GDG": ("Karnataka", "GADAG"),
    "KA-KPL": ("Karnataka", "KOPPAL"), "KA-HSN": ("Karnataka", "HASSAN"), "KA-HVR": ("Karnataka", "HAVERI"),
    "KA-DWD": ("Karnataka", "DHARWAD"), "KA-KLR": ("Karnataka", "KOLAR"), "KA-MDY": ("Karnataka", "MANDYA"),
    "KA-MYS": ("Karnataka", "MYSORE"), "KA-RCR": ("Karnataka", "RAICHUR"), "KA-SMG": ("Karnataka", "SHIMOGA"),
    "MH-NSK": ("Maharashtra", "NASHIK"), "MP-IDR": ("Madhya Pradesh", "INDORE"), "MP-UJN": ("Madhya Pradesh", "UJJAIN"),
    "PB-LDH": ("Punjab", "LUDHIANA"), "RJ-KOT": ("Rajasthan", "KOTA"), "TG-NZB": ("Telangana", "NIZAMABAD"),
    "UP-AGR": ("Uttar Pradesh", "AGRA"), "UP-FRK": ("Uttar Pradesh", "FARRUKHABAD"),
}


def _row(r) -> dict:
    out = {"day": r["day"].isoformat()}
    for c in COLUMNS:
        v = r[c]
        out[c] = float(v) if v is not None else None
    return out


def soil_properties(data: dict) -> dict:
    props = {}
    for layer in data["properties"]["layers"]:
        factor = layer["unit_measure"].get("d_factor") or 1
        props[layer["name"]] = {"unit": layer["unit_measure"].get("target_units"),
                                **{d["label"]: (None if d["values"].get("mean") is None
                                                else round(d["values"]["mean"] / factor, 3))
                                   for d in layer["depths"]}}
    return props


def soil_summary(props: dict) -> dict:
    """Plain-language topsoil reading (0-30 cm mean) for the farmer-facing card."""
    def topsoil(name: str) -> float | None:
        p = props.get(name) or {}
        vals = [p.get(d) for d in SOIL_DEPTHS if p.get(d) is not None]
        return round(sum(vals) / len(vals), 2) if vals else None
    ph, clay, sand, soc = topsoil("phh2o"), topsoil("clay"), topsoil("sand"), topsoil("soc")
    reaction = None if ph is None else ("acidic" if ph < 6.0 else "neutral" if ph <= 7.5 else "alkaline")
    texture = None
    if clay is not None and sand is not None:  # coarse USDA-style grouping (percent)
        texture = "clayey" if clay >= 35 else "sandy" if sand >= 60 else "loamy"
    at = props.get("sampled_at")
    return {"sampled_at": at, "ph": ph, "reaction": reaction, "clay_pct": clay, "sand_pct": sand, "organic_carbon_g_kg": soc,
            "texture": texture, "nitrogen_g_kg": topsoil("nitrogen"), "cec_cmol_kg": topsoil("cec")}


# ------------------------------------------------------------------ one-off backfill from downloaded files
async def load(base: Path) -> None:
    from agn_common.db import make_engine, make_sessionmaker

    from app.settings import MarketSettings
    engine = make_engine(MarketSettings().database_url)
    maker = make_sessionmaker(engine)
    cov = Covariates(maker)
    try:
        async with maker() as session:
            codes = {m["code"]: m["id"] for m in await cov.markets(session)}
            commodity_ids = {r[0].lower(): r[1] for r in (await session.execute(
                text("SELECT name, id FROM commodities"))).all()}
        for f in sorted((base / "weather").glob("*.csv")):
            mid = codes.get(f.stem)
            if mid is None:
                continue
            rows = []
            with f.open() as fh:
                for r in csv.DictReader(fh):
                    row: dict[str, Any] = {"market_id": mid, "day": date.fromisoformat(r["date"]), "kind": "observed",
                                           "source": "open-meteo:era5"}
                    for api_name, col in DAILY.items():
                        row[col] = float(r[api_name]) if r.get(api_name) not in (None, "") else None
                    row["soil_moisture_0_7"] = _f(r.get("soil_moisture_0_to_7cm_mean"))
                    row["soil_moisture_7_28"] = _f(r.get("soil_moisture_7_to_28cm_mean"))
                    rows.append(row)
            async with maker() as session, session.begin():
                for i in range(0, len(rows), 1000):
                    await session.execute(UPSERT_WEATHER, rows[i:i + 1000])
            print(f"weather {f.stem}: {len(rows):,} days")
        soil_file = base / "soil" / "soilgrids_markets.json"
        if soil_file.exists():
            for code, entry in json.loads(soil_file.read_text()).items():
                if code in codes:
                    at = entry.get("sampled_at")
                    await cov.store_soil(codes[code], {**entry["properties"],
                                                       **({"sampled_at": {"lat": at[0], "lon": at[1]}} if at else {})})
            print(f"soil: {len(json.loads(soil_file.read_text()))} markets")
        apy = base / "apy" / "all_india_crop_apy_2022_27.csv"
        if apy.exists():
            n = await load_national_apy(maker, apy, commodity_ids)
            print(f"crop statistics (national): {n} rows")
        district = base / "apy" / "district_apy.csv"
        if district.exists():
            n = await load_district_apy(maker, district, commodity_ids)
            print(f"crop statistics (district): {n} rows")
    finally:
        await engine.dispose()


def _f(v: str | None) -> float | None:
    """A number from an open-data cell; blank, NA and other non-numbers are missing."""
    try:
        return float(str(v).replace(",", "")) if v not in (None, "") else None
    except ValueError:
        return None


CROP_TO_COMMODITY = {"rice": "paddy(dhan)(common)", "wheat": "wheat", "maize": "maize", "onion": "onion",
                     "potato": "potato", "tomato": "tomato"}


async def load_national_apy(maker, path: Path, commodity_ids: dict[str, int]) -> int:
    """The provided All-India crop-wise APY file: years as columns (Area-2022-23 … Yield-2026-27)."""
    rows = []
    with path.open(encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            crop, season = r["Crop"].strip(), r["Season"].strip()
            years = sorted({k.split("-", 1)[1] for k in r if k.startswith("Area-")})
            for y in years:
                vals = {m: _f(r.get(f"{m}-{y}")) for m in ("Area", "Production", "Yield")}
                if all(v is None for v in vals.values()):
                    continue
                rows.append({"crop": crop, "cid": commodity_ids.get(CROP_TO_COMMODITY.get(crop.lower(), "")),
                             "season": season, "year": y, "area": vals["Area"], "prod": vals["Production"],
                             "yld": vals["Yield"]})
    async with maker() as session, session.begin():
        await session.execute(text("DELETE FROM crop_statistics WHERE scope = 'national' AND source = 'DES:all-india'"))
        if rows:
            # DES publishes area in lakh hectares and production in lakh tonnes: ×100 to thousand hectares / tonnes
            await session.execute(text("""
                INSERT INTO crop_statistics (crop, commodity_id, season, year, scope, area_kha, production_kt,
                                             yield_kg_ha, source)
                VALUES (:crop, :cid, :season, :year, 'national', :area * 100, :prod * 100, :yld, 'DES:all-india')"""),
                rows)
    return len(rows)


async def load_district_apy(maker, path: Path, commodity_ids: dict[str, int]) -> int:
    """data.gov.in district-wise, season-wise crop production (area in hectares, production in tonnes), the
    platform's crops only."""
    rows, seen = [], set()
    with path.open(encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            crop = (r.get("crop") or "").strip()
            cid = commodity_ids.get(CROP_TO_COMMODITY.get(crop.lower(), ""))
            if cid is None:
                continue
            area, prod = _f(r.get("area_")), _f(r.get("production_"))
            key = (crop, r["season"].strip(), r["crop_year"].strip(), r["state_name"].strip(), r["district_name"].strip())
            if key in seen:
                continue
            seen.add(key)
            rows.append({"crop": crop, "cid": cid, "season": key[1], "year": key[2], "state": key[3], "district": key[4],
                         "area": None if area is None else area / 1000, "prod": None if prod is None else prod / 1000,
                         "yld": round(prod * 1000 / area, 2) if area and prod is not None else None})
    async with maker() as session, session.begin():
        await session.execute(text("DELETE FROM crop_statistics WHERE scope = 'district' AND source = 'data.gov.in:apy'"))
        for i in range(0, len(rows), 2000):
            await session.execute(text("""
                INSERT INTO crop_statistics (crop, commodity_id, season, year, scope, state, district, area_kha,
                                             production_kt, yield_kg_ha, source)
                VALUES (:crop, :cid, :season, :year, 'district', :state, :district, :area, :prod, :yld,
                        'data.gov.in:apy')"""), rows[i:i + 2000])
    return len(rows)


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "load":
        sys.exit(__doc__)
    asyncio.run(load(Path(sys.argv[2])))
