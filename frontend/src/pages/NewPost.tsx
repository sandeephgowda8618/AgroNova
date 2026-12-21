import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate, useSearchParams } from 'react-router'
import { Icon } from '@/components/Icon'
import { ErrorNote, Field, PageHeader } from '@/components/ui'
import { api } from '@/lib/api'
import { upload } from '@/lib/media'
import { useCrops, useProfile } from '@/lib/queries'

const MAX_PHOTOS = 4

export default function NewPost() {
  const { t, i18n } = useTranslation()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const [params] = useSearchParams()
  const crops = useCrops()
  const profile = useProfile()
  const fromDiagnosis = params.get('diagnosis')
  const [title, setTitle] = useState('')
  const [body, setBody] = useState(fromDiagnosis ? t('community.fromDiagnosis', 'The crop doctor was not sure about my leaf. What could this be?') + '\n\n' : '')
  const [selected, setSelected] = useState<string[]>(params.get('crop') ? [params.get('crop')!] : [])
  const [photos, setPhotos] = useState<{ file: File; url: string }[]>([])
  const [uploading, setUploading] = useState(false)

  const create = useMutation({
    mutationFn: async () => {
      setUploading(true)
      try {
        const ids = []
        for (const p of photos) ids.push((await upload(p.file, 'community_image')).media_id)
        return await api.post<{ post_id: string }>('posts', {
          title: title.trim(), body: body.trim(), language: i18n.language, crop_codes: selected,
          ...(profile.data?.district_code ? { district_code: profile.data.district_code } : {}), image_media_ids: ids,
        })
      } finally {
        setUploading(false)
      }
    },
    onSuccess: (p) => { void qc.invalidateQueries({ queryKey: ['posts'] }); navigate(`/community/${p.post_id}`, { replace: true }) },
  })

  function submit(e: FormEvent) {
    e.preventDefault()
    if (title.trim().length >= 5 && body.trim()) create.mutate()
  }

  return (
    <>
      <PageHeader back="/community" eyebrow={t('community.eyebrow', 'Community')} title={t('community.newTitle', 'Ask the community')}
        lead={t('community.newLead', 'Describe what you see, when it started and what you have tried. Photos help experts answer.')} />
      <form onSubmit={submit} className="page max-w-3xl space-y-6">
        <Field id="post-title" label={t('community.titleLabel', 'Your question in one line')}>
          <input id="post-title" className="field" maxLength={400} required value={title} onChange={(e) => setTitle(e.target.value)} />
        </Field>
        <Field id="post-body" label={t('community.bodyLabel', 'Details')}>
          <textarea id="post-body" rows={7} maxLength={20000} required value={body} onChange={(e) => setBody(e.target.value)}
            className="w-full rounded-[24px] border border-[#d6d6d6] bg-white px-5 py-4 focus:border-forest focus:outline-none" />
        </Field>
        <fieldset>
          <legend className="label">{t('community.cropsLabel', 'Crops')}</legend>
          <div className="flex flex-wrap gap-2">
            {(crops.data ?? []).map((c) => (
              <button key={c.code} type="button" className="chip" aria-pressed={selected.includes(c.code)}
                onClick={() => setSelected((s) => (s.includes(c.code) ? s.filter((x) => x !== c.code) : [...s, c.code].slice(0, 20)))}>{c.name}</button>
            ))}
          </div>
        </fieldset>
        <fieldset>
          <legend className="label">{t('community.photos', 'Photos (up to {{n}})', { n: MAX_PHOTOS })}</legend>
          <div className="flex flex-wrap gap-3">
            {photos.map((p, i) => (
              <div key={p.url} className="relative">
                <img src={p.url} alt="" className="size-24 rounded-2xl object-cover" />
                <button type="button" className="absolute -top-2 -right-2 grid size-7 place-items-center rounded-full bg-charcoal text-white"
                  aria-label={t('community.removePhoto', 'Remove photo')} onClick={() => setPhotos((ps) => ps.filter((_, j) => j !== i))}><Icon name="x" size={14} /></button>
              </div>
            ))}
            {photos.length < MAX_PHOTOS && (
              <label className="grid size-24 cursor-pointer place-items-center rounded-2xl border-2 border-dashed border-[#cfcfcf] text-pewter hover:border-forest hover:text-forest">
                <Icon name="image" />
                <span className="sr-only">{t('community.addPhoto', 'Add photo')}</span>
                <input type="file" accept="image/*" className="sr-only" multiple onChange={(e) => {
                  const files = [...(e.target.files ?? [])].slice(0, MAX_PHOTOS - photos.length)
                  setPhotos((ps) => [...ps, ...files.map((file) => ({ file, url: URL.createObjectURL(file) }))])
                  e.target.value = ''
                }} />
              </label>
            )}
          </div>
        </fieldset>
        {create.error ? <ErrorNote error={create.error} /> : null}
        <button className="btn-primary px-8" disabled={create.isPending || title.trim().length < 5 || !body.trim()}>
          {uploading ? t('community.uploading', 'Uploading photos…') : create.isPending ? t('community.posting', 'Posting…') : t('community.post', 'Post question')}
        </button>
      </form>
    </>
  )
}
