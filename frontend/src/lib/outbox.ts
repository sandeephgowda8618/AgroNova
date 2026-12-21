/** AGN-DOC-12 §7: messages typed while offline wait in an IndexedDB outbox and are re-sent on reconnect with the
 *  same client_message_id; server-side idempotency makes re-sending safe. */
import { openDB, type IDBPDatabase } from 'idb'

export interface OutboxItem {
  client_message_id: string
  conversation_id: string
  message_type: 'text' | 'image' | 'voice'
  text?: string
  media_id?: string
  queued_at: number
}

const DB = 'agn-outbox'
const STORE = 'messages'
let dbp: Promise<IDBPDatabase> | null = null

function db(): Promise<IDBPDatabase> {
  dbp ??= openDB(DB, 1, {
    upgrade(d) {
      const s = d.createObjectStore(STORE, { keyPath: 'client_message_id' })
      s.createIndex('by_conversation', 'conversation_id')
    },
  })
  return dbp
}

export async function enqueue(item: OutboxItem): Promise<void> {
  await (await db()).put(STORE, item)
}

export async function remove(clientMessageId: string): Promise<void> {
  await (await db()).delete(STORE, clientMessageId)
}

export async function pending(conversationId?: string): Promise<OutboxItem[]> {
  const d = await db()
  const items: OutboxItem[] = conversationId
    ? await d.getAllFromIndex(STORE, 'by_conversation', conversationId)
    : await d.getAll(STORE)
  return items.sort((a, b) => a.queued_at - b.queued_at)
}

/** Send every queued item in order; stop at the first failure so ordering is kept for the next attempt. */
export async function flush(send: (item: OutboxItem) => Promise<void>): Promise<number> {
  let sent = 0
  for (const item of await pending()) {
    try {
      await send(item)
    } catch {
      break
    }
    await remove(item.client_message_id)
    sent += 1
  }
  return sent
}

export async function clearOutbox(): Promise<void> {
  await (await db()).clear(STORE)
}
