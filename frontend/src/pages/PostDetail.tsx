import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate, useParams } from 'react-router'
import { Icon } from '@/components/Icon'
import { MediaImage } from '@/components/MediaImage'
import { PersonName } from '@/components/Person'
import { ReportButton } from '@/components/Report'
import { Badge, ErrorNote, PageHeader, Spinner } from '@/components/ui'
import { Vote } from '@/components/Vote'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { relative } from '@/lib/format'
import { useCropName } from '@/lib/queries'
import type { Comment, PostDetail as Detail } from '@/lib/types'

export default function PostDetail() {
  const { id } = useParams()
  const { t, i18n } = useTranslation()
  const { session } = useAuth()
  const navigate = useNavigate()
  const cropName = useCropName()
  const qc = useQueryClient()
  const post = useQuery({ queryKey: ['post', id], queryFn: () => api.get<Detail>(`posts/${id}`) })
  const [showTranslation, setShowTranslation] = useState(false)
  const translation = useQuery({
    queryKey: ['post', id, 'translation', i18n.language],
    queryFn: () => api.get<{ title: string; body: string }>(`posts/${id}/translation`, { lang: i18n.language }),
    enabled: showTranslation,
  })
  const message = useMutation({
    mutationFn: (userId: string) => api.post<{ conversation_id: string }>('conversations', { user_id: userId, context: { post_id: id } }),
    onSuccess: (c) => navigate(`/chats/${c.conversation_id}`),
  })
  const del = useMutation({ mutationFn: () => api.del(`posts/${id}`), onSuccess: () => { void qc.invalidateQueries({ queryKey: ['posts'] }); navigate('/community') } })

  if (post.isLoading) return <div className="page pt-10"><Spinner /></div>
  if (post.error || !post.data) return <div className="page pt-10"><ErrorNote error={post.error} onRetry={() => post.refetch()} /></div>
  const p = post.data
  const mine = p.author_id === session?.userId
  const foreign = p.language !== i18n.language
  const shown = showTranslation && translation.data ? translation.data : p

  return (
    <>
      <PageHeader back="/community" eyebrow={t('community.eyebrow', 'Community')} title={shown.title} />
      <div className="page grid gap-10 lg:grid-cols-[1fr_300px]">
        <article>
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <PersonName id={p.author_id} withAvatar />
            <span className="text-pewter">· {relative(p.created_at, i18n.language)}{p.edited && ` · ${t('community.edited', 'edited')}`}</span>
          </div>
          <p className="prose-measure mt-6 text-[1.075rem] whitespace-pre-line text-charcoal" lang={showTranslation ? i18n.language : p.language}>{shown.body}</p>
          {foreign && (
            <button className="btn-link mt-4 text-sm" onClick={() => setShowTranslation((s) => !s)}>
              <Icon name="globe" size={16} /> {showTranslation ? t('community.showOriginal', 'Show original') : t('community.translate', 'Translate to my language')}
            </button>
          )}
          {translation.isFetching && <p className="mt-2 text-sm text-pewter">{t('community.translating', 'Translating…')}</p>}
          {p.image_media_ids.length > 0 && (
            <div className="mt-6 grid grid-cols-2 gap-3 sm:grid-cols-3">
              {p.image_media_ids.map((m) => <MediaImage key={m} id={m} alt={t('community.photo', 'Photo from the post')} className="aspect-square w-full rounded-card object-cover" />)}
            </div>
          )}
          <div className="mt-6 flex flex-wrap items-center gap-3">
            <Vote type="post" id={p.post_id} score={p.score} mine={p.my_vote} disabled={mine} />
            {p.crop_codes.map((c) => <Badge key={c}>{cropName(c)}</Badge>)}
            <span className="ml-auto flex items-center gap-4">
              {mine ? (
                <button className="text-sm text-alert" onClick={() => window.confirm(t('community.deleteConfirm', 'Delete this post?')) && del.mutate()}>{t('common.delete', 'Delete')}</button>
              ) : <ReportButton type="post" id={p.post_id} />}
            </span>
          </div>

          <section className="mt-12" aria-labelledby="answers">
            <h2 id="answers" className="font-display text-2xl">{t('community.answers', '{{count}} answers', { count: p.comment_count })}</h2>
            <CommentForm postId={p.post_id} />
            <ol className="mt-8 space-y-6">
              {p.comments.map((c) => <li key={c.comment_id}><CommentView c={c} postId={p.post_id} /></li>)}
            </ol>
          </section>
        </article>
        <aside className="space-y-4">
          {!mine && p.author_id && (
            <div className="card bg-mist">
              <p className="text-graphite">{t('community.messageLead', 'Want to talk directly?')}</p>
              <button className="btn-quiet mt-3 w-full bg-white" onClick={() => message.mutate(p.author_id!)} disabled={message.isPending}>
                <Icon name="chat" size={18} /> {t('community.message', 'Send a message')}
              </button>
              {message.error ? <div className="mt-3"><ErrorNote error={message.error} /></div> : null}
            </div>
          )}
        </aside>
      </div>
    </>
  )
}

