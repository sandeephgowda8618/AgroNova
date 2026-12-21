"""Prototype of market-data and forecasting logic (AGN-DOC-17). Real implementations of validation, aggregation,
intermittency, candidate models, rolling-origin backtest, interval calibration, selection and drift."""
import warnings, time, math
import numpy as np, pandas as pd

warnings.filterwarnings("ignore")
OUTLIER_BAND = (0.2, 5.0)        # BR-MKT-001
MIN_FOLDS, MAX_MASE = 8, 1.0     # BR-MKT-005
MIN_WEEKS = 104
ZERO_SHARE = 0.30                # BR-MKT-006
DRIFT = 0.50                     # BR-MKT-007
H, STEP, M = 8, 4, 52            # horizon (weeks), fold step, season length


# ---- validation (BR-MKT-001) ---------------------------------------------------------------------
def validate(df):
    """df: daily rows (trade_date, market, commodity, variety, grade, min, max, modal, arrivals_t).
    Returns (valid, quarantine) where quarantine has a 'check' column naming the failed check."""
    df = df.sort_values("trade_date").copy()
    checks = pd.Series("", index=df.index)
    def fail(mask, name): checks[mask & (checks == "")] = name
    fail(df[["trade_date", "market", "commodity", "variety", "grade"]].isna().any(axis=1), "KEY_MISSING")
    fail(df["trade_date"] > pd.Timestamp("2026-12-20"), "FUTURE_DATE")
    fail(~((df["min"] > 0) & (df["modal"] > 0) & (df["max"] > 0)), "NON_POSITIVE_PRICE")
    fail(~((df["min"] <= df["modal"]) & (df["modal"] <= df["max"])), "MIN_MODAL_MAX_ORDER")
    fail(df["arrivals_t"] < 0, "NEGATIVE_ARRIVALS")
    # outlier band against the trailing 30-day median of *previously valid* modal prices of the same series
    key = ["market", "commodity"]
    ok = checks == ""
    med = (df[ok].set_index("trade_date").groupby(key)["modal"]
           .transform(lambda s: s.rolling("30D", closed="left").median()))
    med = pd.Series(med.values, index=df[ok].index).reindex(df.index)
    ratio = df["modal"] / med
    fail(ratio.notna() & (ratio < OUTLIER_BAND[0]), "OUTLIER_LOW")
    fail(ratio.notna() & (ratio > OUTLIER_BAND[1]), "OUTLIER_HIGH")
    q = df[checks != ""].assign(check=checks[checks != ""])
    return df[checks == ""], q


# ---- aggregation (resolves OQ-SQL-02) -------------------------------------------------------------
def daily_series(valid):
    """One value per (market, commodity, day): arrivals-weighted mean of modal prices across varieties and grades;
    when no row of the day reports arrivals, the median modal price. Arrivals are summed."""
    def agg(g):
        w = g["arrivals_t"].fillna(0)
        price = float((g["modal"] * w).sum() / w.sum()) if w.sum() > 0 else float(g["modal"].median())
        arr = float(g["arrivals_t"].sum()) if g["arrivals_t"].notna().any() else np.nan
        return pd.Series({"price": price, "arrivals_t": arr, "rows": len(g)})
    return valid.groupby(["market", "commodity", "trade_date"]).apply(agg).reset_index()


def weekly(daily):
    """ISO weeks (Monday start). Price: arrivals-weighted mean of the daily values (plain mean if no arrivals).
    Arrivals: sum of reported days; a week with no report at all is missing (NaN), not zero."""
    d = daily.set_index("trade_date")
    def agg(g):
        w = g["arrivals_t"].fillna(0)
        p = float((g["price"] * w).sum() / w.sum()) if w.sum() > 0 else float(g["price"].mean())
        return pd.Series({"price": p, "arrivals_t": g["arrivals_t"].sum(min_count=1), "days": len(g)})
    wk = d.groupby(pd.Grouper(freq="W-SUN")).apply(lambda g: agg(g) if len(g) else pd.Series({"price": np.nan, "arrivals_t": np.nan, "days": 0}))
    return wk


