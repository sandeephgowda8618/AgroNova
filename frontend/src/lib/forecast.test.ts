import i18n from 'i18next'
import { beforeAll, describe, expect, it } from 'vitest'
import { explainForecast } from './forecast'

beforeAll(() => i18n.init({ lng: 'en', resources: { en: { translation: {} } }, keySeparator: false, nsSeparator: false, interpolation: { escapeValue: false } }))
const f = { model: 'sarima', mase: 0.72, baseline: false, trained_at: '2026-04-02T00:00:00Z', granularity: 'weekly' as const }

describe('explainForecast', () => {
  it('names the model and how much it beat the baseline', () => {
    const s = explainForecast(f, i18n.t, 'en')
    expect(s).toContain('seasonal ARIMA')
    expect(s).toContain('28%')
    expect(s).toContain('2 Apr 2026')
  })
  it('explains a baseline forecast by granularity', () => {
    expect(explainForecast({ ...f, baseline: true }, i18n.t, 'en')).toContain('same week')
    expect(explainForecast({ ...f, baseline: true, granularity: 'monthly' }, i18n.t, 'en')).toContain('same month')
  })
  it('never claims a negative improvement and passes unknown model ids through', () => {
    const s = explainForecast({ ...f, model: 'mystery', mase: 1.3 }, i18n.t, 'en')
    expect(s).toContain('mystery')
    expect(s).toContain('about 0%')
  })
})
