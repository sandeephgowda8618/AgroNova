import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { api, getSession, onSession, refreshSession, sessionFromToken, setSession, type Role, type Session } from './api'

interface AuthValue {
  session: Session | null
  ready: boolean
  hasRole: (...roles: Role[]) => boolean
  login: (identifier: string, password: string) => Promise<void>
  register: (input: { mobile?: string; email?: string; password: string; display_name: string; language: string }) => Promise<void>
  logout: () => Promise<void>
}

const AuthContext = createContext<AuthValue | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, set] = useState<Session | null>(getSession())
  const [ready, setReady] = useState(false)

  useEffect(() => {
    const off = onSession(set)
    // Restore the session from the refresh cookie on load; the access token never touches storage.
    refreshSession().finally(() => setReady(true))
    return () => {
      off()
    }
  }, [])

  const value = useMemo<AuthValue>(() => ({
    session,
    ready,
    hasRole: (...roles) => !!session && (session.roles.includes('admin') || roles.some((r) => session.roles.includes(r))),
    login: async (identifier, password) => {
      const t = await api.post<Parameters<typeof sessionFromToken>[0]>('auth/login',
        { identifier, password, device_label: navigator.userAgent.slice(0, 80) }, { auth: false })
      setSession(sessionFromToken(t))
    },
    register: async (input) => {
      const body = Object.fromEntries(Object.entries(input).filter(([, v]) => v !== undefined && v !== ''))
      const t = await api.post<Parameters<typeof sessionFromToken>[0]>('auth/register', body, { auth: false })
      setSession(sessionFromToken(t))
    },
    logout: async () => {
      try {
        await api.post('auth/logout')
      } finally {
        setSession(null)
      }
    },
  }), [session, ready])

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthValue {
  const v = useContext(AuthContext)
  if (!v) throw new Error('useAuth outside AuthProvider')
  return v
}
