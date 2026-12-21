import { useQuery, useQueryClient } from '@tanstack/react-query'
import clsx from 'clsx'
import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useParams } from 'react-router'
import { Icon } from '@/components/Icon'
import { Avatar } from '@/components/Person'
import { ErrorNote, Notice, Spinner } from '@/components/ui'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { sendRest, useChat } from '@/lib/chat'
import { date } from '@/lib/format'
import { upload } from '@/lib/media'
import { enqueue, pending, remove, type OutboxItem } from '@/lib/outbox'
import { usePerson } from '@/lib/queries'
import { useRecorder } from '@/lib/recorder'
import type { Conversation as Conv, Message } from '@/lib/types'

interface History { items: (Message & { content: Message['content'] & { media_url?: string; transcript_translation?: string } })[]; last_read_seq: number }

export default function Conversation() {
  const { id = '' } = useParams()
  const { t, i18n } = useTranslation()
  const { session } = useAuth()
  const { socket, state } = useChat()
  const qc = useQueryClient()
  const me = session?.userId
  const [text, setText] = useState('')
  // Messages typed here that history does not show yet: queued in the outbox, or acked and awaiting the refetch.
  const [local, setLocal] = useState<Map<string, OutboxItem & { acked?: boolean }>>(new Map())
  const [error, setError] = useState<unknown>(null)
  const endRef = useRef<HTMLDivElement>(null)
  const recorder = useRecorder()

  const conv = useQuery({ queryKey: ['conversations'], queryFn: async () => (await api.get<{ items: Conv[] }>('/api/v1/conversations')).items })
  const c = conv.data?.find((x) => x.conversation_id === id)
  const other = usePerson(c?.other_user_id)
  const history = useQuery({
    queryKey: ['messages', id, i18n.language],
    queryFn: () => api.get<History>(`/api/v1/conversations/${id}/messages`, { limit: 100, lang: i18n.language }),
  })

  const upsert = useCallback((item: OutboxItem, acked = false) => setLocal((m) => new Map(m).set(item.client_message_id, { ...item, acked })), [])
  const markSent = useCallback((cmid: string) => setLocal((m) => {
    const it = m.get(cmid)
    return it ? new Map(m).set(cmid, { ...it, acked: true }) : m
  }), [])
  useEffect(() => {
    setLocal(new Map())
    void pending(id).then((items) => items.forEach((i) => upsert(i)))
  }, [id, upsert])

  useEffect(() => socket.on((f) => {
    if (f.type === 'ack') {
      void remove(f.client_message_id)
      markSent(f.client_message_id)
    }
    if (('conversation_id' in f && f.conversation_id === id) || f.type === 'ack' || f.type === 'transcript') {
      void qc.invalidateQueries({ queryKey: ['messages', id] })
    }
  }), [socket, id, qc, markSent])

  const items = useMemo(() => history.data?.items ?? [], [history.data])
  const known = useMemo(() => new Set(items.map((m) => m.client_message_id)), [items])
  useEffect(() => { // drop local copies once history has them
    setLocal((m) => ([...m.keys()].some((k) => known.has(k)) ? new Map([...m].filter(([k]) => !known.has(k))) : m))
  }, [known])
  const lastSeq = items.at(-1)?.seq ?? 0
  useEffect(() => {
    if (!lastSeq || lastSeq <= (history.data?.last_read_seq ?? 0)) return
    if (!socket.send({ type: 'read', conversation_id: id, up_to_seq: lastSeq })) void api.post(`/api/v1/conversations/${id}/read`, { up_to_seq: lastSeq }).catch(() => undefined)
    socket.cursors.set(id, lastSeq)
    void qc.invalidateQueries({ queryKey: ['conversations'] })
  }, [lastSeq, id, socket, history.data?.last_read_seq, qc])
  useEffect(() => { endRef.current?.scrollIntoView({ block: 'end' }) }, [items.length, local.size])

  async function deliver(item: OutboxItem) {
    upsert(item)
    await enqueue(item)
    setError(null)
    if (socket.send({ type: 'send', ...item })) return // removed from the outbox on ack
    try {
      await sendRest(item)
      await remove(item.client_message_id)
      markSent(item.client_message_id)
      void qc.invalidateQueries({ queryKey: ['messages', id] })
    } catch (err) {
      if (navigator.onLine) setError(err) // offline: stays in the outbox and is re-sent on reconnect
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault()
    const body = text.trim()
    if (!body) return
    setText('')
    void deliver({ client_message_id: crypto.randomUUID(), conversation_id: id, message_type: 'text', text: body, queued_at: Date.now() })
  }

  async function attach(file: File | undefined, kind: 'image' | 'voice') {
    if (!file) return
    try {
      const m = await upload(file, kind === 'image' ? 'message_image' : 'voice_note')
      await deliver({ client_message_id: crypto.randomUUID(), conversation_id: id, message_type: kind, media_id: m.media_id, queued_at: Date.now() })
    } catch (err) {
      setError(err)
    }
  }

  async function voice() {
    if (recorder.state === 'recording') { recorder.stop(); return }
    const blob = await recorder.start()
    if (blob) await attach(new File([blob], 'voice', { type: blob.type }), 'voice')
  }

  const name = c?.kind === 'group' ? c.title ?? t('chats.group', 'Group') : other.data?.display_name ?? t('community.member', 'Member')
  const shownLocal = [...local.values()].filter((q) => !known.has(q.client_message_id)).sort((a, b) => a.queued_at - b.queued_at)

  return (
    <div className="page flex max-w-3xl flex-col pt-4" style={{ minHeight: 'calc(100dvh - 4rem - 7rem)' }}>
      <header className="flex items-center gap-3 border-b border-black/5 pb-4">
        <Link to="/chats" className="grid size-10 place-items-center rounded-full hover:bg-ash" aria-label={t('common.back', 'Back')}><Icon name="arrowLeft" /></Link>
        <Avatar name={name} id={c?.other_user_id ?? id} size={40} />
        <div className="min-w-0">
          <h1 className="truncate font-medium">{name}</h1>
          {other.data?.district_name && <p className="text-sm text-pewter">{other.data.district_name}</p>}
        </div>
        {state !== 'open' && <span className="ml-auto text-xs text-pewter" role="status">{state === 'connecting' ? t('chats.connecting', 'Connecting…') : t('chats.offline', 'Offline: messages will send later')}</span>}
      </header>

      <section className="flex-1 space-y-2 py-6" aria-live="polite" aria-label={t('chats.messages', 'Messages')}>
        {history.isLoading ? <Spinner /> : history.error ? <ErrorNote error={history.error} onRetry={() => history.refetch()} /> : null}
        {items.map((m, i) => {
          const mine = m.sender_id === me
          const newDay = i === 0 || items[i - 1].sent_at.slice(0, 10) !== m.sent_at.slice(0, 10)
          return (
            <div key={m.message_id}>
              {newDay && <p className="my-4 text-center text-xs font-medium text-pewter">{date(m.sent_at, i18n.language, { weekday: 'short', day: 'numeric', month: 'short' })}</p>}
              <Bubble m={m} mine={mine} />
            </div>
          )
        })}
        {shownLocal.map((q) => (
          <Bubble key={q.client_message_id} mine pendingSend={!q.acked} m={{ message_id: q.client_message_id, conversation_id: id, seq: 0, sender_id: me ?? '', message_type: q.message_type,
            content: { text: q.text ?? (q.message_type === 'voice' ? t('chats.voiceNote', 'Voice note') : t('chats.photo', 'Photo')) }, sent_at: new Date(q.queued_at).toISOString() }} />
        ))}
        <div ref={endRef} />
      </section>

      {error ? <div className="mb-3"><ErrorNote error={error} /></div> : null}
      {recorder.state === 'denied' && <div className="mb-3"><Notice tone="warn">{t('assistant.micDenied', 'Microphone access is blocked. Allow it in your browser settings, or type your question.')}</Notice></div>}
      <form onSubmit={submit} className="sticky bottom-24 flex items-center gap-2 rounded-full border border-[#d6d6d6] bg-white p-2 pl-3 lg:bottom-6">
        <label className="grid size-11 shrink-0 cursor-pointer place-items-center rounded-full text-graphite hover:bg-ash" aria-label={t('chats.attachPhoto', 'Send a photo')}>
          <Icon name="image" />
          <input type="file" accept="image/*" className="sr-only" onChange={(e) => { void attach(e.target.files?.[0], 'image'); e.target.value = '' }} />
        </label>
        <label htmlFor="message" className="sr-only">{t('chats.message', 'Message')}</label>
        <input id="message" value={text} onChange={(e) => setText(e.target.value)} maxLength={8000} autoComplete="off"
          placeholder={recorder.state === 'recording' ? t('assistant.recording', 'Listening… {{s}}s of {{max}}s', { s: recorder.seconds, max: 60 }) : t('chats.placeholder', 'Write a message')}
          disabled={recorder.state === 'recording'} className="min-h-11 flex-1 bg-transparent outline-none placeholder:text-pewter" />
        {text.trim() ? (
          <button className="grid size-11 shrink-0 place-items-center rounded-full bg-forest text-white" aria-label={t('assistant.send', 'Send')}><Icon name="send" size={20} /></button>
        ) : recorder.state !== 'unsupported' && (
          <button type="button" onClick={() => void voice()} className={clsx('grid size-11 shrink-0 place-items-center rounded-full', recorder.state === 'recording' ? 'bg-alert text-white' : 'bg-lime text-forest')}
            aria-label={recorder.state === 'recording' ? t('assistant.stopRecording', 'Stop and send') : t('chats.recordVoice', 'Record a voice note')}>
            <Icon name={recorder.state === 'recording' ? 'stop' : 'mic'} />
          </button>
        )}
      </form>
    </div>
  )
}

function Bubble({ m, mine, pendingSend }: { m: History['items'][number] | Message; mine: boolean; pendingSend?: boolean }) {
  const { t, i18n } = useTranslation()
  const content = m.content as History['items'][number]['content']
  const time = new Intl.DateTimeFormat(i18n.language === 'en' ? 'en-IN' : `${i18n.language}-IN`, { hour: 'numeric', minute: '2-digit' }).format(new Date(m.sent_at))
  return (
    <div className={clsx('flex', mine ? 'justify-end' : 'justify-start')}>
      <div className={clsx('max-w-[80%] rounded-[22px] px-4 py-2.5', mine ? 'rounded-br-md bg-forest text-white' : 'rounded-bl-md bg-ash text-charcoal')}>
        {m.tombstone ? <em className="opacity-70">{t('chats.deleted', 'Message deleted')}</em> : (
          <>
            {m.message_type === 'image' && content.media_url && <img src={content.media_url} alt={t('chats.photo', 'Photo')} className="mb-1 max-h-72 rounded-2xl object-cover" loading="lazy" />}
            {m.message_type === 'voice' && content.media_url && <audio controls src={content.media_url} className="max-w-full" preload="none" />}
            {content.text && <p className="whitespace-pre-line">{content.text}</p>}
            {content.transcript && <p className={clsx('mt-1 text-sm', mine ? 'text-white/80' : 'text-graphite')}>“{content.transcript_translation ?? content.transcript}”</p>}
          </>
        )}
        <p className={clsx('mt-0.5 flex items-center justify-end gap-1 text-[11px]', mine ? 'text-white/70' : 'text-pewter')}>
          {time}
          {pendingSend && <span aria-label={t('chats.queued', 'Waiting to send')}>· {t('chats.sending', 'sending')}</span>}
        </p>
      </div>
    </div>
  )
}
