"""RC-038: weather, soil and crop statistics beside the prices. Open-Meteo and SoilGrids are a mock transport."""
import asyncio
from datetime import date, timedelta

import httpx
from agn_common.db import make_engine, make_sessionmaker
from agn_common.testing import async_url
from app.covariates import Covariates, daily_rows, load_district_apy, load_national_apy, soil_summary

TODAY = date(2026, 12, 22)


def fake_weather(params, kind):
    if kind == "forecast":
        days = [(TODAY + timedelta(days=i)).isoformat() for i in range(16)]
        soil = ["soil_moisture_3_to_9cm", "soil_moisture_9_to_27cm"]
    else:
        start, end = date.fromisoformat(params["start_date"]), date.fromisoformat(params["end_date"])
        days = [(start + timedelta(days=i)).isoformat() for i in range((end - start).days + 1)]
        soil = ["soil_moisture_0_to_7cm", "soil_moisture_7_to_28cm"]
    n = len(days)
    daily = {"time": days, "temperature_2m_max": [36.0] * n, "temperature_2m_min": [21.0] * n,
             "precipitation_sum": [2.0] * n, "rain_sum": [2.0] * n, "precipitation_hours": [1.0] * n,
             "et0_fao_evapotranspiration": [4.5] * n, "shortwave_radiation_sum": [20.0] * n,
             "wind_speed_10m_max": [12.0] * n}
    hours = [f"{d}T{h:02d}:00" for d in days for h in range(24)]
    hourly = {"time": hours, soil[0]: [0.2] * len(hours), soil[1]: [0.3] * len(hours)}
    return {"daily": daily, "hourly": hourly}


SOIL = {"properties": {"layers": [
    {"name": "phh2o", "unit_measure": {"d_factor": 10, "target_units": "pH"},
     "depths": [{"label": d, "values": {"mean": 65}} for d in ("0-5cm", "5-15cm", "15-30cm")]},
    {"name": "clay", "unit_measure": {"d_factor": 10, "target_units": "%"},
     "depths": [{"label": d, "values": {"mean": 380}} for d in ("0-5cm", "5-15cm", "15-30cm")]},
    {"name": "sand", "unit_measure": {"d_factor": 10, "target_units": "%"},
     "depths": [{"label": d, "values": {"mean": 300}} for d in ("0-5cm", "5-15cm", "15-30cm")]}]}}


def transport(calls):
    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        assert request.headers["user-agent"].startswith("AgroNova")
        params = dict(request.url.params)
        if request.url.host == "api.open-meteo.com":
            return httpx.Response(200, json=fake_weather(params, "forecast"))
        if request.url.host == "archive-api.open-meteo.com":
            return httpx.Response(200, json=fake_weather(params, "archive"))
        if not any(c == "rest.isric.org" for c in calls[:-1]):  # the first point (in town) is masked: all null
            empty = {"properties": {"layers": [{**layer, "depths": [{**d, "values": {"mean": None}} for d in layer["depths"]]}
                                               for layer in SOIL["properties"]["layers"]]}}
            return httpx.Response(200, json=empty)
        return httpx.Response(200, json=SOIL)
    return httpx.MockTransport(handle)


def test_daily_rows_average_hourly_soil_moisture():
    rows = daily_rows(101, fake_weather({}, "forecast"), "forecast", "t", ["soil_moisture_3_to_9cm",
                                                                         "soil_moisture_9_to_27cm"])
    assert len(rows) == 16 and rows[0]["soil_moisture_0_7"] == 0.2 and rows[0]["temp_max_c"] == 36.0


def test_soil_summary_reads_in_plain_terms():
    from app.covariates import soil_properties
    s = soil_summary(soil_properties(SOIL))
    assert s["ph"] == 6.5 and s["reaction"] == "neutral" and s["texture"] == "clayey"


def test_refresh_stores_and_api_serves_weather_soil_and_production(client, keys, db_url, monkeypatch, tmp_path):
    apy = tmp_path / "apy.csv"  # the provided All-India file's shape: years as columns, lakh ha / lakh t
    apy.write_text('"Crop","Season","Area-2024-25","Production-2024-25","Yield-2024-25"\n'
                   '"Tomato","Total","10.0","200.5","20050"\n', encoding="utf-8")
    dist = tmp_path / "district.csv"  # data.gov.in district-wise APY: hectares and tonnes, district names
    dist.write_text("area_,crop,crop_year,district_name,production_,season,state_name\n"
                    "5000,Tomato,2013,KOLAR,150000,Whole Year,Karnataka\n"
                    "800,Tomato,2013,MYSORE,NA,Whole Year,Karnataka\n", encoding="utf-8")
    import app.covariates as cov_mod
    real_sleep = asyncio.sleep
    monkeypatch.setattr(cov_mod.asyncio, "sleep", lambda *_: real_sleep(0))  # SoilGrids pacing, not in tests
    calls = []

    async def run():
        engine = make_engine(async_url(db_url))
        try:
            http = httpx.AsyncClient(transport=transport(calls), headers=cov_mod.UA)
            cov = Covariates(make_sessionmaker(engine), http)
            stats = await cov.refresh(TODAY)
            await load_national_apy(make_sessionmaker(engine), apy, {"tomato": 78, "paddy(dhan)(common)": 2})
            await load_district_apy(make_sessionmaker(engine), dist, {"tomato": 78, "paddy(dhan)(common)": 2})
            return stats
        finally:
            await engine.dispose()
    stats = asyncio.run(run())
    assert stats["failed"] == 0 and stats["soil"] >= 1 and stats["forecast_days"] >= 16
    assert {"api.open-meteo.com", "archive-api.open-meteo.com", "rest.isric.org"} <= set(calls)
    monkeypatch.setattr("app.api.today_ist", lambda: TODAY)
    h = keys.headers()
    w = client.get("/api/v1/markets/KA-kolar/weather?days=30", headers=h)
    assert w.status_code == 200, w.text
    body = w.json()
    assert len(body["forecast"]) == 16 and body["summary"]["hot_days_next_16d"] == 16
    assert body["summary"]["rain_next_16d_mm"] == 32.0 and "Open-Meteo" in body["attribution"]
    soil = client.get("/api/v1/markets/KA-kolar/soil", headers=h).json()
    assert soil["summary"]["reaction"] == "neutral" and "SoilGrids" in soil["attribution"]
    assert soil["summary"]["sampled_at"] is not None  # found by walking out from the market point
    prod = client.get("/api/v1/commodities/Tomato/production", headers=h).json()
    assert prod["items"] and prod["items"][0]["area_kha"] == 1000.0  # 10 lakh ha
    here = client.get("/api/v1/commodities/tomato/production?market=KA-kolar", headers=h).json()
    local = [r for r in here["items"] if r["scope"] == "district"]
    assert here["district"] == "KOLAR" and [r["district"] for r in local] == ["KOLAR"]  # Mysore is not Kolar's
    assert local[0]["area_kha"] == 5.0 and local[0]["production_kt"] == 150.0
    assert client.get("/api/v1/markets/NOPE/weather", headers=h).status_code == 404
    assert client.get("/api/v1/markets/KA-kolar/weather").status_code == 401

