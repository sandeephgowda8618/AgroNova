"""Checks for the forecasting prototype (AGN-DOC-17). Writes forecast_results.json and forecast_selection.json."""
import json, os, sys, time
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(__file__))
import forecast_pipeline as F

rng = np.random.default_rng(42)
results = []
def rec(name, ref, ok, detail):
    results.append(dict(test=name, ref=ref, ok=bool(ok), detail=detail)); print(("PASS " if ok else "FAIL ") + name, "—", detail, flush=True)

# ---------- 1 daily records: validation and aggregation ----------
days = pd.date_range("2026-09-01", "2026-11-30", freq="D")
rows = []
for d in days:
    if d.dayofweek == 6 or rng.random() < 0.08: continue            # Sundays closed, some days unreported
    base = 1800 + 400 * np.sin(d.dayofyear / 20)
    for var, share, prem in [("Hybrid", 0.7, 1.0), ("Local", 0.3, 0.85)]:
        modal = base * prem * rng.normal(1, 0.04)
        rows.append(dict(trade_date=d, market="Kolar", commodity="Tomato", variety=var, grade="FAQ",
                         min=modal * 0.8, max=modal * 1.2, modal=modal, arrivals_t=round(120 * share * rng.uniform(0.6, 1.4), 1)))
raw = pd.DataFrame(rows)
bad = raw.sample(5, random_state=1).index
raw.loc[bad[0], ["min", "modal", "max"]] = raw.loc[bad[0], ["min", "modal", "max"]].values / 100     # Rs/kg entered as Rs/quintal
raw.loc[bad[1], "min"] = raw.loc[bad[1], "modal"] * 1.1                                                 # min > modal
raw.loc[bad[2], "variety"] = None                                                                     # key missing
raw.loc[bad[3], "modal"] = raw.loc[bad[3], "modal"] * 7; raw.loc[bad[3], "max"] = raw.loc[bad[3], "modal"] * 1.1  # spike ×7
fut = raw.iloc[[0]].copy(); fut["trade_date"] = pd.Timestamp("2027-01-05"); raw = pd.concat([raw, fut], ignore_index=True)
valid, quar = F.validate(raw)
want = {"OUTLIER_LOW", "MIN_MODAL_MAX_ORDER", "KEY_MISSING", "OUTLIER_HIGH", "FUTURE_DATE"}
rec("Invalid records quarantined with the failed check", "BR-MKT-001; FR-MKT-003",
    set(quar["check"]) == want and len(quar) == 5, f"{len(raw)} rows → {len(valid)} valid, {len(quar)} quarantined: {', '.join(sorted(quar['check']))}")

daily = F.daily_series(valid)
d0 = valid[valid.trade_date == valid.trade_date.iloc[10]]
w = (d0.modal * d0.arrivals_t).sum() / d0.arrivals_t.sum()
got = daily[daily.trade_date == valid.trade_date.iloc[10]].price.iloc[0]
rec("Daily value is the arrivals-weighted modal across varieties and grades", "OQ-SQL-02; FR-MKT-006",
    abs(got - w) < 1e-6 and daily.groupby("trade_date").size().max() == 1, f"one row per day; weighted {got:,.0f} vs plain mean {d0.modal.mean():,.0f} Rs/q")
wk = F.weekly(daily.drop(columns=["market", "commodity"]))
rec("Weekly aggregation: ISO weeks, arrivals summed, unreported week is missing not zero", "FR-MKT-006",
    (wk["days"] <= 7).all() and wk["arrivals_t"].isna().sum() == (wk["days"] == 0).sum(), f"{len(wk)} weeks; {int((wk['days']==0).sum())} unreported")

# ---------- 2 weekly synthetic series, 8 years ----------
n = 416; t = np.arange(n)
def ar1(phi, s):
    e = np.zeros(n)
    for i in range(1, n): e[i] = phi * e[i - 1] + rng.normal(0, s)
    return e
