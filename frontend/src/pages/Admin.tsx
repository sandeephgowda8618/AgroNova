import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import clsx from 'clsx'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { NavLink, Navigate, Route, Routes } from 'react-router'
import { MediaImage } from '@/components/MediaImage'
import { PersonName } from '@/components/Person'
import { Badge, Empty, ErrorNote, PageHeader, Spinner } from '@/components/ui'
import { api, type Page, type Role } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { date, number, percent, relative } from '@/lib/format'

interface Tab { path: string; label: string; roles: Role[]; el: React.ReactNode }

export default function Admin() {
  const { t } = useTranslation()
  const { hasRole } = useAuth()
  const all: Tab[] = [
    { path: 'verifications', label: t('admin.verifications', 'Verifications'), roles: ['admin'], el: <Verifications /> },
    { path: 'moderation', label: t('admin.moderation', 'Moderation'), roles: ['moderator'], el: <Moderation /> },
    { path: 'answers', label: t('admin.answers', 'Low-rated answers'), roles: ['expert', 'admin'], el: <LowRated /> },
    { path: 'ingestion', label: t('admin.ingestion', 'Price ingestion'), roles: ['admin'], el: <Ingestion /> },
    { path: 'models', label: t('admin.models', 'Disease models'), roles: ['admin'], el: <Models /> },
  ]
  const tabs = all.filter((tab) => hasRole(...tab.roles))
  return (
    <>
      <PageHeader eyebrow={t('nav.admin', 'Admin')} title={t('admin.title', 'Operations')} />
      <div className="page">
        <nav aria-label={t('admin.sections', 'Admin sections')} className="flex flex-wrap gap-2">
          {tabs.map((tab) => (
            <NavLink key={tab.path} to={`/admin/${tab.path}`} className={({ isActive }) => clsx('rounded-[110px] px-4 py-2 text-sm font-medium', isActive ? 'bg-forest text-white' : 'bg-ash text-graphite hover:bg-[#e4e4e4]')}>
              {tab.label}
            </NavLink>
          ))}
        </nav>
        <div className="mt-8">
          <Routes>
            {tabs.map((tab) => <Route key={tab.path} path={tab.path} element={tab.el} />)}
            {tabs[0] && <Route index element={<Navigate to={tabs[0].path} replace />} />}
          </Routes>
        </div>
      </div>
    </>
  )
}

interface Application { id: string; user_id: string; role: string; status: string; evidence: Record<string, unknown>; document_media_ids: string[]; created_at: string; version: number }

function Verifications() {
  const { t, i18n } = useTranslation()
  const qc = useQueryClient()
  const q = useQuery({ queryKey: ['admin', 'verifications'], queryFn: () => api.get<Page<Application>>('admin/verifications') })
  const [reason, setReason] = useState<Record<string, string>>({})
  const decide = useMutation({
    mutationFn: ({ a, decision }: { a: Application; decision: 'approved' | 'rejected' }) =>
      api.post(`admin/verifications/${a.id}/decision`, { decision, reason: reason[a.id]?.trim() || (decision === 'approved' ? 'Documents verified.' : ''), version: a.version }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['admin', 'verifications'] }),
  })
  if (q.isLoading) return <Spinner />
  if (q.error) return <ErrorNote error={q.error} onRetry={() => q.refetch()} />
  const items = q.data?.items.filter((a) => a.status === 'pending') ?? []
  if (!items.length) return <Empty icon="verified" title={t('admin.noApplications', 'No applications waiting')} />
  return (
    <ul className="grid gap-4 lg:grid-cols-2">
      {items.map((a) => (
        <li key={a.id} className="card bg-mist">
          <div className="flex items-center justify-between gap-3"><PersonName id={a.user_id} withAvatar /><Badge tone="sky">{a.role}</Badge></div>
          <p className="mt-1 text-sm text-pewter">{relative(a.created_at, i18n.language)}</p>
          <dl className="mt-4 space-y-1 text-sm">
            {Object.entries(a.evidence).map(([k, v]) => (
              <div key={k} className="flex gap-3"><dt className="w-32 shrink-0 text-pewter">{k}</dt><dd className="break-words">{typeof v === 'string' ? v : JSON.stringify(v)}</dd></div>
            ))}
          </dl>
          <div className="mt-4 grid grid-cols-3 gap-2">
            {a.document_media_ids.map((m) => <MediaImage key={m} id={m} alt={t('admin.document', 'Document')} className="aspect-square w-full rounded-xl object-cover" />)}
          </div>
          <label htmlFor={`r-${a.id}`} className="label mt-4">{t('admin.reason', 'Reason (shown to the applicant)')}</label>
          <input id={`r-${a.id}`} className="field bg-white" value={reason[a.id] ?? ''} onChange={(e) => setReason((r) => ({ ...r, [a.id]: e.target.value }))} />
          <div className="mt-3 flex gap-2">
            <button className="btn-primary min-h-10 px-5 text-sm" onClick={() => decide.mutate({ a, decision: 'approved' })} disabled={decide.isPending}>{t('admin.approve', 'Approve')}</button>
            <button className="btn-quiet min-h-10 bg-white px-5 text-sm" onClick={() => decide.mutate({ a, decision: 'rejected' })} disabled={decide.isPending || (reason[a.id]?.trim().length ?? 0) < 3}>{t('admin.reject', 'Reject')}</button>
          </div>
        </li>
      ))}
      {decide.error ? <li><ErrorNote error={decide.error} /></li> : null}
    </ul>
  )
}

