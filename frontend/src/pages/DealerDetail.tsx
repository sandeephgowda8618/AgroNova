import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate, useParams } from 'react-router'
import { Icon } from '@/components/Icon'
import { MediaImage } from '@/components/MediaImage'
import { PersonName } from '@/components/Person'
import { ReportButton } from '@/components/Report'
import { Badge, ErrorNote, PageHeader, Spinner, Stars } from '@/components/ui'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { number, relative } from '@/lib/format'
import type { Dealer, DealerCategory, Review } from '@/lib/types'
import { useCategoryLabels } from './Dealers'

const DAYS = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'] as const

export default function DealerDetail() {
  const { id } = useParams()
  const { t, i18n } = useTranslation()
  const { hasRole } = useAuth()
  const navigate = useNavigate()
  const labels = useCategoryLabels()
  const dealer = useQuery({ queryKey: ['dealer', id], queryFn: () => api.get<Dealer>(`dealers/${id}`) })
  const reviews = useQuery({ queryKey: ['dealer', id, 'reviews'], queryFn: () => api.get<{ items: Review[] }>(`dealers/${id}/reviews`) })
  const [category, setCategory] = useState<DealerCategory | null>(null)
  const contact = useMutation({
    mutationFn: async (cat: DealerCategory) => {
      const inq = await api.post<{ dealer_user_id: string }>(`dealers/${id}/inquiries`, { category: cat })
      return api.post<{ conversation_id: string }>('conversations', { user_id: inq.dealer_user_id, context: { dealer_id: id, category: cat } })
    },
    onSuccess: (c) => navigate(`/chats/${c.conversation_id}`),
  })
  const dayNames: Record<string, string> = {
    mon: t('days.mon', 'Monday'), tue: t('days.tue', 'Tuesday'), wed: t('days.wed', 'Wednesday'), thu: t('days.thu', 'Thursday'),
    fri: t('days.fri', 'Friday'), sat: t('days.sat', 'Saturday'), sun: t('days.sun', 'Sunday'),
  }

  if (dealer.isLoading) return <div className="page pt-10"><Spinner /></div>
  if (dealer.error || !dealer.data) return <div className="page pt-10"><ErrorNote error={dealer.error} onRetry={() => dealer.refetch()} /></div>
  const d = dealer.data
  const cat = category ?? d.categories[0]

  return (
    <>
      <PageHeader back="/dealers" eyebrow={d.categories.map((c) => labels[c]).join(' · ')} title={d.shop_name} lead={d.address} />
      <div className="page grid gap-8 lg:grid-cols-[1fr_360px]">
        <div className="space-y-8">
          <div className="flex flex-wrap items-center gap-2">
            {d.verified ? <Badge tone="lime"><Icon name="verified" size={14} /> {t('dealers.verifiedLong', 'Licence verified')}</Badge>
              : d.verification === 'expired' ? <Badge tone="peach">{t('dealers.expired', 'Licence check expired')}</Badge>
              : <Badge tone="ash">{t('dealers.unverified', 'Not verified')}</Badge>}
            {d.open_now === true && <Badge tone="sage">{t('dealers.open', 'Open')}</Badge>}
            {d.open_now === false && <Badge tone="ash">{t('dealers.closed', 'Closed')}</Badge>}
            {d.rating.count > 0 && <span className="ml-2 inline-flex items-center gap-2 text-graphite"><Stars value={d.rating.mean ?? 0} /> {number(d.rating.mean, i18n.language, 1)} ({d.rating.count})</span>}
          </div>
          {d.photo_media_ids.length > 0 && (
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
              {d.photo_media_ids.map((m) => <MediaImage key={m} id={m} alt={d.shop_name} className="aspect-[4/3] w-full rounded-card object-cover" />)}
            </div>
          )}
          <section aria-labelledby="reviews">
            <h2 id="reviews" className="font-display text-2xl">{t('dealers.reviewsTitle', 'Reviews')}</h2>
            {hasRole('farmer') && <ReviewForm dealerId={d.dealer_id} />}
            {reviews.data?.items.length ? (
              <ul className="mt-6 space-y-5">
                {reviews.data.items.map((r) => (
                  <li key={r.review_id} className="border-b border-black/5 pb-5">
                    <div className="flex flex-wrap items-center gap-2 text-sm"><PersonName id={r.farmer_id} /><Stars value={r.rating} /><span className="text-pewter">· {relative(r.created_at, i18n.language)}</span></div>
                    {r.text && <p className="prose-measure mt-2 text-charcoal">{r.text}</p>}
                    {r.reply && <p className="mt-3 rounded-2xl bg-mist px-4 py-3 text-sm text-graphite"><strong className="block text-charcoal">{t('dealers.reply', 'Reply from the dealer')}</strong>{r.reply.text}</p>}
                  </li>
                ))}
              </ul>
            ) : <p className="mt-4 text-pewter">{t('dealers.noReviews', 'No reviews yet.')}</p>}
          </section>
          <ReportButton type="dealer" id={d.dealer_id} />
        </div>
        <aside className="space-y-4">
          {hasRole('farmer') && (
            <div className="card bg-forest text-white">
              <h2 className="font-display text-2xl">{t('dealers.contactTitle', 'Contact this dealer')}</h2>
              <p className="mt-2 text-white/80">{t('dealers.contactLead', 'Start a chat about what you need. You can review the dealer afterwards.')}</p>
              {d.categories.length > 1 && (
                <div className="mt-4 flex flex-wrap gap-2" role="group" aria-label={t('dealers.category', 'Category')}>
                  {d.categories.map((c) => (
                    <button key={c} className="chip border-white/40 text-white aria-pressed:border-lime aria-pressed:bg-lime aria-pressed:text-forest" aria-pressed={cat === c} onClick={() => setCategory(c)}>{labels[c]}</button>
                  ))}
                </div>
              )}
              <button className="btn mt-5 w-full bg-lime text-forest hover:bg-[#dcf56a]" onClick={() => contact.mutate(cat)} disabled={contact.isPending}>
                <Icon name="chat" size={18} /> {t('dealers.startChat', 'Start a chat')}
              </button>
              {contact.error ? <div className="mt-3"><ErrorNote error={contact.error} /></div> : null}
            </div>
          )}
          {d.opening_hours && (
            <div className="card bg-mist">
              <h2 className="font-display text-xl">{t('dealers.hours', 'Opening hours')}</h2>
              <dl className="mt-3 space-y-1.5 text-sm">
                {DAYS.map((day) => (
                  <div key={day} className="flex justify-between gap-4">
                    <dt className="text-graphite">{dayNames[day]}</dt>
                    <dd className="tabular-nums">{d.opening_hours?.[day]?.length ? d.opening_hours[day].map((r) => r.join('–')).join(', ') : t('dealers.closed', 'Closed')}</dd>
                  </div>
                ))}
              </dl>
            </div>
          )}
          <a className="btn-quiet w-full" target="_blank" rel="noreferrer" href={`https://www.openstreetmap.org/?mlat=${d.location.lat}&mlon=${d.location.lon}#map=17/${d.location.lat}/${d.location.lon}`}>
            <Icon name="pin" size={18} /> {t('dealers.directions', 'Open in map')}
          </a>
        </aside>
      </div>
    </>
  )
}

