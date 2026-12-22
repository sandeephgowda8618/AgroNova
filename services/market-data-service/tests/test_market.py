"""Ingestion (BR-MKT-001/002/003), price views (FR-MKT-005/006/007), alerts (BR-MKT-004), forecasts, admin, gRPC."""
import uuid
from datetime import timedelta

import pytest
from agn_common.db import run_tx
from agn_common.grpc import ServiceClient, ServiceIdentity, grpc_server
from agn_proto.agronova.market.v1 import market_pb2 as pb
from agn_proto.agronova.market.v1 import market_pb2_grpc as pbg
from app.ingest import Ingestor, today_ist
from app.source import StaticSource
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

TODAY = today_ist()


def rec(day, modal, market="Hubli (Amaragol)", commodity="Tomato", variety="Local", grade="FAQ", arrivals=10.0,
        state="Karnataka", lo=None, hi=None):
    return {"state": state, "market": market, "commodity": commodity, "variety": variety, "grade": grade,
            "arrival_date": day.strftime("%d/%m/%Y"), "min_price": lo if lo is not None else modal - 200,
            "max_price": hi if hi is not None else modal + 200, "modal_price": modal, "arrivals_tonnes": arrivals}


def ingest(client, records, frm=None, to=None, kind="DAILY"):
    frm, to = frm or TODAY - timedelta(days=30), to or TODAY
    ing = Ingestor(client.app_state.sessionmaker)

    async def go():
        run_id = await ing.start_run(kind, "API", frm, to, None)
        return run_id, await ing.execute(run_id, StaticSource(records), frm, to)

    return client.portal.call(go)


def tx(client, fn):
    """Run fn(session) in one committed transaction on the app's loop."""
    async def go():
        async with client.app_state.sessionmaker() as s:
            return await run_tx(s, lambda: fn(s))
    return client.portal.call(go)


def outbox(db, type_):
    return [r[0]["data"] for r in db.execute("SELECT payload FROM outbox_events WHERE event_type = %s ORDER BY seq",
                                     (type_,))]


def history_records():
    days = [TODAY - timedelta(days=d) for d in range(1, 31)]
    return [rec(day, 2000 + 10 * (30 - (TODAY - day).days)) for day in days if day.weekday() != 6]  # no Sunday trading


def test_validation_quarantines_each_failed_check(client, db):  # BR-MKT-001, FR-MKT-003
    ingest(client, history_records())
    bad = [rec(TODAY, 2300, market="Nowhere"),                        # KEY_MISSING (unmapped market)
           rec(TODAY + timedelta(days=2), 2300),                       # FUTURE_DATE
           rec(TODAY, 0, lo=0, hi=0, variety="Zero"),                  # NON_POSITIVE_PRICE
           rec(TODAY, 2300, lo=2400, hi=2500, variety="Order"),        # MIN_MODAL_MAX_ORDER
           rec(TODAY, 2300, arrivals=-1, variety="Neg"),               # NEGATIVE_ARRIVALS
           rec(TODAY, 23, lo=20, hi=25, variety="Kg"),                 # OUTLIER_LOW (Rs/kg not rescaled)
           rec(TODAY, 23000, variety="Spike")]                         # OUTLIER_HIGH
    run_id, stats = ingest(client, bad, to=TODAY + timedelta(days=3))
    checks = sorted(r[0] for r in db.execute("SELECT failed_check FROM quarantine WHERE run_id = %s", (run_id,)))
    assert checks == sorted(["KEY_MISSING", "FUTURE_DATE", "NON_POSITIVE_PRICE", "MIN_MODAL_MAX_ORDER",
                             "NEGATIVE_ARRIVALS", "OUTLIER_LOW", "OUTLIER_HIGH"])
    assert (stats.quarantined, stats.upserted) == (7, 0)
    assert db.execute("SELECT status FROM ingestion_runs WHERE id = %s", (run_id,)).fetchone()[0] == "PARTIAL"


def test_idempotent_upsert_and_revisions(client, db):  # BR-MKT-002, FR-MKT-004, NFR-MKT-REL-001, FR-MKT-001
    recs = history_records()
    _, first = ingest(client, recs)
    _, again = ingest(client, recs)
    assert first.upserted == len(recs) and (again.upserted, again.unchanged) == (0, len(recs))
    assert db.execute("SELECT count(*) FROM price_observations").fetchone()[0] == len(recs)
    changed = [dict(recs[-1], modal_price=recs[-1]["modal_price"] + 50)]
    _, third = ingest(client, changed)
    assert third.upserted == 1
    rev, prev = db.execute("SELECT o.revision, r.previous_values FROM price_observations o "
                           "JOIN price_observation_revisions r ON r.observation_id = o.id").fetchone()
    assert rev == 2 and float(prev["modal"]) == recs[-1]["modal_price"]
    events = outbox(db, "market.price.ingested.v1")
    assert len(events) == 2 and events[0]["series_id"] == "tomato:KA-hubli:modal"  # unchanged run published none
    assert len(outbox(db, "market.ingestion.completed.v1")) == 3


