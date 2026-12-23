"""Series preparation, candidate models, rolling-origin backtest, interval calibration and selection (AGN-DOC-17
§5–§10). Pure functions on numpy arrays, run in a worker thread by the service; ported from proto/forecast_pipeline.py.

Conventions: prices are modelled on the log scale and arrivals on log1p, so every statistical model works in a
transformed space ("z") and forecasts are transformed back; Chronos-Bolt and the Croston family work on raw values.
Interval errors are taken on the same scale, so price intervals widen with the price level (OQ-MKT-04).
"""
from __future__ import annotations

import math
import time
import warnings
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

warnings.filterwarnings("ignore")

MAX_MASE = 1.0  # BR-MKT-005
ZERO_SHARE = 0.30  # BR-MKT-006
DRIFT = 0.50  # BR-MKT-007
TIE = 0.02  # §8: within 0.02 the simpler model wins
CROSTON_ALPHAS = (0.05, 0.1, 0.2, 0.3)  # §6


@dataclass(frozen=True)
class Plan:
    """Backtest geometry per granularity (§8). Demand series use shorter steps (FR-MKT-016: forecastable after
    26 weeks; RC-017)."""
    season: int
    horizon: int
    step: int
    folds: int
    calib_folds: int
    min_history: int


PLANS = {"WEEKLY": Plan(52, 8, 4, 8, 16, 104), "MONTHLY": Plan(12, 6, 1, 8, 16, 36),
         "DEMAND": Plan(52, 4, 1, 8, 16, 26)}

# order of AGN-DOC-17 §7 = simplicity order for the tie rule
ORDER = ["seasonal_naive", "moving_average", "arima", "sarima", "sarimax_fourier", "holt_winters", "lightgbm",
         "lightgbm_weather", "chronos", "croston", "sba", "tsb"]
PLAIN = {"seasonal_naive": "same period last year (baseline)", "moving_average": "recent average", "arima": "ARIMA",
         "sarima": "seasonal ARIMA", "sarimax_fourier": "seasonal ARIMA (SARIMAX with yearly terms)",
         "holt_winters": "Holt-Winters", "lightgbm": "LightGBM", "lightgbm_weather": "LightGBM with local weather",
         "chronos": "Chronos-Bolt", "croston": "Croston", "sba": "SBA", "tsb": "TSB"}


# ------------------------------------------------------------------ preparation (§5, §6)
def fill_price_gaps(values: list[float | None], max_gap: int = 2) -> tuple[np.ndarray, np.ndarray, int]:
    """Gaps ≤ 2 periods are linearly interpolated and flagged; after a longer gap training starts at the next
    observation. Returns (segment, imputed mask, start index in the input)."""
    y = np.array([np.nan if v is None else float(v) for v in values])
    obs = np.where(~np.isnan(y))[0]
    if len(obs) == 0:
        return np.array([]), np.array([], bool), len(y)
    start, run = obs[0], 0
    for i in range(obs[0], obs[-1] + 1):  # only gaps followed by an observation move the start
        run = run + 1 if np.isnan(y[i]) else 0
        if run > max_gap:
            start = i + 1
    seg = y[start:]
    nz = np.where(~np.isnan(seg))[0]
    if len(nz) == 0:
        return np.array([]), np.array([], bool), len(y)
    seg = seg[: nz[-1] + 1]  # trailing gap: train on what is observed
    imputed = np.isnan(seg)
    if imputed.any():
        seg = seg.copy()
        seg[imputed] = np.interp(np.where(imputed)[0], nz, seg[nz])
    return seg, imputed, int(start)


def classify_intermittent(values: list[float | None], window: int = 104) -> tuple[bool, dict]:
    """BR-MKT-006: ≥ 30 % of the last 104 periods zero or missing; Syntetos–Boylan class for the report."""
    last = np.array([np.nan if v is None else float(v) for v in values[-window:]])
    if len(last) == 0:
        return False, {"zero_share": None}
    zero_share = float(((last == 0) | np.isnan(last)).mean())
    nz = last[last > 0]
    adi = len(last) / max(1, len(nz))
    cv2 = float((nz.std(ddof=1) / nz.mean()) ** 2) if len(nz) > 1 else 0.0
    sb = ("smooth" if adi < 1.32 and cv2 < 0.49 else "erratic" if adi < 1.32 else "intermittent" if cv2 < 0.49
          else "lumpy")
    return zero_share >= ZERO_SHARE, {"zero_share": round(zero_share, 3), "adi": round(adi, 2), "cv2": round(cv2, 2),
                                      "syntetos_boylan": sb}


