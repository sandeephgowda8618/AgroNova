import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import clsx from 'clsx'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useLocation, useNavigate, useParams } from 'react-router'
import { Icon } from '@/components/Icon'
import { Badge, ErrorNote, Notice, PageHeader, Spinner } from '@/components/ui'
import { api } from '@/lib/api'
import { confidenceBand, humanClass, retakeTip, statusLabel } from '@/lib/diagnosis'
import { focusWords, structureGuidance } from '@/lib/guidance'
import { percent, relative } from '@/lib/format'
import { mediaObjectUrl } from '@/lib/media'
import { SpokenPlayer, type SpokenPart, type SpokenState } from '@/lib/spoken'
import type { Diagnosis } from '@/lib/types'

const PENDING = ['received', 'queued', 'processing']

export default function DiagnosisDetail() {
  const { id } = useParams()
  const { t, i18n } = useTranslation()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const initial = useLocation().state as Diagnosis | undefined
  const q = useQuery({
    queryKey: ['diagnosis', id, i18n.language],
    queryFn: () => api.get<Diagnosis>(`diagnoses/${id}`, { language: i18n.language }),
    initialData: initial?.diagnosis_id === id && initial?.top3 ? initial : undefined,
    refetchInterval: (query) => (query.state.data && PENDING.includes(query.state.data.status) ? 3000 : false),
  })
  const [audio, setAudio] = useState<SpokenState>('idle')
  const player = useRef<SpokenPlayer | null>(null)
  useEffect(() => () => player.current?.stop(), [])
  const [feedback, setFeedback] = useState<'ask' | 'pick' | 'sent'>('ask')

  const label = useMutation({
    mutationFn: (class_code: string) => api.post(`diagnoses/${id}/labels`, { class_code }),
    onSuccess: () => setFeedback('sent'),
  })
  const remove = useMutation({
    mutationFn: () => api.del(`diagnoses/${id}`),
    onSuccess: () => { void qc.invalidateQueries({ queryKey: ['diagnoses'] }); navigate('/diagnose') },
  })

  async function listen() {
    if (audio === 'playing' || audio === 'loading') { player.current?.stop(); return }
    player.current = new SpokenPlayer({
      fetchPart: (part) => api.get<SpokenPart>(`diagnoses/${id}/guidance/audio`, { language: i18n.language, part }),
      objectUrl: mediaObjectUrl,
    }, setAudio)
    await player.current.play()
  }

  if (q.isLoading) return <div className="page pt-10"><Spinner /></div>
  if (q.error || !q.data) return <div className="page pt-10"><ErrorNote error={q.error} onRetry={() => q.refetch()} /></div>
  const d = q.data
  const top = d.top3?.[0]
  const name = top?.name ?? humanClass(d.top_class)
  const band = confidenceBand(d.confidence)
  const pending = PENDING.includes(d.status)

  const hero = {
    diagnosed: { bg: 'bg-peach', title: name, lead: band === 'high' ? t('diagnose.likely', 'This is very likely the cause.') : t('diagnose.possibly', 'This is the most likely cause, but check the alternatives below.') },
    healthy: { bg: 'bg-sage', title: t('diagnose.healthyTitle', 'Your leaf looks healthy'), lead: t('diagnose.healthyLead', 'No disease was found. Keep watching for new spots.') },
    unsure: { bg: 'bg-bone', title: t('diagnose.unsureTitle', 'We are not sure'), lead: t('diagnose.unsureLead', 'The photo could show more than one problem. Ask an expert, or try a clearer photo.') },
    rejected: { bg: 'bg-warn-soft', title: t('diagnose.retakeTitle', 'Let\'s try that photo again'), lead: retakeTip(d.rejection_reason, t) ?? t('diagnose.retakeGeneric', 'Please take the photo again, closer and in good light.') },
    failed: { bg: 'bg-ash', title: t('diagnose.failedTitle', 'We could not check this photo'), lead: t('diagnose.failedLead', 'Please try again in a little while.') },
  }[d.status as 'diagnosed'] ?? { bg: 'bg-mist', title: t('diagnose.analysing', 'Looking at your leaf…'), lead: t('diagnose.queuedLead', 'This can take a minute. We will also notify you when it is ready.') }

  return (
    <>
      <PageHeader back="/diagnose" eyebrow={`${statusLabel(d.status, t)} · ${relative(d.created_at, i18n.language)}`} title={t('diagnose.resultTitle', 'Diagnosis')} />
      <div className="page grid gap-6 lg:grid-cols-[1.4fr_1fr]">
        <div className="space-y-6">
          <section className={clsx('card lg:rounded-hero lg:p-12', hero.bg)} aria-live="polite">
            {pending && <span className="mb-4 inline-block size-6 animate-spin rounded-full border-2 border-forest/25 border-t-forest" aria-hidden />}
            <h2 className="font-display text-title font-medium">{hero.title}</h2>
            <p className="prose-measure mt-3 text-lg text-graphite">{hero.lead}</p>
            {d.status === 'diagnosed' && d.confidence !== null && (
              <p className="mt-4"><Badge tone="lime">{t('diagnose.confidence', 'Confidence {{p}}', { p: percent(d.confidence, i18n.language, 0) })}</Badge></p>
            )}
            {(d.status === 'unsure' || d.ask_expert) && (
              <div className="mt-6 flex flex-wrap gap-3">
                <Link to={`/community/new?crop=${(d.top_class ?? d.crop_hint ?? '').split('__')[0].toLowerCase()}&diagnosis=${d.diagnosis_id}`} className="btn-primary">
                  <Icon name="people" /> {t('diagnose.askExpert', 'Ask an expert')}
                </Link>
                <Link to="/diagnose" className="btn-quiet">{t('diagnose.another', 'Take another photo')}</Link>
              </div>
            )}
            {['rejected', 'failed'].includes(d.status) && <Link to="/diagnose" className="btn-primary mt-6">{t('diagnose.another', 'Take another photo')}</Link>}
          </section>

          {d.guidance && (
            <section className="card bg-white px-0 sm:px-0">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <h2 className="font-display text-2xl">{d.status === 'healthy' ? t('diagnose.prevention', 'Keep your crop healthy') : t('diagnose.whatToDo', 'What to do')}</h2>
                {d.guidance.available && (
                  <button className="chip" onClick={() => void listen()} aria-pressed={audio === 'playing'}>
                    <Icon name={audio === 'playing' ? 'stop' : 'speaker'} size={16} className="mr-1.5" />
                    {audio === 'loading' ? t('assistant.preparingAudio', 'Preparing audio…') : audio === 'playing' ? t('assistant.stop', 'Stop') : t('assistant.listen', 'Listen')}
                  </button>
                )}
              </div>
              {audio === 'error' && <p className="mt-2 text-sm text-pewter">{t('assistant.audioUnavailable', 'Audio is not available right now.')}</p>}
              {d.guidance.notice === 'translation_unavailable' && <p className="mt-3 text-sm text-pewter">{t('assistant.untranslated', 'Translation was not available, so part of this answer is in English.')}</p>}
              {d.guidance.available ? (
                <ol className="mt-5 space-y-4">
                  {d.guidance.passages.map((p, i) => (
                    <li key={i} className="rounded-card bg-mist p-5">
                      <div className="prose-measure space-y-4 text-charcoal">
                        {structureGuidance(p.text, focusWords(d.top_class)).map((b, j) => (
                          <div key={j} className={clsx(b.match && '-mx-3 rounded-xl bg-white px-3 py-3 shadow-sm')}>
                            {b.heading && (
                              <h3 className="font-semibold leading-snug">
                                {b.heading}
                                {b.match && <span className="ml-2 align-middle"><Badge tone="lime">{t('diagnose.yourResult', 'Your result')}</Badge></span>}
                              </h3>
                            )}
                            {b.items.length === 1 && !b.heading ? <p>{b.items[0]}</p> : (
                              <ul className={clsx('list-disc space-y-1.5 pl-5 marker:text-pewter', b.heading && 'mt-2')}>
                                {b.items.map((x, k) => <li key={k}>{x}</li>)}
                              </ul>
                            )}
                          </div>
                        ))}
                      </div>
                      <p className="mt-4 border-t border-black/5 pt-3 text-sm text-pewter">{[p.title, p.section, p.publisher].filter(Boolean).join(' · ')}</p>
                    </li>
                  ))}
                </ol>
              ) : (
                <p className="mt-4 text-pewter">{t('diagnose.noGuidance', 'Advice for this result is not available right now. You can ask the assistant or an expert.')}</p>
              )}
              <p className="mt-5 text-sm text-pewter">{t('diagnose.disclaimer', 'This is guidance, not a lab test. Follow the label on any product, and ask an expert before spraying.')}</p>
            </section>
          )}
        </div>

        <aside className="space-y-6">
          {d.top3 && d.top3.length > 0 && !['rejected', 'failed'].includes(d.status) && (
            <section className="card bg-mist">
              <h2 className="font-display text-xl">{t('diagnose.alternatives', 'Possible causes')}</h2>
              <ul className="mt-4 space-y-4">
                {d.top3.map((p) => (
                  <li key={p.class_code}>
                    <div className="flex justify-between gap-3 text-[0.95rem]"><span>{p.name}</span><span className="tabular-nums text-pewter">{percent(p.probability, i18n.language, 0)}</span></div>
                    <div className="mt-1.5 h-2 rounded-full bg-white"><div className="h-full rounded-full bg-forest" style={{ width: `${Math.max(2, p.probability * 100)}%` }} /></div>
                  </li>
                ))}
              </ul>
            </section>
          )}
          {['diagnosed', 'healthy', 'unsure'].includes(d.status) && (
            <section className="card bg-white ring-1 ring-black/5">
              <h2 className="font-display text-xl">{t('diagnose.wasRight', 'Was this right?')}</h2>
              {feedback === 'sent' ? (
                <p className="mt-3 text-forest">{t('diagnose.thanks', 'Thank you. Your answer helps improve the crop doctor.')}</p>
              ) : feedback === 'pick' ? (
                <div className="mt-4 flex flex-wrap gap-2">
                  {(d.top3 ?? []).slice(1).map((p) => (
                    <button key={p.class_code} className="chip" onClick={() => label.mutate(p.class_code)}>{p.name}</button>
                  ))}
                  <Link to={`/community/new?diagnosis=${d.diagnosis_id}`} className="chip">{t('diagnose.somethingElse', 'Something else, ask an expert')}</Link>
                </div>
              ) : (
                <div className="mt-4 flex gap-2">
                  <button className="chip" onClick={() => d.top_class && label.mutate(d.top_class)}><Icon name="thumbUp" size={16} className="mr-1.5" />{t('assistant.yes', 'Yes')}</button>
                  <button className="chip" onClick={() => setFeedback('pick')}><Icon name="thumbDown" size={16} className="mr-1.5" />{t('assistant.no', 'No')}</button>
                </div>
              )}
              {label.error ? <div className="mt-3"><ErrorNote error={label.error} /></div> : null}
            </section>
          )}
          {d.model_version && <Notice>{t('diagnose.model', 'Checked by {{model}}.', { model: d.model_version })}</Notice>}
          <button className="btn-link text-alert" onClick={() => window.confirm(t('diagnose.deleteConfirm', 'Delete this check and its photo?')) && remove.mutate()}>
            {t('diagnose.delete', 'Delete this check')}
          </button>
        </aside>
      </div>
    </>
  )
}
