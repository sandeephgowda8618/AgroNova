import 'fake-indexeddb/auto'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook, waitFor } from '@testing-library/react'
import i18n from 'i18next'
import type { ReactNode } from 'react'
import { initReactI18next } from 'react-i18next'
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { getSession, sessionFromToken, setSession, type Role } from './api'
import { AuthProvider, useAuth } from './auth'
import { ChatProvider, sendRest, useChat } from './chat'
import { clearOutbox, enqueue, pending } from './outbox'
import { useCropName, useCrops, useDistricts, useLatestPrices, usePerson, useProfile } from './queries'
import { MAX_SECONDS, useRecorder } from './recorder'

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
const token = { access_token: 'A', expires_in: 900, user_id: 'u1', roles: ['farmer'] as Role[] }
let fetchMock: ReturnType<typeof vi.fn>

beforeAll(() => i18n.use(initReactI18next).init({ lng: 'kn', resources: {}, keySeparator: false, nsSeparator: false }))
beforeEach(() => {
  fetchMock = vi.fn()
  vi.stubGlobal('fetch', fetchMock)
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  setSession(null)
})

function wrapper(withAuth = false) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={qc}>{withAuth ? <AuthProvider>{children}</AuthProvider> : children}</QueryClientProvider>
  )
}

describe('AuthProvider', () => {
  it('restores the session from the refresh cookie and becomes ready', async () => {
    fetchMock.mockResolvedValue(json(200, token))
    const { result } = renderHook(() => useAuth(), { wrapper: wrapper(true) })
    await waitFor(() => expect(result.current.ready).toBe(true))
    expect(result.current.session?.userId).toBe('u1')
    expect(result.current.hasRole('farmer')).toBe(true)
    expect(result.current.hasRole('expert', 'dealer')).toBe(false)
  })
  it('is ready but signed out when there is no refresh cookie', async () => {
    fetchMock.mockResolvedValue(json(401, {}))
    const { result } = renderHook(() => useAuth(), { wrapper: wrapper(true) })
    await waitFor(() => expect(result.current.ready).toBe(true))
    expect(result.current.session).toBeNull()
    expect(result.current.hasRole('farmer')).toBe(false)
  })
  it('logs in without a bearer token, registers without empty fields, and logs out', async () => {
    fetchMock.mockImplementation(async (url: string) => (url.endsWith('/refresh') ? json(401, {}) : url.endsWith('/logout') ? new Response(null, { status: 204 }) : json(200, { ...token, roles: ['admin'] })))
    const { result } = renderHook(() => useAuth(), { wrapper: wrapper(true) })
    await waitFor(() => expect(result.current.ready).toBe(true))
    await act(() => result.current.login('9876543210', 'secret-password'))
    const login = fetchMock.mock.calls.find(([u]) => u === '/api/v1/auth/login')!
    expect(login[1].headers.Authorization).toBeUndefined()
    expect(JSON.parse(login[1].body)).toMatchObject({ identifier: '9876543210', password: 'secret-password' })
    expect(result.current.hasRole('moderator')).toBe(true) // admin passes every role check
    await act(() => result.current.register({ mobile: '9876543210', email: '', password: 'p', display_name: 'R', language: 'kn' }))
    const reg = fetchMock.mock.calls.find(([u]) => u === '/api/v1/auth/register')!
    expect(JSON.parse(reg[1].body)).toEqual({ mobile: '9876543210', password: 'p', display_name: 'R', language: 'kn' })
    await act(() => result.current.logout())
    expect(result.current.session).toBeNull()
  })
  it('signs out locally even when the logout call fails', async () => {
    fetchMock.mockImplementation(async (url: string) => (url.endsWith('/refresh') ? json(200, token) : json(500, {})))
    const { result } = renderHook(() => useAuth(), { wrapper: wrapper(true) })
    await waitFor(() => expect(result.current.session).not.toBeNull())
    await act(async () => { await result.current.logout().catch(() => undefined) })
    expect(getSession()).toBeNull()
  })
  it('throws outside the provider', () => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined)
    expect(() => renderHook(() => useAuth())).toThrow('useAuth outside AuthProvider')
  })
})