def test_latest_weighted_and_changes(client, keys):  # FR-MKT-005, Q-MKT-002
    d0, d1, d7 = TODAY - timedelta(days=1), TODAY - timedelta(days=2), TODAY - timedelta(days=8)
    ingest(client, [rec(d0, 2000, arrivals=30), rec(d0, 3000, variety="Hybrid", arrivals=10),
                    rec(d1, 2000, arrivals=10), rec(d7, 2500, arrivals=10)])
    r = client.get("/api/v1/prices/latest", params={"commodity": "tomato", "market": "KA-hubli"},
                   headers=keys.headers())
    assert r.status_code == 200, r.text
    item = r.json()["items"][0]
    assert item["modal"] == 2250.0  # (2000*30 + 3000*10) / 40
    assert item["change_day_pct"] == 12.5 and item["change_week_pct"] == -10.0
    assert item["unit"] == "INR/quintal" and item["stale"] is False and r.json()["attribution"]
    bad = client.get("/api/v1/prices/latest", params={"commodity": "tomato"}, headers=keys.headers())
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "PLT_VALIDATION_FAILED"


def test_history_weekly_and_compare(client, keys):  # FR-MKT-006, FR-MKT-007
    recs = history_records() + [rec(TODAY - timedelta(days=1), 1500, market="Kolar"),
                                rec(TODAY - timedelta(days=1), 2600, market="Azadpur", state="NCT of Delhi")]
    ingest(client, recs)
    h = client.get("/api/v1/prices/history", params={"commodity": "tomato", "market": "KA-hubli",
                                                     "granularity": "weekly"}, headers=keys.headers()).json()
    assert h["points"] and all(p["period"] <= TODAY.isoformat() for p in h["points"])
    assert sum(p["trading_days"] for p in h["points"]) == len(history_records())
    by_price = client.get("/api/v1/prices/compare", params={"commodity": "tomato"}, headers=keys.headers()).json()
    prices = [i["modal"] for i in by_price["items"]]
    assert prices == sorted(prices, reverse=True) and len(prices) == 3
    near = client.get("/api/v1/prices/compare", params={"commodity": "tomato", "sort": "distance", "lat": 13.1,
                                                        "lon": 78.1}, headers=keys.headers()).json()
    assert near["items"][0]["market"]["code"] == "KA-kolar"
    assert [i["market"]["code"] for i in near["items"]][-1] == "DL-azadpur"
    mk = client.get("/api/v1/markets", params={"commodity": "tomato"}, headers=keys.headers()).json()["items"]
    assert len(mk) == 8 and all(m["provisional"] for m in mk)


def price_event(client, price, day=None):
    env = {"id": str(uuid.uuid4()), "data": {"series_id": "tomato:KA-hubli:modal", "latest": {
        "trade_date": (day or TODAY).isoformat(), "modal": price, "min": price - 100, "max": price + 100,
        "arrivals_t": 5.0}}}
    return tx(client, lambda s: client.app_state.market.on_price_ingested(s, env))


def test_alert_crossing_once_and_hysteresis(client, keys, db):  # BR-MKT-004, FR-MKT-008
    farmer = str(uuid.uuid4())
    h = keys.headers(farmer, roles=["farmer"])
    r = client.post("/api/v1/alerts", headers=h, json={"commodity": "tomato", "market": "KA-hubli",
                                                       "direction": "above", "threshold": 2000})
    assert r.status_code == 201, r.text
    assert price_event(client, 1900) == 0
    assert price_event(client, 2050) == 1   # crossing
    assert price_event(client, 2100) == 0   # still above: no repeat
    assert price_event(client, 1980) == 0   # back below but within 2%: not re-armed
    assert price_event(client, 2010) == 0
    assert price_event(client, 1950) == 0   # below threshold*0.98 → re-armed
    assert price_event(client, 2001) == 1   # second real crossing
    events = outbox(db, "market.alert.triggered.v1")
    assert len(events) == 2 and events[0]["user_id"] == farmer and events[0]["direction"] == "above"
    alerts = client.get("/api/v1/alerts", headers=h).json()["items"]
    assert alerts[0]["status"] == "triggered" and alerts[0]["last_price"] == 2001.0


