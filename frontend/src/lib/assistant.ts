/** Assistant turn stream (API-04-005): meta → token/citation/fallback … → done | error. */
import { request } from './api'
import { readSse } from './sse'
import type { Citation } from './types'

export interface TurnState {
  key: string
  question: string
  mode: 'text' | 'voice'
  transcript?: string
  transcriptConfidence?: number
  needsConfirmation?: boolean
  answer: string
  untranslated?: boolean
  citations: Citation[]
  fallback?: { reason: string; message: string; sources: Citation[] }
  outcome?: string
  turnId?: string
  error?: string
  errorCode?: string
  streaming: boolean
  rating?: 'helpful' | 'not_helpful'
}

export type AskInput = { text: string; confirmed?: boolean } | { media_id: string }

/** Applies one stream event to a turn (pure, unit-tested). */
export function reduceTurn(turn: TurnState, event: string, data: Record<string, unknown>): TurnState {
  switch (event) {
    case 'meta':
      return {
        ...turn,
        turnId: data.turn_id as string,
        needsConfirmation: !!data.needs_confirmation,
        transcript: (data.transcript as string | undefined) ?? turn.transcript,
        transcriptConfidence: (data.transcript_confidence as number | undefined) ?? turn.transcriptConfidence,
        question: turn.mode === 'voice' && data.transcript ? String(data.transcript) : turn.question,
      }
    case 'token':
      return { ...turn, answer: turn.answer + String(data.text ?? ''), untranslated: turn.untranslated || !!data.untranslated }
    case 'citation': {
      const c = data as unknown as Citation
      return turn.citations.some((x) => x.index === c.index) ? turn : { ...turn, citations: [...turn.citations, c] }
    }
    case 'fallback':
      return {
        ...turn,
        fallback: { reason: String(data.reason ?? ''), message: String(data.message ?? ''), sources: (data.sources as Citation[]) ?? [] },
        untranslated: turn.untranslated || !!data.untranslated,
      }
    case 'done':
      return { ...turn, streaming: false, outcome: data.outcome as string, turnId: (data.turn_id as string) ?? turn.turnId }
    case 'error': {
      // the code picks the farmer-language message on screen; the server's English message is only a fallback
      const err = (data.error ?? {}) as { code?: string; message?: string }
      return { ...turn, streaming: false, error: err.message ?? 'error', errorCode: err.code }
    }
    default:
      return turn
  }
}

export async function ask(sessionId: string, input: AskInput, language: string, onEvent: (event: string, data: Record<string, unknown>) => void,
                          signal?: AbortSignal): Promise<void> {
  const res = await request<Response>(`assistant/sessions/${sessionId}/ask`, {
    method: 'POST', body: { ...input, language }, raw: true, signal, headers: { Accept: 'text/event-stream' },
  })
  if (!res.body) throw new Error('no stream')
  for await (const e of readSse(res.body)) onEvent(e.event, (e.data ?? {}) as Record<string, unknown>)
}

/** Splits an answer into text and [n] citation markers for rendering. */
export function splitCitations(text: string): ({ text: string } | { ref: number })[] {
  const out: ({ text: string } | { ref: number })[] = []
  let last = 0
  for (const m of text.matchAll(/\[(\d{1,2})\]/g)) {
    if (m.index! > last) out.push({ text: text.slice(last, m.index) })
    out.push({ ref: Number(m[1]) })
    last = m.index! + m[0].length
  }
  if (last < text.length) out.push({ text: text.slice(last) })
  return out
}