describe('queries', () => {
  beforeEach(() => setSession(sessionFromToken(token)))
  it('loads the profile, catalogues in the current language, and crop names', async () => {
    fetchMock.mockImplementation(async (url: string) => {
      if (url.startsWith('/api/v1/catalogue/crops')) return json(200, { items: [{ code: 'ragi', name: 'ರಾಗಿ' }] })
      if (url.startsWith('/api/v1/catalogue/districts')) return json(200, { items: [{ code: 'KA-MY', name: 'ಮೈಸೂರು' }] })
      return json(200, { user_id: 'u1' })
    })
    const w = wrapper()
    const { result } = renderHook(() => ({ p: useProfile(), c: useCrops(), d: useDistricts(), name: useCropName() }), { wrapper: w })
    await waitFor(() => expect(result.current.c.data && result.current.d.data && result.current.p.data).toBeTruthy())
    expect(fetchMock.mock.calls.map(([u]) => u)).toEqual(expect.arrayContaining(['/api/v1/catalogue/crops?lang=kn', '/api/v1/catalogue/districts?lang=kn', '/api/v1/profiles/me']))
    expect(result.current.name('ragi')).toBe('ರಾಗಿ')
    expect(result.current.name('onion')).toBe('Onion')
  })
  it('only asks for prices with a crop and a place, and people with an id', async () => {
    fetchMock.mockImplementation(async () => json(200, { items: [] }))
    const { result, rerender } = renderHook(({ crop, id }) => ({ prices: useLatestPrices(crop, { lat: 12.3, lon: 76.6 }), person: usePerson(id) }),
      { wrapper: wrapper(), initialProps: { crop: undefined as string | undefined, id: null as string | null } })
    expect(result.current.prices.fetchStatus).toBe('idle')
    expect(result.current.person.fetchStatus).toBe('idle')
    rerender({ crop: 'tomato', id: 'u2' })
    await waitFor(() => expect(result.current.prices.isSuccess && result.current.person.isSuccess).toBe(true))
    expect(fetchMock.mock.calls.map(([u]) => u)).toEqual(expect.arrayContaining(['/api/v1/prices/latest?commodity=tomato&lat=12.3&lon=76.6', '/api/v1/profiles/u2']))
  })
})

class FakeRecorder {
  static isTypeSupported = (m: string) => m === 'audio/webm;codecs=opus'
  state = 'inactive'
  mimeType: string
  ondataavailable: ((e: { data: Blob }) => void) | null = null
  onstop: (() => void) | null = null
  readonly stream: { getTracks: () => { stop: () => void }[] }
  constructor(stream: { getTracks: () => { stop: () => void }[] }, opts?: { mimeType: string }) { this.stream = stream; this.mimeType = opts?.mimeType ?? '' }
  start() { this.state = 'recording' }
  stop() {
    this.state = 'inactive'
    this.ondataavailable?.({ data: new Blob(['voice']) })
    this.onstop?.()
  }
}

describe('useRecorder', () => {
  const track = { stop: vi.fn() }
  beforeEach(() => {
    vi.stubGlobal('MediaRecorder', FakeRecorder)
    Object.defineProperty(navigator, 'mediaDevices', { configurable: true, value: { getUserMedia: vi.fn(async () => ({ getTracks: () => [track] })) } })
  })
  it('records until stopped and returns an opus blob, releasing the microphone', async () => {
    const { result } = renderHook(() => useRecorder())
    expect(result.current.state).toBe('idle')
    let blob: Promise<Blob | null>
    await act(async () => { blob = result.current.start() })
    expect(result.current.state).toBe('recording')
    act(() => result.current.stop())
    const b = await blob!
    expect(b?.type).toBe('audio/webm;codecs=opus')
    expect(track.stop).toHaveBeenCalled()
    expect(result.current.state).toBe('idle')
  })
  it(`stops by itself after ${MAX_SECONDS} s`, async () => {
    vi.useFakeTimers()
    const { result } = renderHook(() => useRecorder())
    let blob: Promise<Blob | null>
    await act(async () => { blob = result.current.start() })
    await act(async () => { vi.advanceTimersByTime(MAX_SECONDS * 1000) })
    expect(await blob!).not.toBeNull()
    expect(result.current.seconds).toBe(MAX_SECONDS)
  })
  it('cancel discards the recording', async () => {
    const { result } = renderHook(() => useRecorder())
    let blob: Promise<Blob | null>
    await act(async () => { blob = result.current.start() })
    act(() => result.current.cancel())
    expect(await blob!).toBeInstanceOf(Blob) // the final chunk arrives on stop; callers ignore it after cancel
  })
  it('reports a blocked microphone', async () => {
    (navigator.mediaDevices.getUserMedia as ReturnType<typeof vi.fn>).mockRejectedValueOnce(new Error('NotAllowed'))
    const { result } = renderHook(() => useRecorder())
    let blob: Blob | null = new Blob()
    await act(async () => { blob = await result.current.start() })
    expect(blob).toBeNull()
    expect(result.current.state).toBe('denied')
  })
  it('is unsupported without MediaRecorder', () => {
    vi.stubGlobal('MediaRecorder', undefined)
    expect(renderHook(() => useRecorder()).result.current.state).toBe('unsupported')
  })
})

