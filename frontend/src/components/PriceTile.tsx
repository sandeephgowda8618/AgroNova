import clsx from 'clsx'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { CountUp } from '@/components/Animated'
import { date } from '@/lib/format'
import { useLatestPrices } from '@/lib/queries'
import { Icon } from './Icon'

export function Change({ pct, label }: { pct: number | null | undefined; label: string }) {
  const { i18n } = useTranslation()
  if (pct === null || pct === undefined) return null
  const up = pct > 0
  const flat = pct === 0
  return (
    <span className={clsx('inline-flex items-center gap-1 text-sm font-medium', flat ? 'text-pewter' : up ? 'text-forest' : 'text-alert')}>
      {!flat && <Icon name={up ? 'arrowUp' : 'arrowDown'} size={15} />}
      {new Intl.NumberFormat(i18n.language === 'en' ? 'en-IN' : `${i18n.language}-IN`, { maximumFractionDigits: 1, signDisplay: 'exceptZero' }).format(pct)}%
      <span className="font-normal text-graphite">{label}</span>
    </span>
  )
}

export function PriceTile({ crop, name, loc }: { crop: string; name: string; loc: { lat: number; lon: number } }) {
  const { t, i18n } = useTranslation()
  const q = useLatestPrices(crop, loc)
  const p = q.data?.items.find((i) => i.trade_date)
  return (
    <Link to={p ? `/prices/${crop}/${p.market.code}` : '/prices'} className="card block bg-white transition-transform hover:-translate-y-0.5">
      <p className="eyebrow">{name}</p>
      {q.isLoading ? (
        <div className="mt-4 h-12 w-40 animate-pulse rounded-xl bg-ash" />
      ) : p && p.modal !== undefined ? (
        <>
          <p className="mt-2 font-display text-4xl font-medium tabular-nums">
            ₹<CountUp to={p.modal} locale="en-IN" />
            <span className="ml-1 font-sans text-base font-normal text-pewter">/{t('prices.quintal', 'quintal')}</span>
          </p>
          <p className="mt-1 text-graphite">{p.market.name} · {date(p.trade_date, i18n.language)}</p>
          <div className="mt-3"><Change pct={p.change_week_pct} label={t('prices.vsWeek', 'vs last week')} /></div>
          {p.stale && <p className="mt-2 text-sm text-warn">{t('prices.stale', 'No new price for a few days')}</p>}
        </>
      ) : (
        <p className="mt-3 text-pewter">{t('prices.noRecent', 'No recent prices from nearby markets.')}</p>
      )}
    </Link>
  )
}