interface QueueItem { kind: string; target_type: string; target_id: string; created_at: string; reports: number; reasons: string[]; author_id?: string; title?: string | null; body?: string; status?: string }

function Moderation() {
  const { t, i18n } = useTranslation()
  const qc = useQueryClient()
  const q = useQuery({ queryKey: ['admin', 'moderation'], queryFn: async () => (await api.get<{ items: QueueItem[] }>('moderation/queue')).items })
  const act = useMutation({
    mutationFn: ({ item, action }: { item: QueueItem; action: string }) => api.post('moderation/actions', {
      target_type: item.target_type, target_id: item.target_id, action, reason: `Moderator decision: ${action}`, ...(item.author_id ? { author_id: item.author_id } : {}),
    }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['admin', 'moderation'] }),
  })
  if (q.isLoading) return <Spinner />
  if (q.error) return <ErrorNote error={q.error} onRetry={() => q.refetch()} />
  if (!q.data?.length) return <Empty icon="shield" title={t('admin.queueEmpty', 'Nothing to review')} />
  const actions: [string, string][] = [['hide', t('admin.hide', 'Hide')], ['dismiss', t('admin.dismiss', 'Dismiss')], ['warn', t('admin.warn', 'Warn author')], ['suspend_24h', t('admin.suspend', 'Suspend 24 h')], ['escalate', t('admin.escalate', 'Escalate')]]
  return (
    <ul className="space-y-4">
      {q.data.map((item) => (
        <li key={item.target_id} className="card bg-mist">
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <Badge tone="peach">{item.target_type}</Badge>
            <span className="text-graphite">{t('admin.reports', '{{count}} reports', { count: item.reports })}: {item.reasons.join(', ')}</span>
            <span className="ml-auto text-pewter">{relative(item.created_at, i18n.language)}</span>
          </div>
          {item.title && <p className="mt-3 font-medium">{item.title}</p>}
          {item.body && <p className="prose-measure mt-1 text-graphite">{item.body}</p>}
          <div className="mt-4 flex flex-wrap gap-2">
            {actions.map(([a, label]) => <button key={a} className="chip bg-white" onClick={() => act.mutate({ item, action: a })} disabled={act.isPending}>{label}</button>)}
          </div>
        </li>
      ))}
      {act.error ? <li><ErrorNote error={act.error} /></li> : null}
    </ul>
  )
}

interface LowRatedTurn { turn_id: string; question: string; answer: string | null; reason: string | null; outcome: string; language: string; rated_at: string }

function LowRated() {
  const { t, i18n } = useTranslation()
  const { hasRole } = useAuth()
  const q = useQuery({ queryKey: ['admin', 'low-rated'], queryFn: async () => (await api.get<{ items: LowRatedTurn[] }>('admin/assistant/low-rated')).items })
  const [note, setNote] = useState<Record<string, string>>({})
  const [done, setDone] = useState<Set<string>>(new Set())
  const correct = useMutation({
    mutationFn: (turnId: string) => api.post('admin/assistant/corrections', { turn_id: turnId, note: note[turnId].trim() }),
    onSuccess: (_d, id) => setDone((s) => new Set(s).add(id)),
  })
  if (q.isLoading) return <Spinner />
  if (q.error) return <ErrorNote error={q.error} onRetry={() => q.refetch()} />
  if (!q.data?.length) return <Empty icon="thumbUp" title={t('admin.noLowRated', 'No low-rated answers')} />
  return (
    <ul className="space-y-4">
      {q.data.map((x) => (
        <li key={x.turn_id} className="card bg-mist">
          <p className="text-sm text-pewter">{x.language} · {x.outcome} · {relative(x.rated_at, i18n.language)}</p>
          <p className="mt-2 font-medium" lang={x.language}>{x.question}</p>
          {x.answer && <p className="prose-measure mt-2 text-graphite" lang={x.language}>{x.answer}</p>}
          {x.reason && <p className="mt-2 text-sm text-alert">{x.reason}</p>}
          {hasRole('expert') && (done.has(x.turn_id) ? <p className="mt-3 text-forest">{t('admin.correctionSent', 'Correction sent for review.')}</p> : (
            <form className="mt-4" onSubmit={(e) => { e.preventDefault(); correct.mutate(x.turn_id) }}>
              <label htmlFor={`c-${x.turn_id}`} className="label">{t('admin.correction', 'Correct answer and source')}</label>
              <textarea id={`c-${x.turn_id}`} rows={3} className="w-full rounded-[24px] border border-[#d6d6d6] bg-white px-5 py-3" value={note[x.turn_id] ?? ''} onChange={(e) => setNote((n) => ({ ...n, [x.turn_id]: e.target.value }))} />
              <button className="btn-primary mt-2 min-h-10 px-5 text-sm" disabled={(note[x.turn_id]?.trim().length ?? 0) < 10 || correct.isPending}>{t('admin.sendCorrection', 'Send correction')}</button>
            </form>
          ))}
        </li>
      ))}
    </ul>
  )
}

