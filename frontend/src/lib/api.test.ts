import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api, ApiError, buildUrl, getSession, refreshSession, request, sessionFromToken, setSession, toApiError, type Role } from './api'

const json = (status: number, body: unknown, headers: Record<string, string> = {}) =>
  new Response(body === undefined ? null : JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json', ...headers } })
const token = (t: string, expiresIn = 900) => ({ access_token: t, expires_in: expiresIn, user_id: 'u1', roles: ['farmer'] as Role[] })

let fetchMock: ReturnType<typeof vi.fn>
beforeEach(() => {
  fetchMock = vi.fn()
  vi.stubGlobal('fetch', fetchMock)
  setSession(sessionFromToken(token('A')))
})
afterEach(() => {
  vi.unstubAllGlobals()
  setSession(null)
})

describe('buildUrl', () => {
  it('prefixes relative paths and drops empty query values', () => {
    expect(buildUrl('prices/latest', { crop: 'tomato', market: undefined, q: '', n: 0, f: false })).toBe('/api/v1/prices/latest?crop=tomato&n=0&f=false')
  })
  it('keeps absolute paths and repeats array params', () => {
    expect(buildUrl('/api/v1/x', { c: ['a', 'b'] })).toBe('/api/v1/x?c=a&c=b')
  })
})

describe('toApiError', () => {
  it('reads the AgnError envelope and Retry-After', async () => {
    const e = await toApiError(json(429, { error: { code: 'PLT_RATE_LIMITED', message: 'Slow down', details: [{ field: 'x' }], rule: 'R1', request_id: 'rq' } }, { 'Retry-After': '7' }))
    expect(e).toBeInstanceOf(ApiError)
    expect([e.code, e.message, e.status, e.rule, e.requestId, e.retryAfter, e.details]).toEqual(['PLT_RATE_LIMITED', 'Slow down', 429, 'R1', 'rq', 7, [{ field: 'x' }]])
  })
  it('maps a non-JSON 5xx to PLT_UNAVAILABLE and a 4xx to PLT_ERROR', async () => {
    expect((await toApiError(new Response('bad gateway', { status: 502 }))).code).toBe('PLT_UNAVAILABLE')
    expect((await toApiError(new Response('nope', { status: 404 }))).code).toBe('PLT_ERROR')
  })
})

describe('request', () => {
  it('sends the bearer token, JSON body and idempotency key', async () => {
    fetchMock.mockResolvedValue(json(201, { ok: 1 }))
    expect(await api.post('posts', { a: 1 }, { idempotencyKey: 'k1' })).toEqual({ ok: 1 })
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('/api/v1/posts')
    expect(init.method).toBe('POST')
    expect(init.body).toBe('{"a":1}')
    expect(init.headers).toMatchObject({ Authorization: 'Bearer A', 'Content-Type': 'application/json', 'Idempotency-Key': 'k1' })
  })
  it('returns undefined for 204 and for an empty body', async () => {
    fetchMock.mockResolvedValueOnce(new Response(null, { status: 204 })).mockResolvedValueOnce(new Response('', { status: 200 }))
    expect(await api.del('x')).toBeUndefined()
    expect(await api.get('y')).toBeUndefined()
  })
  it('omits Authorization when auth is false', async () => {
    fetchMock.mockResolvedValue(json(200, {}))
    await request('auth/login', { body: {}, auth: false })
    expect(fetchMock.mock.calls[0][1].headers.Authorization).toBeUndefined()
  })
  it('throws ApiError on failure', async () => {
    fetchMock.mockResolvedValue(json(422, { error: { code: 'PLT_VALIDATION_FAILED', message: 'bad' } }))
    await expect(api.get('x')).rejects.toMatchObject({ code: 'PLT_VALIDATION_FAILED', status: 422 })
  })
  it('refreshes once on 401 and retries with the new token', async () => {
    fetchMock.mockImplementation(async (url: string, init: RequestInit) => {
      if (url === '/api/v1/auth/refresh') return json(200, token('B'))
      return (init.headers as Record<string, string>).Authorization === 'Bearer A' ? json(401, {}) : json(200, { ok: true })
    })
    expect(await api.get('me')).toEqual({ ok: true })
    expect(getSession()?.accessToken).toBe('B')
    expect(fetchMock.mock.calls.filter(([u]) => u === '/api/v1/auth/refresh')).toHaveLength(1)
  })
  it('shares one refresh between concurrent 401s', async () => {
    fetchMock.mockImplementation(async (url: string, init: RequestInit) => {
      if (url === '/api/v1/auth/refresh') { await new Promise((r) => setTimeout(r, 5)); return json(200, token('B')) }
      return (init.headers as Record<string, string>).Authorization === 'Bearer A' ? json(401, {}) : json(200, { url })
    })
    const out = await Promise.all([api.get('a'), api.get('b'), api.get('c')])
    expect(out).toHaveLength(3)
    expect(fetchMock.mock.calls.filter(([u]) => u === '/api/v1/auth/refresh')).toHaveLength(1)
  })
  it('refreshes pre-emptively when the token is about to expire', async () => {
    setSession(sessionFromToken(token('A', 10)))
    fetchMock.mockImplementation(async (url: string) => (url === '/api/v1/auth/refresh' ? json(200, token('B')) : json(200, {})))
    await api.get('x')
    expect(fetchMock.mock.calls[0][0]).toBe('/api/v1/auth/refresh')
    expect(fetchMock.mock.calls[1][1].headers.Authorization).toBe('Bearer B')
  })
  it('signs out when the refresh is rejected', async () => {
    fetchMock.mockImplementation(async (url: string) => (url === '/api/v1/auth/refresh' ? json(401, {}) : json(401, { error: { code: 'IDN_TOKEN_EXPIRED' } })))
    await expect(api.get('x')).rejects.toMatchObject({ status: 401 })
    expect(getSession()).toBeNull()
  })
  it('keeps the session when the refresh fails on the network', async () => {
    fetchMock.mockRejectedValue(new TypeError('offline'))
    expect(await refreshSession()).toMatchObject({ accessToken: 'A' })
  })
  it('returns the raw response when asked', async () => {
    fetchMock.mockResolvedValue(json(200, { a: 1 }))
    const res = await request<Response>('x', { raw: true })
    expect(res).toBeInstanceOf(Response)
  })
})
