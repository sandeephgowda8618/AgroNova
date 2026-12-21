import clsx from 'clsx'
import type { TFunction } from 'i18next'
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { ApiError } from '@/lib/api'
import { Icon, type IconName } from './Icon'

export function PageHeader({ eyebrow, title, lead, back, actions }: {
  eyebrow?: string; title: string; lead?: ReactNode; back?: string; actions?: ReactNode
}) {
  const { t } = useTranslation()
  return (
    <header className="page pt-8 pb-6 sm:pt-14 sm:pb-10">
      {back && (
        <Link to={back} className="btn-link mb-5 text-sm">
          <Icon name="arrowLeft" size={18} /> {t('common.back', 'Back')}
        </Link>
      )}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          {eyebrow && <p className="eyebrow mb-2">{eyebrow}</p>}
          <h1 className="font-display text-title font-medium text-charcoal">{title}</h1>
          {lead && <p className="prose-measure mt-3 text-lg text-pewter">{lead}</p>}
        </div>
        {actions && <div className="flex flex-wrap gap-3">{actions}</div>}
      </div>
    </header>
  )
}

export function Spinner({ label }: { label?: string }) {
  const { t } = useTranslation()
  return (
    <div role="status" className="flex items-center gap-3 py-10 text-pewter">
      <span className="size-5 animate-spin rounded-full border-2 border-forest/25 border-t-forest" aria-hidden />
      <span>{label ?? t('common.loading', 'Loading…')}</span>
    </div>
  )
}

type T = TFunction

/** Known error codes always get a translated message; the server's (English) text is only a fallback. */
export function errorMessage(err: unknown, t: T, lang = 'en'): string {
  if (err instanceof ApiError) {
    const known: Record<string, () => string> = {
      PLT_UNAUTHENTICATED: () => t('errors.credentials', 'That mobile number, email or password is not right.'),
      IDN_ACCOUNT_LOCKED: () => t('errors.locked', 'Too many wrong attempts. Your account is locked for a while.'),
      IDN_DUPLICATE_ACCOUNT: () => t('errors.duplicate', 'An account with this mobile number or email already exists.'),
      IDN_WEAK_PASSWORD: () => t('errors.weakPassword', 'Choose a longer password that is not easy to guess.'),
      PLT_RATE_LIMITED: () => t('errors.rateLimited', 'Too many requests. Please wait a little and try again.'),
      AST_RATE_LIMITED: () => t('errors.rateLimited', 'Too many requests. Please wait a little and try again.'),
      PLT_SERVICE_UNAVAILABLE: () => t('errors.unavailable', 'This service is not available right now. Please try again soon.'),
      PLT_UNAVAILABLE: () => t('errors.unavailable', 'This service is not available right now. Please try again soon.'),
      PLT_TIMEOUT: () => t('errors.timeout', 'This took too long. Please try again.'),
      PLT_FORBIDDEN: () => t('errors.forbidden', 'You do not have permission to do this.'),
      PLT_CONFLICT: () => t('errors.conflict', 'This was changed somewhere else. Refresh and try again.'),
      PLT_PAYLOAD_TOO_LARGE: () => t('errors.tooLarge', 'This file is too large.'),
      PLT_VALIDATION_FAILED: () => t('errors.validation', 'Some details are missing or not valid.'),
      // BR-COM-001 uses one code for two things: 429 is the daily limit, 422 lists the fields outside their limits
      COM_LIMIT_EXCEEDED: () => err.status === 429 ? t('errors.dailyLimit', 'You have reached today\'s limit. Try again tomorrow.')
        : comFieldMessage(err, t),
      COM_EDIT_WINDOW_CLOSED: () => t('errors.editWindow', 'This can no longer be edited.'),
      DLR_REVIEW_NOT_ELIGIBLE: () => t('errors.reviewNotEligible', 'You can review a dealer after contacting them through AgroNova.'),
    }
    if (known[err.code]) return known[err.code]()
    if (err.code === 'PLT_NOT_FOUND') return lang === 'en' && err.message ? err.message : t('errors.notFound', 'We could not find that.')
    return lang === 'en' && err.message ? err.message : t('errors.generic', 'Something went wrong. Please try again.')
  }
  if (typeof navigator !== 'undefined' && !navigator.onLine) return t('errors.offline', 'You are offline. Check your connection.')
  return t('errors.generic', 'Something went wrong. Please try again.')
}