def fill_price_gaps(s, max_gap=2):
    """Gaps of ≤ 2 weeks are linearly interpolated for model input and flagged; longer gaps are left and the
    series is trained only on the segment after the last long gap."""
    isna = s.isna()
    run = isna.groupby((~isna).cumsum()).transform("sum")
    long_gap = isna & (run > max_gap)
    start = s.index[0] if not long_gap.any() else s.index[np.where(long_gap)[0][-1] + 1]
    seg = s[start:]
    imputed = seg.isna()
    return seg.interpolate(limit_area="inside"), imputed


# ---- intermittency (BR-MKT-006) -------------------------------------------------------------------
def classify_intermittent(arrivals):
    last = arrivals.iloc[-104:]
    zero_share = float(((last == 0) | last.isna()).mean())
    nz = last[(last > 0)]
    adi = len(last) / max(1, len(nz))
    cv2 = float((nz.std() / nz.mean()) ** 2) if len(nz) > 1 else 0.0
    sb = ("smooth" if adi < 1.32 and cv2 < 0.49 else "erratic" if adi < 1.32 else "intermittent" if cv2 < 0.49 else "lumpy")
    return zero_share >= ZERO_SHARE, {"zero_share": round(zero_share, 2), "adi": round(adi, 2), "cv2": round(cv2, 2), "syntetos_boylan": sb}


# ---- models: each returns (point[h], residual-based sigma or None) -----------------------------------
def m_seasonal_naive(y, h):
    return np.array([y[-M + (i % M)] for i in range(h)]) if len(y) >= M else np.repeat(y[-1], h)


def m_arima(y, h, log=True):
    from statsmodels.tsa.arima.model import ARIMA
    z = np.log(y) if log else y
    best = None
    for order in [(1, 1, 0), (0, 1, 1), (1, 1, 1), (2, 1, 1)]:
        try:
            r = ARIMA(z, order=order).fit()
            if best is None or r.aic < best.aic: best = r
        except Exception: pass
    f = best.forecast(h)
    return np.exp(f) if log else f


def fourier(n, start, K=3, m=M):
    t = np.arange(start, start + n)
    return np.column_stack([f(2 * np.pi * k * t / m) for k in range(1, K + 1) for f in (np.sin, np.cos)])


def m_sarimax_fourier(y, h):
    """Weekly seasonality via Fourier terms (K = 3) with ARIMA(1,1,1) errors, on log prices. Used instead of
    SARIMA with s = 52, which is slow and unstable on weekly data."""
    from statsmodels.tsa.statespace.sarimax import SARIMAX
    X = fourier(len(y), 0); Xf = fourier(h, len(y))
    r = SARIMAX(np.log(y), exog=X, order=(1, 1, 1)).fit(disp=False)
    return np.exp(r.forecast(h, exog=Xf))


def m_holt_winters(y, h):
    from statsmodels.tsa.holtwinters import ExponentialSmoothing
    r = ExponentialSmoothing(np.log(y), trend="add", damped_trend=True, seasonal="add", seasonal_periods=M).fit()
    return np.exp(r.forecast(h))


def lag_features(y, lags=(1, 2, 3, 4, 8, 13, 26, 52)):
    df = pd.DataFrame({"y": np.log(y)})
    for l in lags: df[f"lag{l}"] = df["y"].shift(l)
    df["roll4"] = df["y"].shift(1).rolling(4).mean(); df["woy"] = np.arange(len(y)) % M
    return df


def m_lightgbm(y, h):
    """Direct multi-horizon: one model per horizon on lagged log prices."""
    import lightgbm as lgb
    df = lag_features(y)
    out = []
    for k in range(1, h + 1):
        d = df.copy(); d["target"] = d["y"].shift(-k + 1)    # predict y[t+k-1] from features known at t-1
        feats = [c for c in d.columns if c.startswith("lag") or c in ("roll4", "woy")]
        tr = d.dropna()
        mdl = lgb.LGBMRegressor(n_estimators=200, learning_rate=0.05, num_leaves=15, min_child_samples=10, verbose=-1).fit(tr[feats], tr["target"])
        last = lag_features(np.append(y, [y[-1]]))[feats].iloc[[-1]].copy()     # features for the next step
        last["woy"] = (len(y) + k - 1) % M
        out.append(float(np.exp(mdl.predict(last)[0])))
    return np.array(out)


