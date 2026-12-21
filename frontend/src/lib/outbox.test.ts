import 'fake-indexeddb/auto'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { clearOutbox, enqueue, flush, pending, remove, type OutboxItem } from './outbox'

const item = (id: string, conv: string, at: number): OutboxItem => ({ client_message_id: id, conversation_id: conv, message_type: 'text', text: id, queued_at: at })

beforeEach(() => clearOutbox())

describe('outbox', () => {
  it('lists pending items oldest first, per conversation', async () => {
    await enqueue(item('b', 'c1', 2))
    await enqueue(item('a', 'c1', 1))
    await enqueue(item('x', 'c2', 3))
    expect((await pending('c1')).map((i) => i.client_message_id)).toEqual(['a', 'b'])
    expect(await pending()).toHaveLength(3)
    await remove('a')
    expect((await pending('c1')).map((i) => i.client_message_id)).toEqual(['b'])
  })
  it('re-enqueueing the same client_message_id does not duplicate', async () => {
    await enqueue(item('a', 'c1', 1))
    await enqueue(item('a', 'c1', 1))
    expect(await pending()).toHaveLength(1)
  })
  it('flushes in order and stops at the first failure, keeping the rest', async () => {
    await enqueue(item('1', 'c', 1))
    await enqueue(item('2', 'c', 2))
    await enqueue(item('3', 'c', 3))
    const send = vi.fn(async (i: OutboxItem) => { if (i.client_message_id === '2') throw new Error('offline') })
    expect(await flush(send)).toBe(1)
    expect(send.mock.calls.map(([i]) => i.client_message_id)).toEqual(['1', '2'])
    expect((await pending()).map((i) => i.client_message_id)).toEqual(['2', '3'])
    expect(await flush(async () => undefined)).toBe(2)
    expect(await pending()).toEqual([])
  })
})
