"""Download the forecasting data sources into datasets/crop_forecasting/ (Optimization and Data Set guidance, §8).

  python tools/data_fetch.py agmarknet   # data.gov.in price history for the catalogue markets (AGN_DATAGOV_API_KEY)
  python tools/data_fetch.py weather     # Open-Meteo daily history at each market (ERA5 via archive-api)
  python tools/data_fetch.py soil        # ISRIC SoilGrids v2.0 topsoil properties at each market
  python tools/data_fetch.py apy         # crop area/production/yield (data.gov.in district APY + the provided CSV)
  python tools/data_fetch.py all

Keys come from infrastructure/compose/.env and are never written to disk elsewhere. Every request names its client
generically (no personal details). Downloads are resumable: a finished file is not fetched again.
Licences: AGMARKNET/data.gov.in GODL-India; Open-Meteo CC-BY 4.0 (attribution shown with the data); SoilGrids
CC-BY 4.0 (ISRIC).
"""
from __future__ import annotations

import csv
import json
import os
import re
import subprocess
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "datasets" / "crop_forecasting"
UA = {"User-Agent": "AgroNova-data/1.0"}  # data.gov.in stalls httpx's default User-Agent (see market source.py)
HISTORY_FROM = date(2016, 1, 1)
PRICE_RESOURCE = "35985678-0d79-46b4-9ed6-6f13308a1d24"  # Variety-wise Daily Market Prices Data of Commodity
COMMODITIES = {"Wheat": 1, "Paddy(Dhan)(Common)": 2, "Maize": 4, "Onion": 23, "Potato": 24, "Tomato": 78}


def log(msg: str) -> None:
    print(f"[data] {msg}", flush=True)


def client() -> httpx.Client:
    return httpx.Client(headers=UA, timeout=120, follow_redirects=True)


def get_json(c: httpx.Client, url: str, params: dict, tries: int = 5) -> dict:
    for i in range(tries):
        try:
            r = c.get(url, params=params)
            if r.status_code == 429:
                time.sleep(20 * (i + 1))
                continue
            r.raise_for_status()
            return r.json()
        except (httpx.HTTPError, ValueError) as exc:
            if i == tries - 1:
                raise
            log(f"  retry {i + 1}: {type(exc).__name__} {str(exc)[:80]}")
            time.sleep(5 * (i + 1))
    raise RuntimeError("unreachable")


def markets() -> list[dict]:
    """Catalogue markets with their coordinates, from the running market-data-service database."""
    sql = ("select m.id, m.code, m.name, m.district_code, ST_Y(m.location::geometry), ST_X(m.location::geometry) "
           "from markets m where m.in_scope order by m.id")
    out = subprocess.run(["docker", "exec", "agronova-postgres-1", "psql", "-U", "postgres", "-d", "agn_market_data",
                          "-AtF", "|", "-c", sql], capture_output=True, text=True, check=True,
                         env={**os.environ, "PATH": "/usr/local/bin:" + os.environ.get("PATH", "")}).stdout
    names = json.loads((ROOT / "services" / "market-data-service" / "app" / "market_names.json").read_text())["markets"]
    state_of = {v: k.split("|")[0] for k, v in names.items()}
    rows = []
    for line in out.strip().splitlines():
        mid, code, name, district, lat, lon = line.split("|")
        rows.append({"id": int(mid), "code": code, "name": name, "district_code": district, "state": state_of[int(mid)],
                     "lat": float(lat), "lon": float(lon)})
    return rows