function ReviewForm({ dealerId }: { dealerId: string }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const [rating, setRating] = useState(0)
  const [text, setText] = useState('')
  const add = useMutation({
    mutationFn: () => api.post(`dealers/${dealerId}/reviews`, { rating, ...(text.trim() ? { text: text.trim() } : {}) }),
    onSuccess: () => { setRating(0); setText(''); void qc.invalidateQueries({ queryKey: ['dealer', dealerId] }) },
  })
  function submit(e: FormEvent) {
    e.preventDefault()
    if (rating) add.mutate()
  }
  return (
    <form onSubmit={submit} className="mt-4 rounded-card bg-mist p-5">
      <fieldset>
        <legend className="label">{t('dealers.yourRating', 'Your rating')}</legend>
        <div className="flex gap-1">
          {[1, 2, 3, 4, 5].map((n) => (
            <button key={n} type="button" onClick={() => setRating(n)} aria-pressed={rating >= n} aria-label={t('dealers.stars', '{{count}} stars', { count: n })}
              className="grid size-10 place-items-center rounded-full text-forest hover:bg-white">
              <svg width="24" height="24" viewBox="0 0 24 24" fill={rating >= n ? 'currentColor' : 'none'} stroke="currentColor" strokeWidth={1.5} aria-hidden><path d="m12 3 2.8 5.7 6.2.9-4.5 4.4 1 6.2L12 17.3 6.5 20.2l1-6.2L3 9.6l6.2-.9L12 3Z" /></svg>
            </button>
          ))}
        </div>
      </fieldset>
      <label htmlFor="review-text" className="label mt-4">{t('dealers.reviewText', 'Tell other farmers about your experience (optional)')}</label>
      <textarea id="review-text" rows={3} maxLength={1000} value={text} onChange={(e) => setText(e.target.value)}
        className="w-full rounded-[24px] border border-[#d6d6d6] bg-white px-5 py-3 focus:border-forest focus:outline-none" />
      {add.error ? <div className="mt-3"><ErrorNote error={add.error} /></div> : null}
      {add.isSuccess && <p className="mt-3 text-forest" role="status">{t('dealers.reviewThanks', 'Thank you for your review.')}</p>}
      <button className="btn-primary mt-3" disabled={!rating || add.isPending}>{t('dealers.submitReview', 'Post review')}</button>
    </form>
  )
}
