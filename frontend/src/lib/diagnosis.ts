import type { TFunction } from 'i18next'

export const DIAGNOSE_CROPS = ['tomato', 'potato', 'maize', 'rice', 'wheat'] as const

/** AGN-DOC-16 §3 retake guidance, translated by reason code (the server's tip is English). */
export function retakeTip(reason: string | null | undefined, t: TFunction): string | null {
  switch (reason) {
    case 'TOO_SMALL': return t('diagnose.tipTooSmall', 'Move closer so the leaf fills the frame.')
    case 'TOO_DARK': return t('diagnose.tipTooDark', 'Take the photo in daylight or open shade.')
    case 'TOO_BRIGHT': return t('diagnose.tipTooBright', 'Avoid direct sun on the leaf; shade it with your hand.')
    case 'BLURRED': return t('diagnose.tipBlurred', 'Hold the phone steady and tap the leaf to focus.')
    case 'NOT_A_LEAF': return t('diagnose.tipNotLeaf', 'Take a close photo of one leaf of a supported crop: tomato, potato, maize, rice or wheat.')
    default: return null
  }
}

/** "TOMATO__LATE_BLIGHT" → "Late blight" when no localised name is available. */
export function humanClass(code: string | null | undefined): string {
  if (!code) return ''
  const [, disease = code] = code.split('__')
  const s = disease.replace(/_/g, ' ').toLowerCase()
  return s.charAt(0).toUpperCase() + s.slice(1)
}

export function confidenceBand(p: number | null | undefined): 'high' | 'medium' | 'low' {
  if (p === null || p === undefined) return 'low'
  return p >= 0.85 ? 'high' : p >= 0.6 ? 'medium' : 'low'
}

export function statusLabel(status: string, t: TFunction): string {
  const labels: Record<string, string> = {
    received: t('diagnose.status.received', 'Received'),
    queued: t('diagnose.status.queued', 'In queue'),
    processing: t('diagnose.status.processing', 'Checking'),
    diagnosed: t('diagnose.status.diagnosed', 'Disease found'),
    healthy: t('diagnose.status.healthy', 'Looks healthy'),
    unsure: t('diagnose.status.unsure', 'Not sure'),
    rejected: t('diagnose.status.rejected', 'Retake needed'),
    failed: t('diagnose.status.failed', 'Could not check'),
  }
  return labels[status] ?? status
}
