import { useState, type FormEvent, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, Navigate, useLocation, useNavigate } from 'react-router'
import { FieldsIllustration } from '@/components/Illustrations'
import { LanguageMenu } from '@/components/LanguageMenu'
import { Logo } from '@/components/Logo'
import { ErrorNote, Field } from '@/components/ui'
import { LANGUAGES, setLanguage, type Lang } from '@/i18n'
import { useAuth } from '@/lib/auth'

function AuthFrame({ title, lead, children }: { title: string; lead: string; children: ReactNode }) {
  return (
    <div className="grid min-h-dvh lg:grid-cols-[1.05fr_1fr]">
      <section className="relative hidden overflow-hidden bg-bone lg:flex lg:flex-col lg:justify-between">
        <div className="p-12"><Logo /></div>
        <div className="px-12">
          <h2 className="font-display text-hero font-medium text-forest">{title}</h2>
          <p className="prose-measure mt-5 text-xl text-graphite">{lead}</p>
        </div>
        <FieldsIllustration className="mt-10 h-72 w-full" />
      </section>
      <section className="flex flex-col">
        <div className="flex items-center justify-between p-5 sm:p-8">
          <span className="lg:invisible"><Logo /></span>
          <LanguageMenu />
        </div>
        <div className="flex flex-1 items-center justify-center px-5 pb-16 sm:px-8">
          <div className="w-full max-w-md">{children}</div>
        </div>
      </section>
    </div>
  )
}

export function Login() {
  const { t } = useTranslation()
  const { login, session } = useAuth()
  const navigate = useNavigate()
  const from = (useLocation().state as { from?: string } | null)?.from ?? '/'
  const [identifier, setIdentifier] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  if (session) return <Navigate to={from} replace />

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await login(identifier.trim(), password)
      navigate(from, { replace: true })
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthFrame title={t('auth.heroTitle', 'Grow with better answers.')}
      lead={t('auth.heroLead', 'Advice in your language, crop diagnosis from a photo, and market prices you can plan with.')}>
      <h1 className="font-display text-title font-medium">{t('auth.signInTitle', 'Sign in')}</h1>
      <p className="mt-2 text-pewter">{t('auth.signInLead', 'Welcome back. Use your mobile number or email.')}</p>
      <form onSubmit={submit} className="mt-8 space-y-5" noValidate>
        <Field id="identifier" label={t('auth.identifier', 'Mobile number or email')}>
          <input id="identifier" className="field" autoComplete="username" inputMode="email" required value={identifier}
            onChange={(e) => setIdentifier(e.target.value)} />
        </Field>
        <Field id="password" label={t('auth.password', 'Password')}>
          <input id="password" type="password" className="field" autoComplete="current-password" required value={password}
            onChange={(e) => setPassword(e.target.value)} />
        </Field>
        {error ? <ErrorNote error={error} /> : null}
        <button className="btn-primary w-full" disabled={busy || identifier.length < 3 || !password}>
          {busy ? t('auth.signingIn', 'Signing in…') : t('auth.signIn', 'Sign in')}
        </button>
      </form>
      <p className="mt-8 text-pewter">
        {t('auth.noAccount', 'New to AgroNova?')} <Link to="/register" className="btn-link">{t('auth.createAccount', 'Create an account')}</Link>
      </p>
    </AuthFrame>
  )
}

export function Register() {
  const { t, i18n } = useTranslation()
  const { register, session } = useAuth()
  const navigate = useNavigate()
  const [name, setName] = useState('')
  const [contact, setContact] = useState('')
  const [password, setPassword] = useState('')
  const [lang, setLang] = useState<Lang>(i18n.language as Lang)
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  if (session) return <Navigate to="/" replace />
  const isEmail = contact.includes('@')

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await register({
        display_name: name.trim(), password, language: lang,
        ...(isEmail ? { email: contact.trim() } : { mobile: contact.replace(/[\s-]/g, '') }),
      })
      navigate('/profile?welcome=1', { replace: true })
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthFrame title={t('auth.registerHeroTitle', 'Your farm, your language.')}
      lead={t('auth.registerHeroLead', 'Ask questions by voice, check a sick leaf, and follow prices at the markets near you.')}>
      <h1 className="font-display text-title font-medium">{t('auth.registerTitle', 'Create your account')}</h1>
      <form onSubmit={submit} className="mt-8 space-y-5" noValidate>
        <Field id="name" label={t('auth.name', 'Your name')}>
          <input id="name" className="field" autoComplete="name" required maxLength={80} value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        <Field id="contact" label={t('auth.identifier', 'Mobile number or email')} hint={t('auth.contactHint', 'We use this only to sign you in.')}>
          <input id="contact" className="field" autoComplete="username" required value={contact} onChange={(e) => setContact(e.target.value)} aria-describedby="contact-hint" />
        </Field>
        <Field id="new-password" label={t('auth.password', 'Password')} hint={t('auth.passwordHint', 'At least 10 characters.')}>
          <input id="new-password" type="password" className="field" autoComplete="new-password" required minLength={10} value={password}
            onChange={(e) => setPassword(e.target.value)} aria-describedby="new-password-hint" />
        </Field>
        <fieldset>
          <legend className="label">{t('auth.languageQuestion', 'Which language do you prefer?')}</legend>
          <div className="flex flex-wrap gap-2">
            {LANGUAGES.map((l) => (
              <button key={l.code} type="button" lang={l.code} className="chip" aria-pressed={lang === l.code}
                onClick={() => { setLang(l.code); void setLanguage(l.code) }}>{l.native}</button>
            ))}
          </div>
        </fieldset>
        {error ? <ErrorNote error={error} /> : null}
        <button className="btn-primary w-full" disabled={busy || !name.trim() || contact.length < 3 || password.length < 10}>
          {busy ? t('auth.creating', 'Creating account…') : t('auth.createAccount', 'Create an account')}
        </button>
      </form>
      <p className="mt-8 text-pewter">
        {t('auth.haveAccount', 'Already have an account?')} <Link to="/login" className="btn-link">{t('auth.signIn', 'Sign in')}</Link>
      </p>
    </AuthFrame>
  )
}
