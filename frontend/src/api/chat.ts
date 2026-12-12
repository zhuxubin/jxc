import { client, TOKEN_KEY } from './client'

export interface PendingAction {
  tool_name: string
  args: Record<string, unknown>
  summary: string
  required_perm: string | null
}

export interface ChatSession {
  id: number
  title: string | null
  status: number
  created_at: string
}

export interface ChatMessage {
  id: number
  role: string
  content: string
  tool_call_id: string | null
  tool_name: string | null
  pending_action: PendingAction | null
  sort: number
  created_at: string
}

export interface ChatTurn {
  messages: ChatMessage[]
  pending_action: PendingAction | null
}

export type ChatDecision = 'approve' | 'reject'

export async function createSession(): Promise<ChatSession> {
  const res = await client.post<ChatSession>('/chat/sessions')
  return res.data
}

export async function listSessions(): Promise<ChatSession[]> {
  const res = await client.get<ChatSession[]>('/chat/sessions')
  return res.data
}

export async function getMessages(sid: number): Promise<ChatMessage[]> {
  const res = await client.get<ChatMessage[]>(`/chat/sessions/${sid}/messages`)
  return res.data
}

export async function sendMessage(sid: number, content: string): Promise<ChatTurn> {
  const res = await client.post<ChatTurn>(`/chat/sessions/${sid}/messages`, { content })
  return res.data
}

export async function resume(
  sid: number,
  decision: ChatDecision,
  edits?: Record<string, unknown> | null,
): Promise<ChatTurn> {
  const res = await client.post<ChatTurn>(`/chat/sessions/${sid}/resume`, { decision, edits })
  return res.data
}

export interface StreamHandlers {
  onProgress?: (text: string) => void
  onToken?: (text: string) => void
}

/**
 * POST an SSE request and dispatch `progress` / `token` frames as they arrive.
 * Resolves with the `done` payload (the same shape as the non-streaming turn).
 * `EventSource` is not used: it cannot send an Authorization header.
 */
async function postStream(
  path: string,
  body: unknown,
  handlers: StreamHandlers,
): Promise<ChatTurn> {
  const token = localStorage.getItem(TOKEN_KEY)
  let res: Response
  try {
    res = await fetch(`/api${path}`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify(body),
    })
  } catch {
    throw new Error('智能助手暂时不可用，请稍后重试')
  }

  if (res.status === 401) {
    // fetch bypasses the axios interceptor; keep the expired-token behaviour.
    localStorage.removeItem(TOKEN_KEY)
    const here = window.location.pathname + window.location.search
    window.location.assign('/login?redirect=' + encodeURIComponent(here))
    throw new Error('登录已过期，请重新登录')
  }

  if (!res.ok || !res.body) {
    let detail = '请求失败'
    try {
      const data = await res.json()
      if (typeof data?.detail === 'string') detail = data.detail
    } catch {
      // keep the generic message
    }
    throw new Error(detail)
  }

  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let turn: ChatTurn | null = null

  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })

    let boundary = buffer.indexOf('\n\n')
    while (boundary >= 0) {
      const frame = buffer.slice(0, boundary)
      buffer = buffer.slice(boundary + 2)
      boundary = buffer.indexOf('\n\n')

      const line = frame.split('\n').find((l) => l.startsWith('data:'))
      if (!line) continue
      const event = JSON.parse(line.slice(5).trim())
      if (event.type === 'progress') handlers.onProgress?.(event.text)
      else if (event.type === 'token') handlers.onToken?.(event.text)
      else if (event.type === 'done') turn = event.turn
      else if (event.type === 'error') throw new Error(event.detail)
    }
  }

  if (!turn) throw new Error('智能助手暂时不可用，请稍后重试')
  return turn
}

export function streamMessage(
  sid: number,
  content: string,
  handlers: StreamHandlers = {},
): Promise<ChatTurn> {
  return postStream(`/chat/sessions/${sid}/messages/stream`, { content }, handlers)
}

export function streamResume(
  sid: number,
  decision: ChatDecision,
  handlers: StreamHandlers = {},
): Promise<ChatTurn> {
  return postStream(`/chat/sessions/${sid}/resume/stream`, { decision }, handlers)
}