# ------------------------------------------------------------------ candidate models (§7)
# ------------------------------------------------------------------ price routing (RC-039)
STEADY_CV = 0.05  # coefficient of variation below which a price is floor-bound (MSP-anchored grains and pulses)
CV_WINDOW = {"WEEKLY": 26, "MONTHLY": 12}


def route(values: list[float | None], kind: str, granularity: str) -> tuple[str, dict]:
    """Price regime: STALE (the latest period has no trading: BR-MKT-003, no flat forward-fill), STEADY (CV < 0.05
    over the last half-year) or VOLATILE. Insufficient history stays with run_series (plan.min_history)."""
    if kind != "PRICE":
        return "ALL", {}
    trailing = 0
    for v in reversed(values):
        if v is not None:
            break
        trailing += 1
    if not values or trailing >= 1:
        return "STALE", {"trailing_missing_periods": trailing}
    recent = np.array([v for v in values[-CV_WINDOW[granularity]:] if v is not None], float)
    cv = float(recent.std() / recent.mean()) if len(recent) > 2 and recent.mean() > 0 else math.inf
    return ("STEADY" if cv < STEADY_CV else "VOLATILE"), {"cv": None if math.isinf(cv) else round(cv, 4)}


def m_moving_average(z: np.ndarray, h: int, m: int) -> np.ndarray:
    """Flat at the mean of the last 4 weeks (3 months): the deterministic baseline for steady prices."""
    k = 4 if m == 52 else 3
    return np.full(h, float(np.mean(z[-k:])))


def m_seasonal_naive(z: np.ndarray, h: int, m: int) -> np.ndarray:
    return np.array([z[-m + (i % m)] for i in range(h)]) if len(z) >= m else np.repeat(z[-1], h)


def m_arima(z: np.ndarray, h: int, m: int) -> np.ndarray:
    from statsmodels.tsa.arima.model import ARIMA
    best = None
    for order in [(1, 1, 0), (0, 1, 1), (1, 1, 1), (2, 1, 1)]:  # by AIC
        try:
            r = ARIMA(z, order=order).fit()
            if best is None or r.aic < best.aic:
                best = r
        except Exception:
            continue
    if best is None:
        raise RuntimeError("no ARIMA order converged")
    return np.asarray(best.forecast(h))


def m_sarima(z: np.ndarray, h: int, m: int) -> np.ndarray:
    """Monthly only: seasonal period 12, orders from a small grid by AIC."""
    from statsmodels.tsa.statespace.sarimax import SARIMAX
    best = None
    for order, seasonal in [((1, 1, 0), (0, 1, 1, m)), ((0, 1, 1), (0, 1, 1, m)), ((1, 1, 1), (1, 0, 0, m))]:
        try:
            r = SARIMAX(z, order=order, seasonal_order=seasonal).fit(disp=False)
            if best is None or r.aic < best.aic:
                best = r
        except Exception:
            continue
    if best is None:
        raise RuntimeError("no SARIMA order converged")
    return np.asarray(best.forecast(h))


def fourier(n: int, start: int, k: int = 3, m: int = 52) -> np.ndarray:
    t = np.arange(start, start + n)
    return np.column_stack([f(2 * np.pi * j * t / m) for j in range(1, k + 1) for f in (np.sin, np.cos)])


def m_sarimax_fourier(z: np.ndarray, h: int, m: int) -> np.ndarray:
    """Weekly: ARIMA(1,1,1) errors with 3 pairs of yearly Fourier terms, in place of SARIMA with period 52."""
    from statsmodels.tsa.statespace.sarimax import SARIMAX
    r = SARIMAX(z, exog=fourier(len(z), 0, m=m), order=(1, 1, 1)).fit(disp=False)
    return np.asarray(r.forecast(h, exog=fourier(h, len(z), m=m)))


