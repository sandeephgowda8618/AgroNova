/** Weather, soil and crop statistics beside a market's prices (RC-038).
 *  Rain is one measure in one hue: past days solid, the 16-day forecast in a lighter tint of the same hue, with a
 *  per-bar tooltip (pointer and keyboard) and a table view. Headline numbers are stat tiles, not charts. */
import { useQuery } from '@tanstack/react-query'
import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Spinner } from '@/components/ui'
import { api, ApiError } from '@/lib/api'
import { date, number } from '@/lib/format'
import type { CropStat, Production, Soil, Weather, WeatherDay } from '@/lib/types'

const H = 200
const M = { top: 12, right: 8, bottom: 26, left: 40 }

export interface RainBar { day: string; mm: number; forecast: boolean }

/** Observed days then forecast days, one bar each; a forecast day already observed is dropped. */
export function rainBars(observed: WeatherDay[], forecast: WeatherDay[], days = 45): RainBar[] {
  const past = observed.slice(-days).map((d) => ({ day: d.day, mm: d.rain_mm ?? d.precipitation_mm ?? 0, forecast: false }))
  const last = past.at(-1)?.day ?? ''
  const next = forecast.filter((d) => d.day > last).map((d) => ({ day: d.day, mm: d.precipitation_mm ?? 0, forecast: true }))
  return [...past, ...next]
}

export interface DistrictYear { year: string; area_ha: number; production_t: number | null; yield_kg_ha: number | null; seasons: number }

/** The latest year of a district's rows, all seasons added up (the district files list Kharif, Rabi, Whole Year …
 *  separately); yield is recomputed from the sums rather than averaged. */
export const DISTRICT_MIN_YEAR = '2010' // the district series ends in 2014; an older latest year would mislead

export function districtLatest(items: CropStat[]): DistrictYear | null {
  const rows = items.filter((r) => r.scope === 'district' && r.area_kha != null && !/total/i.test(r.season))
  const year = rows.map((r) => r.year).sort().at(-1)
  if (!year || year < DISTRICT_MIN_YEAR) return null
  const y = rows.filter((r) => r.year === year)
  const area = y.reduce((a, r) => a + (r.area_kha ?? 0) * 1000, 0)
  const withProd = y.filter((r) => r.production_kt != null)
  const prod = withProd.length ? withProd.reduce((a, r) => a + (r.production_kt ?? 0) * 1000, 0) : null
  const prodArea = withProd.reduce((a, r) => a + (r.area_kha ?? 0) * 1000, 0)
  return { year, area_ha: area, production_t: prod, yield_kg_ha: prod != null && prodArea > 0 ? (prod * 1000) / prodArea : null, seasons: y.length }
}