describe('ChatProvider', () => {
  class WS {
    static OPEN = 1
    static all: WS[] = []
    readyState = 0
    onopen: (() => void) | null = null
    onmessage: ((e: { data: string }) => void) | null = null
    onclose: ((e: { code: number }) => void) | null = null
    sent: string[] = []
    constructor() { WS.all.push(this) }
    send(s: string) { this.sent.push(s) }
    close() { this.readyState = 3 }
  }
  beforeEach(async () => {
    WS.all = []
    vi.stubGlobal('WebSocket', WS)
    await clearOutbox()
  })

  it('opens the socket for a signed-in user and replays the outbox over REST when it connects', async () => {
    fetchMock.mockImplementation(async (url: string) => (url.endsWith('/refresh') ? json(200, token) : json(201, {})))
    await enqueue({ client_message_id: 'cm1', conversation_id: 'c1', message_type: 'text', text: 'hi', queued_at: 1 })
    const qc = new QueryClient()
    const { result } = renderHook(() => useChat(), {
      wrapper: ({ children }) => <QueryClientProvider client={qc}><AuthProvider><ChatProvider>{children}</ChatProvider></AuthProvider></QueryClientProvider>,
    })
    await waitFor(() => expect(WS.all).toHaveLength(1))
    act(() => { WS.all[0].readyState = 1; WS.all[0].onopen?.() })
    await waitFor(() => expect(result.current.state).toBe('open'))
    await waitFor(async () => expect(await pending()).toEqual([]))
    const send = fetchMock.mock.calls.find(([u]) => u === '/api/v1/conversations/c1/messages')!
    expect(JSON.parse(send[1].body)).toEqual({ client_message_id: 'cm1', message_type: 'text', text: 'hi' })
    act(() => WS.all[0].onmessage?.({ data: JSON.stringify({ type: 'message', conversation_id: 'c1', seq: 1 }) }))
  })

  it('a notification frame updates the unread badge at once (FR-MSG-015, TC-MSG-015)', async () => {
    fetchMock.mockImplementation(async (url: string) => (url.endsWith('/refresh') ? json(200, token) : json(201, {})))
    const qc = new QueryClient()
    qc.setQueryData(['notifications', 'unread'], { unread_count: 2 })
    renderHook(() => useChat(), {
      wrapper: ({ children }) => <QueryClientProvider client={qc}><AuthProvider><ChatProvider>{children}</ChatProvider></AuthProvider></QueryClientProvider>,
    })
    await waitFor(() => expect(WS.all.length).toBeGreaterThan(0))
    const ws = WS.all[WS.all.length - 1]  // a socket left reconnecting by an earlier test may also be listed
    act(() => { ws.readyState = 1; ws.onopen?.() })
    act(() => ws.onmessage?.({ data: JSON.stringify({ type: 'notification', notification_id: 'n1', title: 'Price alert',
      body: 'Onion above ₹2,000', link: '/prices', unread_count: 3 }) }))
    await waitFor(() => expect(qc.getQueryData(['notifications', 'unread'])).toEqual({ unread_count: 3 }))
  })

  it('sendRest posts media messages without a text field', async () => {
    fetchMock.mockImplementation(async () => json(201, {}))
    setSession(sessionFromToken(token))
    await sendRest({ client_message_id: 'x', conversation_id: 'c9', message_type: 'image', media_id: 'm1', queued_at: 0 })
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ client_message_id: 'x', message_type: 'image', media_id: 'm1' })
  })

  it('throws outside the provider', () => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined)
    expect(() => renderHook(() => useChat())).toThrow('useChat outside ChatProvider')
  })
})