def test_alert_limit_edit_delete(client, keys):  # BR-MKT-004 limit, API-09-009/010
    farmer = str(uuid.uuid4())
    h = keys.headers(farmer, roles=["farmer"])
    ids = [client.post("/api/v1/alerts", headers=h, json={"commodity": "onion", "market": "KA-hubli",
                                                          "direction": "below", "threshold": 1000 + i}).json()["alert_id"]
           for i in range(20)]
    over = client.post("/api/v1/alerts", headers=h, json={"commodity": "onion", "market": "KA-hubli",
                                                          "direction": "below", "threshold": 900})
    assert over.status_code == 409 and over.json()["error"]["code"] == "MKT_ALERT_LIMIT"
    p = client.patch(f"/api/v1/alerts/{ids[0]}", headers=h, json={"threshold": 1200, "renew": True})
    assert p.status_code == 200 and p.json()["threshold"] == 1200.0
    other = keys.headers(str(uuid.uuid4()), roles=["farmer"])
    assert client.delete(f"/api/v1/alerts/{ids[0]}", headers=other).status_code == 404
    assert client.delete(f"/api/v1/alerts/{ids[0]}", headers=h).status_code == 204
    assert client.post("/api/v1/alerts", headers=h, json={"commodity": "onion", "market": "KA-hubli",
                                                          "direction": "below", "threshold": 900}).status_code == 201
    expert = keys.headers(roles=["expert"])
    assert client.get("/api/v1/alerts", headers=expert).status_code == 403
    nope = client.post("/api/v1/alerts", headers=h, json={"commodity": "wheat", "market": "KA-kolar",
                                                          "direction": "below", "threshold": 900})
    assert nope.status_code == 422  # wheat is not tracked at Kolar


def test_staleness_excludes_sundays_and_holidays(client, db):  # BR-MKT-003, Q-MKT-008, FR-MKT-014
    old = TODAY - timedelta(days=10)
    ingest(client, [rec(old, 2000)])
    assert db.execute("SELECT is_stale FROM series WHERE id = 'tomato:KA-hubli:modal'").fetchone()[0] is True
    recent = TODAY - timedelta(days=1)
    ingest(client, [rec(recent, 2000)])
    assert db.execute("SELECT is_stale FROM series WHERE id = 'tomato:KA-hubli:modal'").fetchone()[0] is False
    # 3 trading days without data, all holidays → not stale
    db.execute("UPDATE series SET last_date = %s WHERE id = 'tomato:KA-hubli:modal'", (TODAY - timedelta(days=4),))
    for d in range(0, 4):
        db.execute("INSERT INTO market_holidays VALUES (104, %s) ON CONFLICT DO NOTHING", (TODAY - timedelta(days=d),))
    from app.ingest import mark_stale
    tx(client, mark_stale)
    assert db.execute("SELECT is_stale FROM series WHERE id = 'tomato:KA-hubli:modal'").fetchone()[0] is False


def test_forecast_read_model_and_explanation(client, keys):  # FR-MKT-009, 012; BR-MKT-005, FR-MKT-012
    h = keys.headers()
    assert client.get("/api/v1/forecasts", params={"series_id": "tomato:KA-hubli:modal"}, headers=h).status_code == 404
    from datetime import UTC, datetime
    env = {"id": str(uuid.uuid4()), "data": {
        "series_id": "tomato:KA-hubli:modal", "kind": "price", "granularity": "weekly", "model": "sarimax",
        "model_version": "1.0.0", "trained_at": datetime.now(UTC).isoformat(), "mase": 0.82, "baseline": False,
        "horizon": [{"step": 1, "period": "2026-12-28", "mean": 2100, "lo80": 1900, "hi80": 2300, "lo95": 1800,
                     "hi95": 2450}]}}
    tx(client, lambda s: client.app_state.market.on_forecast_published(s, env))
    f = client.get("/api/v1/forecasts", params={"series_id": "tomato:KA-hubli:modal"}, headers=h).json()
    assert f["model"] == "sarimax" and f["mase"] == 0.82 and f["outdated"] is False
    assert "18% smaller" in f["explanation"] and f["horizon"][0]["hi95"] == 2450