const COM_FIELD_REASONS: Record<string, [string, string]> = {
  ONE_TO_FIVE_TAGS: ['errors.cropTags', 'Choose one to five crops.'],
  AT_MOST_4_IMAGES: ['errors.tooManyPhotos', 'Add at most 4 photos.'],
}

function comFieldMessage(err: ApiError, t: T): string {
  const reason = err.details.map((d) => d.reason).find((r) => r && r in COM_FIELD_REASONS)
  if (reason) return t(COM_FIELD_REASONS[reason][0], COM_FIELD_REASONS[reason][1])
  if (err.details.some((d) => d.reason?.startsWith('LENGTH'))) return t('errors.postLength', 'The question or its details are too long.')
  return t('errors.validation', 'Some details are missing or not valid.')
}

export function ErrorNote({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { t, i18n } = useTranslation()
  return (
    <div role="alert" className="flex flex-wrap items-center gap-3 rounded-card bg-alert-soft px-5 py-4 text-alert">
      <Icon name="warn" />
      <span className="flex-1">{errorMessage(error, t, i18n.language)}</span>
      {onRetry && <button className="btn-link text-alert" onClick={onRetry}>{t('common.retry', 'Try again')}</button>}
    </div>
  )
}

export function Notice({ tone = 'info', children }: { tone?: 'info' | 'warn'; children: ReactNode }) {
  return (
    <div className={clsx('flex gap-3 rounded-card px-5 py-4', tone === 'warn' ? 'bg-warn-soft text-warn' : 'bg-sage text-forest')}>
      <Icon name={tone === 'warn' ? 'warn' : 'info'} className="mt-0.5 shrink-0" />
      <div>{children}</div>
    </div>
  )
}

export function Empty({ icon = 'leaf', title, body, action }: { icon?: IconName; title: string; body?: string; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-start gap-3 rounded-hero bg-mist px-6 py-10 sm:px-10">
      <span className="grid size-12 place-items-center rounded-full bg-white text-forest"><Icon name={icon} /></span>
      <h2 className="font-display text-2xl">{title}</h2>
      {body && <p className="prose-measure text-pewter">{body}</p>}
      {action}
    </div>
  )
}

export function Segmented<T extends string>({ value, options, onChange, label }: {
  value: T; options: { value: T; label: string }[]; onChange: (v: T) => void; label: string
}) {
  return (
    <div role="group" aria-label={label} className="inline-flex flex-wrap gap-2">
      {options.map((o) => (
        <button key={o.value} type="button" className="chip" aria-pressed={o.value === value} onClick={() => onChange(o.value)}>
          {o.label}
        </button>
      ))}
    </div>
  )
}

export function Stars({ value, size = 16 }: { value: number; size?: number }) {
  return (
    <span className="inline-flex text-forest" aria-hidden>
      {[1, 2, 3, 4, 5].map((i) => (
        <svg key={i} width={size} height={size} viewBox="0 0 24 24" fill={i <= Math.round(value) ? 'currentColor' : 'none'}
          stroke="currentColor" strokeWidth={1.5}><path d="m12 3 2.8 5.7 6.2.9-4.5 4.4 1 6.2L12 17.3 6.5 20.2l1-6.2L3 9.6l6.2-.9L12 3Z" /></svg>
      ))}
    </span>
  )
}

export function Badge({ children, tone = 'sage' }: { children: ReactNode; tone?: 'sage' | 'lime' | 'peach' | 'sky' | 'ash' }) {
  const bg = { sage: 'bg-sage', lime: 'bg-lime', peach: 'bg-peach', sky: 'bg-sky', ash: 'bg-ash' }[tone]
  return <span className={clsx('inline-flex items-center gap-1 rounded-full px-3 py-1 text-xs font-semibold text-charcoal', bg)}>{children}</span>
}

export function Field({ label, hint, error, children, id }: { label: string; hint?: string; error?: string; children: ReactNode; id: string }) {
  return (
    <div>
      <label htmlFor={id} className="label">{label}</label>
      {children}
      {hint && !error && <p id={`${id}-hint`} className="mt-2 text-sm text-pewter">{hint}</p>}
      {error && <p id={`${id}-error`} className="mt-2 text-sm text-alert">{error}</p>}
    </div>
  )
}
