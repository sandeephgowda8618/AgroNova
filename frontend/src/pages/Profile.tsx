import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate, useSearchParams } from 'react-router'
import { Icon } from '@/components/Icon'
import { Badge, ErrorNote, Field, Notice, PageHeader, Segmented, Spinner } from '@/components/ui'
import { LANGUAGES, setLanguage, type Lang } from '@/i18n'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { date } from '@/lib/format'
import { upload } from '@/lib/media'
import { useCrops, useDistricts, useProfile } from '@/lib/queries'
import type { DealerCategory, Profile as P } from '@/lib/types'
import { useCategoryLabels } from './Dealers'

export default function Profile() {
  const { t } = useTranslation()
  const [params] = useSearchParams()
  const profile = useProfile()
  return (
    <>
      <PageHeader eyebrow={t('nav.profile', 'Profile')} title={params.get('welcome') ? t('profile.welcomeTitle', 'Welcome to AgroNova') : t('profile.title', 'Your profile')}
        lead={params.get('welcome') ? t('profile.welcomeLead', 'Tell us about your farm so prices, advice and dealers match where you are.') : undefined} />
      <div className="page grid gap-8 lg:grid-cols-[1fr_380px]">
        {profile.isLoading ? <Spinner /> : profile.error ? <ErrorNote error={profile.error} onRetry={() => profile.refetch()} /> : profile.data && <ProfileForm p={profile.data} />}
        <aside className="space-y-6">
          {profile.data && <Verification p={profile.data} />}
          <DeleteAccount />
        </aside>
      </div>
    </>
  )
}