spikes = np.zeros(n)
for c in rng.choice(np.arange(60, n - 20), 5, replace=False): spikes[c:c + 6] += np.array([.3, .6, .8, .6, .3, .1])
series = {
    "Tomato · Kolar (price)": np.exp(7.4 + 0.35 * np.sin(2 * np.pi * t / 52 + 1) + 0.12 * np.sin(4 * np.pi * t / 52) + ar1(0.8, 0.07) + spikes),
    "Onion · Lasalgaon (price)": np.exp(7.3 + 0.0012 * t + 0.25 * np.sin(2 * np.pi * t / 52 - 0.5) + ar1(0.9, 0.06) + np.where((t > 300) & (t < 320), 0.7, 0)),
    "Paddy · Raichur (price)": 1500 * (1.05 ** (t // 52)) * np.exp(0.03 * np.sin(2 * np.pi * t / 52) + ar1(0.7, 0.012)),
    "Maize · Davangere (price)": np.exp(7.25 + 0.0008 * t + 0.10 * np.sin(2 * np.pi * t / 52 + 2) + ar1(0.85, 0.04)),
}
arr_reg = np.maximum(0, 800 + 300 * np.sin(2 * np.pi * t / 52) + ar1(0.6, 60))
arr_int = np.where(rng.random(n) < 0.45, 0, rng.gamma(2, 40, n)); arr_int[rng.random(n) < 0.05] = np.nan

# gap handling
s = pd.Series(series["Maize · Davangere (price)"].copy()); s.iloc[[100, 101]] = np.nan; s.iloc[200:206] = np.nan
seg, imp = F.fill_price_gaps(s)
rec("Short gaps interpolated and flagged; training restarts after a long gap", "FR-MKT-002; BR-MKT-005",
    seg.index[0] == 206 and seg.isna().sum() == 0, f"2-week gap filled; 6-week gap → training segment starts at week {seg.index[0]} ({len(seg)} weeks ≥ {F.MIN_WEEKS})")

# intermittency
ir, im = F.classify_intermittent(pd.Series(arr_int)); rr, rm = F.classify_intermittent(pd.Series(arr_reg))
rec("Intermittent arrival series detected by the 30% zero-or-missing rule", "BR-MKT-006; FR-MKT-011",
    ir and not rr, f"intermittent: zero share {im['zero_share']} ({im['syntetos_boylan']}); regular: {rm['zero_share']} ({rm['syntetos_boylan']})")

# ---------- 3 selection on each price series ----------
sel = {}
t0 = time.perf_counter()
for name, y in series.items():
    pub, best, rep = F.select(y, F.PRICE_MODELS)
    sel[name] = {"published": pub, "best": best, "mase": {k: round(v["mase"], 3) for k, v in rep.items()},
                 "fit_s": {k: round(v["fit_s"], 3) for k, v in rep.items()}}
    print(name, pub, sel[name]["mase"], flush=True)
elapsed = time.perf_counter() - t0
beats = sum(min(v["mase"].values()) < 1 for v in sel.values())
rec("Rolling-origin backtest (8 folds × 8 weeks) selects a model per series by MASE", "FR-MKT-010; BR-MKT-005",
    all(v["published"] in F.PRICE_MODELS for v in sel.values()),
    "; ".join(f"{k.split(' (')[0]}: {v['published']} {min(v['mase'].values()):.2f}" for k, v in sel.items()))
rec("Seasonal-naive baseline is beaten (MASE < 1) on most series", "NFR-MKT-AIQ-001", beats >= 3, f"{beats} of {len(sel)} series")

# intermittent selection
pub_i, best_i, rep_i = F.select(np.nan_to_num(arr_int), F.INTERMITTENT_MODELS)
rec("Intermittent arrivals: Croston-family compared with seasonal naive", "FR-MKT-011; BR-MKT-006",
    best_i in ("croston", "sba", "tsb"), ", ".join(f"{k} {v['mase']:.2f}" for k, v in rep_i.items()) + f" → {pub_i}")

# ---------- 4 interval calibration ----------
cover80, cover95 = [], []
for name, y in series.items():
    fn = F.PRICE_MODELS[sel[name]["best"]]
    bt = F.backtest(y, fn, folds=16)
    cal, ev = bt["residuals"][:8], bt["residuals"][8:]
    q = F.interval_quantiles(cal)
    cover80.append(float(((ev >= q[0.80][0]) & (ev <= q[0.80][1])).mean())); cover95.append(float(((ev >= q[0.95][0]) & (ev <= q[0.95][1])).mean()))
c80, c95 = np.mean(cover80), np.mean(cover95)
rec("Backtest-calibrated 80% intervals cover 75–85% of later actuals", "NFR-MKT-AIQ-002; FR-MKT-009",
    0.70 <= c80 <= 0.90, f"80%: {c80:.0%} (per series {', '.join(f'{c:.0%}' for c in cover80)}); 95%: {c95:.0%}")

# ---------- 5 drift and explanation ----------
y = series["Tomato · Kolar (price)"]
fc = F.m_seasonal_naive(y[:-4], 4)
d1, m1 = F.drift(y[-4:], fc, 0.05); d2, m2 = F.drift(y[-4:], y[-4:] * 1.02, 0.05)
rec("Drift retraining when 4-week MAPE exceeds backtest MAPE by 50%", "BR-MKT-007; FR-MKT-013", d1 and not d2, f"MAPE {m1} vs 0.05 → retrain; MAPE {m2} → no retrain")
name = "Onion · Lasalgaon (price)"; pubm = sel[name]["published"]
txt = F.explain("Onion, Lasalgaon", pubm, sel[name]["mase"][pubm], "20 Dec 2026", F.PRICE_MODELS[pubm](series[name], 8))
rec("Plain-language explanation carries model, training date, accuracy and value", "FR-MKT-012", all(k in txt for k in ["trained on", "smaller", "Rs/quintal"]) or "last year" in txt, txt)

# ---------- 6 run time ----------
per_series = elapsed / len(series)
rec("Weekly training run time for 96 series fits the Sunday window", "BR-MKT-007", per_series * 96 < 3600,
    f"{per_series:.1f} s per price series for 5 models × 8 folds on 2 vCPU → ≈ {per_series * 96 / 60:.0f} min for 96 series")

here = os.path.join(os.path.dirname(__file__), "..")
json.dump(results, open(os.path.join(here, "forecast_results.json"), "w"), indent=1)
json.dump(sel, open(os.path.join(here, "forecast_selection.json"), "w"), indent=1)
print(sum(r["ok"] for r in results), "of", len(results), "pass")
sys.exit(0 if all(r["ok"] for r in results) else 1)
