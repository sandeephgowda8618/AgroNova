"""AGN-DOC-17 §5–§11, BR-MKT-005 … 007, FR-MKT-009 … 013 and 016: preparation, intermittency, selection and the
publication gate, calibrated intervals, training runs and Q-MKT-011, dealer demand, drift, API-10-001 … 003."""
import json
import uuid
from datetime import date, timedelta

import numpy as np
import pytest
from app import pipeline as P
from app.service import last_full_week

TODAY = date(2026, 12, 21)  # a Monday


def uid() -> str:
    return str(uuid.uuid4())


# ------------------------------------------------------------------ pure rules
def test_gap_handling():  # §5
    v = [100.0 + i for i in range(30)]
    v[5] = v[6] = None  # 2-period gap: interpolated and flagged
    seg, imputed, start = P.fill_price_gaps(v)
    assert start == 0 and imputed.sum() == 2 and seg[5] == pytest.approx(105) and seg[6] == pytest.approx(106)
    v[12:15] = [None] * 3  # 3-period gap: training restarts after it
    seg, imputed, start = P.fill_price_gaps(v)
    assert start == 15 and len(seg) == 15 and not imputed.any()
    seg, _, _ = P.fill_price_gaps(v + [None, None, None, None])  # trailing gap: train on what is observed
    assert len(seg) == 15


def test_intermittency_rule():  # BR-MKT-006, FR-MKT-011
    regular = [50.0 + (i % 7) for i in range(120)]
    assert P.classify_intermittent(regular)[0] is False
    sparse = [0.0 if i % 3 else 40.0 for i in range(120)]
    hit, info = P.classify_intermittent(sparse)
    assert hit and info["zero_share"] == pytest.approx(70 / 104, abs=0.001) and info["syntetos_boylan"] == "intermittent"
    missing = [None if i % 10 < 3 else 40.0 for i in range(104)]  # missing weeks count towards the 30 %
    assert P.classify_intermittent(missing)[0] is True


def bt(model, mase):
    return P.Backtest(model, 8, mase, 0.1)


def test_selection_tie_rule_and_publication_gate():  # §8, BR-MKT-005, FR-MKT-010
    chosen, baseline = P.choose([bt("seasonal_naive", 0.9), bt("arima", 0.41), bt("lightgbm", 0.40)])
    assert chosen.model == "arima" and not baseline  # within 0.02 the simpler model wins
    chosen, _ = P.choose([bt("seasonal_naive", 0.9), bt("arima", 0.45), bt("lightgbm", 0.40)])
    assert chosen.model == "lightgbm"
    chosen, baseline = P.choose([bt("seasonal_naive", 2.05), bt("arima", 1.2), bt("holt_winters", 1.1)])
    assert chosen.model == "seasonal_naive" and baseline  # nothing reached MASE < 1
    chosen, baseline = P.choose([bt("seasonal_naive", 0.6), bt("arima", 0.9)])
    assert chosen.model == "seasonal_naive" and baseline  # the baseline itself is always labelled baseline
    failed = P.Backtest("arima", 8, float("inf"), None, error="boom")
    assert P.choose([bt("seasonal_naive", 0.8), failed])[0].model == "seasonal_naive"


def test_intervals_and_drift():  # §9, FR-MKT-013
    errs = np.random.default_rng(1).normal(0, 0.05, (16, 8))
    point = np.full(8, 2000.0)
    b = P.intervals(point, errs, "PRICE")
    assert (b["lo95"] <= b["lo80"]).all() and (b["lo80"] <= point).all() and (b["hi95"] >= b["hi80"]).all()
    arr = P.intervals(np.full(8, 3.0), np.random.default_rng(2).normal(0, 10, (16, 8)), "ARRIVAL")
    assert arr["lo95"].min() == 0.0  # floored at zero
    assert P.levels(15, 0.10, 0.90) == pytest.approx((0.04, 0.96))
    assert P.drift([100, 100, 100, 100], [92, 91, 90, 92], 0.05) == (True, 0.0875)
    assert P.drift([100, 100, 100, 100], [98, 98, 98, 98], 0.05)[0] is False