def m_holt_winters(z: np.ndarray, h: int, m: int) -> np.ndarray:
    from statsmodels.tsa.holtwinters import ExponentialSmoothing
    if len(z) < 2 * m + 2:
        raise RuntimeError("Holt-Winters needs two full seasons")
    r = ExponentialSmoothing(z, trend="add", damped_trend=True, seasonal="add", seasonal_periods=m).fit()
    return np.asarray(r.forecast(h))


LAGS = (1, 2, 3, 4, 8, 13, 26, 52)


def _lag_matrix(z: np.ndarray, m: int) -> np.ndarray:
    n = len(z)
    cols = []
    for lag in LAGS:
        c = np.full(n, np.nan)
        c[lag:] = z[:-lag]
        cols.append(c)
    roll = np.full(n, np.nan)
    for i in range(4, n):
        roll[i] = z[i - 4:i].mean()
    cols += [roll, np.arange(n) % m]
    return np.column_stack(cols)


def weather_features(w: np.ndarray, m: int) -> np.ndarray:
    """Local weather known before period t (RC-039): last period's value, the 4- and 8-period means, and the 4-period
    mean's departure from the same time of year in earlier years. w: (n, k) aligned with the series, NaN = missing.
    Only the past is used, so backtests stay honest; LightGBM routes the missing values itself."""
    n, k = w.shape
    out = np.full((n, 4 * k), np.nan)
    for j in range(k):
        col = w[:, j]
        for i in range(1, n):
            last4, last8 = col[max(0, i - 4):i], col[max(0, i - 8):i]
            out[i, 4 * j] = col[i - 1]
            out[i, 4 * j + 1] = np.nanmean(last4) if np.isfinite(last4).any() else np.nan
            out[i, 4 * j + 2] = np.nanmean(last8) if np.isfinite(last8).any() else np.nan
            same = [np.nanmean(col[max(0, s - 4):s]) for s in range(i - m, 3, -m) if np.isfinite(col[max(0, s - 4):s]).any()]
            if same and np.isfinite(out[i, 4 * j + 1]):
                out[i, 4 * j + 3] = out[i, 4 * j + 1] - float(np.mean(same))
    return out


def m_lightgbm(z: np.ndarray, h: int, m: int, weather: np.ndarray | None = None) -> np.ndarray:
    """Direct multi-horizon: one model per horizon k, trained to predict z[t+k-1] from features known at t-1;
    with weather (n+1 rows: the series' periods and the next one), local weather known at t-1 joins the lags."""
    import lightgbm as lgb
    lags = _lag_matrix(z, m)
    lags_next = _lag_matrix(np.append(z, z[-1]), m)[-1]  # features for the next period (lags of observed values)
    x, x_next = lags, lags_next
    if weather is not None:
        wf = weather_features(weather[: len(z) + 1], m)
        x, x_next = np.column_stack([lags, wf[: len(z)]]), np.concatenate([lags_next, wf[len(z)]])
    out = []
    for k in range(1, h + 1):
        target = np.full(len(z), np.nan)
        target[: len(z) - k + 1] = z[k - 1:]
        # short lags (1-4) and the 4-period mean must exist; the 8-52 lags may be missing (LightGBM routes NaN),
        # so the first year of a series still trains
        ok = ~np.isnan(lags[:, [0, 1, 2, 3, len(LAGS)]]).any(1) & ~np.isnan(target)
        if ok.sum() < 30:
            raise RuntimeError("too little history for LightGBM")
        params = {"objective": "regression", "learning_rate": 0.05, "num_leaves": 15, "min_data_in_leaf": 10,
                  "verbose": -1, "num_threads": 2, "seed": 7, "deterministic": True}
        mdl = lgb.train(params, lgb.Dataset(x[ok], target[ok]), num_boost_round=200)
        row = x_next.copy()
        row[len(LAGS) + 1] = (len(z) + k - 1) % m  # season index column of the lag block
        out.append(float(mdl.predict(row[None])[0]))
    return np.array(out)


