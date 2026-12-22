import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { useParams } from 'react-router'
import { FieldConditions } from '@/components/FieldConditions'
import { PriceChart } from '@/components/PriceChart'
import { Change } from '@/components/PriceTile'
import { ErrorNote, Field, Notice, PageHeader, Segmented, Spinner } from '@/components/ui'
import { api, ApiError } from '@/lib/api'
import { date, rupees } from '@/lib/format'
import { explainForecast } from '@/lib/forecast'
import { useCropName, useLatestPrices } from '@/lib/queries'
import type { Forecast, PriceHistory } from '@/lib/types'

function isoDaysAgo(days: number): string {
  const d = new Date(Date.now() - days * 86400_000)
  return d.toISOString().slice(0, 10)
}

export default function PriceDetail() {
  const { crop = '', market = '' } = useParams()
  const { t, i18n } = useTranslation()
  const lang = i18n.language
  const cropName = useCropName()
  const [gran, setGran] = useState<'weekly' | 'monthly'>('weekly')
  const latest = useLatestPrices(crop, null, market)
  const p = latest.data?.items[0]
  const seriesId = p?.series_id ?? `${crop}:${market}:modal`
  const history = useQuery({
    queryKey: ['prices', 'history', crop, market, gran],
    queryFn: () => api.get<PriceHistory>('prices/history', { commodity: crop, market, granularity: gran, from: isoDaysAgo(gran === 'weekly' ? 365 : 365 * 3) }),
  })
  const forecast = useQuery({
    queryKey: ['forecast', seriesId, gran],
    queryFn: () => api.get<Forecast>('forecasts', { series_id: seriesId, granularity: gran }),
    retry: false,
  })
  const noForecast = forecast.error instanceof ApiError && forecast.error.status === 404

  return (
    <>
      <PageHeader back={`/prices?crop=${crop}`} eyebrow={cropName(crop)} title={p?.market.name ?? market} />
      <div className="page space-y-10">
        <section className="grid gap-4 sm:grid-cols-3">
          <div className="card bg-sky sm:col-span-1">
            <p className="eyebrow text-graphite">{t('prices.today', 'Latest modal price')}</p>
            {latest.isLoading ? <Spinner /> : p?.modal !== undefined ? (
              <>
                <p className="mt-2 font-display text-5xl font-medium tabular-nums">{rupees(p.modal, lang)}</p>
                <p className="mt-1 text-graphite">{t('prices.perQuintal', 'per quintal')} · {date(p.trade_date, lang)}</p>
                <div className="mt-3 flex flex-wrap gap-x-4"><Change pct={p.change_day_pct} label={t('prices.vsDay', 'vs previous day')} /><Change pct={p.change_week_pct} label={t('prices.vsWeek', 'vs last week')} /></div>
              </>
            ) : <p className="mt-3 text-graphite">{t('prices.noRecent', 'No recent prices from nearby markets.')}</p>}
          </div>
          <div className="card bg-mist sm:col-span-2">
            <p className="eyebrow">{t('prices.rangeToday', 'Range that day')}</p>
            {p?.min !== undefined && p.max !== undefined ? (
              <div className="mt-4">
                <div className="flex justify-between text-sm text-pewter"><span>{t('prices.min', 'Lowest')}</span><span>{t('prices.max', 'Highest')}</span></div>
                <div className="relative mt-2 h-2 rounded-full bg-white">
                  <div className="absolute top-1/2 size-4 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-white bg-forest"
                    style={{ left: `${p.max > p.min ? ((p.modal! - p.min) / (p.max - p.min)) * 100 : 50}%` }} aria-hidden />
                </div>
                <div className="mt-2 flex justify-between font-medium tabular-nums"><span>{rupees(p.min, lang)}</span><span>{rupees(p.max, lang)}</span></div>
                {p.arrivals_t != null && <p className="mt-4 text-graphite">{t('prices.arrivals', 'Arrivals: {{t}} tonnes', { t: p.arrivals_t })}</p>}
              </div>
            ) : <p className="mt-3 text-pewter">—</p>}
          </div>
        </section>

        <section aria-labelledby="trend">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <h2 id="trend" className="font-display text-title font-medium">{t('prices.trend', 'Trend and forecast')}</h2>
            <Segmented label={t('prices.granularity', 'View')} value={gran} onChange={setGran}
              options={[{ value: 'weekly', label: t('prices.weekly', 'Weekly') }, { value: 'monthly', label: t('prices.monthly', 'Monthly') }]} />
          </div>
          <div className="mt-6">
            {history.isLoading ? <Spinner /> : history.error ? <ErrorNote error={history.error} onRetry={() => history.refetch()} /> : (
              <PriceChart history={history.data?.points ?? []} horizon={forecast.data?.horizon ?? []} granularity={gran} />
            )}
          </div>
          <div className="mt-6 max-w-3xl space-y-3">
            {forecast.data && <p className="prose-measure text-graphite">{explainForecast(forecast.data, t, lang)}</p>}
            {forecast.data?.outdated && <Notice tone="warn">{t('prices.outdated', 'This forecast is older than usual. Use it with care.')}</Notice>}
            {noForecast && <Notice>{t('prices.noForecast', 'There is not enough price history for a forecast at this market yet.')}</Notice>}
            <p className="text-sm text-pewter">{t('prices.forecastNote', 'Forecasts are estimates from past prices, not promises. Weather, policy and demand can change prices quickly.')}</p>
            {history.data && <p className="text-sm text-pewter">{history.data.attribution}</p>}
          </div>
        </section>

        <FieldConditions market={market} crop={crop} />

        <AlertForm crop={crop} market={market} current={p?.modal} />
      </div>
    </>
  )
}