def weekly_price(n=300, seed=1):
    r = np.random.default_rng(seed)
    t = np.arange(n)
    return 2000 * np.exp(0.25 * np.sin(2 * np.pi * t / 52) + np.cumsum(r.normal(0, 0.02, n)) + r.normal(0, 0.03, n))


def test_pipeline_beats_baseline_with_calibrated_intervals():  # NFR-MKT-AIQ-001/002
    res = P.run_series(list(weekly_price()), "PRICE", "WEEKLY")
    assert not res.baseline and res.mase < 1 and res.model != "seasonal_naive"
    assert 0.70 <= res.coverage80 <= 0.90
    # RC-039: a volatile price is routed to Holt-Winters, LightGBM (no weather here) and Chronos (not loaded here)
    assert res.report["regime"] == "VOLATILE" and res.report["weather"] is False
    assert {c["model"] for c in res.report["candidates"]} == {"seasonal_naive", "holt_winters", "lightgbm"}
    assert res.report["training"]["calibration_folds"] == 16 and len(res.point) == 8
    with pytest.raises(ValueError, match="INSUFFICIENT_HISTORY"):
        P.run_series(list(weekly_price(80)), "PRICE", "WEEKLY")


def test_price_routing():  # RC-039 three tiers
    steady = [3000.0 * (1 + 0.01 * np.sin(i)) for i in range(200)]  # MSP-anchored grain: CV well under 0.05
    assert P.route(steady, "PRICE", "WEEKLY")[0] == "STEADY"
    res = P.run_series(steady, "PRICE", "WEEKLY")
    assert {c["model"] for c in res.report["candidates"]} == {"seasonal_naive", "moving_average", "holt_winters"}
    assert P.route(list(weekly_price()), "PRICE", "WEEKLY")[0] == "VOLATILE"
    stale = list(weekly_price()) + [None]  # the latest week had no trading: no flat forward-fill (BR-MKT-003)
    assert P.route(stale, "PRICE", "WEEKLY") == ("STALE", {"trailing_missing_periods": 1})
    with pytest.raises(ValueError, match="STALE"):
        P.run_series(stale, "PRICE", "WEEKLY")
    assert P.route([1.0, None], "ARRIVAL", "WEEKLY")[0] == "ALL"  # arrivals and demand keep the full set


def test_weather_model_uses_only_past_weather():  # RC-039
    n = 300
    r = np.random.default_rng(3)
    rain = r.gamma(1.0, 20.0, n + 1)
    price = weekly_price(n) * np.exp(0.004 * np.convolve(rain, np.ones(4), "full")[:n])  # prices follow past rain
    w = np.column_stack([rain, np.full(n + 1, 30.0), np.full(n + 1, np.nan), np.full(n + 1, np.nan)])
    res = P.run_series(list(price), "PRICE", "WEEKLY", weather=w)
    assert res.report["weather"] is True and "lightgbm_weather" in {c["model"] for c in res.report["candidates"]}
    f = P.weather_features(w[:10], 52)
    assert np.isnan(f[0]).all() and f[5, 0] == rain[4]  # row t sees weather up to t-1, never t itself
    poisoned = w.copy()
    poisoned[200:, 0] = 1e6  # changing weather from period 200 on cannot change features before 201
    assert np.array_equal(P.weather_features(poisoned, 52)[:201], P.weather_features(w, 52)[:201], equal_nan=True)


# ------------------------------------------------------------------ service
def fake_market(series: dict[str, np.ndarray], start: date):
    """GetSeries stand-in: weekly periods (Mondays) from `start`; NaN → missing. Weather measures: none."""
    async def fetch(series_id, granularity, frm, to, measure):
        if measure not in ("modal", "arrivals"):
            return []
        y = series[series_id]
        out = []
        for i, v in enumerate(y):
            p = start + timedelta(weeks=i)
            if frm <= p <= to:
                out.append((p.isoformat(), None if np.isnan(v) else float(v)))
        return out
    return fetch