def croston(y: np.ndarray, h: int, alpha: float = 0.1, variant: str = "croston") -> np.ndarray:
    """Croston, SBA (bias-corrected) and TSB (probability-updating) on raw values."""
    y = np.nan_to_num(np.asarray(y, float))
    nz = np.where(y > 0)[0]
    if len(nz) == 0:
        return np.zeros(h)
    if variant == "tsb":
        p, size = (y > 0).mean(), y[nz].mean()
        for v in y:
            p += alpha * ((v > 0) - p)
            if v > 0:
                size += alpha * (v - size)
        return np.repeat(p * size, h)
    size, interval, last = y[nz[0]], float(nz[0] + 1), nz[0]
    for i in nz[1:]:
        size += alpha * (y[i] - size)
        interval += alpha * ((i - last) - interval)
        last = i
    return np.repeat(size / interval * ((1 - alpha / 2) if variant == "sba" else 1.0), h)


class Chronos:
    """MDL-09 Chronos-Bolt small, zero-shot on CPU (context ≤ 512 periods); a challenger like any other model."""

    def __init__(self, path: str) -> None:
        import torch
        from agn_common.model_integrity import verify_model
        from chronos import BaseChronosPipeline
        verify_model(path)  # AGN-DOC-20 §10
        self.torch = torch
        self.pipe = BaseChronosPipeline.from_pretrained(path, device_map="cpu", torch_dtype=torch.float32)

    def __call__(self, y: np.ndarray, h: int, m: int) -> np.ndarray:
        return self.batch([y], h)[0]

    def batch(self, ys: list[np.ndarray], h: int, size: int = 16) -> list[np.ndarray]:
        """Several contexts per call, at most 16 at a time (RC-039: bounded CPU memory). Contexts of different
        lengths are left-padded with NaN, which Chronos-Bolt treats as missing."""
        out: list[np.ndarray] = []
        for i in range(0, len(ys), size):
            chunk = [np.asarray(y[-512:], float) for y in ys[i:i + size]]
            width = max(len(c) for c in chunk)
            ctx = np.full((len(chunk), width), np.nan)
            for j, c in enumerate(chunk):
                ctx[j, width - len(c):] = c
            q, _ = self.pipe.predict_quantiles(self.torch.tensor(ctx, dtype=self.torch.float32), prediction_length=h,
                                               quantile_levels=[0.5])
            out += [q[j, :, 0].numpy().astype(float) for j in range(len(chunk))]
        return out


@dataclass
class Candidate:
    name: str
    fn: Callable[[np.ndarray, int, int], np.ndarray]
    space: str  # "z" (transformed) or "raw"


def candidates(kind: str, granularity: str, intermittent: bool, chronos: Chronos | None, regime: str = "ALL",
               weather: np.ndarray | None = None) -> list[Candidate]:
    """RC-039 routing for prices: steady prices get the recent average and Holt-Winters; volatile prices get
    Holt-Winters, LightGBM with local weather (when the market has weather) and Chronos-Bolt. Every route keeps
    seasonal naive, so a model is published only if it beats it (BR-MKT-005). Arrivals and dealer demand keep the
    full AGN-DOC-17 §7 set (Croston family for intermittent series)."""
    c = [Candidate("seasonal_naive", m_seasonal_naive, "z")]
    if regime == "STEADY":
        return c + [Candidate("moving_average", m_moving_average, "z"), Candidate("holt_winters", m_holt_winters, "z")]
    if regime == "VOLATILE":
        c.append(Candidate("holt_winters", m_holt_winters, "z"))
        if weather is not None and np.isfinite(weather).any():
            c.append(Candidate("lightgbm_weather", (lambda z, h, m, w=weather: m_lightgbm(z, h, m, w)), "z"))
        else:
            c.append(Candidate("lightgbm", m_lightgbm, "z"))
        if chronos is not None:
            c.append(Candidate("chronos", chronos, "raw"))
        return c
    if intermittent:  # §6: intermittent arrivals and dealer demand
        return c + [Candidate(v, (lambda y, h, m, v=v: croston(y, h, variant=v)), "raw") for v in ("croston", "sba", "tsb")]
    c.append(Candidate("arima", m_arima, "z"))
    if granularity == "MONTHLY":
        c += [Candidate("sarima", m_sarima, "z"), Candidate("holt_winters", m_holt_winters, "z")]
    else:
        c += [Candidate("sarimax_fourier", m_sarimax_fourier, "z"), Candidate("holt_winters", m_holt_winters, "z"),
              Candidate("lightgbm", m_lightgbm, "z")]
    if chronos is not None:
        c.append(Candidate("chronos", chronos, "raw"))
    return c


