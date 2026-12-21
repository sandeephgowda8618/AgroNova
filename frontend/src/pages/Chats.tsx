import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { Avatar } from '@/components/Person'
import { Empty, ErrorNote, PageHeader, Spinner } from '@/components/ui'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { relative } from '@/lib/format'
import { usePerson } from '@/lib/queries'
import type { Conversation } from '@/lib/types'

function Row({ c }: { c: Conversation }) {
  const { t, i18n } = useTranslation()
  const { session } = useAuth()
  const other = usePerson(c.other_user_id)
  const name = c.kind === 'group' ? c.title ?? t('chats.group', 'Group') : other.data?.display_name ?? t('community.member', 'Member')
  const last = c.last_message
  const preview = !last ? t('chats.noMessages', 'No messages yet') : last.deleted ? t('chats.deleted', 'Message deleted')
    : last.type === 'voice' ? t('chats.voiceNote', 'Voice note') : last.type === 'image' ? t('chats.photo', 'Photo') : last.text ?? ''
  return (
    <Link to={`/chats/${c.conversation_id}`} className="flex items-center gap-4 px-5 py-4 transition-colors hover:bg-ash sm:px-6">
      <Avatar name={name} id={c.other_user_id ?? c.conversation_id} size={48} />
      <div className="min-w-0 flex-1">
        <div className="flex items-baseline justify-between gap-3">
          <p className="truncate font-medium text-charcoal">{name}</p>
          <span className="shrink-0 text-xs text-pewter">{relative(c.last_message_at, i18n.language)}</span>
        </div>
        <p className={`truncate text-sm ${c.unread ? 'font-medium text-charcoal' : 'text-pewter'}`}>
          {last && last.sender_id === session?.userId ? `${t('chats.you', 'You')}: ` : ''}{preview}
        </p>
      </div>
      {c.unread > 0 && <span className="grid min-w-6 place-items-center rounded-full bg-forest px-1.5 text-xs font-bold text-white" aria-label={t('chats.unread', '{{count}} unread', { count: c.unread })}>{c.unread}</span>}
    </Link>
  )
}

export default function Chats() {
  const { t } = useTranslation()
  const q = useQuery({ queryKey: ['conversations'], queryFn: async () => (await api.get<{ items: Conversation[] }>('/api/v1/conversations')).items, refetchInterval: 30_000 })
  return (
    <>
      <PageHeader eyebrow={t('nav.chats', 'Chats')} title={t('chats.title', 'Messages')} lead={t('chats.lead', 'Talk with experts, dealers and other farmers.')} />
      <div className="page max-w-3xl">
        {q.isLoading ? <Spinner /> : q.error ? <ErrorNote error={q.error} onRetry={() => q.refetch()} /> : !q.data?.length ? (
          <Empty icon="chat" title={t('chats.emptyTitle', 'No conversations yet')} body={t('chats.emptyBody', 'Start one from a community post or a dealer page.')}
            action={<Link to="/community" className="btn-primary">{t('home.communityCta', 'Open community')}</Link>} />
        ) : (
          <ul className="divide-y divide-black/5 overflow-hidden rounded-hero bg-mist">{q.data.map((c) => <li key={c.conversation_id}><Row c={c} /></li>)}</ul>
        )}
      </div>
    </>
  )
}
