import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import clsx from 'clsx'
import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router'
import { Icon } from '@/components/Icon'
import { errorMessage, Notice } from '@/components/ui'
import { ApiError, api } from '@/lib/api'
import { ask, reduceTurn, splitCitations, type AskInput, type TurnState } from '@/lib/assistant'
import { mediaObjectUrl, upload } from '@/lib/media'
import { useRecorder, MAX_SECONDS } from '@/lib/recorder'
import type { Citation } from '@/lib/types'

interface SessionSummary { session_id: string; title: string | null; turns: number; last_active_at: string }
interface SessionDetail {
  session_id: string
  turns: { turn_id: string; input_mode: string; question: string; answer: string | null; outcome: string;
           rating: 'helpful' | 'not_helpful' | null; citations: Citation[] }[]
}

function fromHistory(d: SessionDetail): TurnState[] {
  return d.turns.map((x) => ({
    key: x.turn_id, turnId: x.turn_id, question: x.question, mode: x.input_mode === 'voice' ? 'voice' : 'text',
    answer: x.answer ?? '', citations: x.citations, outcome: x.outcome, streaming: false, rating: x.rating ?? undefined,
  }))
}

export default function Assistant() {
  const { t, i18n } = useTranslation()
  const qc = useQueryClient()
  const [params, setParams] = useSearchParams()
  const [sessionId, setSessionId] = useState<string | null>(params.get('session'))
  const [turns, setTurns] = useState<TurnState[]>([])
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)
  const abort = useRef<AbortController | null>(null)
  const endRef = useRef<HTMLDivElement>(null)
  const recorder = useRecorder()
  const autoVoice = useRef(params.get('voice') === '1')

  const sessions = useQuery({
    queryKey: ['assistant', 'sessions'],
    queryFn: async () => (await api.get<{ items: SessionSummary[] }>('assistant/sessions')).items,
  })

  useEffect(() => {
    const id = params.get('session')
    if (!id || turns.length) return
    api.get<SessionDetail>(`assistant/sessions/${id}`).then((d) => { setSessionId(id); setTurns(fromHistory(d)) }).catch(() => undefined)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => { endRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' }) }, [turns])
  useEffect(() => () => abort.current?.abort(), [])

  const ensureSession = useCallback(async () => {
    if (sessionId) return sessionId
    const s = await api.post<{ session_id: string }>('assistant/sessions', { language: i18n.language })
    setSessionId(s.session_id)
    setParams((p) => { p.set('session', s.session_id); p.delete('voice'); return p }, { replace: true })
    return s.session_id
  }, [sessionId, i18n.language, setParams])

  const run = useCallback(async (input: AskInput, turn: TurnState) => {
    setBusy(true)
    setNotice(null)
    setTurns((ts) => [...ts, turn])
    const update = (fn: (x: TurnState) => TurnState) => setTurns((ts) => ts.map((x) => (x.key === turn.key ? fn(x) : x)))
    abort.current = new AbortController()
    try {
      const sid = await ensureSession()
      await ask(sid, input, i18n.language, (event, data) => update((x) => reduceTurn(x, event, data)), abort.current.signal)
      update((x) => ({ ...x, streaming: false }))
      void qc.invalidateQueries({ queryKey: ['assistant', 'sessions'] })
    } catch (err) {
      if ((err as Error).name === 'AbortError') update((x) => ({ ...x, streaming: false }))
      else update((x) => ({ ...x, streaming: false, error: errorMessage(err, t, i18n.language) }))
    } finally {
      setBusy(false)
    }
  }, [ensureSession, i18n.language, qc, t])

  const sendText = (q: string, confirmed = false) => {
    const question = q.trim()
    if (!question || busy) return
    setText('')
    void run({ text: question, confirmed }, { key: crypto.randomUUID(), question, mode: 'text', answer: '', citations: [], streaming: true })
  }

  const speak = useCallback(async () => {
    if (busy) return
    if (recorder.state === 'recording') { recorder.stop(); return }
    const blob = await recorder.start()
    if (!blob) return
    const key = crypto.randomUUID()
    const placeholder: TurnState = { key, question: t('assistant.listening', 'Voice question'), mode: 'voice', answer: '', citations: [], streaming: true }
    try {
      setBusy(true)
      const media = await upload(blob, 'assistant_audio')
      setBusy(false)
      await run({ media_id: media.media_id }, placeholder)
    } catch (err) {
      setBusy(false)
      setNotice(errorMessage(err, t, i18n.language))
    }
  }, [busy, recorder, run, t, i18n.language])

  useEffect(() => {
    if (autoVoice.current && recorder.state === 'idle') { autoVoice.current = false; void speak() }
  }, [speak, recorder.state])

  const rate = useMutation({
    mutationFn: ({ turnId, helpful }: { turnId: string; helpful: boolean }) => api.post(`assistant/turns/${turnId}/rating`, { helpful }),
    onSuccess: (_d, v) => setTurns((ts) => ts.map((x) => (x.turnId === v.turnId ? { ...x, rating: v.helpful ? 'helpful' : 'not_helpful' } : x))),
  })

  const newChat = () => {
    abort.current?.abort()
    setTurns([])
    setSessionId(null)
    setParams({}, { replace: true })
  }

  const suggestions = [
    t('assistant.s1', 'How do I control late blight in tomato?'),
    t('assistant.s2', 'What is the onion price in Kolar today?'),
    t('assistant.s3', 'When should I irrigate wheat after sowing?'),
  ]

  function submit(e: FormEvent) {
    e.preventDefault()
    sendText(text)
  }

  return (
    <div className="page grid gap-8 pt-6 lg:grid-cols-[240px_1fr] lg:pt-10">
      <aside className="hidden lg:block" aria-label={t('assistant.history', 'Past conversations')}>
        <button className="btn-quiet w-full" onClick={newChat}><Icon name="plus" size={18} /> {t('assistant.new', 'New conversation')}</button>
        <h2 className="eyebrow mt-8 mb-3">{t('assistant.history', 'Past conversations')}</h2>
        <ul className="space-y-1">
          {(sessions.data ?? []).slice(0, 20).map((s) => (
            <li key={s.session_id}>
              <a href={`/assistant?session=${s.session_id}`} className={clsx('block truncate rounded-2xl px-3 py-2 text-[0.95rem] hover:bg-ash',
                s.session_id === sessionId ? 'bg-ash font-medium text-charcoal' : 'text-graphite')}>
                {s.title ?? t('assistant.untitled', 'Conversation')}
              </a>
            </li>
          ))}
        </ul>
      </aside>

      <section className="mx-auto flex w-full max-w-3xl flex-col" aria-label={t('nav.assistant', 'Ask')}>
        {turns.length === 0 ? (
          <div className="pt-6 pb-10 sm:pt-12">
            <h1 className="font-display text-title font-medium">{t('assistant.title', 'What would you like to know?')}</h1>
            <p className="prose-measure mt-3 text-lg text-pewter">
              {t('assistant.lead', 'Answers come from agricultural sources and show where they came from. For an emergency, call 108.')}
            </p>
            <ul className="mt-8 grid gap-3">
              {suggestions.map((s) => (
                <li key={s}>
                  <button className="w-full rounded-card bg-mist px-5 py-4 text-left text-graphite transition-colors hover:bg-ash" onClick={() => sendText(s)}>
                    {s}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        ) : (
          <ol className="space-y-10 pt-4 pb-6" aria-live="polite" aria-busy={busy}>
            {turns.map((turn) => (
              <li key={turn.key}>
                <TurnView turn={turn}
                  onConfirm={(q) => { setTurns((ts) => ts.filter((x) => x.key !== turn.key)); sendText(q, true) }}
                  onRate={(helpful) => turn.turnId && rate.mutate({ turnId: turn.turnId, helpful })} />
              </li>
            ))}
          </ol>
        )}
        <div ref={endRef} />
        {notice && <div className="mb-3"><Notice tone="warn">{notice}</Notice></div>}
        {recorder.state === 'denied' && <div className="mb-3"><Notice tone="warn">{t('assistant.micDenied', 'Microphone access is blocked. Allow it in your browser settings, or type your question.')}</Notice></div>}

        <form onSubmit={submit} className="sticky bottom-24 mt-auto lg:bottom-6">
          <div className="flex items-center gap-2 rounded-full border border-[#d6d6d6] bg-white p-2 pl-5">
            {recorder.state === 'recording' ? (
              <p className="flex flex-1 items-center gap-3 text-graphite" role="status">
                <span className="relative flex size-3"><span className="absolute inline-flex size-full animate-ping rounded-full bg-alert opacity-60" /><span className="relative inline-flex size-3 rounded-full bg-alert" /></span>
                {t('assistant.recording', 'Listening… {{s}}s of {{max}}s', { s: recorder.seconds, max: MAX_SECONDS })}
              </p>
            ) : (
              <>
                <label htmlFor="question" className="sr-only">{t('assistant.inputLabel', 'Your question')}</label>
                <input id="question" value={text} onChange={(e) => setText(e.target.value)} maxLength={1000} autoComplete="off"
                  placeholder={t('assistant.placeholder', 'Ask about crops, pests, prices…')}
                  className="min-h-12 flex-1 bg-transparent text-[1.05rem] outline-none placeholder:text-pewter" />
              </>
            )}
            {recorder.state === 'recording' && (
              <button type="button" className="btn-quiet min-h-12 px-4" onClick={recorder.cancel}>{t('common.cancel', 'Cancel')}</button>
            )}
            {recorder.state !== 'unsupported' && (
              <button type="button" onClick={() => void speak()} disabled={busy && recorder.state !== 'recording'}
                className={clsx('grid size-12 shrink-0 place-items-center rounded-full transition-colors',
                  recorder.state === 'recording' ? 'bg-alert text-white' : 'bg-lime text-forest hover:bg-[#dcf56a]')}
                aria-label={recorder.state === 'recording' ? t('assistant.stopRecording', 'Stop and send') : t('assistant.speak', 'Ask by voice')}>
                <Icon name={recorder.state === 'recording' ? 'stop' : 'mic'} />
              </button>
            )}
            {recorder.state !== 'recording' && (
              <button type="submit" disabled={busy || !text.trim()} className="grid size-12 shrink-0 place-items-center rounded-full bg-forest text-white disabled:opacity-40"
                aria-label={t('assistant.send', 'Send')}>
                <Icon name="send" size={20} />
              </button>
            )}
          </div>
        </form>
      </section>
    </div>
  )
}

function TurnView({ turn, onConfirm, onRate }: { turn: TurnState; onConfirm: (q: string) => void; onRate: (helpful: boolean) => void }) {
  const { t, i18n } = useTranslation()
  const [edit, setEdit] = useState(turn.transcript ?? '')
  const [audio, setAudio] = useState<'idle' | 'loading' | 'playing' | 'error'>('idle')
  const player = useRef<HTMLAudioElement | null>(null)
  useEffect(() => { if (turn.transcript) setEdit(turn.transcript) }, [turn.transcript])
  useEffect(() => () => player.current?.pause(), [])

  async function listen() {
    if (audio === 'playing') { player.current?.pause(); setAudio('idle'); return }
    if (!turn.turnId) return
    setAudio('loading')
    try {
      const a = await api.get<{ media_id: string }>(`assistant/turns/${turn.turnId}/audio`)
      const el = new Audio(await mediaObjectUrl(a.media_id))
      player.current = el
      el.onended = () => setAudio('idle')
      await el.play()
      setAudio('playing')
    } catch {
      setAudio('error')
    }
  }

  const parts = splitCitations(turn.answer)
  return (
    <article>
      <div className="flex justify-end">
        <p className="max-w-[85%] rounded-[22px] rounded-br-md bg-ash px-5 py-3 text-charcoal">
          {turn.mode === 'voice' && <Icon name="mic" size={16} className="mr-2 inline align-[-2px] text-pewter" />}
          {turn.question}
        </p>
      </div>

      {turn.needsConfirmation ? (
        <form className="mt-5 rounded-card bg-sage p-5" onSubmit={(e) => { e.preventDefault(); onConfirm(edit) }}>
          <label htmlFor={`confirm-${turn.key}`} className="label">{t('assistant.confirmTitle', 'Is this what you said? You can correct it.')}</label>
          <input id={`confirm-${turn.key}`} className="field" value={edit} onChange={(e) => setEdit(e.target.value)} />
          <button className="btn-primary mt-3" disabled={!edit.trim()}>{t('assistant.confirmAsk', 'Yes, ask this')}</button>
        </form>
      ) : (
        <div className="mt-5">
          {turn.fallback && <Notice>{turn.fallback.message}</Notice>}
          {turn.answer && (
            <p className="prose-measure text-[1.075rem] leading-relaxed text-charcoal">
              {parts.map((p, i) => 'text' in p ? <span key={i}>{p.text}</span> : (
                <a key={i} href={`#cite-${turn.key}-${p.ref}`} className="mx-0.5 inline-grid size-5 place-items-center rounded-full bg-sage align-[2px] text-[11px] font-bold text-forest no-underline"
                  aria-label={t('assistant.source', 'Source {{n}}', { n: p.ref })}>{p.ref}</a>
              ))}
              {turn.streaming && <span className="ml-1 inline-block h-4 w-1.5 animate-pulse rounded bg-forest align-middle" aria-hidden />}
            </p>
          )}
          {turn.streaming && !turn.answer && !turn.fallback && (
            <p className="flex items-center gap-2 text-pewter" role="status">
              <span className="size-4 animate-spin rounded-full border-2 border-forest/25 border-t-forest" aria-hidden />
              {t('assistant.thinking', 'Finding an answer…')}
            </p>
          )}
          {turn.untranslated && <p className="mt-2 text-sm text-pewter">{t('assistant.untranslated', 'Translation was not available, so part of this answer is in English.')}</p>}
          {turn.error && (
            <p role="alert" className="mt-2 text-alert">
              {errorMessage(new ApiError(turn.errorCode ?? 'PLT_SERVICE_UNAVAILABLE', turn.error, 503), t, i18n.language)}
            </p>
          )}

          {turn.citations.length > 0 && (
            <div className="mt-5">
              <h3 className="eyebrow mb-2">{t('assistant.sources', 'Sources')}</h3>
              <ol className="grid gap-2 sm:grid-cols-2">
                {turn.citations.map((c) => (
                  <li key={c.index} id={`cite-${turn.key}-${c.index}`} className="rounded-2xl bg-mist px-4 py-3 text-sm">
                    <span className="mr-2 inline-grid size-5 place-items-center rounded-full bg-sage text-[11px] font-bold text-forest">{c.index}</span>
                    <span className="font-medium text-charcoal">{c.title}</span>
                    <span className="block text-pewter">{[c.publisher, c.section].filter(Boolean).join(' · ')}</span>
                  </li>
                ))}
              </ol>
            </div>
          )}

          {!turn.streaming && turn.turnId && (turn.answer || turn.fallback) && (
            <div className="mt-4 flex flex-wrap items-center gap-2 text-sm">
              <button className="chip" onClick={() => void listen()} aria-pressed={audio === 'playing'}>
                <Icon name={audio === 'playing' ? 'stop' : 'speaker'} size={16} className="mr-1.5" />
                {audio === 'loading' ? t('assistant.preparingAudio', 'Preparing audio…') : audio === 'playing' ? t('assistant.stop', 'Stop') : t('assistant.listen', 'Listen')}
              </button>
              {audio === 'error' && <span className="text-pewter">{t('assistant.audioUnavailable', 'Audio is not available right now.')}</span>}
              <span className="ml-auto flex items-center gap-1">
                <span className="mr-1 text-pewter">{t('assistant.helpful', 'Was this helpful?')}</span>
                <button className="chip px-3" aria-pressed={turn.rating === 'helpful'} onClick={() => onRate(true)} aria-label={t('assistant.yes', 'Yes')}><Icon name="thumbUp" size={16} /></button>
                <button className="chip px-3" aria-pressed={turn.rating === 'not_helpful'} onClick={() => onRate(false)} aria-label={t('assistant.no', 'No')}><Icon name="thumbDown" size={16} /></button>
              </span>
            </div>
          )}
        </div>
      )}
    </article>
  )
}