interface Run { run_id: string; kind: string; source: string; status: string; range_from: string; range_to: string; records_in: number; upserted: number; quarantined: number; started_at: string; duration_s: number | null; error: string | null }

function Ingestion() {
  const { t, i18n } = useTranslation()
  const q = useQuery({ queryKey: ['admin', 'runs'], queryFn: async () => (await api.get<{ items: Run[] }>('admin/ingestion/runs')).items })
  if (q.isLoading) return <Spinner />
  if (q.error) return <ErrorNote error={q.error} onRetry={() => q.refetch()} />
  return (
    <div className="overflow-x-auto rounded-card bg-mist">
      <table className="w-full min-w-[720px] text-left text-sm">
        <thead className="text-pewter"><tr>{[t('admin.started', 'Started'), t('admin.kind', 'Kind'), t('admin.range', 'Range'), t('admin.status', 'Status'), t('admin.records', 'Records'), t('admin.quarantined', 'Quarantined'), t('admin.duration', 'Duration')].map((h) => <th key={h} className="px-4 py-3 font-medium">{h}</th>)}</tr></thead>
        <tbody className="tabular-nums">
          {q.data?.map((r) => (
            <tr key={r.run_id} className="border-t border-black/5">
              <td className="px-4 py-3">{relative(r.started_at, i18n.language)}</td>
              <td className="px-4 py-3">{r.kind} · {r.source}</td>
              <td className="px-4 py-3">{date(r.range_from, i18n.language)} – {date(r.range_to, i18n.language)}</td>
              <td className="px-4 py-3"><Badge tone={r.status === 'succeeded' ? 'sage' : r.status === 'failed' ? 'peach' : 'sky'}>{r.status}</Badge></td>
              <td className="px-4 py-3">{number(r.records_in, i18n.language)}</td>
              <td className="px-4 py-3">{number(r.quarantined, i18n.language)}</td>
              <td className="px-4 py-3">{r.duration_s != null ? `${number(r.duration_s, i18n.language, 1)} s` : '—'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

interface ModelVersion { version: string; status: string; metrics: Record<string, number> | null; promoted_at: string | null; created_at: string }

function Models() {
  const { t, i18n } = useTranslation()
  const qc = useQueryClient()
  const q = useQuery({ queryKey: ['admin', 'models'], queryFn: async () => (await api.get<{ items: ModelVersion[] }>('admin/disease-models')).items })
  const promote = useMutation({ mutationFn: (v: string) => api.post(`admin/disease-models/${v}/promote`), onSuccess: () => qc.invalidateQueries({ queryKey: ['admin', 'models'] }) })
  const rollback = useMutation({ mutationFn: () => api.post('admin/disease-models/rollback'), onSuccess: () => qc.invalidateQueries({ queryKey: ['admin', 'models'] }) })
  if (q.isLoading) return <Spinner />
  if (q.error) return <ErrorNote error={q.error} onRetry={() => q.refetch()} />
  return (
    <div className="space-y-4">
      <ul className="grid gap-4 lg:grid-cols-2">
        {q.data?.map((m) => (
          <li key={m.version} className={clsx('card', m.status === 'active' ? 'bg-sage' : 'bg-mist')}>
            <div className="flex items-center justify-between"><p className="font-display text-2xl">{m.version}</p><Badge tone={m.status === 'active' ? 'lime' : 'ash'}>{m.status}</Badge></div>
            {m.metrics && (
              <dl className="mt-3 grid grid-cols-2 gap-2 text-sm">
                {Object.entries(m.metrics).filter(([, v]) => typeof v === 'number').slice(0, 6).map(([k, v]) => (
                  <div key={k}><dt className="text-pewter">{k}</dt><dd className="font-medium tabular-nums">{v <= 1 ? percent(v, i18n.language, 1) : number(v, i18n.language, 2)}</dd></div>
                ))}
              </dl>
            )}
            <p className="mt-3 text-sm text-pewter">{m.promoted_at ? t('admin.promotedOn', 'Promoted {{d}}', { d: date(m.promoted_at, i18n.language) }) : t('admin.createdOn', 'Added {{d}}', { d: date(m.created_at, i18n.language) })}</p>
            {m.status === 'candidate' && <button className="btn-primary mt-4 min-h-10 px-5 text-sm" onClick={() => promote.mutate(m.version)} disabled={promote.isPending}>{t('admin.promote', 'Promote')}</button>}
          </li>
        ))}
      </ul>
      {(promote.error || rollback.error) ? <ErrorNote error={promote.error ?? rollback.error} /> : null}
      <button className="btn-quiet" onClick={() => window.confirm(t('admin.rollbackConfirm', 'Roll back to the previous model?')) && rollback.mutate()}>{t('admin.rollback', 'Roll back to previous model')}</button>
    </div>
  )
}