def croston(y, h, alpha=0.1, variant="croston"):
    """Croston, SBA (bias-corrected) and TSB (probability-updating) for intermittent series."""
    y = np.nan_to_num(np.asarray(y, float))
    nz = np.where(y > 0)[0]
    if len(nz) == 0: return np.zeros(h)
    if variant == "tsb":
        p, z = (y > 0).mean(), y[nz].mean()
        for v in y:
            p = p + alpha * ((v > 0) - p)
            if v > 0: z = z + alpha * (v - z)
        return np.repeat(p * z, h)
    z, q, last = y[nz[0]], (nz[0] + 1), nz[0]
    for i in nz[1:]:
        z = z + alpha * (y[i] - z); q = q + alpha * ((i - last) - q); last = i
    f = z / q * ((1 - alpha / 2) if variant == "sba" else 1)
    return np.repeat(f, h)


PRICE_MODELS = {"seasonal_naive": m_seasonal_naive, "arima": m_arima, "sarimax_fourier": m_sarimax_fourier,
                "holt_winters": m_holt_winters, "lightgbm": m_lightgbm}
INTERMITTENT_MODELS = {"seasonal_naive": m_seasonal_naive, "croston": lambda y, h: croston(y, h),
                       "sba": lambda y, h: croston(y, h, variant="sba"), "tsb": lambda y, h: croston(y, h, variant="tsb")}


# ---- backtest, MASE, intervals ---------------------------------------------------------------------
def mase_scale(train):
    d = np.abs(train[M:] - train[:-M]); return float(np.mean(d)) if len(d) else float(np.mean(np.abs(np.diff(train))))


def backtest(y, model, folds=MIN_FOLDS, h=H, step=STEP):
    """Rolling origin: the last fold ends at the series end; origins step back 'step' weeks."""
    y = np.asarray(y, float); n = len(y)
    res, mases, times = [], [], []
    for f in range(folds):
        cut = n - h - (folds - 1 - f) * step
        tr, te = y[:cut], y[cut:cut + h]
        t0 = time.perf_counter(); fc = model(tr, h); times.append(time.perf_counter() - t0)
        e = te - fc; res.append(e)
        scale = mase_scale(tr) or 1e-9
        mases.append(float(np.mean(np.abs(e)) / scale))
    return {"mase": float(np.mean(mases)), "residuals": np.array(res), "fit_s": float(np.mean(times))}


def interval_quantiles(residuals, levels=(0.80, 0.95)):
    """Per-horizon empirical residual quantiles from the backtest (split-conformal style)."""
    out = {}
    for lv in levels:
        a = (1 - lv) / 2
        out[lv] = (np.quantile(residuals, a, axis=0), np.quantile(residuals, 1 - a, axis=0))
    return out


def select(y, models, folds=MIN_FOLDS):
    """FR-MKT-010 / BR-MKT-005: lowest backtest MASE wins; published only if MASE < 1, else seasonal naive (baseline)."""
    report = {name: backtest(y, fn, folds) for name, fn in models.items()}
    best = min(report, key=lambda k: report[k]["mase"])
    published = best if report[best]["mase"] < MAX_MASE and best != "seasonal_naive" else "seasonal_naive"
    return published, best, report


def drift(recent_actual, recent_fc, backtest_mape):
    mape = float(np.mean(np.abs((recent_actual - recent_fc) / recent_actual)))
    return mape > backtest_mape * (1 + DRIFT), round(mape, 3)


def explain(series_name, model, mase, trained, horizon_values, unit="Rs/quintal"):
    names = {"arima": "ARIMA", "sarimax_fourier": "seasonal ARIMA (SARIMAX with yearly terms)", "holt_winters": "Holt-Winters",
             "lightgbm": "LightGBM", "seasonal_naive": "same week last year (baseline)", "croston": "Croston", "sba": "SBA", "tsb": "TSB"}
    better = round((1 - mase) * 100)
    q = (f"its errors were about {better}% smaller than the usual error of repeating last year's price" if mase < 1
         else "it did no better than repeating last year's price, so last year's price is shown")
    return (f"{series_name}: forecast by {names[model]}, trained on {trained}. In past tests {q}. "
            f"Expected in 4 weeks: {horizon_values[3]:,.0f} {unit}.")
