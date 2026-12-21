import { useQuery, useQueryClient } from '@tanstack/react-query'
import clsx from 'clsx'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, NavLink, Outlet, useNavigate } from 'react-router'
import { isLang, setLanguage, type Lang } from '@/i18n'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { ChatProvider } from '@/lib/chat'
import { useProfile } from '@/lib/queries'
import { Icon, type IconName } from './Icon'
import { LanguageMenu } from './LanguageMenu'
import { Logo } from './Logo'

interface NavItem { to: string; icon: IconName; label: string; end?: boolean }

export function Layout() {
  const { t, i18n } = useTranslation()
  const { hasRole, logout, session } = useAuth()
  const profile = useProfile()
  // NFR-PLT-USE-001: the language saved in the profile follows the farmer to every device. It is applied once per
  // session; a change made with the menu afterwards is saved back to the profile, from either menu.
  const applied = useRef(false)
  useEffect(() => {
    const lang = profile.data?.language?.toLowerCase()
    if (applied.current || !lang) return
    applied.current = true
    if (isLang(lang) && lang !== i18n.language) void setLanguage(lang)
  }, [profile.data?.language, i18n.language])
  const saveLanguage = (lang: Lang) => session && api.patch('profiles/me', { language: lang })
    .then(() => qc.invalidateQueries({ queryKey: ['profile'] })).catch(() => undefined)
  const navigate = useNavigate()
  const qc = useQueryClient()
  const [menu, setMenu] = useState(false)
  const unread = useQuery({
    queryKey: ['notifications', 'unread'],
    queryFn: () => api.get<{ unread_count: number }>('notifications/unread-count'),
    refetchInterval: 60_000,
    enabled: !!session,
  })
  const count = unread.data?.unread_count ?? 0

  const main: NavItem[] = [
    { to: '/', icon: 'home', label: t('nav.home', 'Home'), end: true },
    { to: '/assistant', icon: 'mic', label: t('nav.assistant', 'Ask') },
    { to: '/diagnose', icon: 'leaf', label: t('nav.diagnose', 'Diagnose') },
    { to: '/prices', icon: 'chart', label: t('nav.prices', 'Prices') },
    { to: '/community', icon: 'people', label: t('nav.community', 'Community') },
  ]
  const more: NavItem[] = [
    { to: '/dealers', icon: 'store', label: t('nav.dealers', 'Dealers') },
    { to: '/chats', icon: 'chat', label: t('nav.chats', 'Chats') },
    { to: '/profile', icon: 'user', label: t('nav.profile', 'Profile') },
    ...(hasRole('admin', 'moderator', 'expert') ? [{ to: '/admin', icon: 'shield' as IconName, label: t('nav.admin', 'Admin') }] : []),
  ]

  return (
    <ChatProvider>
    <div className="flex min-h-dvh flex-col">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded-full focus:bg-forest focus:px-4 focus:py-2 focus:text-white">
        {t('nav.skip', 'Skip to content')}
      </a>
      <header className="sticky top-0 z-30 border-b border-black/5 bg-white/85 backdrop-blur-xl">
        <div className="page flex h-16 items-center gap-4">
          <Link to="/" aria-label={t('nav.homeLink', 'AgroNova home')}><Logo /></Link>
          <nav aria-label={t('nav.main', 'Main')} className="ml-6 hidden items-center gap-1 lg:flex">
            {[...main.slice(1), more[0], more[1]].map((item) => (
              <NavLink key={item.to} to={item.to} className={({ isActive }) => clsx(
                'rounded-[110px] px-4 py-2 text-[0.95rem] font-medium transition-colors',
                isActive ? 'bg-forest text-white' : 'text-graphite hover:bg-ash')}>
                {item.label}
              </NavLink>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-2">
            <div className="hidden sm:block"><LanguageMenu onChange={saveLanguage} /></div>
            <Link to="/chats" className="grid size-10 place-items-center rounded-full text-graphite hover:bg-ash lg:hidden" aria-label={t('nav.chats', 'Chats')}>
              <Icon name="chat" />
            </Link>
            <Link to="/notifications" className="relative grid size-10 place-items-center rounded-full text-graphite hover:bg-ash"
              aria-label={count ? t('nav.notificationsCount', 'Notifications, {{count}} unread', { count }) : t('nav.notifications', 'Notifications')}>
              <Icon name="bell" />
              {count > 0 && (
                <span className="absolute top-1 right-1 grid min-w-[18px] place-items-center rounded-full bg-lime px-1 text-[11px] font-bold text-forest" aria-hidden>
                  {count > 99 ? '99+' : count}
                </span>
              )}
            </Link>
            <div className="relative">
              <button className="grid size-10 place-items-center rounded-full bg-sage text-forest" aria-expanded={menu}
                aria-haspopup="menu" aria-label={t('nav.account', 'Account')} onClick={() => setMenu((m) => !m)}>
                <Icon name="user" size={20} />
              </button>
              {menu && (
                <div role="menu" className="absolute right-0 mt-2 w-64 rounded-card border border-black/10 bg-white p-2"
                  onKeyDown={(e) => e.key === 'Escape' && setMenu(false)}>
                  <div className="px-3 py-2 sm:hidden"><LanguageMenu onChange={saveLanguage} /></div>
                  {more.map((item) => (
                    <Link key={item.to} role="menuitem" to={item.to} onClick={() => setMenu(false)}
                      className="flex items-center gap-3 rounded-2xl px-3 py-3 text-graphite hover:bg-ash">
                      <Icon name={item.icon} size={20} /> {item.label}
                    </Link>
                  ))}
                  <button role="menuitem" className="flex w-full items-center gap-3 rounded-2xl px-3 py-3 text-graphite hover:bg-ash"
                    onClick={async () => { setMenu(false); await logout(); qc.clear(); navigate('/login') }}>
                    <Icon name="logout" size={20} /> {t('nav.signOut', 'Sign out')}
                  </button>
                </div>
              )}
            </div>
          </div>
        </div>
      </header>

      <main id="main" className="flex-1 pb-28 lg:pb-16">
        <Outlet />
      </main>

      <nav aria-label={t('nav.tabs', 'Sections')}
        className="fixed inset-x-0 bottom-0 z-30 border-t border-black/5 bg-white/92 pb-[env(safe-area-inset-bottom)] backdrop-blur-xl lg:hidden">
        <ul className="mx-auto grid max-w-lg grid-cols-5">
          {main.map((item) => (
            <li key={item.to}>
              <NavLink to={item.to} end={item.end} className={({ isActive }) => clsx(
                'flex min-h-16 flex-col items-center justify-center gap-1 text-[11px] font-medium',
                isActive ? 'text-forest' : 'text-pewter')}>
                {({ isActive }) => (
                  <>
                    <span className={clsx('grid h-8 w-14 place-items-center rounded-full transition-colors', isActive && 'bg-lime')}>
                      <Icon name={item.icon} size={21} />
                    </span>
                    <span className="max-w-full truncate px-1">{item.label}</span>
                  </>
                )}
              </NavLink>
            </li>
          ))}
        </ul>
      </nav>
    </div>
    </ChatProvider>
  )
}