function ProfileForm({ p }: { p: P }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const crops = useCrops()
  const districts = useDistricts()
  const [name, setName] = useState(p.display_name)
  const [lang, setLang] = useState<Lang>(p.language as Lang)
  const [district, setDistrict] = useState(p.district_code ?? '')
  const [loc, setLoc] = useState(p.location)
  const [share, setShare] = useState(p.share_exact_location)
  const [land, setLand] = useState(p.land_size_acres?.toString() ?? '')
  const [myCrops, setMyCrops] = useState(p.crop_codes)
  const [expertise, setExpertise] = useState(p.expertise_crop_codes)
  const [locating, setLocating] = useState(false)
  const [locError, setLocError] = useState(false)
  const isExpert = p.roles.includes('expert')

  const save = useMutation({
    mutationFn: () => api.patch<P>('profiles/me', {
      display_name: name.trim(), language: lang, crop_codes: myCrops, share_exact_location: share,
      ...(district ? { district_code: district } : {}), ...(loc ? { location: loc } : {}),
      land_size_acres: land ? Number(land) : null, ...(isExpert ? { expertise_crop_codes: expertise } : {}),
    }, { headers: { 'If-Match': String(p.version) } }),
    onSuccess: (d) => { qc.setQueryData(['profile'], d); void setLanguage(lang) },
  })

  function locate() {
    setLocating(true)
    setLocError(false)
    navigator.geolocation?.getCurrentPosition(
      (pos) => { setLoc({ lat: Number(pos.coords.latitude.toFixed(5)), lon: Number(pos.coords.longitude.toFixed(5)) }); setLocating(false) },
      () => { setLocError(true); setLocating(false) }, { enableHighAccuracy: false, timeout: 15_000 })
  }
  function submit(e: FormEvent) {
    e.preventDefault()
    save.mutate()
  }
  const toggle = (list: string[], set: (v: string[]) => void, code: string) => set(list.includes(code) ? list.filter((c) => c !== code) : [...list, code].slice(0, 20))
  const byState = (districts.data ?? []).reduce<Record<string, typeof districts.data>>((acc, d) => { (acc[d.state_code] ??= []).push(d); return acc }, {})

  return (
    <form onSubmit={submit} className="space-y-8">
      <section className="card space-y-5 bg-mist">
        <h2 className="font-display text-2xl">{t('profile.about', 'About you')}</h2>
        <Field id="p-name" label={t('auth.name', 'Your name')}>
          <input id="p-name" className="field" maxLength={80} required value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        <fieldset>
          <legend className="label">{t('profile.language', 'Language for the app, answers and notifications')}</legend>
          <div className="flex flex-wrap gap-2">
            {LANGUAGES.map((l) => <button key={l.code} type="button" lang={l.code} className="chip bg-white" aria-pressed={lang === l.code} onClick={() => setLang(l.code)}>{l.native}</button>)}
          </div>
        </fieldset>
        <div className="flex flex-wrap gap-2">{p.roles.map((r) => <Badge key={r} tone={r === 'farmer' ? 'sage' : 'lime'}>{r}</Badge>)}</div>
      </section>

      <section className="card space-y-5 bg-mist">
        <h2 className="font-display text-2xl">{t('profile.farm', 'Your farm')}</h2>
        <Field id="p-district" label={t('profile.district', 'District')}>
          <select id="p-district" className="field appearance-none" value={district} onChange={(e) => setDistrict(e.target.value)}>
            <option value="">{t('profile.chooseDistrict', 'Choose your district')}</option>
            {Object.entries(byState).map(([state, ds]) => (
              <optgroup key={state} label={state}>{ds!.map((d) => <option key={d.code} value={d.code}>{d.name}</option>)}</optgroup>
            ))}
          </select>
        </Field>
        <div>
          <p className="label">{t('profile.location', 'Farm location')}</p>
          <div className="flex flex-wrap items-center gap-3">
            <button type="button" className="btn-quiet bg-white" onClick={locate} disabled={locating}>
              <Icon name="pin" size={18} /> {locating ? t('profile.locating', 'Finding you…') : loc ? t('profile.updateLocation', 'Update location') : t('profile.useLocation', 'Use my current location')}
            </button>
            {loc && <span className="text-sm text-pewter tabular-nums">{loc.lat.toFixed(3)}, {loc.lon.toFixed(3)}</span>}
          </div>
          {locError && <p className="mt-2 text-sm text-alert">{t('profile.locationError', 'We could not get your location. Check location permission and try again.')}</p>}
          <label className="mt-4 flex items-start gap-3 text-graphite">
            <input type="checkbox" className="mt-1 size-5 accent-forest" checked={share} onChange={(e) => setShare(e.target.checked)} />
            <span>{t('profile.shareExact', 'Show my exact location to others')}<span className="block text-sm text-pewter">{t('profile.shareExactHint', 'Off by default. Others only see your district.')}</span></span>
          </label>
        </div>
        <Field id="p-land" label={t('profile.land', 'Land size (acres, optional)')}>
          <input id="p-land" className="field max-w-48" type="number" inputMode="decimal" min={0} step="0.1" value={land} onChange={(e) => setLand(e.target.value)} />
        </Field>
        <fieldset>
          <legend className="label">{t('profile.crops', 'Crops you grow')}</legend>
          <div className="flex flex-wrap gap-2">
            {(crops.data ?? []).map((c) => <button key={c.code} type="button" className="chip bg-white" aria-pressed={myCrops.includes(c.code)} onClick={() => toggle(myCrops, setMyCrops, c.code)}>{c.name}</button>)}
          </div>
        </fieldset>
        {isExpert && (
          <fieldset>
            <legend className="label">{t('profile.expertise', 'Crops you advise on')}</legend>
            <div className="flex flex-wrap gap-2">
              {(crops.data ?? []).map((c) => <button key={c.code} type="button" className="chip bg-white" aria-pressed={expertise.includes(c.code)} onClick={() => toggle(expertise, setExpertise, c.code)}>{c.name}</button>)}
            </div>
          </fieldset>
        )}
      </section>
      {save.error ? <ErrorNote error={save.error} /> : null}
      {save.isSuccess && <p className="text-forest" role="status">{t('profile.saved', 'Saved.')}</p>}
      <button className="btn-primary px-10" disabled={save.isPending || !name.trim()}>{save.isPending ? t('profile.saving', 'Saving…') : t('profile.save', 'Save profile')}</button>
    </form>
  )
}

interface Application { id: string; role: string; status: string; decision_reason: string | null; created_at: string }