function AlertForm({ crop, market, current }: { crop: string; market: string; current?: number }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const [direction, setDirection] = useState<'above' | 'below'>('above')
  const [value, setValue] = useState('')
  const create = useMutation({
    mutationFn: () => api.post('alerts', { commodity: crop, market, direction, threshold: Number(value) }),
    onSuccess: () => { setValue(''); void qc.invalidateQueries({ queryKey: ['alerts'] }) },
  })
  function submit(e: FormEvent) {
    e.preventDefault()
    if (Number(value) > 0) create.mutate()
  }
  return (
    <section className="card bg-bone lg:rounded-hero lg:p-12" aria-labelledby="alert-title">
      <h2 id="alert-title" className="font-display text-2xl">{t('prices.alertTitle', 'Tell me when the price changes')}</h2>
      <p className="mt-2 text-graphite">{t('prices.alertLead', 'We will send you a notification when the modal price crosses your number.')}</p>
      <form onSubmit={submit} className="mt-6 grid gap-4 sm:grid-cols-[auto_1fr_auto] sm:items-end">
        <Segmented label={t('prices.direction', 'Direction')} value={direction} onChange={setDirection}
          options={[{ value: 'above', label: t('prices.above', 'Goes above') }, { value: 'below', label: t('prices.below', 'Goes below') }]} />
        <Field id="threshold" label={t('prices.threshold', 'Price per quintal (₹)')}>
          <input id="threshold" className="field bg-white" inputMode="decimal" type="number" min={1} step="any" value={value}
            placeholder={current ? String(Math.round(current)) : ''} onChange={(e) => setValue(e.target.value)} />
        </Field>
        <button className="btn-primary" disabled={!(Number(value) > 0) || create.isPending}>{t('prices.createAlert', 'Set alert')}</button>
      </form>
      {create.isSuccess && <p className="mt-4 text-forest" role="status">{t('prices.alertCreated', 'Alert set. You can manage it on the Prices page.')}</p>}
      {create.error ? <div className="mt-4"><ErrorNote error={create.error} /></div> : null}
    </section>
  )
}