function CommentForm({ postId, parentId, onDone }: { postId: string; parentId?: string; onDone?: () => void }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const [body, setBody] = useState('')
  const add = useMutation({
    mutationFn: () => api.post(`posts/${postId}/comments`, { body: body.trim(), ...(parentId ? { parent_id: parentId } : {}) }),
    onSuccess: () => { setBody(''); onDone?.(); void qc.invalidateQueries({ queryKey: ['post', postId] }) },
  })
  function submit(e: FormEvent) {
    e.preventDefault()
    if (body.trim()) add.mutate()
  }
  const fid = `comment-${parentId ?? postId}`
  return (
    <form onSubmit={submit} className="mt-5">
      <label htmlFor={fid} className="sr-only">{parentId ? t('community.reply', 'Reply') : t('community.yourAnswer', 'Your answer')}</label>
      <textarea id={fid} rows={parentId ? 2 : 3} value={body} onChange={(e) => setBody(e.target.value)} maxLength={8000}
        placeholder={parentId ? t('community.replyPlaceholder', 'Write a reply') : t('community.answerPlaceholder', 'Share what you know or what worked for you')}
        className="w-full rounded-[24px] border border-[#d6d6d6] bg-white px-5 py-4 focus:border-forest focus:outline-none" />
      {add.error ? <div className="mt-2"><ErrorNote error={add.error} /></div> : null}
      <div className="mt-2 flex justify-end gap-2">
        {onDone && <button type="button" className="btn-quiet min-h-10 px-4 text-sm" onClick={onDone}>{t('common.cancel', 'Cancel')}</button>}
        <button className="btn-primary min-h-10 px-5 text-sm" disabled={!body.trim() || add.isPending}>{parentId ? t('community.reply', 'Reply') : t('community.postAnswer', 'Post answer')}</button>
      </div>
    </form>
  )
}

function CommentView({ c, postId }: { c: Comment; postId: string }) {
  const { t, i18n } = useTranslation()
  const { session, hasRole } = useAuth()
  const qc = useQueryClient()
  const [replying, setReplying] = useState(false)
  const verify = useMutation({
    mutationFn: () => (c.verified ? api.del(`comments/${c.comment_id}/verification`) : api.post(`comments/${c.comment_id}/verification`)),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['post', postId] }),
  })
  const deleted = c.status === 'deleted'
  const mine = c.author_id === session?.userId
  return (
    <div className={c.verified ? 'rounded-card bg-sage p-5' : ''}>
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <PersonName id={c.author_id} withAvatar />
        <span className="text-pewter">· {relative(c.created_at, i18n.language)}</span>
        {c.verified && <Badge tone="lime"><Icon name="verified" size={14} /> {t('community.verified', 'Verified by an expert')}</Badge>}
      </div>
      <p className="prose-measure mt-2 whitespace-pre-line text-charcoal">{deleted ? <em className="text-pewter">{t('community.removed', 'This answer was removed.')}</em> : c.body}</p>
      {!deleted && (
        <div className="mt-3 flex flex-wrap items-center gap-3 text-sm">
          <Vote type="comment" id={c.comment_id} score={c.score} mine={c.my_vote} disabled={mine} />
          {!c.parent_id && <button className="font-medium text-forest" onClick={() => setReplying((r) => !r)}>{t('community.reply', 'Reply')}</button>}
          {hasRole('expert') && !mine && (
            <button className="font-medium text-forest" onClick={() => verify.mutate()} disabled={verify.isPending}>
              {c.verified ? t('community.unverify', 'Remove verification') : t('community.verify', 'Verify this answer')}
            </button>
          )}
          {!mine && <span className="ml-auto"><ReportButton type="comment" id={c.comment_id} /></span>}
        </div>
      )}
      {verify.error ? <div className="mt-2"><ErrorNote error={verify.error} /></div> : null}
      {replying && <CommentForm postId={postId} parentId={c.comment_id} onDone={() => setReplying(false)} />}
      {c.replies.length > 0 && (
        <ol className="mt-4 space-y-4 border-l-2 border-ash pl-5">
          {c.replies.map((r) => <li key={r.comment_id}><CommentView c={r} postId={postId} /></li>)}
        </ol>
      )}
    </div>
  )
}
