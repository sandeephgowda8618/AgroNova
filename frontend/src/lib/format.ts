/** Locale-aware formatting. Prices are rupees per quintal (AGMARKNET modal price, AGN-DOC-17). */
const locales: Record<string, string> = { en: 'en-IN', hi: 'hi-IN', kn: 'kn-IN', te: 'te-IN', ta: 'ta-IN' }

export function loc(lang: string): string {
  return locales[lang] ?? 'en-IN'
}

export function rupees(value: number | null | undefined, lang = 'en', digits = 0): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—'
  return new Intl.NumberFormat(loc(lang), { style: 'currency', currency: 'INR', maximumFractionDigits: digits,
    minimumFractionDigits: digits }).format(value)
}

export function number(value: number | null | undefined, lang = 'en', digits = 0): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—'
  return new Intl.NumberFormat(loc(lang), { maximumFractionDigits: digits }).format(value)
}

export function percent(value: number | null | undefined, lang = 'en', digits = 1, signed = false): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—'
  return new Intl.NumberFormat(loc(lang), { style: 'percent', maximumFractionDigits: digits,
    signDisplay: signed ? 'exceptZero' : 'auto' }).format(value)
}

export function date(iso: string | null | undefined, lang = 'en', opts: Intl.DateTimeFormatOptions = { day: 'numeric', month: 'short' }): string {
  if (!iso) return '—'
  const d = new Date(iso.length === 10 ? `${iso}T00:00:00` : iso)
  return Number.isNaN(d.getTime()) ? '—' : new Intl.DateTimeFormat(loc(lang), opts).format(d)
}

export function relative(iso: string | null | undefined, lang = 'en', now = Date.now()): string {
  if (!iso) return ''
  const diff = (new Date(iso).getTime() - now) / 1000
  const abs = Math.abs(diff)
  const rtf = new Intl.RelativeTimeFormat(loc(lang), { numeric: 'auto' })
  if (abs < 60) return rtf.format(Math.round(diff), 'second')
  if (abs < 3600) return rtf.format(Math.round(diff / 60), 'minute')
  if (abs < 86400) return rtf.format(Math.round(diff / 3600), 'hour')
  if (abs < 86400 * 30) return rtf.format(Math.round(diff / 86400), 'day')
  return date(iso, lang, { day: 'numeric', month: 'short', year: 'numeric' })
}

export function change(current: number, previous: number | null | undefined): number | null {
  if (previous === null || previous === undefined || previous === 0) return null
  return (current - previous) / previous
}