export function RainChart({ bars }: { bars: RainBar[] }) {
  const { t, i18n } = useTranslation()
  const lang = i18n.language
  const wrap = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(720)
  const [active, setActive] = useState<number | null>(null)
  const [table, setTable] = useState(false)
  useEffect(() => {
    const el = wrap.current
    if (!el) return
    const ro = new ResizeObserver(([e]) => setWidth(Math.max(280, e.contentRect.width)))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  const max = Math.max(5, ...bars.map((b) => b.mm))
  const step = max <= 10 ? 5 : max <= 40 ? 10 : max <= 100 ? 25 : 50
  const top = Math.ceil(max / step) * step
  const ticks = Array.from({ length: top / step + 1 }, (_, i) => i * step)
  const iw = width - M.left - M.right
  const ih = H - M.top - M.bottom
  const slot = iw / Math.max(1, bars.length)
  const bw = Math.max(2, slot - 2) // 2px surface gap between bars
  const x = (i: number) => M.left + i * slot + (slot - bw) / 2
  const y = (v: number) => M.top + ih - (v / top) * ih
  const firstForecast = bars.findIndex((b) => b.forecast)
  const fmt = (iso: string) => date(iso, lang, { day: 'numeric', month: 'short' })

  function onMove(e: PointerEvent<SVGSVGElement>) {
    const r = e.currentTarget.getBoundingClientRect()
    const px = ((e.clientX - r.left) / r.width) * width
    setActive(Math.min(bars.length - 1, Math.max(0, Math.floor((px - M.left) / slot))))
  }
  function onKey(e: KeyboardEvent<SVGSVGElement>) {
    if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
      e.preventDefault()
      setActive((a) => Math.min(bars.length - 1, Math.max(0, (a ?? bars.length - 1) + (e.key === 'ArrowRight' ? 1 : -1))))
    } else if (e.key === 'Escape') setActive(null)
  }
  if (!bars.length) return <p className="text-pewter">{t('field.noWeather', 'No weather data for this market yet.')}</p>
  const a = active !== null ? bars[active] : null
  const tipLeft = active !== null ? Math.min(Math.max(x(active) + bw / 2, 80), width - 80) : 0
  return (
    <figure>
      <div ref={wrap} className="relative">
        <svg width={width} height={H} viewBox={`0 0 ${width} ${H}`} className="block touch-pan-y select-none outline-none" tabIndex={0}
          role="img" aria-label={t('field.rainLabel', 'Daily rain chart. Use the left and right arrow keys to read values.')}
          onPointerMove={onMove} onPointerLeave={() => setActive(null)} onKeyDown={onKey}
          onFocus={() => setActive(bars.length - 1)} onBlur={() => setActive(null)}>
          {ticks.map((v) => (
            <g key={v}>
              <line x1={M.left} x2={width - M.right} y1={y(v)} y2={y(v)} stroke="#ececec" strokeWidth={1} />
              <text x={M.left - 8} y={y(v)} dy="0.32em" textAnchor="end" className="fill-pewter text-[12px] tabular-nums">{number(v, lang)}</text>
            </g>
          ))}
          {firstForecast > 0 && <rect x={M.left + firstForecast * slot} y={M.top} width={width - M.right - M.left - firstForecast * slot} height={ih} fill="#f6f6f4" />}
          {bars.map((b, i) => {
            const h = Math.max(0, y(0) - y(b.mm))
            if (h < 0.5) return null
            const r = Math.min(4, bw / 2, h)
            const x0 = x(i), y0 = y(b.mm)
            // rounded data end, square at the baseline
            const d = `M${x0},${y(0)}V${y0 + r}Q${x0},${y0} ${x0 + r},${y0}H${x0 + bw - r}Q${x0 + bw},${y0} ${x0 + bw},${y0 + r}V${y(0)}Z`
            return <path key={b.day} d={d} fill={b.forecast ? 'var(--color-band80)' : 'var(--color-data)'} opacity={active === null || active === i ? 1 : 0.55} />
          })}
          <text x={M.left} y={H - 6} className="fill-pewter text-[12px]">{fmt(bars[0].day)}</text>
          {firstForecast > 0 && <text x={M.left + firstForecast * slot + 6} y={M.top + 14} className="fill-graphite text-[12px] font-medium">{t('field.forecast', 'Forecast')}</text>}
          <text x={width - M.right} y={H - 6} textAnchor="end" className="fill-pewter text-[12px]">{fmt(bars.at(-1)!.day)}</text>
        </svg>
        {a && (
          <div className="pointer-events-none absolute top-2 -translate-x-1/2 rounded-2xl bg-charcoal px-3 py-2 text-sm text-white" style={{ left: tipLeft }} role="status">
            <div className="text-white/70">{fmt(a.day)}{a.forecast ? ` · ${t('field.forecast', 'Forecast')}` : ''}</div>
            <div className="font-semibold tabular-nums">{t('field.mm', '{{v}} mm', { v: number(a.mm, lang, 1) })}</div>
          </div>
        )}
      </div>
      <figcaption className="mt-3 flex flex-wrap items-center gap-x-6 gap-y-2 text-sm text-graphite">
        <span className="inline-flex items-center gap-2"><span className="h-3 w-3 rounded-sm bg-data" aria-hidden />{t('field.rainPast', 'Rain (recorded)')}</span>
        <span className="inline-flex items-center gap-2"><span className="h-3 w-3 rounded-sm bg-band80" aria-hidden />{t('field.rainNext', 'Rain (forecast)')}</span>
        <button type="button" className="link ml-auto" onClick={() => setTable((v) => !v)} aria-expanded={table}
          aria-label={`${table ? t('prices.hideTable', 'Hide table') : t('prices.showTable', 'Show as table')}: ${t('field.rainMm', 'Rain (mm)')}`}>
          {table ? t('prices.hideTable', 'Hide table') : t('prices.showTable', 'Show as table')}
        </button>
      </figcaption>
      {table && (
        <div className="mt-3 max-h-64 overflow-auto rounded-2xl border border-mist">
          <table className="w-full text-sm">
            <thead className="sticky top-0 bg-white text-left text-pewter"><tr><th className="px-3 py-2">{t('field.day', 'Day')}</th><th className="px-3 py-2 text-right">{t('field.rainMm', 'Rain (mm)')}</th></tr></thead>
            <tbody>{bars.map((b) => <tr key={b.day} className="border-t border-mist"><td className="px-3 py-1.5">{fmt(b.day)}{b.forecast ? ` · ${t('field.forecast', 'Forecast')}` : ''}</td><td className="px-3 py-1.5 text-right tabular-nums">{number(b.mm, lang, 1)}</td></tr>)}</tbody>
          </table>
        </div>
      )}
    </figure>
  )
}

function Stat({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="card bg-mist">
      <p className="eyebrow">{label}</p>
      <p className="mt-2 font-display text-3xl font-medium tabular-nums">{value}</p>
      {note && <p className="mt-1 text-sm text-graphite">{note}</p>}
    </div>
  )
}

export function FieldConditions({ market, crop }: { market: string; crop: string }) {
  const { t, i18n } = useTranslation()
  const lang = i18n.language
  const weather = useQuery({ queryKey: ['weather', market], queryFn: () => api.get<Weather>(`markets/${market}/weather`, { days: 60 }), retry: false, staleTime: 3600_000 })
  const soil = useQuery({ queryKey: ['soil', market], queryFn: () => api.get<Soil>(`markets/${market}/soil`), retry: false, staleTime: 86400_000 })
  const prod = useQuery({ queryKey: ['production', crop, market], queryFn: () => api.get<Production>(`commodities/${crop}/production`, { market }), retry: false, staleTime: 86400_000 })
  const bars = useMemo(() => rainBars(weather.data?.observed ?? [], weather.data?.forecast ?? []), [weather.data])
  const sum = weather.data?.summary
  const missing = (e: unknown) => e instanceof ApiError && e.status === 404
  const mm = (v: number | null | undefined) => (v == null ? '—' : t('field.mm', '{{v}} mm', { v: number(v, lang, 0) }))
  const national = (prod.data?.items ?? []).filter((r) => r.scope === 'national')
  const latestYear = national.map((r) => r.year).sort().at(-1)
  const latest = national.filter((r) => r.year === latestYear)
  const total = latest.find((r) => /total/i.test(r.season)) ?? latest[0]
  const here = useMemo(() => districtLatest(prod.data?.items ?? []), [prod.data])
  const districtName = prod.data?.district ? prod.data.district.toLowerCase().replace(/\b\w/g, (c) => c.toUpperCase()) : null
  const s = soil.data?.summary
  const reaction = { acidic: t('field.acidic', 'acidic'), neutral: t('field.neutral', 'neutral'), alkaline: t('field.alkaline', 'alkaline') }
  const texture = { clayey: t('field.clayey', 'Clayey'), sandy: t('field.sandy', 'Sandy'), loamy: t('field.loamy', 'Loamy') }

  return (
    <section aria-labelledby="field" className="space-y-6">
      <div>
        <h2 id="field" className="font-display text-title font-medium">{t('field.title', 'Weather and soil here')}</h2>
        <p className="mt-1 max-w-2xl text-graphite">{t('field.lead', 'Rain, heat and soil shape what reaches the market. These are measured and forecast for this market’s location.')}</p>
      </div>
      {weather.isLoading ? <Spinner /> : weather.data ? (
        <>
          <div className="grid gap-4 sm:grid-cols-3">
            <Stat label={t('field.rain30', 'Rain, last 30 days')} value={mm(sum?.rain_last_30d_mm)}
              note={sum?.rain_normal_30d_mm != null ? t('field.normal', 'Usual for this time of year: {{v}}', { v: mm(sum.rain_normal_30d_mm) }) : undefined} />
            <Stat label={t('field.rain16', 'Rain expected, next 16 days')} value={mm(sum?.rain_next_16d_mm)}
              note={sum?.et0_next_16d_mm != null ? t('field.et0', 'Crops lose about {{v}} to evaporation', { v: mm(sum.et0_next_16d_mm) }) : undefined} />
            <Stat label={t('field.hot', 'Hot days ahead (35 °C or more)')} value={number(sum?.hot_days_next_16d ?? 0, lang)} />
          </div>
          <RainChart bars={bars} />
          <p className="text-sm text-pewter">{weather.data.attribution}</p>
        </>
      ) : missing(weather.error) || weather.error ? <p className="text-pewter">{t('field.noWeather', 'No weather data for this market yet.')}</p> : null}

      <div className="grid gap-4 lg:grid-cols-2">
        <div className="card bg-bone">
          <p className="eyebrow">{t('field.soil', 'Soil (top 30 cm)')}</p>
          {soil.isLoading ? <Spinner /> : s ? (
            <>
              <dl className="mt-3 grid grid-cols-2 gap-x-6 gap-y-3">
                <div><dt className="text-sm text-pewter">{t('field.ph', 'pH')}</dt><dd className="text-xl font-medium tabular-nums">{s.ph != null ? number(s.ph, lang, 1) : '—'}{s.reaction ? ` · ${reaction[s.reaction]}` : ''}</dd></div>
                <div><dt className="text-sm text-pewter">{t('field.texture', 'Texture')}</dt><dd className="text-xl font-medium">{s.texture ? texture[s.texture] : '—'}</dd></div>
                <div><dt className="text-sm text-pewter">{t('field.claySand', 'Clay / sand')}</dt><dd className="text-xl font-medium tabular-nums">{s.clay_pct != null && s.sand_pct != null ? `${number(s.clay_pct, lang, 0)}% / ${number(s.sand_pct, lang, 0)}%` : '—'}</dd></div>
                <div><dt className="text-sm text-pewter">{t('field.carbon', 'Organic carbon')}</dt><dd className="text-xl font-medium tabular-nums">{s.organic_carbon_g_kg != null ? t('field.gkg', '{{v}} g/kg', { v: number(s.organic_carbon_g_kg, lang, 1) }) : '—'}</dd></div>
              </dl>
              <p className="mt-4 text-sm text-pewter">{t('field.soilNote', 'Mapped estimates for the area, not a test of your field. A Soil Health Card test is best for fertiliser doses.')}</p>
              <p className="mt-1 text-sm text-pewter">{soil.data!.attribution}</p>
            </>
          ) : <p className="mt-3 text-pewter">{t('field.noSoil', 'No soil data for this market yet.')}</p>}
        </div>
        <div className="card bg-bone">
          <p className="eyebrow">{t('field.india', 'This crop across India')}</p>
          {prod.isLoading ? <Spinner /> : total ? (
            <>
              <p className="mt-1 text-sm text-pewter">{t('field.season', '{{season}}, {{year}}', { season: total.season, year: total.year })}</p>
              <dl className="mt-3 grid grid-cols-3 gap-4">
                <div><dt className="text-sm text-pewter">{t('field.area', 'Area')}</dt><dd className="text-xl font-medium tabular-nums">{total.area_kha != null ? t('field.lakhHa', '{{v}} lakh ha', { v: number(total.area_kha / 100, lang, 1) }) : '—'}</dd></div>
                <div><dt className="text-sm text-pewter">{t('field.production', 'Production')}</dt><dd className="text-xl font-medium tabular-nums">{total.production_kt != null ? t('field.lakhT', '{{v}} lakh t', { v: number(total.production_kt / 100, lang, 1) }) : '—'}</dd></div>
                <div><dt className="text-sm text-pewter">{t('field.yield', 'Yield')}</dt><dd className="text-xl font-medium tabular-nums">{total.yield_kg_ha != null ? t('field.kgHa', '{{v}} kg/ha', { v: number(total.yield_kg_ha, lang, 0) }) : '—'}</dd></div>
              </dl>
              <p className="mt-4 text-sm text-pewter">{prod.data!.attribution}</p>
            </>
          ) : <p className="mt-3 text-pewter">{t('field.noStats', 'No national statistics for this crop yet.')}</p>}
        </div>
        {here && districtName && (
          <div className="card bg-bone lg:col-span-2">
            <p className="eyebrow">{t('field.district', 'This crop in {{district}} district', { district: districtName })}</p>
            <p className="mt-1 text-sm text-pewter">{t('field.districtYear', 'All seasons, {{year}} (latest year published)', { year: here.year })}</p>
            <dl className="mt-3 grid grid-cols-3 gap-4">
              <div><dt className="text-sm text-pewter">{t('field.area', 'Area')}</dt><dd className="text-xl font-medium tabular-nums">{t('field.ha', '{{v}} ha', { v: number(here.area_ha, lang, 0) })}</dd></div>
              <div><dt className="text-sm text-pewter">{t('field.production', 'Production')}</dt><dd className="text-xl font-medium tabular-nums">{here.production_t != null ? t('field.tonnes', '{{v}} t', { v: number(here.production_t, lang, 0) }) : '—'}</dd></div>
              <div><dt className="text-sm text-pewter">{t('field.yield', 'Yield')}</dt><dd className="text-xl font-medium tabular-nums">{here.yield_kg_ha != null ? t('field.kgHa', '{{v}} kg/ha', { v: number(here.yield_kg_ha, lang, 0) }) : '—'}</dd></div>
            </dl>
            <p className="mt-4 text-sm text-pewter">{t('field.districtNote', 'District figures are older than the national ones. The district series is published only up to this year.')}</p>
          </div>
        )}
      </div>
    </section>
  )
}