def env(data):
    return {"id": uid(), "data": data}


def tx(client, fn):
    async def go():
        async with client.app_state.sessionmaker() as s, s.begin():
            return await fn(s)
    return client.portal.call(go)


def test_training_run_publishes_and_supersedes(client, keys, db):  # FR-MKT-009/010, Q-MKT-011, API-10-001..003
    f = client.app_state.forecast
    end = last_full_week(TODAY)
    n = 300
    start = end - timedelta(weeks=n - 1)
    r = np.random.default_rng(4)
    arrivals = r.poisson(0.6, n) * r.gamma(2, 30, n)
    f.fetch = fake_market({"tomato:KOLAR:modal": weekly_price(n), "tomato:KOLAR:arrivals": arrivals,
                           "onion:LSG:modal": weekly_price(60), "onion:LSG:arrivals": np.full(60, 5.0)}, start)
    tx(client, lambda s: f.on_price_ingested(s, env({"series_id": "tomato:KOLAR:modal"})))
    tx(client, lambda s: f.on_price_ingested(s, env({"series_id": "onion:LSG:modal"})))
    admin = keys.headers(uid(), roles=["admin"])
    run = client.post("/api/v1/admin/forecasting/runs", headers=admin)
    assert run.status_code == 202
    assert client.post("/api/v1/admin/forecasting/runs", headers=admin).status_code == 409  # one active run
    status = client.portal.call(f.execute_run, run.json()["run_id"], None, TODAY)
    assert status == "SUCCEEDED"
    runs = client.get("/api/v1/admin/forecasting/runs", headers=admin).json()["items"]
    assert runs[0]["status"] == "succeeded" and runs[0]["series_count"] == 2
    assert {s["series_id"] for s in runs[0]["error"]["skipped"]} == {"onion:LSG:modal", "onion:LSG:arrivals"}
    events = [r[0]["data"] for r in db.execute("SELECT payload FROM outbox_events WHERE event_type = "
                                               "'forecast.forecast.published.v1' ORDER BY seq")]
    price = next(e for e in events if e["series_id"] == "tomato:KOLAR:modal")
    assert price["kind"] == "price" and price["granularity"] == "weekly" and price["baseline"] is False
    h0 = price["horizon"][0]
    assert h0["step"] == 1 and h0["period"] == (end + timedelta(weeks=1)).isoformat()
    assert h0["lo95"] <= h0["lo80"] <= h0["mean"] <= h0["hi80"] <= h0["hi95"]
    arr = next(e for e in events if e["series_id"] == "tomato:KOLAR:arrivals")
    assert arr["kind"] == "arrival" and arr["model"] in ("seasonal_naive", "croston", "sba", "tsb")
    assert min(h["lo95"] for h in arr["horizon"]) >= 0
    rep = client.get("/api/v1/admin/forecasting/series/tomato:KOLAR:modal/selection", headers=admin).json()
    assert rep["chosen_model"] == price["model"] and len(rep["backtests"]) == 3  # RC-039 volatile route
    assert rep["forecast"]["status"] == "published" and "smaller than the usual error" in rep["report"]["explanation"]
    assert db.execute("SELECT classification FROM series_registry WHERE series_id = 'tomato:KOLAR:arrivals'"
                      ).fetchone()[0] == "INTERMITTENT"
    # a second run supersedes: one current forecast per series and granularity
    run2 = client.post("/api/v1/admin/forecasting/runs", headers=admin, json={"series_ids": ["tomato:KOLAR:arrivals"]})
    client.portal.call(f.execute_run, run2.json()["run_id"], ["tomato:KOLAR:arrivals"], TODAY)
    assert db.execute("SELECT count(*), count(*) FILTER (WHERE is_current) FROM forecasts "
                      "WHERE series_id = 'tomato:KOLAR:arrivals'").fetchone() == (2, 1)
    assert client.post("/api/v1/admin/forecasting/runs", headers=admin,
                       json={"series_ids": ["nope:X:modal"]}).status_code == 422
    # RC-039 incremental: nothing new → nothing recomputed; a new week for one series → only that series
    def incremental():
        rid = tx(client, lambda s: f.start_run(s, "INCREMENTAL"))["run_id"]
        client.portal.call(lambda: f.execute_run(rid, None, TODAY, incremental=True))
        return json.loads(db.execute("SELECT error FROM training_runs WHERE id = %s", (rid,)).fetchone()[0])
    before = db.execute("SELECT count(*) FROM forecasts").fetchone()[0]
    notes = incremental()
    assert notes["unchanged"] == 4 and notes["published"] == 0
    assert db.execute("SELECT count(*) FROM forecasts").fetchone()[0] == before
    nxt = TODAY + timedelta(weeks=1)
    f.fetch = fake_market({"tomato:KOLAR:modal": np.append(weekly_price(n), 2100.0),
                           "tomato:KOLAR:arrivals": np.append(arrivals, 0), "onion:LSG:modal": weekly_price(60),
                           "onion:LSG:arrivals": np.full(60, 5.0)}, start)
    rid = tx(client, lambda s: f.start_run(s, "INCREMENTAL"))["run_id"]
    client.portal.call(lambda: f.execute_run(rid, None, nxt, incremental=True))
    notes = db.execute("SELECT error, series_count FROM training_runs WHERE id = %s", (rid,)).fetchone()
    assert notes[1] == 2 and json.loads(notes[0])["unchanged"] == 2  # the tomato pair recomputed; the onion pair (skipped) not
    assert client.get("/api/v1/admin/forecasting/runs", headers=keys.headers(uid())).status_code == 403
    assert client.get("/api/v1/admin/forecasting/series/x:y:modal/selection", headers=admin).status_code == 404


