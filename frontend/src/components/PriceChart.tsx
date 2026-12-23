/** Price history and forecast: one entity, one hue. History solid, forecast dashed, 80 %/95 % bands as
 *  lighter tints of the same hue. Crosshair tooltip (pointer and keyboard) and a table view. */
import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { date, rupees } from '@/lib/format'
import type { HistoryPoint, HorizonPoint } from '@/lib/types'

export interface ChartPoint { period: string; value?: number; mean?: number; lo80?: number; hi80?: number; lo95?: number; hi95?: number }

export function mergeSeries(history: HistoryPoint[], horizon: HorizonPoint[]): ChartPoint[] {
  const pts: ChartPoint[] = history.map((h) => ({ period: h.period, value: h.modal }))
  const lastHist = history.at(-1)
  if (lastHist && horizon.length) pts[pts.length - 1] = { ...pts[pts.length - 1], mean: lastHist.modal } // join the lines
  for (const f of horizon) pts.push({ period: f.period, mean: f.mean, lo80: f.lo80, hi80: f.hi80, lo95: f.lo95, hi95: f.hi95 })
  return pts
}

export function niceTicks(min: number, max: number, count = 4): number[] {
  if (!(max > min)) return [min]
  const raw = (max - min) / count
  const mag = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? raw
  const out: number[] = []
  for (let v = Math.ceil(min / step) * step; v <= max + 1e-9; v += step) out.push(Math.round(v * 100) / 100)
  return out
}

const H = 300
const M = { top: 16, right: 16, bottom: 28, left: 64 }