function Verification({ p }: { p: P }) {
  const { t, i18n } = useTranslation()
  const qc = useQueryClient()
  const labels = useCategoryLabels()
  const apps = useQuery({ queryKey: ['verifications'], queryFn: async () => (await api.get<{ items: Application[] }>('verifications/me')).items })
  const [role, setRole] = useState<'expert' | 'dealer'>('expert')
  const [open, setOpen] = useState(false)
  const [qualification, setQualification] = useState('')
  const [employer, setEmployer] = useState('')
  const [idProof, setIdProof] = useState('')
  const [shop, setShop] = useState('')
  const [licences, setLicences] = useState<Partial<Record<DealerCategory, string>>>({})
  const [docs, setDocs] = useState<File[]>([])
  useEffect(() => { if (p.roles.includes('expert')) setRole('dealer') }, [p.roles])

  const apply = useMutation({
    mutationFn: async () => {
      const ids = []
      for (const f of docs) ids.push((await upload(f, 'verification_document')).media_id)
      const evidence = role === 'expert'
        ? { qualification: qualification.trim() || undefined, employer: employer.trim() || undefined, identity_proof: idProof }
        : { shop_address: shop.trim(), licences: Object.entries(licences).filter(([, n]) => n?.trim()).map(([category, number]) => ({ category, number: number!.trim() })) }
      return api.post('verifications', { role, evidence, document_media_ids: ids }, { idempotencyKey: crypto.randomUUID() })
    },
    onSuccess: () => { setOpen(false); void qc.invalidateQueries({ queryKey: ['verifications'] }) },
  })
  const pendingApp = apps.data?.find((a) => a.status === 'pending')
  const valid = docs.length >= 1 && docs.length <= 3 && (role === 'expert'
    ? !!(qualification.trim() || employer.trim()) && !!idProof
    : !!shop.trim() && Object.values(licences).some((n) => n?.trim()))
  const statusText: Record<string, string> = {
    pending: t('profile.appPending', 'Under review'), approved: t('profile.appApproved', 'Approved'), rejected: t('profile.appRejected', 'Not approved'),
  }
  if (p.roles.includes('expert') && p.roles.includes('dealer')) return null

  return (
    <section className="card bg-bone">
      <h2 className="font-display text-xl">{t('profile.verifyTitle', 'Become a verified expert or dealer')}</h2>
      <p className="mt-2 text-sm text-graphite">{t('profile.verifyLead', 'Verified experts can mark answers as correct. Verified dealers appear with a licence badge.')}</p>
      {apps.data?.map((a) => (
        <p key={a.id} className="mt-3 text-sm">
          <Badge tone={a.status === 'approved' ? 'lime' : a.status === 'rejected' ? 'peach' : 'sky'}>{statusText[a.status] ?? a.status}</Badge>
          <span className="ml-2 text-graphite">{a.role} · {date(a.created_at, i18n.language)}</span>
          {a.decision_reason && <span className="mt-1 block text-pewter">{a.decision_reason}</span>}
        </p>
      ))}
      {!pendingApp && !open && <button className="btn-quiet mt-4 w-full bg-white" onClick={() => setOpen(true)}>{t('profile.apply', 'Apply for verification')}</button>}
      {open && (
        <form className="mt-4 space-y-4" onSubmit={(e) => { e.preventDefault(); if (valid) apply.mutate() }}>
          <Segmented label={t('profile.applyAs', 'Apply as')} value={role} onChange={setRole} options={[
            ...(!p.roles.includes('expert') ? [{ value: 'expert' as const, label: t('profile.expert', 'Expert') }] : []),
            ...(!p.roles.includes('dealer') ? [{ value: 'dealer' as const, label: t('profile.dealer', 'Dealer') }] : [])]} />
          {role === 'expert' ? (
            <>
              <Field id="v-qual" label={t('profile.qualification', 'Qualification (e.g. B.Sc. Agriculture)')}><input id="v-qual" className="field bg-white" value={qualification} onChange={(e) => setQualification(e.target.value)} /></Field>
              <Field id="v-emp" label={t('profile.employer', 'Employer (e.g. KVK, agriculture department)')}><input id="v-emp" className="field bg-white" value={employer} onChange={(e) => setEmployer(e.target.value)} /></Field>
              <Field id="v-id" label={t('profile.idProof', 'Identity document')}>
                <select id="v-id" className="field appearance-none bg-white" value={idProof} onChange={(e) => setIdProof(e.target.value)}>
                  <option value="">{t('profile.chooseId', 'Choose one')}</option>
                  <option value="aadhaar">Aadhaar</option><option value="voter_id">{t('profile.voterId', 'Voter ID')}</option>
                  <option value="pan">PAN</option><option value="employee_id">{t('profile.employeeId', 'Employee ID card')}</option>
                </select>
              </Field>
            </>
          ) : (
            <>
              <Field id="v-shop" label={t('profile.shopAddress', 'Shop address')}><input id="v-shop" className="field bg-white" value={shop} onChange={(e) => setShop(e.target.value)} /></Field>
              <fieldset className="space-y-2">
                <legend className="label">{t('profile.licences', 'Licence numbers (one per category you sell)')}</legend>
                {(Object.keys(labels) as DealerCategory[]).map((c) => (
                  <label key={c} className="flex items-center gap-3">
                    <span className="w-28 shrink-0 text-sm text-graphite">{labels[c]}</span>
                    <input className="field min-h-10 bg-white" value={licences[c] ?? ''} onChange={(e) => setLicences((l) => ({ ...l, [c]: e.target.value }))} />
                  </label>
                ))}
              </fieldset>
            </>
          )}
          <div>
            <label htmlFor="v-docs" className="label">{t('profile.documents', 'Documents (1 to 3 photos or PDFs)')}</label>
            <input id="v-docs" type="file" accept="image/*,application/pdf" multiple className="block w-full text-sm" onChange={(e) => setDocs([...(e.target.files ?? [])].slice(0, 3))} />
          </div>
          {apply.error ? <ErrorNote error={apply.error} /> : null}
          <div className="flex gap-2">
            <button className="btn-primary" disabled={!valid || apply.isPending}>{apply.isPending ? t('profile.sending', 'Sending…') : t('profile.submitApplication', 'Send application')}</button>
            <button type="button" className="btn-quiet bg-white" onClick={() => setOpen(false)}>{t('common.cancel', 'Cancel')}</button>
          </div>
        </form>
      )}
    </section>
  )
}

