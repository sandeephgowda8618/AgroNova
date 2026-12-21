import { useQuery } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate } from 'react-router'
import { Icon } from '@/components/Icon'
import { LeafScanIllustration } from '@/components/Illustrations'
import { Badge, ErrorNote, Notice, PageHeader } from '@/components/ui'
import { api, ApiError, type Page } from '@/lib/api'
import { DIAGNOSE_CROPS, humanClass, retakeTip, statusLabel } from '@/lib/diagnosis'
import { relative } from '@/lib/format'
import { upload } from '@/lib/media'
import { useCropName } from '@/lib/queries'
import type { Diagnosis } from '@/lib/types'

export default function Diagnose() {
  const { t, i18n } = useTranslation()
  const navigate = useNavigate()
  const cropName = useCropName()
  const fileRef = useRef<HTMLInputElement>(null)
  const [crop, setCrop] = useState<string | null>(null)
  const [preview, setPreview] = useState<string | null>(null)
  const [stage, setStage] = useState<'idle' | 'uploading' | 'analysing'>('idle')
  const [progress, setProgress] = useState(0)
  const [error, setError] = useState<unknown>(null)
  const [retake, setRetake] = useState<string | null>(null)
  const history = useQuery({ queryKey: ['diagnoses'], queryFn: () => api.get<Page<Diagnosis>>('diagnoses', { limit: 10 }) })

  async function onFile(file: File | undefined) {
    if (!file) return
    setError(null)
    setRetake(null)
    setPreview(URL.createObjectURL(file))
    try {
      setStage('uploading')
      const media = await upload(file, 'diagnosis_image', setProgress)
      setStage('analysing')
      const res = await api.post<Diagnosis & { status: string }>(`diagnoses?language=${i18n.language}`,
        { media_id: media.media_id, ...(crop ? { crop_hint: crop } : {}) })
      navigate(`/diagnose/${res.diagnosis_id}`, { state: res.status === 'queued' ? undefined : res })
    } catch (err) {
      setStage('idle')
      const d = err instanceof ApiError ? err.details[0] : undefined
      if (err instanceof ApiError && err.code === 'DIS_UNSUPPORTED_IMAGE') {
        setRetake(t('diagnose.unsupportedFormat', 'Use a JPEG or PNG photo up to 10 MB.'))
      } else if (err instanceof ApiError && ['DIS_POOR_QUALITY', 'DIS_NOT_A_LEAF'].includes(err.code)) {
        setRetake(retakeTip(String(d?.reason ?? ''), t) ?? t('diagnose.retakeGeneric', 'Please take the photo again, closer and in good light.'))
      } else {
        setError(err)
      }
    } finally {
      if (fileRef.current) fileRef.current.value = ''
    }
  }

  const busy = stage !== 'idle'
  return (
    <>
      <PageHeader eyebrow={t('diagnose.eyebrow', 'Crop doctor')} title={t('diagnose.title', 'Check a sick leaf')}
        lead={t('diagnose.lead', 'Photograph one affected leaf. You will get the most likely cause and advice from trusted sources.')} />
      <div className="page grid gap-6 lg:grid-cols-[1.3fr_1fr]">
        <section className="card flex flex-col items-center bg-peach text-center lg:rounded-hero lg:p-12">
          {preview ? (
            <img src={preview} alt={t('diagnose.previewAlt', 'Your leaf photo')} className="aspect-square w-full max-w-sm rounded-card object-cover" />
          ) : (
            <LeafScanIllustration className="w-56 sm:w-64" />
          )}
          {busy ? (
            <div className="mt-8 w-full max-w-sm" role="status">
              <p className="font-medium">{stage === 'uploading' ? t('diagnose.uploading', 'Uploading photo…') : t('diagnose.analysing', 'Looking at your leaf…')}</p>
              <div className="mt-3 h-2 overflow-hidden rounded-full bg-white">
                <div className="h-full rounded-full bg-forest transition-[width] duration-300" style={{ width: `${stage === 'uploading' ? progress * 80 : 92}%` }} />
              </div>
            </div>
          ) : (
            <>
              <input ref={fileRef} type="file" accept="image/*" capture="environment" className="sr-only" id="leaf-photo"
                onChange={(e) => void onFile(e.target.files?.[0])} />
              <label htmlFor="leaf-photo" className="btn-primary mt-8 cursor-pointer px-8 text-lg">
                <Icon name="camera" /> {preview ? t('diagnose.another', 'Take another photo') : t('diagnose.take', 'Take or choose a photo')}
              </label>
            </>
          )}
          <fieldset className="mt-8 w-full max-w-md" disabled={busy}>
            <legend className="mb-3 text-sm font-medium text-graphite">{t('diagnose.whichCrop', 'Which crop is it? (optional)')}</legend>
            <div className="flex flex-wrap justify-center gap-2">
              {DIAGNOSE_CROPS.map((c) => (
                <button key={c} type="button" className="chip bg-white" aria-pressed={crop === c} onClick={() => setCrop(crop === c ? null : c)}>
                  {cropName(c)}
                </button>
              ))}
            </div>
          </fieldset>
          <div className="mt-6 w-full max-w-md text-left">
            {retake && <Notice tone="warn"><strong className="block">{t('diagnose.retakeTitle', 'Let\'s try that photo again')}</strong>{retake}</Notice>}
            {error ? <ErrorNote error={error} /> : null}
          </div>
        </section>

        <aside className="space-y-6">
          <div className="card bg-mist">
            <h2 className="font-display text-2xl">{t('diagnose.tipsTitle', 'For a good result')}</h2>
            <ul className="mt-4 space-y-3 text-graphite">
              {[t('diagnose.tip1', 'One leaf, filling most of the photo'), t('diagnose.tip2', 'Daylight or open shade, no flash'),
                t('diagnose.tip3', 'Show the spots or damage clearly'), t('diagnose.tip4', 'Hold steady until the photo is sharp')].map((tip) => (
                <li key={tip} className="flex gap-3"><Icon name="check" className="mt-0.5 shrink-0 text-forest" /> {tip}</li>
              ))}
            </ul>
          </div>
          <div>
            <h2 className="eyebrow mb-3">{t('diagnose.recent', 'Recent checks')}</h2>
            {history.data?.items.length ? (
              <ul className="divide-y divide-black/5 rounded-card bg-white">
                {history.data.items.map((d) => (
                  <li key={d.diagnosis_id}>
                    <Link to={`/diagnose/${d.diagnosis_id}`} className="flex items-center justify-between gap-3 py-4">
                      <span>
                        <span className="block font-medium">{d.top_class ? humanClass(d.top_class) : statusLabel(d.status, t)}</span>
                        <span className="text-sm text-pewter">{relative(d.created_at, i18n.language)}</span>
                      </span>
                      <Badge tone={d.status === 'healthy' ? 'sage' : d.status === 'diagnosed' ? 'peach' : 'ash'}>{statusLabel(d.status, t)}</Badge>
                    </Link>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-pewter">{t('diagnose.noHistory', 'Your checks will appear here.')}</p>
            )}
          </div>
        </aside>
      </div>
    </>
  )
}