export function PriceChart({ history, horizon, granularity }: { history: HistoryPoint[]; horizon: HorizonPoint[]; granularity: string }) {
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

  const pts = useMemo(() => mergeSeries(history, horizon), [history, horizon])
  const vals = pts.flatMap((p) => [p.value, p.lo95, p.hi95, p.mean].filter((v): v is number => v !== undefined))
  const lo = Math.min(...vals)
  const hi = Math.max(...vals)
  const pad = (hi - lo) * 0.08 || hi * 0.1 || 1
  const ticks = niceTicks(Math.max(0, lo - pad), hi + pad)
  const yMin = Math.min(ticks[0], lo - pad)
  const yMax = Math.max(ticks.at(-1)!, hi + pad)
  const iw = width - M.left - M.right
  const ih = H - M.top - M.bottom
  const x = (i: number) => M.left + (pts.length <= 1 ? iw / 2 : (i / (pts.length - 1)) * iw)
  const y = (v: number) => M.top + ih - ((v - yMin) / (yMax - yMin)) * ih

  const line = (key: 'value' | 'mean') => pts.map((p, i) => (p[key] === undefined ? null : `${x(i)},${y(p[key]!)}`)).filter(Boolean).join(' ')
  const band = (loK: 'lo80' | 'lo95', hiK: 'hi80' | 'hi95') => {
    const idx = pts.map((p, i) => (p[loK] !== undefined ? i : -1)).filter((i) => i >= 0)
    if (!idx.length) return ''
    const start = history.length ? history.length - 1 : idx[0]
    const top = [`${x(start)},${y(pts[start].value ?? pts[start].mean!)}`, ...idx.map((i) => `${x(i)},${y(pts[i][hiK]!)}`)]
    const bottom = [...idx].reverse().map((i) => `${x(i)},${y(pts[i][loK]!)}`)
    return [...top, ...bottom].join(' ')
  }
  const fmtX = (iso: string) => date(iso, lang, granularity === 'monthly' ? { month: 'short', year: '2-digit' } : { day: 'numeric', month: 'short' })
  const xLabels = [0, Math.floor((pts.length - 1) / 2), pts.length - 1].filter((v, i, a) => a.indexOf(v) === i)
  const forecastStart = history.length ? x(history.length - 1) : null

  function onMove(e: PointerEvent<SVGSVGElement>) {
    const r = e.currentTarget.getBoundingClientRect()
    const px = ((e.clientX - r.left) / r.width) * width
    const i = Math.round(((px - M.left) / iw) * (pts.length - 1))
    setActive(Math.min(pts.length - 1, Math.max(0, i)))
  }
  function onKey(e: KeyboardEvent<SVGSVGElement>) {
    if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
      e.preventDefault()
      setActive((a) => Math.min(pts.length - 1, Math.max(0, (a ?? pts.length - 1) + (e.key === 'ArrowRight' ? 1 : -1))))
    } else if (e.key === 'Escape') setActive(null)
  }

  const a = active !== null ? pts[active] : null
  const tipLeft = active !== null ? Math.min(Math.max(x(active), 90), width - 90) : 0

  if (!pts.length) return <p className="text-pewter">{t('prices.noHistory', 'No price history for this market yet.')}</p>
  return (
    <figure>
      <div ref={wrap} className="relative">
        <svg width={width} height={H} viewBox={`0 0 ${width} ${H}`} className="block touch-pan-y select-none outline-none" tabIndex={0}
          role="img" aria-label={t('prices.chartLabel', 'Price chart. Use the left and right arrow keys to read values.')}
          onPointerMove={onMove} onPointerLeave={() => setActive(null)} onKeyDown={onKey} onFocus={() => setActive(pts.length - 1)} onBlur={() => setActive(null)}>
          {ticks.map((v) => (
            <g key={v}>
              <line x1={M.left} x2={width - M.right} y1={y(v)} y2={y(v)} stroke="#ececec" strokeWidth={1} />
              <text x={M.left - 10} y={y(v)} dy="0.32em" textAnchor="end" className="fill-pewter text-[12px] tabular-nums">{rupees(v, lang)}</text>
            </g>
          ))}
          {forecastStart !== null && horizon.length > 0 && (
            <rect x={forecastStart} y={M.top} width={width - M.right - forecastStart} height={ih} fill="#f6f6f4" />
          )}
          <polygon points={band('lo95', 'hi95')} fill="var(--color-band95)" />
          <polygon points={band('lo80', 'hi80')} fill="var(--color-band80)" />
          <polyline points={line('value')} fill="none" stroke="var(--color-data)" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
          <polyline points={line('mean')} fill="none" stroke="var(--color-data)" strokeWidth={2} strokeDasharray="6 4" strokeLinejoin="round" strokeLinecap="round" />
          {xLabels.map((i) => (
            <text key={i} x={x(i)} y={H - 6} textAnchor={i === 0 ? 'start' : i === pts.length - 1 ? 'end' : 'middle'} className="fill-pewter text-[12px]">{fmtX(pts[i].period)}</text>
          ))}
          {forecastStart !== null && horizon.length > 0 && (
            <text x={forecastStart + 8} y={M.top + 14} className="fill-graphite text-[12px] font-medium">{t('prices.forecast', 'Forecast')}</text>
          )}
          {a && active !== null && (
            <g pointerEvents="none">
              <line x1={x(active)} x2={x(active)} y1={M.top} y2={M.top + ih} stroke="#353535" strokeWidth={1} />
              <circle cx={x(active)} cy={y(a.value ?? a.mean!)} r={5} fill="var(--color-data)" stroke="#fff" strokeWidth={2} />
            </g>
          )}
        </svg>
        {a && active !== null && (
          <div className="pointer-events-none absolute top-2 -translate-x-1/2 rounded-2xl bg-charcoal px-3 py-2 text-sm text-white" style={{ left: tipLeft }} role="status">
            <div className="text-white/70">{fmtX(a.period)}</div>
            {a.value !== undefined && <div className="font-semibold tabular-nums">{rupees(a.value, lang)}</div>}
            {a.value === undefined && a.mean !== undefined && (
              <>
                <div className="font-semibold tabular-nums">{t('prices.expected', 'Expected {{v}}', { v: rupees(a.mean, lang) })}</div>
                {a.lo80 !== undefined && <div className="text-white/80 tabular-nums">{t('prices.range80', '80% range {{lo}} – {{hi}}', { lo: rupees(a.lo80, lang), hi: rupees(a.hi80, lang) })}</div>}
              </>
            )}
          </div>
        )}
      </div>
      <figcaption className="mt-4 flex flex-wrap items-center gap-x-6 gap-y-2 text-sm text-graphite">
        <span className="inline-flex items-center gap-2"><svg width="22" height="4" aria-hidden><line x1="0" x2="22" y1="2" y2="2" stroke="var(--color-data)" strokeWidth="2" /></svg>{t('prices.legendActual', 'Price')}</span>
        {horizon.length > 0 && (
          <>
            <span className="inline-flex items-center gap-2"><svg width="22" height="4" aria-hidden><line x1="0" x2="22" y1="2" y2="2" stroke="var(--color-data)" strokeWidth="2" strokeDasharray="6 4" /></svg>{t('prices.legendForecast', 'Forecast')}</span>
            <span className="inline-flex items-center gap-2"><span className="h-3 w-5 rounded-sm bg-band80" aria-hidden />{t('prices.legend80', 'Likely range (80%)')}</span>
            <span className="inline-flex items-center gap-2"><span className="h-3 w-5 rounded-sm bg-band95" aria-hidden />{t('prices.legend95', 'Wider range (95%)')}</span>
          </>
        )}
        {/* the name says which table: the prices page has a second one, for rain (RC-048) */}
        <button type="button" className="btn-link ml-auto" aria-expanded={table} onClick={() => setTable((v) => !v)}
          aria-label={`${table ? t('prices.hideTable', 'Hide table') : t('prices.showTable', 'Show as table')}: ${t('prices.tableLabel', 'Price table')}`}>
          {table ? t('prices.hideTable', 'Hide table') : t('prices.showTable', 'Show as table')}
        </button>
      </figcaption>
      {table && (
        <div className="mt-4 max-h-80 overflow-auto rounded-card bg-mist focus-visible:outline-3 focus-visible:outline-forest" tabIndex={0} role="region"
          aria-label={t('prices.tableLabel', 'Price table')}>
          <table className="w-full text-left text-sm">
            <thead className="sticky top-0 bg-mist text-pewter">
              <tr><th className="px-4 py-3 font-medium">{t('prices.period', 'Period')}</th><th className="px-4 py-3 font-medium">{t('prices.legendActual', 'Price')}</th>
                <th className="px-4 py-3 font-medium">{t('prices.legendForecast', 'Forecast')}</th><th className="px-4 py-3 font-medium">{t('prices.legend80', 'Likely range (80%)')}</th></tr>
            </thead>
            <tbody className="tabular-nums">
              {pts.map((p) => (
                <tr key={p.period} className="border-t border-black/5">
                  <td className="px-4 py-2">{fmtX(p.period)}</td>
                  <td className="px-4 py-2">{p.value !== undefined ? rupees(p.value, lang) : ''}</td>
                  <td className="px-4 py-2">{p.value === undefined && p.mean !== undefined ? rupees(p.mean, lang) : ''}</td>
                  <td className="px-4 py-2">{p.lo80 !== undefined ? `${rupees(p.lo80, lang)} – ${rupees(p.hi80, lang)}` : ''}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </figure>
  )
}