# ------------------------------------------------------------------ AGMARKNET price history
def agmarknet() -> None:
    key = os.environ.get("AGN_DATAGOV_API_KEY") or sys.exit("AGN_DATAGOV_API_KEY is not set")
    d = OUT / "agmarknet"
    d.mkdir(parents=True, exist_ok=True)
    url = f"https://api.data.gov.in/resource/{PRICE_RESOURCE}"
    with client() as c:
        for m in markets():
            target = d / f"{m['code']}.csv"
            if target.exists():
                log(f"{m['code']}: done earlier")
                continue
            rows: list[dict] = []
            for source_name in (m["name"], f"{m['name']} APMC"):  # AGMARKNET's 2025-26 renaming
                for commodity in COMMODITIES:
                    offset = 0
                    while True:
                        data = get_json(c, url, {"api-key": key, "format": "json", "limit": 1000, "offset": offset,
                                                 "filters[State]": m["state"], "filters[Market]": source_name,
                                                 "filters[Commodity]": commodity})
                        recs = data.get("records") or []
                        for r in recs:
                            day = datetime.strptime(r["Arrival_Date"], "%d/%m/%Y").date()
                            if day >= HISTORY_FROM:
                                rows.append({"State": m["state"], "Market": m["name"], "Commodity": commodity,
                                             "Variety": r.get("Variety") or "Other", "Grade": r.get("Grade") or "FAQ",
                                             "Arrival_Date": r["Arrival_Date"], "Min_Price": r.get("Min_Price"),
                                             "Max_Price": r.get("Max_Price"), "Modal_Price": r.get("Modal_Price")})
                        offset += len(recs)
                        if len(recs) < 1000:
                            break
            rows.sort(key=lambda r: (r["Commodity"], datetime.strptime(r["Arrival_Date"], "%d/%m/%Y")))
            tmp = target.with_suffix(".part")
            with tmp.open("w", newline="") as f:
                w = csv.DictWriter(f, fieldnames=["State", "Market", "Commodity", "Variety", "Grade", "Arrival_Date",
                                                  "Min_Price", "Max_Price", "Modal_Price"])
                w.writeheader()
                w.writerows(rows)
            tmp.rename(target)
            log(f"{m['code']}: {len(rows):,} price rows since {HISTORY_FROM}")


# ------------------------------------------------------------------ Open-Meteo weather history
DAILY = ["temperature_2m_max", "temperature_2m_min", "precipitation_sum", "rain_sum", "et0_fao_evapotranspiration",
         "shortwave_radiation_sum", "wind_speed_10m_max", "precipitation_hours"]
HOURLY = ["soil_moisture_0_to_7cm", "soil_moisture_7_to_28cm"]  # 10 variables: Open-Meteo's per-call weighting unit


def weather() -> None:
    """ERA5 daily history at every market (archive-api: about 5 days behind today). One request per market covers
    the whole range; Open-Meteo counts it as about 290 calls (2-week, 10-variable units), so 26 markets stay under the
    free 10,000 a day. Hourly soil moisture is averaged to daily."""
    d = OUT / "weather"
    d.mkdir(parents=True, exist_ok=True)
    end = date.today() - timedelta(days=6)
    with client() as c:
        for m in markets():
            target = d / f"{m['code']}.csv"
            if target.exists():
                log(f"{m['code']}: done earlier")
                continue
            data = get_json(c, "https://archive-api.open-meteo.com/v1/archive", {
                "latitude": m["lat"], "longitude": m["lon"], "start_date": HISTORY_FROM.isoformat(),
                "end_date": end.isoformat(), "daily": ",".join(DAILY), "hourly": ",".join(HOURLY),
                "timezone": "Asia/Kolkata"})
            daily, hourly = data["daily"], data["hourly"]
            soil: dict[str, list[list[float]]] = {}
            for i, t in enumerate(hourly["time"]):
                day = t[:10]
                vals = soil.setdefault(day, [[], []])
                for j, v in enumerate(HOURLY):
                    if hourly[v][i] is not None:
                        vals[j].append(hourly[v][i])
            tmp = target.with_suffix(".part")
            with tmp.open("w", newline="") as f:
                w = csv.writer(f)
                w.writerow(["date", *DAILY, *[f"{v}_mean" for v in HOURLY]])
                for i, day in enumerate(daily["time"]):
                    sm = soil.get(day, [[], []])
                    w.writerow([day, *[daily[v][i] for v in DAILY],
                                *[round(sum(x) / len(x), 4) if x else None for x in sm]])
            tmp.rename(target)
            log(f"{m['code']}: {len(daily['time']):,} days of weather ({daily['time'][0]} … {daily['time'][-1]})")
            time.sleep(2)  # well under 600 calls a minute even counting the weighting


