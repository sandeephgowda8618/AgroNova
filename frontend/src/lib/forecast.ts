import type { TFunction } from 'i18next'
import { date } from './format'
import type { Forecast } from './types'

/** FR-MKT-012 explanation, built from the forecast's fields so it can be shown in every language
 *  (mirrors market-data-service's explain()). */
export function explainForecast(f: Pick<Forecast, 'model' | 'mase' | 'baseline' | 'trained_at' | 'granularity'>, t: TFunction, lang: string): string {
  const when = date(f.trained_at, lang, { day: 'numeric', month: 'short', year: 'numeric' })
  if (f.baseline) {
    return f.granularity === 'weekly'
      ? t('forecast.baselineWeekly', 'No model beat simply repeating last year\'s pattern in testing, so this forecast follows last year\'s prices for the same week. Updated {{when}}.', { when })
      : t('forecast.baselineMonthly', 'No model beat simply repeating last year\'s pattern in testing, so this forecast follows last year\'s prices for the same month. Updated {{when}}.', { when })
  }
  const better = Math.max(0, Math.round((1 - f.mase) * 100))
  const names: Record<string, string> = {
    seasonal_naive: t('forecast.model.seasonalNaive', 'repeating last year\'s pattern'),
    sarima: t('forecast.model.sarima', 'seasonal ARIMA'),
    sarimax: t('forecast.model.sarimax', 'SARIMAX with yearly seasonality'),
    holt_winters: t('forecast.model.holtWinters', 'Holt-Winters smoothing'),
    sba: 'Syntetos-Boylan', arima: 'ARIMA', lightgbm: 'LightGBM', xgboost: 'XGBoost', chronos_bolt: 'Chronos-Bolt', croston: 'Croston', tsb: 'TSB',
  }
  return t('forecast.explain', 'Forecast by {{model}}, trained on {{when}}. In tests on past data its errors were about {{better}}% smaller than repeating last year\'s pattern. The shaded bands show where the price is likely to fall: 80% and 95% of the time.',
    { model: names[f.model] ?? f.model, when, better })
}
