import sys, json, os
from agn_style import *
from registry import MODELS
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "proto"))
import forecast_pipeline as FP

MAIN = __name__ == "__main__"
OUT = sys.argv[1] if MAIN else "/tmp/_unused17.pdf"
doc = AGNDoc(OUT, "AGN-DOC-17", "Market Intelligence and\nForecasting Design", "1.0", "20 December 2026", "Baseline")
HERE = os.path.dirname(os.path.abspath(__file__))
FR = json.load(open(os.path.join(HERE, "forecast_results.json")))
SEL = json.load(open(os.path.join(HERE, "forecast_selection.json")))
MODEL_NAMES = {"seasonal_naive": "Seasonal naive", "arima": "ARIMA", "sarimax_fourier": "SARIMAX (Fourier)", "holt_winters": "Holt-Winters", "lightgbm": "LightGBM"}
per_series = [r for r in FR if r["test"].startswith("Weekly training run time")][0]["detail"]

story = [SP(1)]
story += toc()
story += [H1("1. Document Control"),
          H2("1.1 Version history"),
          T(["Version", "Date", "Author", "Change"],
            [["1.0", "20 Dec 2026", "AgroNova Engineering", f"Baseline: data sources and licences, ingestion, validation, series construction (resolves OQ-SQL-02), intermittency, candidate models, backtest and selection, intervals, publication, retraining; validated by a prototype ({sum(r['ok'] for r in FR)} of {len(FR)} checks). AGN-DOC-02 §4.5 corrected (v1.3)"]],
            [0.1, 0.15, 0.22, 0.53]),
          H2("1.2 Purpose and scope"),
          P("This document designs module M3, market intelligence, delivered by SVC-09 market-data-service (ingestion, "
            "prices, alerts) and SVC-10 forecasting-service (training, selection, publication). It covers FR-MKT-001 to 016, "
            "BR-MKT-001 to 007, NFR-MKT-PERF-001, NFR-MKT-REL-001 and NFR-MKT-AIQ-001/002, and uses MDL-09 as a challenger "
            "model. It fixes the series aggregation rule left open as OQ-SQL-02 in AGN-DOC-10."),
          H2("1.3 Related documents"),
          T(["Document", "Relationship"],
            [["AGN-DOC-02 Product Requirements Document", "Commodities, markets and methods (§4.4–4.6)"],
             ["AGN-DOC-04 Business Rules Catalogue", "BR-MKT-001 to 007"],
             ["AGN-DOC-06 API and Event Contracts", "API-09-001 to 013, API-10-001 to 003; market and forecast events"],
             ["AGN-DOC-09 Relational Database Design", "agn_market_data and agn_forecasting schemas, partitions"],
             ["AGN-DOC-10 SQL Query Catalogue", "Q-MKT-001 to 013"],
             ["AGN-DOC-11 Caching and Event Broker Design", "Scheduler lock (ADR-013), topics"]],
            [0.4, 0.6]),
          H1("2. Data Sources and Licences"),
          P("Every source must allow commercial use (ADR-018). The licences were read on 20 December 2026."),
          T(["Source", "Content", "Licence", "Use"],
            [["data.gov.in, Current Daily Price of Various Commodities from Various Markets (API)", "Today's min, max and modal prices by market, commodity, variety and grade", "GODL-India: commercial use with attribution", "Daily incremental ingestion"],
             ["data.gov.in, Variety-wise Daily Market Prices Data of Commodity", "Daily price history per commodity, from AGMARKNET", "GODL-India", "Price backfill"],
             ["India Data Portal, AGMARKNET commodity-wise report", "Daily prices and arrivals (tonnes), last 5 years", "Open Data Commons Attribution", "Arrival backfill"],
             ["CEDA Agri Market Data (Ashoka University)", "Cleaned prices and arrivals since 2001", "Non-commercial use only", "<b>Excluded</b>"],
             ["IMD gridded rainfall", "Daily district rainfall", "To verify", "Optional SARIMAX regressor (OQ-MKT-02)"]],
            [0.3, 0.27, 0.2, 0.23]),
          NOTE("AGN-DOC-02 named the CEDA archive as the backfill source. Its terms permit only non-commercial use, so it is "
               "removed (AGN-DOC-02 v1.3). Arrival history under a compatible licence currently covers 5 years, short of the "
               "8 years in FR-MKT-002 but above the 104 weeks a weekly model needs (BR-MKT-005). Deeper arrival history is "
               "OQ-MKT-01. Attribution to data.gov.in, AGMARKNET and India Data Portal appears on every market screen.", "Licence finding"),
          PageBreak()]

