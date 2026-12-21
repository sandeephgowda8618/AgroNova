import 'leaflet/dist/leaflet.css'
import { useQuery } from '@tanstack/react-query'
import L from 'leaflet'
import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { MapContainer, Marker, Popup, TileLayer, useMap } from 'react-leaflet'
import { Link } from 'react-router'
import { Icon } from '@/components/Icon'
import { Badge, Empty, ErrorNote, PageHeader, Segmented, Spinner, Stars } from '@/components/ui'
import { api } from '@/lib/api'
import { number } from '@/lib/format'
import { useProfile } from '@/lib/queries'
import type { Dealer, DealerCategory, DealerSearch } from '@/lib/types'

const pin = (verified: boolean) => L.divIcon({
  className: '',
  html: `<span style="display:grid;place-items:center;width:30px;height:30px;border-radius:999px;background:${verified ? '#07503f' : '#353535'};border:3px solid #fff"><span style="width:8px;height:8px;border-radius:999px;background:#e8fe85"></span></span>`,
  iconSize: [30, 30],
  iconAnchor: [15, 15],
})

function Fit({ points }: { points: [number, number][] }) {
  const map = useMap()
  useEffect(() => {
    if (points.length) map.fitBounds(L.latLngBounds(points).pad(0.2), { maxZoom: 13 })
  }, [map, points])
  return null
}

export function useCategoryLabels() {
  const { t } = useTranslation()
  return {
    seed: t('dealers.seed', 'Seeds'), fertiliser: t('dealers.fertiliser', 'Fertilisers'),
    pesticide: t('dealers.pesticide', 'Pesticides'), equipment: t('dealers.equipment', 'Equipment'),
  } as Record<DealerCategory, string>
}

export default function Dealers() {
  const { t, i18n } = useTranslation()
  const profile = useProfile()
  const labels = useCategoryLabels()
  const [category, setCategory] = useState<DealerCategory | 'all'>('all')
  const [openNow, setOpenNow] = useState(false)
  const [here, setHere] = useState<{ lat: number; lon: number } | null>(null)
  const loc = here ?? profile.data?.location ?? null
  const search = useQuery({
    queryKey: ['dealers', category, openNow, loc?.lat, loc?.lon, profile.data?.district_code],
    queryFn: () => api.get<DealerSearch>('dealers/search', {
      lat: loc?.lat, lon: loc?.lon, district: loc ? undefined : profile.data?.district_code ?? undefined,
      category: category === 'all' ? undefined : category, open_now: openNow || undefined,
    }),
    enabled: !!loc || !!profile.data?.district_code,
  })
  const dealers = useMemo(() => search.data?.items ?? [], [search.data])
  const points = useMemo(() => dealers.map((d) => [d.location.lat, d.location.lon] as [number, number]), [dealers])
  const center: [number, number] = loc ? [loc.lat, loc.lon] : [12.97, 77.59]

  return (
    <>
      <PageHeader eyebrow={t('dealers.eyebrow', 'Dealers')} title={t('dealers.title', 'Input dealers near you')}
        lead={t('dealers.lead', 'Verified shops have a current licence checked by AgroNova. Ratings come from farmers who contacted them.')} />
      <div className="page">
        <div className="flex flex-wrap items-center gap-3">
          <Segmented label={t('dealers.category', 'Category')} value={category} onChange={setCategory}
            options={[{ value: 'all', label: t('dealers.all', 'All') }, ...(Object.keys(labels) as DealerCategory[]).map((c) => ({ value: c, label: labels[c] }))]} />
          <button className="chip" aria-pressed={openNow} onClick={() => setOpenNow((o) => !o)}>{t('dealers.openNow', 'Open now')}</button>
          <button className="btn-link ml-auto text-sm" onClick={() => navigator.geolocation?.getCurrentPosition(
            (p) => setHere({ lat: p.coords.latitude, lon: p.coords.longitude }), () => undefined, { maximumAge: 300_000 })}>
            <Icon name="pin" size={16} /> {t('dealers.useLocation', 'Use my current location')}
          </button>
        </div>

        {!loc && !profile.data?.district_code && !profile.isLoading ? (
          <div className="mt-8"><Empty icon="pin" title={t('dealers.needLocation', 'Where are you?')} body={t('dealers.needLocationBody', 'Share your location or set your district in your profile to find dealers nearby.')}
            action={<Link to="/profile" className="btn-primary">{t('home.completeProfile', 'Complete your profile')}</Link>} /></div>
        ) : (
          <div className="mt-8 grid gap-6 lg:grid-cols-[1fr_420px]">
            <div className="h-80 overflow-hidden rounded-hero bg-ash sm:h-[28rem] lg:sticky lg:top-24 lg:h-[36rem]">
              <MapContainer center={center} zoom={11} className="size-full" scrollWheelZoom={false} attributionControl>
                <TileLayer url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors' />
                <Fit points={points} />
                {dealers.map((d) => (
                  <Marker key={d.dealer_id} position={[d.location.lat, d.location.lon]} icon={pin(d.verified)} title={d.shop_name}>
                    <Popup><Link to={`/dealers/${d.dealer_id}`} className="font-medium text-forest">{d.shop_name}</Link></Popup>
                  </Marker>
                ))}
              </MapContainer>
            </div>
            <section aria-live="polite">
              {search.isLoading ? <Spinner /> : search.error ? <ErrorNote error={search.error} onRetry={() => search.refetch()} /> : dealers.length === 0 ? (
                <Empty icon="store" title={t('dealers.empty', 'No dealers found')} body={t('dealers.emptyBody', 'Try another category or turn off "Open now".')} />
              ) : (
                <>
                  <p className="mb-3 text-sm text-pewter">{t('dealers.within', '{{count}} dealers within {{km}} km', { count: dealers.length, km: search.data?.radius_km })}</p>
                  <ul className="space-y-3">{dealers.map((d) => <li key={d.dealer_id}><DealerCard d={d} lang={i18n.language} /></li>)}</ul>
                </>
              )}
            </section>
          </div>
        )}
      </div>
    </>
  )
}

function DealerCard({ d, lang }: { d: Dealer; lang: string }) {
  const { t } = useTranslation()
  const labels = useCategoryLabels()
  return (
    <Link to={`/dealers/${d.dealer_id}`} className="card block bg-white ring-1 ring-black/5 transition-colors hover:bg-mist">
      <div className="flex items-start justify-between gap-3">
        <h3 className="font-display text-xl font-medium">{d.shop_name}</h3>
        {d.distance_km !== undefined && <span className="shrink-0 text-sm text-pewter">{t('prices.km', '{{km}} km', { km: number(d.distance_km, lang, 1) })}</span>}
      </div>
      <p className="mt-1 text-sm text-graphite">{d.address}</p>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        {d.verified && <Badge tone="lime"><Icon name="verified" size={14} /> {t('dealers.verified', 'Verified')}</Badge>}
        {d.open_now === true && <Badge tone="sage">{t('dealers.open', 'Open')}</Badge>}
        {d.open_now === false && <Badge tone="ash">{t('dealers.closed', 'Closed')}</Badge>}
        {d.categories.map((c) => <Badge key={c} tone="sky">{labels[c]}</Badge>)}
      </div>
      {d.rating.count > 0 && (
        <p className="mt-3 flex items-center gap-2 text-sm text-graphite">
          <Stars value={d.rating.mean ?? d.rating.bayes} /> {number(d.rating.mean ?? d.rating.bayes, lang, 1)}
          <span className="text-pewter">({t('dealers.reviews', '{{count}} reviews', { count: d.rating.count })})</span>
        </p>
      )}
    </Link>
  )
}
