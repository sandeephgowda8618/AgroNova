import { useMutation } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { api } from '@/lib/api'
import { Icon } from './Icon'
import { ErrorNote } from './ui'

const REASONS = ['spam', 'abuse', 'harassment', 'misinformation', 'illegal', 'fraud', 'other'] as const

export function ReportButton({ type, id }: { type: 'post' | 'comment' | 'message' | 'dealer'; id: string }) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  const [reason, setReason] = useState<(typeof REASONS)[number]>('spam')
  const report = useMutation({ mutationFn: () => api.post('reports', { target_type: type, target_id: id, reason }) })
  const labels: Record<string, string> = {
    spam: t('report.spam', 'Spam or advertising'), abuse: t('report.abuse', 'Abusive language'), harassment: t('report.harassment', 'Harassment'),
    misinformation: t('report.misinformation', 'Wrong or harmful advice'), illegal: t('report.illegal', 'Banned product or illegal'),
    fraud: t('report.fraud', 'Fraud or scam'), other: t('report.other', 'Something else'),
  }
  if (report.isSuccess) return <span className="text-sm text-pewter">{t('report.thanks', 'Reported. A moderator will review it.')}</span>
  return (
    <span className="relative">
      <button className="inline-flex items-center gap-1 text-sm text-pewter hover:text-charcoal" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        <Icon name="flag" size={15} /> {t('report.report', 'Report')}
      </button>
      {open && (
        <form className="absolute right-0 z-20 mt-2 w-72 space-y-3 rounded-card border border-black/10 bg-white p-4" onSubmit={(e) => { e.preventDefault(); report.mutate() }}>
          <fieldset>
            <legend className="label">{t('report.why', 'Why are you reporting this?')}</legend>
            {REASONS.map((r) => (
              <label key={r} className="flex items-center gap-2 py-1 text-sm">
                <input type="radio" name={`reason-${id}`} checked={reason === r} onChange={() => setReason(r)} className="accent-forest" /> {labels[r]}
              </label>
            ))}
          </fieldset>
          {report.error ? <ErrorNote error={report.error} /> : null}
          <div className="flex gap-2">
            <button className="btn-primary min-h-10 px-4 text-sm" disabled={report.isPending}>{t('report.send', 'Send report')}</button>
            <button type="button" className="btn-quiet min-h-10 px-4 text-sm" onClick={() => setOpen(false)}>{t('common.cancel', 'Cancel')}</button>
          </div>
        </form>
      )}
    </span>
  )
}
