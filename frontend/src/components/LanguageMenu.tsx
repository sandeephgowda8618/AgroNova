import { useTranslation } from 'react-i18next'
import { LANGUAGES, setLanguage, type Lang } from '@/i18n'
import { Icon } from './Icon'

export function LanguageMenu({ onChange }: { onChange?: (lang: Lang) => void }) {
  const { t, i18n } = useTranslation()
  return (
    <label className="relative inline-flex items-center">
      <span className="sr-only">{t('nav.language', 'Language')}</span>
      <Icon name="globe" size={18} className="pointer-events-none absolute left-3 text-graphite" />
      <select
        value={i18n.language}
        onChange={async (e) => {
          const lang = e.target.value as Lang
          await setLanguage(lang)
          onChange?.(lang)
        }}
        className="min-h-10 appearance-none rounded-full bg-ash py-1 pr-4 pl-9 text-sm font-medium text-charcoal"
      >
        {LANGUAGES.map((l) => <option key={l.code} value={l.code} lang={l.code}>{l.native}</option>)}
      </select>
    </label>
  )
}