def test_admin_replay_from_raw_creates_no_duplicates(client, keys, db):  # FR-MKT-015, API-09-011..013
    recs = history_records() + [rec(TODAY, 0, lo=0, hi=0, variety="Bad")]
    ingest(client, recs)
    n = db.execute("SELECT count(*) FROM price_observations").fetchone()[0]
    admin = keys.headers(roles=["admin"])
    assert client.post("/api/v1/admin/ingestion/replays", headers=keys.headers(roles=["farmer"]),
                       json={"from": str(TODAY - timedelta(days=30)), "to": str(TODAY)}).status_code == 403
    r = client.post("/api/v1/admin/ingestion/replays", headers=admin,
                    json={"from": str(TODAY - timedelta(days=30)), "to": str(TODAY)})
    assert r.status_code == 202, r.text
    import time
    for _ in range(50):
        runs = client.get("/api/v1/admin/ingestion/runs", headers=admin).json()["items"]
        if runs[0]["status"] != "running":
            break
        time.sleep(0.1)
    assert runs[0]["kind"] == "replay" and runs[0]["unchanged"] == n and runs[0]["upserted"] == 0
    assert db.execute("SELECT count(*) FROM price_observations").fetchone()[0] == n
    audit = [r[0]["data"] for r in db.execute(  # BR-PLT-002: backfill and replay are audited
        "SELECT payload FROM outbox_events WHERE event_type = 'platform.audit.recorded.v1'")]
    assert [a["action"] for a in audit] == ["ingestion.replay"] and audit[0]["target_type"] == "ingestion_run"
    q = client.get("/api/v1/admin/ingestion/quarantine", headers=admin).json()["items"]
    assert {i["failed_check"] for i in q} == {"NON_POSITIVE_PRICE"}


@pytest.fixture
async def grpc_market(client):
    key = Ed25519PrivateKey.generate()
    pubs = {n: key.public_key() for n in ("market-data-service", "assistant-service", "forecasting-service")}
    server = grpc_server(ServiceIdentity("market-data-service", key, pubs))
    from agn_common.db import make_engine, make_sessionmaker
    from app.grpc_api import MarketServicer

    engine = make_engine(client.app_state.settings.database_url)

    class _App:  # servicer bound to this test loop's engine
        class state:
            market = client.app_state.market
            sessionmaker = make_sessionmaker(engine)

    pbg.add_MarketDataServicer_to_server(MarketServicer(_App), server)
    port = server.add_insecure_port("127.0.0.1:0")
    await server.start()
    yield key, pubs, port
    await server.stop(0)
    await engine.dispose()


async def test_grpc_latest_and_series(client, grpc_market):  # AGN-DOC-06 §7 call table
    key, pubs, port = grpc_market
    assistant = ServiceClient(ServiceIdentity("assistant-service", key, pubs), "market-data-service",
                              f"127.0.0.1:{port}", pbg.MarketDataStub)
    trainer = ServiceClient(ServiceIdentity("forecasting-service", key, pubs), "market-data-service",
                            f"127.0.0.1:{port}", pbg.MarketDataStub)
    with pytest.raises(RuntimeError, match="not allowed"):  # call table: forecasting-service may not call GetLatestPrice
        await trainer.call("GetLatestPrice", pb.GetLatestPriceRequest(commodity_id=78, market_id="KA-hubli"))
    try:
        await assistant.call("GetLatestPrice", pb.GetLatestPriceRequest(commodity_id=78, market_id="KA-hubli"))
    except Exception as exc:
        assert "PLT_NOT_FOUND" in str(exc)  # no data loaded in this loop: contract still exercised
    pts = [p async for p in trainer.stream("GetSeries", pb.GetSeriesRequest(
        series_id="tomato:KA-hubli:modal", from_date=str(TODAY - timedelta(days=21)), to_date=str(TODAY),
        granularity="weekly"))]
    assert len(pts) >= 3 and all(not p.observed for p in pts)


async def test_grpc_weather_series_prefers_reanalysis_then_forecast(client, grpc_market, db):  # RC-039
    key, pubs, port = grpc_market
    mid = db.execute("SELECT id FROM markets WHERE code = 'KA-hubli'").fetchone()[0]
    monday = TODAY - timedelta(days=TODAY.weekday() + 7)
    for i in range(7):  # one full week: ERA5 for the first five days, forecast-as-nowcast after; a forecast copy of day 0
        d = monday + timedelta(days=i)
        db.execute("INSERT INTO weather_daily (market_id, day, kind, rain_mm, temp_max_c, source) VALUES "
                   "(%s, %s, %s, %s, 30, 't')", (mid, d, "observed" if i < 5 else "forecast", 2.0))
    db.execute("INSERT INTO weather_daily (market_id, day, kind, rain_mm, temp_max_c, source) VALUES "
               "(%s, %s, 'forecast', 50, 40, 't')", (mid, monday))
    trainer = ServiceClient(ServiceIdentity("forecasting-service", key, pubs), "market-data-service",
                            f"127.0.0.1:{port}", pbg.MarketDataStub)

    async def series(measure):
        return [p async for p in trainer.stream("GetSeries", pb.GetSeriesRequest(
            series_id="tomato:KA-hubli:modal", from_date=str(monday), to_date=str(monday + timedelta(days=13)),
            granularity="weekly", measure=measure))]
    rain, temp = await series("rain"), await series("temp_max")
    assert rain[0].observed and rain[0].value == 14.0  # 7 × 2 mm: the observed day 0 wins over its forecast
    assert temp[0].value == 30.0 and not rain[1].observed  # a week with no weather is missing, not zero