story += [H1("3. Ingestion"),
          T(["Aspect", "Design"],
            [["Schedule", "Daily at 20:30 IST and again at 23:30 IST for late reports; APScheduler with a Redis lock so one instance runs it (ADR-013)"],
             ["Fetch", "data.gov.in API filtered by state and commodity, paged 1,000 records per call; API key held as a secret, never in the repository"],
             ["Raw store", "Every response kept in raw_payloads (monthly partitions) with run id, for replay and audit"],
             ["Validate", "BR-MKT-001 checks (Section 4); failures go to quarantine with the check name (FR-MKT-003, API-09-013)"],
             ["Upsert", "Q-MKT-001 on the natural key (BR-MKT-002); a changed value creates a revision; replays create no duplicates (FR-MKT-004, NFR-MKT-REL-001)"],
             ["After commit", "market.price.ingested.v1 per series touched, then market.ingestion.completed.v1 for the run; alerts evaluated (Q-MKT-006, Q-MKT-007); stale series marked (Q-MKT-008)"],
             ["Backfill and replay", "API-09-012 replays a date range from raw payloads or the source (FR-MKT-002, 015)"],
             ["Performance", "All 96 series in under 10 minutes (NFR-MKT-PERF-001); a run records counts, rejects and duration in ingestion_runs"]],
            [0.17, 0.83], bold_first=True),
          H1("4. Validation"),
          T(["Check name", "Rule (BR-MKT-001)"],
            [["KEY_MISSING", "trade date, market, commodity, variety and grade all present and mapped to the catalogue"],
             ["FUTURE_DATE", "trade date not after today"],
             ["NON_POSITIVE_PRICE", "min, modal and max > 0 in Rs/quintal"],
             ["MIN_MODAL_MAX_ORDER", "min ≤ modal ≤ max"],
             ["NEGATIVE_ARRIVALS", "arrivals ≥ 0 tonnes"],
             ["OUTLIER_LOW / OUTLIER_HIGH", "modal within 0.2× to 5× of the trailing 30-day median of earlier valid prices of the same series"]],
            [0.3, 0.7], bold_first=True),
          P("Prices entered in Rs/kg instead of Rs/quintal are 1/100 of the usual level and are caught by OUTLIER_LOW; "
            "they are quarantined, never rescaled automatically, because the source is the record of truth. Quarantined "
            "records are reviewed by an Administrator and released by replay after the source corrects them.", "small"),
          H1("5. Series Construction"),
          P("This section resolves OQ-SQL-02. A series is one (market, commodity) pair; varieties and grades are combined."),
          T(["Level", "Price", "Arrivals"],
            [["Daily", "Arrivals-weighted mean of modal prices across varieties and grades; median modal when no row reports arrivals", "Sum across varieties and grades; missing if none reported"],
             ["Weekly (ISO, Monday–Sunday)", "Arrivals-weighted mean of daily values; plain mean if no arrivals reported", "Sum of reported days; a week with no report is missing, not zero"],
             ["Monthly", "As weekly, over the calendar month", "As weekly"],
             ["Gaps for modelling", "Gaps ≤ 2 weeks interpolated and flagged; after a longer gap training starts at the next observation", "Not interpolated; missing weeks count towards intermittency"],
             ["Holidays", "Market holidays (market_holidays) are not missing days and do not count towards staleness (BR-MKT-003)", "Same"]],
            [0.2, 0.43, 0.37], bold_first=True),
          P("Weighting by arrivals makes the series price represent where most produce actually traded: in the prototype "
            "the weighted daily value differed from the plain mean of varieties by several percent whenever a premium "
            "variety traded in small volumes. Q-MKT-003 implements the same rule in SQL.", "small"),
          PageBreak()]

