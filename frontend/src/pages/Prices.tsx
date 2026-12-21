import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useSearchParams } from 'react-router'
import { Icon } from '@/components/Icon'
import { Change } from '@/components/PriceTile'
import { Badge, Empty, ErrorNote, PageHeader, Segmented, Spinner } from '@/components/ui'
import { api } from '@/lib/api'
import { date, number, rupees } from '@/lib/format'
import { useCropName, useProfile } from '@/lib/queries'
import type { Alert, Commodity, PriceList } from '@/lib/types'

export default function Prices() {
  const { t, i18n } = useTranslation()
  const lang = i18n.language
  const cropName = useCropName()
  const profile = useProfile()
  const [params, setParams] = useSearchParams()
  const commodities = useQuery({ queryKey: ['commodities'], queryFn: async () => (await api.get<{ items: Commodity[] }>('commodities')).items, staleTime: 3600_000 })
  const loc = profile.data?.location
  const crop = params.get('crop') ?? profile.data?.crop_codes.find((c) => commodities.data?.some((x) => x.crop_code === c)) ?? commodities.data?.[0]?.crop_code
  const [sort, setSort] = useState<'price' | 'distance'>('price')
  useEffect(() => { if (loc) setSort('distance') }, [loc])

  const compare = useQuery({
    queryKey: ['prices', 'compare', crop, sort, loc?.lat, loc?.lon],
    queryFn: () => api.get<PriceList & { crop_code: string }>('prices/compare', { commodity: crop, sort, lat: loc?.lat, lon: loc?.lon }),
    enabled: !!crop,
  })
  const items = compare.data?.items ?? []
  const best = items.reduce<number | null>((m, i) => (i.modal !== undefined && (m === null || i.modal > m) ? i.modal : m), null)

  return (
    <>
      <PageHeader eyebrow={t('prices.eyebrow', 'Mandi prices')} title={t('prices.title', 'Prices and forecasts')}
        lead={t('prices.lead', 'Daily modal prices from regulated markets, per quintal. Open a market to see the trend and forecast.')} />
      <div className="page">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <Segmented label={t('prices.crop', 'Crop')} value={crop ?? ''} onChange={(c) => setParams({ crop: c })}
            options={(commodities.data ?? []).map((c) => ({ value: c.crop_code, label: cropName(c.crop_code) }))} />
          <Segmented label={t('prices.sortBy', 'Sort by')} value={sort} onChange={setSort} options={[
            { value: 'price', label: t('prices.highest', 'Highest price') },
            ...(loc ? [{ value: 'distance' as const, label: t('prices.nearest', 'Nearest') }] : []),
          ]} />
        </div>
        {!loc && <p className="mt-4 text-sm text-pewter">{t('prices.addLocation', 'Add your location in your profile to sort markets by distance.')} <Link to="/profile" className="btn-link">{t('nav.profile', 'Profile')}</Link></p>}

        <section className="mt-8" aria-live="polite">
          {compare.isLoading ? <Spinner /> : compare.error ? <ErrorNote error={compare.error} onRetry={() => compare.refetch()} /> : items.length === 0 ? (
            <Empty icon="chart" title={t('prices.emptyTitle', 'No recent prices')} body={t('prices.emptyBody', 'No market has reported this crop recently.')} />
          ) : (
            <ul className="divide-y divide-black/5 overflow-hidden rounded-hero bg-mist">
              {items.map((p) => (
                <li key={p.market.code}>
                  <Link to={`/prices/${crop}/${p.market.code}`} className="flex flex-wrap items-center gap-x-6 gap-y-2 px-5 py-5 transition-colors hover:bg-ash sm:px-8">
                    <div className="min-w-0 flex-1">
                      <p className="flex items-center gap-2 font-medium text-charcoal">
                        {p.market.name}
                        {p.modal === best && items.length > 1 && <Badge tone="lime">{t('prices.best', 'Best price')}</Badge>}
                        {p.stale && <Badge tone="peach">{t('prices.staleShort', 'Not updated')}</Badge>}
                      </p>
                      <p className="text-sm text-pewter">
                        {date(p.trade_date, lang)}
                        {p.distance_km != null && <> · {t('prices.km', '{{km}} km', { km: number(p.distance_km, lang) })}</>}
                      </p>
                    </div>
                    <div className="text-right">
                      <p className="font-display text-2xl font-medium tabular-nums">{rupees(p.modal, lang)}</p>
                      <Change pct={p.change_week_pct} label={t('prices.vsWeek', 'vs last week')} />
                    </div>
                    <Icon name="arrowRight" size={18} className="hidden text-pewter sm:block" />
                  </Link>
                </li>
              ))}
            </ul>
          )}
          {compare.data && <p className="mt-4 text-sm text-pewter">{compare.data.attribution}</p>}
        </section>

        <Alerts />
      </div>
    </>
  )
}

function Alerts() {
  const { t, i18n } = useTranslation()
  const cropName = useCropName()
  const qc = useQueryClient()
  const alerts = useQuery({ queryKey: ['alerts'], queryFn: async () => (await api.get<{ items: Alert[] }>('alerts')).items })
  const remove = useMutation({ mutationFn: (id: string) => api.del(`alerts/${id}`), onSuccess: () => qc.invalidateQueries({ queryKey: ['alerts'] }) })
  if (alerts.error || !alerts.data?.length) return null
  return (
    <section className="mt-14" aria-labelledby="alerts">
      <h2 id="alerts" className="font-display text-2xl">{t('prices.alertsTitle', 'Your price alerts')}</h2>
      <ul className="mt-4 grid gap-3 sm:grid-cols-2">
        {alerts.data.map((a) => (
          <li key={a.alert_id} className="card flex items-start justify-between gap-4 bg-white ring-1 ring-black/5">
            <div>
              <p className="font-medium">{cropName(a.crop_code)} · {a.market_code}</p>
              <p className="text-graphite">{a.direction === 'above'
                ? t('prices.alertAbove', 'When price goes above {{v}}', { v: rupees(a.threshold, i18n.language) })
                : t('prices.alertBelow', 'When price goes below {{v}}', { v: rupees(a.threshold, i18n.language) })}</p>
              {a.status === 'triggered' && <p className="mt-1 text-sm font-medium text-forest">{t('prices.alertTriggered', 'Reached on {{d}}', { d: date(a.triggered_at, i18n.language) })}</p>}
            </div>
            <button className="grid size-10 shrink-0 place-items-center rounded-full hover:bg-ash" aria-label={t('prices.deleteAlert', 'Delete alert')} onClick={() => remove.mutate(a.alert_id)}>
              <Icon name="x" size={18} />
            </button>
          </li>
        ))}
      </ul>
    </section>
  )
}