def test_backfill_from_archive_csv(client, db):  # FR-MKT-002
    """History is backfilled from downloaded archive files (ArchiveCsvSource) in a BACKFILL run; a second backfill of
    the same file changes nothing."""
    import csv
    import io

    from app.source import ArchiveCsvSource
    days = [TODAY - timedelta(days=d) for d in range(400, 380, -1)]
    buf = io.StringIO()
    rows = [rec(d, 1500 + i * 10) for i, d in enumerate(days)]
    w = csv.DictWriter(buf, fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows)
    data = buf.getvalue().encode()
    ing = Ingestor(client.app_state.sessionmaker)

    async def backfill():
        run_id = await ing.start_run("BACKFILL", "ARCHIVE", days[0], days[-1], None)
        return await ing.execute(run_id, ArchiveCsvSource(data, "agmarknet-2025.csv"), days[0], days[-1])

    first = client.portal.call(backfill)
    assert first.records_in == len(days) and first.upserted == len(days)
    stored = db.execute("SELECT count(*) FROM price_observations WHERE trade_date BETWEEN %s AND %s",
                        (days[0], days[-1])).fetchone()[0]
    assert stored == len(days)
    again = client.portal.call(backfill)
    assert again.upserted == 0 and again.unchanged == len(days)
    kinds = [r[0] for r in db.execute("SELECT kind FROM ingestion_runs ORDER BY started_at")]
    assert kinds == ["BACKFILL", "BACKFILL"]


def test_backfill_command(client, db, db_url, tmp_path, monkeypatch, capsys):  # FR-MKT-002: the operator command
    import csv

    from agn_common.testing import async_url
    from app.backfill import backfill
    days = [TODAY - timedelta(days=d) for d in range(500, 490, -1)]
    path = tmp_path / "archive.csv"
    rows = [rec(d, 1200 + i) for i, d in enumerate(days)]
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    monkeypatch.setenv("AGN_DATABASE_URL", async_url(db_url))
    assert client.portal.call(backfill, [path]) == 0
    assert f"upserted={len(days)}" in capsys.readouterr().out
    assert db.execute("SELECT count(*) FROM price_observations WHERE trade_date BETWEEN %s AND %s",
                      (days[0], days[-1])).fetchone()[0] == len(days)


def test_daily_ingestion_schedule():  # FR-MKT-001, AGN-DOC-17 §3
    from datetime import datetime

    from app.main import next_run
    from app.settings import MarketSettings
    times = MarketSettings().ingest_schedule_ist
    assert times == ["20:30", "23:30"]
    from app.ingest import IST
    morning = datetime(2026, 12, 21, 9, 0, tzinfo=IST)
    assert next_run(morning, times) == morning.replace(hour=20, minute=30)
    after_first = morning.replace(hour=21)
    assert next_run(after_first, times) == morning.replace(hour=23, minute=30)
    late = morning.replace(hour=23, minute=45)
    assert next_run(late, times) == (morning + timedelta(days=1)).replace(hour=20, minute=30)


def test_market_names_with_the_apmc_suffix_map_to_the_catalogue():  # AGMARKNET 2025-26 renaming
    from app.ingest import NAMES
    from app.source import market_name, normalise
    assert market_name("Chintamani APMC") == "Chintamani" and market_name("  Kolar  ") == "Kolar"
    assert market_name("Binny Mill (F&V), Bangalore") == "Binny Mill (F&V), Bangalore"
    r = normalise({"State": "Karnataka", "Market": "Chintamani APMC", "Commodity": "Tomato", "Arrival_Date": "15/11/2026",
                   "Min_Price": "1500", "Max_Price": "2300", "Modal_Price": "1900"})
    assert NAMES["markets"][f"{r['state']}|{r['market']}"] == 102