story += [H1("6. Arrivals, Demand and Intermittency"),
          P("Open data records <b>arrivals</b>, the supply reaching a mandi, not farm demand; AgroNova labels these as "
            "arrival forecasts (AGN-DOC-02 §4.6). Demand forecasting applies only to demand AgroNova observes itself: dealer "
            "inquiries counted weekly per input category (Q-MKT-012, demand_signals), forecastable after 26 weeks (FR-MKT-016)."),
          T(["Rule", "Design"],
            [["Intermittent", "≥ 30% of the last 104 weeks zero or missing (BR-MKT-006, Q-MKT-013); recomputed at each training run"],
             ["Methods", "Croston, SBA and TSB, smoothing constant chosen from 0.05, 0.1, 0.2, 0.3 by backtest, compared with seasonal naive"],
             ["Reported class", "The Syntetos–Boylan class (smooth, erratic, intermittent, lumpy, from ADI and CV²) is stored with the selection report for explanation"],
             ["Output", "Expected weekly arrivals; intervals from backtest residuals, floored at zero"]],
            [0.17, 0.83], bold_first=True),
          H1("7. Candidate Models"),
          T(["Model", "Specification", "Applies to"],
            [["Seasonal naive", "Value of the same week last year (same month for monthly); the baseline every model must beat", "All"],
             ["ARIMA", "On log prices; orders (1,1,0), (0,1,1), (1,1,1), (2,1,1) compared by AIC", "Price, regular arrivals"],
             ["SARIMA", "Seasonal period 12 on monthly series; orders by AIC from a small grid", "Monthly"],
             ["SARIMAX (Fourier)", "ARIMA(1,1,1) errors with 3 pairs of yearly Fourier terms, optional rainfall regressor; replaces SARIMA with period 52, which is slow and unstable on weekly data", "Weekly"],
             ["Holt-Winters", "Additive damped trend and additive yearly season on log values", "Weekly, monthly"],
             ["LightGBM, XGBoost", "Direct multi-horizon: one model per horizon on lags 1, 2, 3, 4, 8, 13, 26, 52, a 4-week mean and week of year", "Weekly"],
             ["Chronos-Bolt small (MDL-09)", "Zero-shot pretrained forecaster on CPU, context up to 512 weeks; challenger, selected only through the same backtest", "Weekly, monthly"],
             ["Croston, SBA, TSB", "Section 6", "Intermittent arrivals, dealer demand"]],
            [0.2, 0.58, 0.22], bold_first=True),
          H1("8. Backtest and Selection"),
          T(["Aspect", "Weekly", "Monthly"],
            [["Origins", "8 folds, 4 weeks apart, the last ending at the latest data", "8 folds, 1 month apart"],
             ["Horizon", "1–8 weeks", "1–6 months"],
             ["Minimum history", "104 weeks (BR-MKT-005)", "36 months"],
             ["Error measure", "MASE: mean absolute error divided by the in-sample mean absolute error of seasonal naive (period 52)", "MASE with period 12"],
             ["Selection", "Lowest mean MASE across folds; on a tie within 0.02 the simpler model wins (order of the table in Section 7)", "Same"],
             ["Publication gate", "Published only if MASE < 1; otherwise seasonal naive is published and labelled as baseline (BR-MKT-005)", "Same"],
             ["Records", "Every fold's errors in backtests; the decision in model_selections; shown by API-10-003 (FR-MKT-010)", "Same"]],
            [0.18, 0.47, 0.35], bold_first=True),
          P("Because the MASE scale is the in-sample seasonal-naive error, seasonal naive itself can score above 1 out of "
            "sample on trending series (2.05 on the synthetic maize series). The gate is therefore stricter than \u201cbetter "
            "than seasonal naive in the backtest\u201d; the selection report also shows each model's error relative to "
            "seasonal naive in the same folds.", "small"),
          PageBreak()]

story += [H1("9. Prediction Intervals"),
          P("Intervals come from the backtest itself rather than from each model's assumptions, so every model, "
            "including LightGBM and Chronos-Bolt, gets intervals on the same footing. For each horizon h, the 10th and "
            "90th percentiles (80% interval) and the 2.5th and 97.5th (95%) of the backtest errors at that horizon are added "
            "to the point forecast. Where history allows, 16 folds are used for this calibration. Price errors are taken "
            "on the log scale so interval width scales with the price level (OQ-MKT-04). Arrival intervals are floored at zero."),
          P("Coverage is monitored on published forecasts as actuals arrive; NFR-MKT-AIQ-002 requires the 80% interval to "
            "cover 75–85% of actuals. In the prototype the calibrated 80% intervals covered 81% of later actuals on average."),
          H1("10. Publication and Explanation"),
          T(["Aspect", "Design"],
            [["Write", "Q-MKT-011 marks the new forecast current and the old one superseded in one transaction (forecasts)"],
             ["Event", "forecast.forecast.published.v1; market-data-service updates forecasts_read, its read model for API-09-006"],
             ["Outdated", "Not refreshed for 14 days → marked outdated on screen (BR-MKT-005)"],
             ["Explanation (FR-MKT-012)", "Template with the model's plain name, training date, backtest error compared with repeating last year's price, and the 4-week value, translated by speech-language-service"],
             ["Labels", "Arrival forecasts are titled \u201cExpected arrivals\u201d, never \u201cdemand\u201d"]],
            [0.2, 0.8], bold_first=True),
          code_block := None]
