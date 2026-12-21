/**
 * HTTP client for the Kong gateway (AGN-DOC-06). AGN-DOC-20 §4.2: the access token lives only in memory; the
 * refresh token is an HttpOnly, Secure, SameSite=Strict cookie scoped to /api/v1/auth, so a 401 triggers one shared
 * cookie refresh and a single retry.
 */
export type Role = 'farmer' | 'expert' | 'dealer' | 'moderator' | 'admin'

export interface Session {
  accessToken: string
  userId: string
  roles: Role[]
  expiresAt: number
}

export interface ErrorDetail {
  field?: string
  reason?: string
  [k: string]: unknown
}

export class ApiError extends Error {
  readonly code: string
  readonly status: number
  readonly details: ErrorDetail[]
  readonly rule?: string
  readonly requestId?: string
  readonly retryAfter?: number

  constructor(code: string, message: string, status: number, details: ErrorDetail[] = [], rule?: string,
              requestId?: string, retryAfter?: number) {
    super(message)
    this.name = 'ApiError'
    this.code = code
    this.status = status
    this.details = details
    this.rule = rule
    this.requestId = requestId
    this.retryAfter = retryAfter
  }
}

export interface Page<T> {
  items: T[]
  next_cursor: string | null
}

interface TokenOut {
  access_token: string
  expires_in: number
  user_id: string
  roles: Role[]
}

type Listener = (s: Session | null) => void

let session: Session | null = null
let refreshing: Promise<Session | null> | null = null
const listeners = new Set<Listener>()

export function getSession(): Session | null {
  return session
}

export function onSession(fn: Listener): () => void {
  listeners.add(fn)
  return () => listeners.delete(fn)
}

export function setSession(s: Session | null): void {
  session = s
  listeners.forEach((fn) => fn(s))
}

export function sessionFromToken(t: TokenOut, now = Date.now()): Session {
  return { accessToken: t.access_token, userId: t.user_id, roles: t.roles, expiresAt: now + t.expires_in * 1000 }
}

export async function toApiError(res: Response): Promise<ApiError> {
  let body: { error?: { code?: string; message?: string; details?: ErrorDetail[]; rule?: string; request_id?: string } } = {}
  try {
    body = await res.json()
  } catch {
    /* non-JSON body (gateway, proxy) */
  }
  const e = body.error ?? {}
  const retry = res.headers.get('Retry-After')
  return new ApiError(e.code ?? (res.status >= 500 ? 'PLT_UNAVAILABLE' : 'PLT_ERROR'), e.message ?? res.statusText,
    res.status, e.details ?? [], e.rule, e.request_id, retry ? Number(retry) : undefined)
}

/** One refresh at a time; concurrent 401s wait for the same promise (refresh tokens are single-use, BR-IDN-003). */
export function refreshSession(): Promise<Session | null> {
  if (!refreshing) {
    refreshing = (async () => {
      try {
        const res = await fetch('/api/v1/auth/refresh', { method: 'POST', credentials: 'include' })
        if (!res.ok) {
          setSession(null)
          return null
        }
        const s = sessionFromToken(await res.json())
        setSession(s)
        return s
      } catch {
        return session
      } finally {
        refreshing = null
      }
    })()
  }
  return refreshing
}

export interface RequestOptions {
  method?: string
  body?: unknown
  query?: Record<string, string | number | boolean | undefined | null | string[]>
  idempotencyKey?: string
  signal?: AbortSignal
  auth?: boolean
  headers?: Record<string, string>
  raw?: boolean
}

export function buildUrl(path: string, query?: RequestOptions['query']): string {
  const url = new URL(path.startsWith('/') ? path : `/api/v1/${path}`, 'http://x')
  for (const [k, v] of Object.entries(query ?? {})) {
    if (v === undefined || v === null || v === '') continue
    if (Array.isArray(v)) v.forEach((item) => url.searchParams.append(k, item))
    else url.searchParams.set(k, String(v))
  }
  return url.pathname + url.search
}

export async function request<T>(path: string, opts: RequestOptions = {}): Promise<T> {
  const url = buildUrl(path, opts.query)
  const send = (s: Session | null) => {
    const headers: Record<string, string> = { Accept: 'application/json', ...opts.headers }
    if (opts.body !== undefined && !(opts.body instanceof Blob)) headers['Content-Type'] = 'application/json'
    if (opts.idempotencyKey) headers['Idempotency-Key'] = opts.idempotencyKey
    if (s && opts.auth !== false) headers.Authorization = `Bearer ${s.accessToken}`
    return fetch(url, {
      method: opts.method ?? (opts.body === undefined ? 'GET' : 'POST'),
      headers,
      credentials: 'include',
      signal: opts.signal,
      body: opts.body === undefined ? undefined : opts.body instanceof Blob ? opts.body : JSON.stringify(opts.body),
    })
  }
  let current = session
  if (current && opts.auth !== false && current.expiresAt - Date.now() < 30_000) current = await refreshSession()
  let res = await send(current)
  if (res.status === 401 && opts.auth !== false && current) {
    const renewed = await refreshSession()
    if (renewed) res = await send(renewed)
  }
  if (!res.ok) throw await toApiError(res)
  if (opts.raw) return res as unknown as T
  if (res.status === 204) return undefined as T
  const text = await res.text()
  return (text ? JSON.parse(text) : undefined) as T
}

export const api = {
  get: <T>(path: string, query?: RequestOptions['query'], signal?: AbortSignal) => request<T>(path, { query, signal }),
  post: <T>(path: string, body?: unknown, opts: Omit<RequestOptions, 'body' | 'method'> = {}) =>
    request<T>(path, { ...opts, method: 'POST', body: body ?? {} }),
  put: <T>(path: string, body?: unknown, opts: Omit<RequestOptions, 'body' | 'method'> = {}) =>
    request<T>(path, { ...opts, method: 'PUT', body: body ?? {} }),
  patch: <T>(path: string, body: unknown, opts: Omit<RequestOptions, 'body' | 'method'> = {}) =>
    request<T>(path, { ...opts, method: 'PATCH', body }),
  del: <T = void>(path: string, body?: unknown) => request<T>(path, { method: 'DELETE', body }),
}

export function newKey(): string {
  return crypto.randomUUID()
}