def test_dealer_demand_and_drift(client, keys, db, monkeypatch):  # FR-MKT-016, Q-MKT-012/013, FR-MKT-013
    f = client.app_state.forecast
    for k in range(3):
        tx(client, lambda s, k=k: f.on_inquiry(s, env({"inquiry_id": uid(), "dealer_id": uid(), "farmer_id": uid(),
                                                       "category": "seed", "district_code": "KA-KLR",
                                                       "occurred_at": f"2026-12-1{4 + k}T10:00:00Z"})))
    assert db.execute("SELECT week_start, inquiry_count FROM demand_signals").fetchall() == [(date(2026, 12, 14), 3)]
    assert tx(client, lambda s: f.zero_share(s, "KA-KLR", "SEED")) == pytest.approx(103 / 104)
    assert db.execute("SELECT kind FROM series_registry WHERE series_id = 'demand:KA-KLR:seed'").fetchone()[0] == "DEMAND"
    run = tx(client, lambda s: f.start_run(s, "MANUAL", ["demand:KA-KLR:seed"]))
    client.portal.call(f.execute_run, run["run_id"], ["demand:KA-KLR:seed"], TODAY)
    skipped = db.execute("SELECT error FROM training_runs WHERE id = %s", (run["run_id"],)).fetchone()[0]
    assert "INSUFFICIENT_HISTORY: 1 < 26" in skipped  # forecastable after 26 weeks

    # drift: a current weekly price forecast whose last 4 weeks miss by far more than its backtest MAPE
    end = last_full_week(TODAY)
    n = 300
    start = end - timedelta(weeks=n - 1)
    y = weekly_price(n)
    f.fetch = fake_market({"tomato:KOLAR:modal": y, "tomato:KOLAR:arrivals": np.full(n, 10.0)}, start)
    tx(client, lambda s: f.on_price_ingested(s, env({"series_id": "tomato:KOLAR:modal"})))
    sel, fc = uuid.uuid4(), uuid.uuid4()
    rid = tx(client, lambda s: f.start_run(s, "MANUAL", ["tomato:KOLAR:modal"]))["run_id"]
    horizon = [{"step": i + 1, "period": (end - timedelta(weeks=5 - i)).isoformat(),
                "mean": float(y[min(n - 6 + i, n - 1)]) * 1.3, "lo80": 0, "hi80": 0, "lo95": 0, "hi95": 0}
               for i in range(8)]
    db.execute("UPDATE training_runs SET status = 'SUCCEEDED' WHERE id = %s", (rid,))
    db.execute("INSERT INTO model_selections (id, run_id, series_id, granularity, chosen_model, mase, report, created_at) "
               "VALUES (%s, %s, 'tomato:KOLAR:modal', 'WEEKLY', 'arima', 0.5, '{\"mape\": 0.05}', now() - interval '6 weeks')",
               (sel, rid))
    db.execute("INSERT INTO forecasts (id, series_id, granularity, selection_id, status, model_version, mlflow_run_id, "
               "horizon, is_current, published_at) VALUES (%s, 'tomato:KOLAR:modal', 'WEEKLY', %s, 'PUBLISHED', 'x', 'r', "
               "%s, true, now())", (fc, sel, json.dumps(horizon)))
    hits = client.portal.call(f.drifted, TODAY)
    assert [h["series_id"] for h in hits] == ["tomato:KOLAR:modal"] and hits[0]["mape_4w"] > 0.2
    calls = []

    async def fake_execute(run_id, ids, today=None):
        calls.append(ids)
        return "SUCCEEDED"
    monkeypatch.setattr(f, "execute_run", fake_execute)
    assert client.portal.call(f.retrain_drifted, TODAY) is not None and calls == [["tomato:KOLAR:modal"]]
    assert db.execute("SELECT trigger FROM training_runs ORDER BY created_at DESC LIMIT 1").fetchone()[0] == "DRIFT"
    # BR-MKT-007 drift.max_per_day = 1 (TC-MKT-046/047): a series retrained within the day is not retrained again
    db.execute("UPDATE model_selections SET created_at = now() - interval '23 hours' WHERE id = %s", (sel,))
    assert client.portal.call(f.drifted, TODAY) == []
    db.execute("UPDATE model_selections SET created_at = now() - interval '25 hours' WHERE id = %s", (sel,))
    assert [h["series_id"] for h in client.portal.call(f.drifted, TODAY)] == ["tomato:KOLAR:modal"]


