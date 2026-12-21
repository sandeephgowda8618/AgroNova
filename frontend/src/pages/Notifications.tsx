import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import clsx from 'clsx'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'
import { Icon, type IconName } from '@/components/Icon'
import { Empty, ErrorNote, PageHeader, Spinner } from '@/components/ui'
import { api, type Page } from '@/lib/api'
import { relative } from '@/lib/format'
import type { Notification } from '@/lib/types'

const ICONS: Record<string, IconName> = { price_alert: 'chart', reply: 'people', verification: 'verified', diagnosis: 'leaf', message: 'chat', moderation: 'shield', security: 'shield' }

/** Only same-origin app paths are followed from a notification link. */
export function safeLink(link: string | null): string | null {
  if (!link) return null
  return link.startsWith('/') && !link.startsWith('//') ? link : null
}

export default function Notifications() {
  const { t, i18n } = useTranslation()
  const qc = useQueryClient()
  const navigate = useNavigate()
  const list = useInfiniteQuery({
    queryKey: ['notifications', 'list'],
    queryFn: ({ pageParam }) => api.get<Page<Notification>>('notifications', { limit: 30, cursor: pageParam }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (l) => l.next_cursor ?? undefined,
  })
  const refresh = () => qc.invalidateQueries({ queryKey: ['notifications'] })
  const read = useMutation({ mutationFn: (id: string) => api.post(`notifications/${id}/read`), onSuccess: refresh })
  const readAll = useMutation({ mutationFn: () => api.post('notifications/read-all'), onSuccess: refresh })
  const items = list.data?.pages.flatMap((p) => p.items) ?? []

  return (
    <>
      <PageHeader eyebrow={t('nav.notifications', 'Notifications')} title={t('notifications.title', 'Updates for you')}
        actions={items.some((n) => !n.read) ? <button className="btn-quiet" onClick={() => readAll.mutate()}><Icon name="check" size={18} /> {t('notifications.readAll', 'Mark all as read')}</button> : undefined} />
      <div className="page grid gap-10 lg:grid-cols-[1fr_340px]">
        <section aria-live="polite">
          {list.isLoading ? <Spinner /> : list.error ? <ErrorNote error={list.error} onRetry={() => list.refetch()} /> : items.length === 0 ? (
            <Empty icon="bell" title={t('notifications.empty', 'You are all caught up')} body={t('notifications.emptyBody', 'Price alerts, replies and diagnosis results will appear here.')} />
          ) : (
            <ul className="divide-y divide-black/5 overflow-hidden rounded-hero bg-mist">
              {items.map((n) => (
                <li key={n.notification_id}>
                  <button className={clsx('flex w-full items-start gap-4 px-5 py-4 text-left transition-colors hover:bg-ash sm:px-6', !n.read && 'bg-white')}
                    onClick={() => { if (!n.read) read.mutate(n.notification_id); const to = safeLink(n.link); if (to) navigate(to) }}>
                    <span className={clsx('grid size-10 shrink-0 place-items-center rounded-full', n.read ? 'bg-ash text-graphite' : 'bg-lime text-forest')}><Icon name={ICONS[n.type] ?? 'bell'} size={20} /></span>
                    <span className="min-w-0 flex-1">
                      <span className="flex items-baseline justify-between gap-3">
                        <span className={clsx('text-charcoal', !n.read && 'font-semibold')}>{n.title}{n.count > 1 && <span className="ml-2 text-sm font-normal text-pewter">×{n.count}</span>}</span>
                        <span className="shrink-0 text-xs text-pewter">{relative(n.created_at, i18n.language)}</span>
                      </span>
                      <span className="mt-0.5 block text-sm text-graphite">{n.body}</span>
                    </span>
                    {!n.read && <span className="mt-2 size-2.5 shrink-0 rounded-full bg-forest" aria-label={t('notifications.unread', 'Unread')} />}
                  </button>
                </li>
              ))}
            </ul>
          )}
          {list.hasNextPage && <div className="mt-6 flex justify-center"><button className="btn-quiet" onClick={() => list.fetchNextPage()}>{t('common.more', 'Show more')}</button></div>}
        </section>
        <Preferences />
      </div>
    </>
  )
}

interface Pref { type: string; enabled: boolean; can_disable: boolean }

function Preferences() {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const prefs = useQuery({ queryKey: ['notification-prefs'], queryFn: async () => (await api.get<{ items: Pref[] }>('notification-preferences')).items })
  const save = useMutation({
    mutationFn: (patch: Record<string, boolean>) => api.put<{ items: Pref[] }>('notification-preferences', patch),
    onSuccess: (d) => qc.setQueryData(['notification-prefs'], d.items),
  })
  const labels: Record<string, string> = {
    price_alert: t('notifications.prefPrice', 'Price alerts'), reply: t('notifications.prefReply', 'Replies to my posts'),
    verification: t('notifications.prefVerification', 'Verification decisions'), diagnosis: t('notifications.prefDiagnosis', 'Diagnosis results'),
    message: t('notifications.prefMessage', 'New messages'), moderation: t('notifications.prefModeration', 'Moderation decisions'),
    security: t('notifications.prefSecurity', 'Account security'),
  }
  if (!prefs.data) return null
  return (
    <aside className="card h-fit bg-white ring-1 ring-black/5">
      <h2 className="font-display text-xl">{t('notifications.prefsTitle', 'What to notify me about')}</h2>
      <ul className="mt-4 space-y-1">
        {prefs.data.map((p) => (
          <li key={p.type}>
            <label className="flex min-h-12 cursor-pointer items-center justify-between gap-4">
              <span className="text-graphite">
                {labels[p.type] ?? p.type}
                {!p.can_disable && <span className="block text-xs text-pewter">{t('notifications.alwaysOn', 'Always on')}</span>}
              </span>
              <input type="checkbox" role="switch" className="peer sr-only" checked={p.enabled} disabled={!p.can_disable || save.isPending}
                onChange={() => save.mutate({ [p.type]: !p.enabled })} />
              <span aria-hidden className={clsx('relative h-7 w-12 shrink-0 rounded-full transition-colors peer-focus-visible:outline-3 peer-focus-visible:outline-forest',
                p.enabled ? 'bg-forest' : 'bg-[#d6d6d6]', !p.can_disable && 'opacity-60')}>
                <span className={clsx('absolute top-1 size-5 rounded-full bg-white transition-all', p.enabled ? 'left-6' : 'left-1')} />
              </span>
            </label>
          </li>
        ))}
      </ul>
      {save.error ? <div className="mt-3"><ErrorNote error={save.error} /></div> : null}
    </aside>
  )
}