function DeleteAccount() {
  const { t } = useTranslation()
  const { logout } = useAuth()
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const [password, setPassword] = useState('')
  const del = useMutation({
    mutationFn: () => api.del('users/me', { password }),
    onSuccess: async () => { await logout().catch(() => undefined); navigate('/login', { replace: true }) },
  })
  return (
    <section className="card bg-white ring-1 ring-black/5">
      <h2 className="font-display text-xl">{t('profile.deleteTitle', 'Delete account')}</h2>
      <p className="mt-2 text-sm text-graphite">{t('profile.deleteLead', 'Your profile, posts, chats and photos will be removed. This cannot be undone.')}</p>
      {!open ? <button className="btn-link mt-3 text-alert" onClick={() => setOpen(true)}>{t('profile.deleteStart', 'Delete my account')}</button> : (
        <form className="mt-4 space-y-3" onSubmit={(e) => { e.preventDefault(); del.mutate() }}>
          <Notice tone="warn">{t('profile.deleteConfirm', 'Enter your password to confirm.')}</Notice>
          <label htmlFor="del-pw" className="sr-only">{t('auth.password', 'Password')}</label>
          <input id="del-pw" type="password" className="field" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
          {del.error ? <ErrorNote error={del.error} /> : null}
          <div className="flex gap-2">
            <button className="btn bg-alert text-white" disabled={!password || del.isPending}>{t('profile.deleteFinal', 'Delete permanently')}</button>
            <button type="button" className="btn-quiet" onClick={() => setOpen(false)}>{t('common.cancel', 'Cancel')}</button>
          </div>
        </form>
      )}
    </section>
  )
}
