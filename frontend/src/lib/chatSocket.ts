/** Messaging WebSocket (API-13-013): token in the query string, `hello` with per-conversation cursors on (re)connect
 *  so missed messages are replayed in seq order, ping/pong keep-alive, exponential back-off reconnect. */
import { getSession, refreshSession } from './api'

export type Frame =
  | { type: 'message'; message_id: string; conversation_id: string; seq: number; sender_id: string; message_type: string;
      content: Record<string, unknown>; sent_at: string }
  | { type: 'ack'; client_message_id: string; message_id: string; seq: number; sent_at: string }
  | { type: 'receipt'; conversation_id: string; user_id: string; state: string; up_to_seq: number }
  | { type: 'message_updated'; message_id: string; conversation_id: string; [k: string]: unknown }
  | { type: 'transcript'; message_id: string; transcript: string; [k: string]: unknown }
  | { type: 'error'; code: string; message: string; client_message_id?: string }
  // AGN-DOC-12 §8: messaging forwards notification.notification.created.v1 so badges update in real time (FR-MSG-015)
  | { type: 'notification'; notification_id: string; title: string; body: string; link: string | null;
      unread_count: number; [k: string]: unknown }
  | { type: 'ping' } | { type: 'pong' }

type Handler = (f: Frame) => void
export type SocketState = 'connecting' | 'open' | 'closed'

export function backoff(attempt: number): number {
  return Math.min(30_000, 500 * 2 ** attempt)
}

export class ChatSocket {
  private ws: WebSocket | null = null
  private attempt = 0
  private stopped = false
  private timer: ReturnType<typeof setTimeout> | null = null
  private readonly handlers = new Set<Handler>()
  private readonly stateHandlers = new Set<(s: SocketState) => void>()
  readonly cursors = new Map<string, number>()
  state: SocketState = 'closed'

  private readonly url: (token: string) => string

  constructor(url?: (token: string) => string) {
    this.url = url ?? ((t) => `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws?token=${encodeURIComponent(t)}`)
  }

  on(fn: Handler): () => void {
    this.handlers.add(fn)
    return () => this.handlers.delete(fn)
  }

  onState(fn: (s: SocketState) => void): () => void {
    this.stateHandlers.add(fn)
    return () => this.stateHandlers.delete(fn)
  }

  private setState(s: SocketState) {
    this.state = s
    this.stateHandlers.forEach((fn) => fn(s))
  }

  start(): void {
    this.stopped = false
    void this.connect()
  }

  stop(): void {
    this.stopped = true
    if (this.timer) clearTimeout(this.timer)
    this.timer = null
    const ws = this.ws
    this.ws = null // detached first: its late onclose must not touch a newer socket (StrictMode start/stop/start)
    ws?.close()
    this.setState('closed')
  }

  send(frame: Record<string, unknown>): boolean {
    if (this.ws?.readyState !== WebSocket.OPEN) return false
    this.ws.send(JSON.stringify(frame))
    return true
  }

  private async connect(): Promise<void> {
    if (this.ws) return
    let s = getSession()
    if (s && s.expiresAt - Date.now() < 30_000) s = await refreshSession()
    if (!s || this.stopped || this.ws) return
    this.setState('connecting')
    const ws = new WebSocket(this.url(s.accessToken))
    this.ws = ws
    ws.onopen = () => {
      if (this.ws !== ws) return
      this.attempt = 0
      this.setState('open')
      ws.send(JSON.stringify({ type: 'hello', cursors: Object.fromEntries(this.cursors) }))
    }
    ws.onmessage = (e) => {
      if (this.ws !== ws) return
      let f: Frame
      try {
        f = JSON.parse(e.data)
      } catch {
        return
      }
      if (f.type === 'ping') {
        ws.send('{"type":"pong"}')
        return
      }
      if (f.type === 'message') this.cursors.set(f.conversation_id, Math.max(this.cursors.get(f.conversation_id) ?? 0, f.seq))
      this.handlers.forEach((fn) => fn(f))
    }
    ws.onclose = (e) => {
      if (this.ws !== ws) return // a socket we already replaced or stopped
      this.ws = null
      this.setState('closed')
      if (this.stopped) return
      if (e.code === 4401) void refreshSession()
      this.timer = setTimeout(() => void this.connect(), backoff(this.attempt++))
    }
  }
}