# ------------------------------------------------------------------ backtest and selection (§8, §9)
def to_z(y: np.ndarray, kind: str) -> np.ndarray:
    return np.log(y) if kind == "PRICE" else np.log1p(np.maximum(y, 0))


def from_z(z: np.ndarray, kind: str) -> np.ndarray:
    return np.exp(z) if kind == "PRICE" else np.maximum(np.expm1(z), 0)


def mase_scale(train: np.ndarray, m: int) -> float:
    """In-sample mean absolute error of seasonal naive (period m), the MASE denominator."""
    d = np.abs(train[m:] - train[:-m]) if len(train) > m else np.abs(np.diff(train))
    return float(np.mean(d)) if len(d) else 0.0


def forecast_with(c: Candidate, y: np.ndarray, h: int, m: int, kind: str) -> np.ndarray:
    with warnings.catch_warnings():  # statsmodels resets filters on import; convergence notes are expected here
        warnings.simplefilter("ignore")
        if c.space == "raw":
            fc = np.asarray(c.fn(y, h, m), float)
        else:
            fc = from_z(np.asarray(c.fn(to_z(y, kind), h, m), float), kind)
    if not np.all(np.isfinite(fc)):
        raise RuntimeError("non-finite forecast")
    return np.maximum(fc, 0.0)


def err_scale(actual: np.ndarray, fc: np.ndarray, kind: str) -> np.ndarray:
    """Interval errors: log ratio for prices, absolute for arrivals and demand."""
    return np.log(actual) - np.log(fc) if kind == "PRICE" else actual - fc


@dataclass
class Backtest:
    model: str
    folds: int
    mase: float
    mape: float | None
    coverage80: float | None = None
    errors: np.ndarray = field(default_factory=lambda: np.zeros((0, 0)))
    fit_s: float = 0.0
    error: str | None = None