story = [x for x in story if x is not None]
story += [P("Example generated by the prototype:", "small"),
          NOTE([r for r in FR if r["test"].startswith("Plain-language")][0]["detail"], "Explanation"),
          H1("11. Retraining and Drift"),
          T(["Aspect", "Design"],
            [["Schedule", "All series retrain weekly, Sunday 02:00 IST (BR-MKT-007), triggered by APScheduler and API-10-002 for manual runs"],
             ["Drift", "Rolling 4-week MAPE above backtest MAPE by more than 50% triggers a retrain of that series, at most once a day (FR-MKT-013)"],
             ["Run time", per_series.replace("≈", "about")],
             ["Chronos-Bolt", "Inference only (no training), about 0.4 GB resident (AGN-DOC-13); its backtest adds 8 forecasts per series"],
             ["Tracking", "MLflow run per training run: data snapshot date, per-series selection, MASE, coverage; training_runs records status"]],
            [0.17, 0.83], bold_first=True),
          H1("12. Quality Targets"),
          T(["Metric", "Target", "Source"],
            [["Series beating seasonal naive", "MASE < 1 on ≥ 80% of series", "NFR-MKT-AIQ-001"],
             ["80% interval coverage", "75–85% of backtest actuals", "NFR-MKT-AIQ-002"],
             ["Duplicate market records", "0 under retry and replay", "NFR-MKT-REL-001"],
             ["Daily ingestion", "< 10 minutes for all series", "NFR-MKT-PERF-001"],
             ["Forecast coverage", "A forecast or labelled baseline for every in-scope series", "FR-MKT-009"]],
            [0.35, 0.4, 0.25])]

story += [H1("13. Prototype Validation"),
          P("proto/forecast_pipeline.py implements validation, aggregation, gap handling, intermittency, five weekly price "
            "models, Croston, SBA and TSB, the rolling-origin backtest, interval calibration, selection, drift and "
            "explanations. proto/test_forecast.py exercises them on 8 years of synthetic weekly series shaped like mandi "
            "data (seasonal tomato with price spikes, onion with a shock year, MSP-anchored paddy, trending maize) and on "
            "daily records with planted errors. Real AGMARKNET data could not be fetched from the build environment, so "
            "accuracy on real series is still to be measured (OQ-MKT-05)."),
          T(["Check", "Ref", "Result", "Detail"],
            [[r["test"], r["ref"], "Pass" if r["ok"] else "Fail", r["detail"]] for r in FR if not r["test"].startswith("Plain-language")],
            [0.28, 0.16, 0.1, 0.46]),
          H2("13.1 Backtest MASE by model (synthetic series)"),
          T(["Series"] + [MODEL_NAMES[m] for m in MODEL_NAMES] + ["Published"],
            [[k.split(" (")[0]] + [f"<b>{v['mase'][m]:.2f}</b>" if m == v["published"] else f"{v['mase'][m]:.2f}" for m in MODEL_NAMES] + [MODEL_NAMES[v["published"]]] for k, v in SEL.items()],
            [0.2, 0.11, 0.1, 0.13, 0.12, 0.1, 0.24]),
          P("No single model wins everywhere, which is why selection is per series. Chronos-Bolt was not run because model "
            "weights cannot be downloaded in the build environment (OQ-MKT-03).", "small"),
          H1("14. Open Questions"),
          T(["ID", "Question", "Resolved in"],
            [["OQ-MKT-01", "Arrival history beyond 5 years under a commercial-compatible licence (AGMARKNET portal terms for bulk extraction)", "Before backfill; otherwise FR-MKT-002 acceptance amended by change request"],
             ["OQ-MKT-02", "IMD rainfall licence and whether it improves backtests", "First real-data evaluation"],
             ["OQ-MKT-03", "Chronos-Bolt accuracy and run time against the statistical models", "First real-data evaluation"],
             ["OQ-MKT-04", "Log-scale interval calibration for prices (prototype used absolute errors)", "First real-data evaluation"],
             ["OQ-MKT-05", "Accuracy targets on real AGMARKNET series", "After backfill"]],
            [0.13, 0.55, 0.32])]

assert FP.OUTLIER_BAND == (0.2, 5.0) and FP.MIN_FOLDS == 8 and FP.MAX_MASE == 1.0 and FP.ZERO_SHARE == 0.30 and FP.DRIFT == 0.50 and FP.MIN_WEEKS == 104
assert "MDL-09" in MODELS

if MAIN:
    build(doc, story)
    print("ok")
