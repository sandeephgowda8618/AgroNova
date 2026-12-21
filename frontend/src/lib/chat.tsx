import { useQueryClient } from '@tanstack/react-query'
import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { api } from './api'
import { useAuth } from './auth'
import { ChatSocket, type SocketState } from './chatSocket'
import { flush, type OutboxItem } from './outbox'

interface ChatValue { socket: ChatSocket; state: SocketState; sendItem: (item: OutboxItem) => Promise<void> }
const ChatContext = createContext<ChatValue | null>(null)

/** REST send (API-13-006) is idempotent on client_message_id, so outbox replays never duplicate. */
export async function sendRest(item: OutboxItem): Promise<void> {
  await api.post(`/api/v1/conversations/${item.conversation_id}/messages`, {
    client_message_id: item.client_message_id, message_type: item.message_type,
    ...(item.text ? { text: item.text } : {}), ...(item.media_id ? { media_id: item.media_id } : {}),
  })
}

export function ChatProvider({ children }: { children: ReactNode }) {
  const { session } = useAuth()
  const qc = useQueryClient()
  const socket = useMemo(() => new ChatSocket(), [])
  const [state, setState] = useState<SocketState>('closed')

  useEffect(() => {
    const offState = socket.onState(setState)
    const offFrames = socket.on((f) => {
      if (f.type === 'message' || f.type === 'receipt' || f.type === 'message_updated' || f.type === 'transcript') {
        void qc.invalidateQueries({ queryKey: ['conversations'] })
      } else if (f.type === 'notification') {  // FR-MSG-015: the badge follows the server's count at once
        qc.setQueryData(['notifications', 'unread'], { unread_count: f.unread_count })
        void qc.invalidateQueries({ queryKey: ['notifications'], exact: false, refetchType: 'none' })
      }
    })
    return () => { offState(); offFrames() }
  }, [socket, qc])

  useEffect(() => {
    if (!session) { socket.stop(); return }
    socket.start()
    return () => socket.stop()
  }, [session?.userId]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const replay = () => void flush(sendRest).then((n) => { if (n) void qc.invalidateQueries({ queryKey: ['messages'] }) })
    if (state === 'open') replay()
    window.addEventListener('online', replay)
    return () => window.removeEventListener('online', replay)
  }, [state, qc])

  const value = useMemo<ChatValue>(() => ({ socket, state, sendItem: sendRest }), [socket, state])
  return <ChatContext.Provider value={value}>{children}</ChatContext.Provider>
}

export function useChat(): ChatValue {
  const v = useContext(ChatContext)
  if (!v) throw new Error('useChat outside ChatProvider')
  return v
}