def test_retraining_schedule_and_drift_threshold_boundaries():  # BR-MKT-007, TC-MKT-042 … 045
    from datetime import datetime

    from app.main import IST, next_weekly
    from app.settings import ForecastSettings
    spec = ForecastSettings().training_schedule_ist
    assert spec == "SUN 02:00"
    sat_night = datetime(2026, 12, 19, 23, 0, tzinfo=IST)  # a Saturday
    run = next_weekly(sat_night, spec)
    assert (run.weekday(), run.hour, run.minute) == (6, 2, 0)  # Sunday 02:00 IST exactly (TC-MKT-042)
    assert next_weekly(run, spec) == run + timedelta(days=7)  # never a later hour such as 03:00 (TC-MKT-043)
    # drift.threshold = +50 % MAPE: exactly 50 % above the backtest MAPE is allowed, 51 % triggers (TC-MKT-044/045)
    assert P.drift([100] * 4, [70] * 4, 0.20)[0] is False  # 4-week MAPE 0.30 = 0.20 × 1.50
    assert P.drift([100] * 4, [69.8] * 4, 0.20)[0] is True  # 0.302 = 0.20 × 1.51


def test_unreported_arrivals_are_not_forecast():  # RC-039: an unreported week is unknown, not a zero
    sparse = [None] * 300 + [40.0, None, None, 55.0] + [None] * 100
    with pytest.raises(ValueError, match="INSUFFICIENT_HISTORY: arrivals reported in 2 of"):
        P.run_series(sparse, "ARRIVAL", "WEEKLY")
    full = list(np.random.default_rng(4).gamma(4, 10, 160))
    assert P.run_series(full, "ARRIVAL", "WEEKLY").model