# ------------------------------------------------------------------ SoilGrids
SOIL_PROPS = ["phh2o", "soc", "nitrogen", "cec", "clay", "sand", "silt", "bdod"]
SOIL_DEPTHS = ["0-5cm", "5-15cm", "15-30cm"]


# the market point, then ~4 km and ~8 km out in each direction (0.036° latitude ≈ 4 km)
SOIL_OFFSETS = [(0, 0)] + [(r * a, r * b) for r in (0.036, 0.072) for a, b in ((1, 0), (-1, 0), (0, 1), (0, -1))]


def soil() -> None:
    """ISRIC SoilGrids v2.0 mean topsoil properties at each market (fair use: about 5 calls a minute)."""
    target = OUT / "soil" / "soilgrids_markets.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    done = json.loads(target.read_text()) if target.exists() else {}
    with client() as c:
        for m in markets():
            if m["code"] in done:
                continue
            props, at = {}, (m["lat"], m["lon"])
            for dlat, dlon in SOIL_OFFSETS:  # SoilGrids masks built-up land: walk out to the nearest farmland
                at = (round(m["lat"] + dlat, 4), round(m["lon"] + dlon, 4))
                params = [("lon", at[1]), ("lat", at[0]), ("value", "mean")]
                params += [("property", p) for p in SOIL_PROPS] + [("depth", x) for x in SOIL_DEPTHS]
                data = get_json(c, "https://rest.isric.org/soilgrids/v2.0/properties/query", params)
                props = {}
                for layer in data["properties"]["layers"]:
                    factor = layer["unit_measure"]["d_factor"] or 1
                    props[layer["name"]] = {
                        "unit": layer["unit_measure"]["target_units"],
                        **{x["label"]: (None if x["values"]["mean"] is None else round(x["values"]["mean"] / factor, 3))
                           for x in layer["depths"]}}
                time.sleep(13)
                if props.get("phh2o", {}).get("0-5cm") is not None:
                    break
            done[m["code"]] = {"lat": m["lat"], "lon": m["lon"], "sampled_at": list(at), "properties": props}
            target.write_text(json.dumps(done, indent=1))
            log(f"{m['code']}: soil pH {props.get('phh2o', {}).get('0-5cm')} SOC {props.get('soc', {}).get('0-5cm')} at {at}")


# ------------------------------------------------------------------ APY
APY_RESOURCE = "35be999b-0208-4354-b557-f6ca9a5355de"  # District-wise, season-wise crop production statistics


def apy() -> None:
    key = os.environ.get("AGN_DATAGOV_API_KEY") or sys.exit("AGN_DATAGOV_API_KEY is not set")
    d = OUT / "apy"
    d.mkdir(parents=True, exist_ok=True)
    provided = ROOT / "ml" / "data" / "data_added_by_me" / "All-India_-Crop-wise-Area,-Production-&-Yield.csv"
    if provided.exists():
        (d / "all_india_crop_apy_2022_27.csv").write_bytes(provided.read_bytes())
    states = sorted({m["state"] for m in markets()})
    target = d / "district_apy.csv"
    if target.exists():
        log("district APY: done earlier")
        return
    rows: list[dict] = []
    url = f"https://api.data.gov.in/resource/{APY_RESOURCE}"
    with client() as c:
        for st in states:
            offset = 0
            while True:
                data = get_json(c, url, {"api-key": key, "format": "json", "limit": 1000, "offset": offset,
                                         "filters[state_name]": st})
                recs = data.get("records") or []
                rows.extend(recs)
                offset += len(recs)
                if len(recs) < 1000:
                    break
            log(f"district APY {st}: {offset:,} rows")
    if rows:
        fields = sorted({k for r in rows for k in r})
        with target.open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            w.writerows(rows)


def main() -> None:
    what = sys.argv[1] if len(sys.argv) > 1 else "all"
    steps = {"agmarknet": agmarknet, "weather": weather, "soil": soil, "apy": apy}
    for name in (steps if what == "all" else [what]):
        log(f"== {name}")
        steps[name]()


if __name__ == "__main__":
    if not re.fullmatch(r"agmarknet|weather|soil|apy|all", sys.argv[1] if len(sys.argv) > 1 else "all"):
        sys.exit(__doc__)
    main()
