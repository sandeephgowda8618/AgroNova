import { useTranslation } from 'react-i18next'
import { usePerson } from '@/lib/queries'

const tones = ['bg-sage', 'bg-peach', 'bg-sky', 'bg-moss', 'bg-bone']

export function Avatar({ name, id, size = 36 }: { name?: string; id?: string | null; size?: number }) {
  const tone = tones[[...(id ?? name ?? 'x')].reduce((a, c) => a + c.charCodeAt(0), 0) % tones.length]
  const initial = (name ?? '?').trim().charAt(0).toUpperCase() || '?'
  return (
    <span className={`grid shrink-0 place-items-center rounded-full font-semibold text-forest ${tone}`} style={{ width: size, height: size, fontSize: size * 0.42 }} aria-hidden>
      {initial}
    </span>
  )
}

export function PersonName({ id, withAvatar = false }: { id: string | null; withAvatar?: boolean }) {
  const { t } = useTranslation()
  const p = usePerson(id)
  const name = id === null ? t('community.deletedUser', 'Deleted user') : p.data?.display_name ?? t('community.member', 'Member')
  return (
    <span className="inline-flex items-center gap-2">
      {withAvatar && <Avatar name={name} id={id} size={28} />}
      <span className="font-medium text-charcoal">{name}</span>
      {p.data?.district_name && <span className="text-pewter">· {p.data.district_name}</span>}
    </span>
  )
}