def backtest(c: Candidate, y: np.ndarray, plan: Plan, kind: str, folds: int | None = None) -> Backtest:
    """Rolling origin: the last fold ends at the latest data; origins step back plan.step periods."""
    folds = folds or plan.folds
    n, h, m = len(y), plan.horizon, plan.season
    mases, mapes, errs, times = [], [], [], []
    try:
        cuts = [n - h - (folds - 1 - f) * plan.step for f in range(folds)]
        if cuts[0] < max(m // 2, 8):
            raise RuntimeError("history too short for the backtest")
        batched = None
        batch = getattr(c.fn, "batch", None)
        if batch is not None and c.space == "raw":  # Chronos: every fold in one batched call (RC-039)
            t0 = time.perf_counter()
            batched = [np.maximum(np.asarray(f, float), 0.0) for f in batch([y[:cut] for cut in cuts], h)]
            if not all(np.all(np.isfinite(f)) for f in batched):
                raise RuntimeError("non-finite forecast")
            times = [(time.perf_counter() - t0) / folds] * folds
        for f, cut in enumerate(cuts):
            train, test = y[:cut], y[cut:cut + h]
            if batched is not None:
                fc = batched[f]
            else:
                t0 = time.perf_counter()
                fc = forecast_with(c, train, h, m, kind)
                times.append(time.perf_counter() - t0)
            mases.append(float(np.mean(np.abs(test - fc))) / (mase_scale(train, m) or 1e-9))
            pos = test > 0
            if pos.any():
                mapes.append(float(np.mean(np.abs((test[pos] - fc[pos]) / test[pos]))))
            errs.append(err_scale(np.maximum(test, 1e-9), np.maximum(fc, 1e-9), kind))
    except Exception as exc:
        return Backtest(c.name, folds, math.inf, None, error=str(exc)[:300])
    e = np.array(errs)
    return Backtest(c.name, folds, float(np.mean(mases)), float(np.mean(mapes)) if mapes else None, None, e,
                    float(np.mean(times)))


def levels(n: int, lo: float, hi: float) -> tuple[float, float]:
    """Finite-sample (split-conformal) quantile levels: with n fold errors the plain 10th/90th percentiles cover
    only about 70 % of new errors; widening the levels by (n + 1) / n restores nominal coverage (OQ-MKT-04)."""
    return max(0.0, ((n + 1) * lo - 1) / n), min(1.0, (n + 1) * hi / n)


def coverage_80(errors: np.ndarray) -> float | None:
    """Leave-one-fold-out coverage of the 80 % interval, so the estimate is not measured on its own calibration."""
    if len(errors) < 4:
        return None
    hits = []
    for f in range(len(errors)):
        rest = np.delete(errors, f, axis=0)
        a, b = levels(len(rest), 0.10, 0.90)
        lo, hi = np.quantile(rest, a, axis=0), np.quantile(rest, b, axis=0)
        hits.append(((errors[f] >= lo) & (errors[f] <= hi)).mean())
    return round(float(np.mean(hits)), 3)


def choose(results: list[Backtest]) -> tuple[Backtest, bool]:
    """Lowest mean MASE; within TIE the simpler model (§7 order) wins. Published only if MASE < 1 and not the
    baseline itself; otherwise seasonal naive is published, labelled baseline (BR-MKT-005)."""
    ok = [r for r in results if r.error is None]
    if not ok:
        raise RuntimeError("every candidate failed: " + "; ".join(f"{r.model}: {r.error}" for r in results))
    best_mase = min(r.mase for r in ok)
    tied = [r for r in ok if r.mase <= best_mase + TIE]
    best = min(tied, key=lambda r: ORDER.index(r.model))
    if best.mase < MAX_MASE and best.model != "seasonal_naive":
        return best, False
    naive = next((r for r in ok if r.model == "seasonal_naive"), best)
    return naive, True


def intervals(point: np.ndarray, errors: np.ndarray, kind: str) -> dict[str, np.ndarray]:
    """Per-horizon empirical error quantiles added to the point forecast (§9); arrivals floored at zero."""
    out = {}
    for name, lo_q, hi_q in (("80", 0.10, 0.90), ("95", 0.025, 0.975)):
        a, b = levels(len(errors), lo_q, hi_q)
        lo, hi = np.quantile(errors, a, axis=0), np.quantile(errors, b, axis=0)
        if kind == "PRICE":
            out["lo" + name], out["hi" + name] = point * np.exp(lo), point * np.exp(hi)
        else:
            out["lo" + name], out["hi" + name] = np.maximum(point + lo, 0), np.maximum(point + hi, 0)
        out["lo" + name] = np.minimum(out["lo" + name], point)
        out["hi" + name] = np.maximum(out["hi" + name], point)
    return out


@dataclass
class Result:
    model: str
    baseline: bool
    mase: float
    mape: float | None
    coverage80: float | None
    point: np.ndarray
    bands: dict[str, np.ndarray]
    backtests: list[Backtest]
    report: dict


def run_series(values: list[float | None], kind: str, granularity: str, chronos: Chronos | None = None,
               plan_name: str | None = None, weather: np.ndarray | None = None) -> Result:
    """FR-MKT-009 … 011: prepare, classify, route (RC-039), backtest every candidate, select, calibrate, forecast.
    weather: (len(values) + 1, k) local weather per period and the next one, or None."""
    plan = PLANS[plan_name or ("DEMAND" if kind == "DEMAND" else granularity)]
    regime, regime_info = route(values, kind, granularity)
    if regime == "STALE":
        raise ValueError(f"STALE: no trading in the latest {regime_info['trailing_missing_periods']} period(s)")
    if kind == "ARRIVAL":  # RC-039: an unreported week is unknown, not zero (most AGMARKNET archive rows carry no arrivals)
        seen = [i for i, v in enumerate(values) if v is not None]
        reported = len(seen)
        span = len(values) - seen[0] if seen else 0
        if reported < plan.min_history or reported < 0.5 * span:
            raise ValueError(f"INSUFFICIENT_HISTORY: arrivals reported in {reported} of {span} periods")
    intermittent, sb = classify_intermittent(values) if kind != "PRICE" else (False, {})
    if intermittent:
        y = np.nan_to_num(np.array([np.nan if v is None else float(v) for v in values]))
        first = np.where(y > 0)[0]
        y = y[first[0]:] if len(first) else y
        imputed, start = np.zeros(len(y), bool), len(values) - len(y)
    else:
        y, imputed, start = fill_price_gaps(values)
        if kind == "PRICE" and (y <= 0).any():
            raise ValueError("non-positive price in the training segment")
    if len(y) < plan.min_history:
        raise ValueError(f"INSUFFICIENT_HISTORY: {len(y)} < {plan.min_history} periods")
    w = None
    if weather is not None:  # aligned with the training segment y = values[start:start+len(y)] and one period on
        w = np.asarray(weather, float)[start:start + len(y) + 1]
        if len(w) < len(y) + 1:
            w = None
    cands = candidates(kind, granularity, intermittent, chronos, regime, w)
    results = []
    for c in cands:
        if c.name in ("croston", "sba", "tsb"):  # smoothing constant chosen by backtest (§6)
            trials = [backtest(Candidate(c.name, (lambda yy, h, m, a=a, v=c.name: croston(yy, h, a, v)), "raw"), y, plan,
                               kind) for a in CROSTON_ALPHAS]
            best = min(trials, key=lambda r: r.mase)
            best.model = c.name
            alpha = CROSTON_ALPHAS[trials.index(best)]
            results.append(best)
            c.fn = (lambda yy, h, m, a=alpha, v=c.name: croston(yy, h, a, v))
        else:
            results.append(backtest(c, y, plan, kind))
    chosen, baseline = choose(results)
    cand = next(c for c in cands if c.name == chosen.model)
    errors = chosen.errors
    calib_folds = min(plan.calib_folds, (len(y) - plan.horizon - max(plan.season // 2, 8)) // plan.step + 1)
    if calib_folds > plan.folds:  # 16 folds for calibration where history allows (§9)
        more = backtest(cand, y, plan, kind, folds=calib_folds)
        if more.error is None:
            errors = more.errors
    chosen.coverage80 = coverage_80(errors)
    point = forecast_with(cand, y, plan.horizon, plan.season, kind)
    naive = next((r for r in results if r.model == "seasonal_naive" and r.error is None), None)
    report = {
        "candidates": [{"model": r.model, "mase": None if math.isinf(r.mase) else round(r.mase, 4),
                        "mape": None if r.mape is None else round(r.mape, 4), "fit_s": round(r.fit_s, 3),
                        "relative_to_seasonal_naive": (round(r.mase / naive.mase, 3) if naive and naive.mase and r.error is None
                                                       else None), "error": r.error} for r in results],
        "chosen": chosen.model, "best": min((r for r in results if r.error is None), key=lambda r: r.mase).model,
        "baseline": baseline, "intermittent": intermittent, "syntetos_boylan": sb,
        "regime": regime, **regime_info, "weather": w is not None,
        "training": {"periods": len(y), "start_index": start, "imputed": int(imputed.sum()), "folds": plan.folds,
                     "calibration_folds": len(errors), "horizon": plan.horizon, "step": plan.step,
                     "season": plan.season},
        "coverage80": chosen.coverage80}
    return Result(chosen.model, baseline, chosen.mase, chosen.mape, chosen.coverage80, point,
                  intervals(point, errors, kind), results, report)


def drift(actual: list[float], forecast: list[float], backtest_mape: float | None) -> tuple[bool, float | None]:
    """FR-MKT-013: rolling 4-week MAPE above the backtest MAPE by more than 50 % triggers a retrain."""
    a, f = np.asarray(actual, float), np.asarray(forecast, float)
    ok = a > 0
    if not ok.any() or not backtest_mape:
        return False, None
    mape = float(np.mean(np.abs((a[ok] - f[ok]) / a[ok])))
    return mape > backtest_mape * (1 + DRIFT), round(mape, 4)


def explain(series_name: str, model: str, mase: float, baseline: bool, trained: str, horizon: list[dict], unit: str,
            period: str = "weeks") -> str:
    """FR-MKT-012 template (English; translated by speech-language-service where shown)."""
    if baseline:
        q = "no model did better than repeating last year's pattern, so last year's pattern is shown"
    else:
        q = (f"its errors were about {round((1 - mase) * 100)}% smaller than the usual error of repeating last year's "
             "price")
    step = horizon[min(3, len(horizon) - 1)]
    return (f"{series_name}: forecast by {PLAIN[model]}, trained on {trained}. In past tests {q}. "
            f"Expected in {step['step']} {period}: "
            f"{step['mean']:,.0f} {unit}.")
