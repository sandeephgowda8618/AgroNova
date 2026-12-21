import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { sessionFromToken, setSession } from './api'
import { backoff, ChatSocket, type Frame } from './chatSocket'

class FakeWS {
  static OPEN = 1
  static all: FakeWS[] = []
  readyState = 0
  sent: string[] = []
  onopen: (() => void) | null = null
  onmessage: ((e: { data: string }) => void) | null = null
  onclose: ((e: { code: number }) => void) | null = null
  readonly url: string
  constructor(url: string) { this.url = url; FakeWS.all.push(this) }
  send(s: string) { this.sent.push(s) }
  close() { this.readyState = 3 }
  open() { this.readyState = 1; this.onopen?.() }
  receive(f: unknown) { this.onmessage?.({ data: typeof f === 'string' ? f : JSON.stringify(f) }) }
  drop(code = 1006) { this.readyState = 3; this.onclose?.({ code }) }
}

const flush = () => new Promise((r) => setTimeout(r, 0))

beforeEach(() => {
  FakeWS.all = []
  vi.stubGlobal('WebSocket', FakeWS)
  setSession(sessionFromToken({ access_token: 'tok', expires_in: 900, user_id: 'u', roles: ['farmer'] }))
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  setSession(null)
})

describe('backoff', () => {
  it('doubles from 500 ms and caps at 30 s', () => {
    expect([0, 1, 2, 5, 10].map(backoff)).toEqual([500, 1000, 2000, 16000, 30000])
  })
})

describe('ChatSocket', () => {
  it('connects with the token, says hello with cursors, answers pings and tracks seq', async () => {
    const s = new ChatSocket((t) => `ws://x/ws?token=${t}`)
    const states: string[] = []
    s.onState((st) => states.push(st))
    const frames: Frame[] = []
    s.on((f) => frames.push(f))
    s.cursors.set('c1', 4)
    s.start()
    await flush()
    const ws = FakeWS.all[0]
    expect(ws.url).toBe('ws://x/ws?token=tok')
    ws.open()
    expect(JSON.parse(ws.sent[0])).toEqual({ type: 'hello', cursors: { c1: 4 } })
    ws.receive({ type: 'ping' })
    expect(ws.sent[1]).toBe('{"type":"pong"}')
    ws.receive({ type: 'message', conversation_id: 'c1', seq: 9 })
    ws.receive('not json')
    expect(s.cursors.get('c1')).toBe(9)
    expect(frames).toHaveLength(1)
    expect(s.send({ type: 'read' })).toBe(true)
    expect(states).toEqual(['connecting', 'open'])
    s.stop()
    expect(s.send({ type: 'read' })).toBe(false)
  })

  it('reconnects with back-off after a drop', async () => {
    vi.useFakeTimers()
    const s = new ChatSocket(() => 'ws://x')
    s.start()
    await vi.advanceTimersByTimeAsync(0)
    FakeWS.all[0].drop()
    await vi.advanceTimersByTimeAsync(499)
    expect(FakeWS.all).toHaveLength(1)
    await vi.advanceTimersByTimeAsync(1)
    expect(FakeWS.all).toHaveLength(2)
    s.stop()
  })

  it('does not reconnect after stop, and a stale socket cannot open a second connection', async () => {
    vi.useFakeTimers()
    const s = new ChatSocket(() => 'ws://x')
    s.start()
    await vi.advanceTimersByTimeAsync(0)
    const first = FakeWS.all[0]
    s.stop()
    s.start() // React StrictMode: start, stop, start
    await vi.advanceTimersByTimeAsync(0)
    expect(FakeWS.all).toHaveLength(2)
    first.drop() // the old socket's late close event
    await vi.advanceTimersByTimeAsync(60_000)
    expect(FakeWS.all).toHaveLength(2)
    FakeWS.all[1].open()
    expect(s.state).toBe('open')
    s.stop()
    FakeWS.all[1].drop()
    await vi.advanceTimersByTimeAsync(60_000)
    expect(FakeWS.all).toHaveLength(2)
  })

  it('does not connect without a session', async () => {
    setSession(null)
    const s = new ChatSocket(() => 'ws://x')
    s.start()
    await flush()
    expect(FakeWS.all).toHaveLength(0)
  })
})
