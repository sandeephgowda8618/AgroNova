import { describe, expect, it } from 'vitest'
import { parseSse, readSse } from './sse'

describe('parseSse', () => {
  it('parses events, JSON data, comments and keeps the partial tail', () => {
    const { events, rest } = parseSse(': hi\nevent: meta\ndata: {"turn_id":"t"}\n\ndata: plain\n\nevent: tok')
    expect(events).toEqual([{ event: 'meta', data: { turn_id: 't' } }, { event: 'message', data: 'plain' }])
    expect(rest).toBe('event: tok')
  })
  it('joins multi-line data and skips data-less blocks', () => {
    expect(parseSse('event: x\r\n\r\ndata: a\r\ndata: b\r\n\r\n').events).toEqual([{ event: 'message', data: 'a\nb' }])
  })
})

describe('readSse', () => {
  it('reassembles events split across chunks', async () => {
    const enc = new TextEncoder()
    const parts = ['event: token\nda', 'ta: {"text":"he"}\n\nevent: token\ndata: {"text":"llo"}', '\n\nevent: done\ndata: {}']
    const stream = new ReadableStream<Uint8Array>({ start(c) { parts.forEach((p) => c.enqueue(enc.encode(p))); c.close() } })
    const got = []
    for await (const e of readSse(stream)) got.push(e)
    expect(got.map((e) => e.event)).toEqual(['token', 'token', 'done'])
    expect(got.slice(0, 2).map((e) => (e.data as { text: string }).text).join('')).toBe('hello')
  })
})
