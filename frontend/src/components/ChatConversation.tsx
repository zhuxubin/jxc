import { Alert, App, Button, Card, Input, Space, Spin, Tag, Typography } from 'antd'
import { useEffect, useRef, useState } from 'react'
import { createSession, getMessages, listSessions, streamMessage, streamResume } from '../api/chat'
import type { ChatDecision, ChatMessage, PendingAction } from '../api/chat'
import Markdown from './Markdown'

const { Paragraph, Text } = Typography

function ConfirmCard({
  action,
  disabled,
  onDecide,
}: {
  action: PendingAction
  disabled: boolean
  onDecide: (decision: ChatDecision) => void
}) {
  return (
    <Card
      size="small"
      title="待确认操作"
      style={{ marginTop: 8, maxWidth: 520 }}
      data-testid="pending-action-card"
    >
      <Paragraph style={{ marginBottom: 8 }}>{action.summary}</Paragraph>
      {action.required_perm && (
        <Paragraph style={{ marginBottom: 8 }}>
          <Text type="secondary">所需权限：</Text>
          <Tag color="blue">{action.required_perm}</Tag>
        </Paragraph>
      )}
      <pre
        style={{
          background: '#fafafa', border: '1px solid #f0f0f0', borderRadius: 4,
          fontSize: 12, margin: '0 0 12px', maxHeight: 180, overflow: 'auto', padding: 8,
        }}
      >
        {JSON.stringify(action.args, null, 2)}
      </pre>
      <Space>
        <Button type="primary" size="small" loading={disabled} onClick={() => onDecide('approve')}>
          确认执行
        </Button>
        <Button size="small" disabled={disabled} onClick={() => onDecide('reject')}>
          取消
        </Button>
      </Space>
    </Card>
  )
}

function Bubble({ msg, disabled, onDecide }: {
  msg: ChatMessage
  disabled: boolean
  onDecide: (decision: ChatDecision) => void
}) {
  const isUser = msg.role === 'user'
  // the backend persists every AIMessage of a turn, including the empty tool-call step
  if (!msg.content && !msg.pending_action) return null
  return (
    <div
      data-testid="msg-bubble"
      style={{ display: 'flex', justifyContent: isUser ? 'flex-end' : 'flex-start', marginBottom: 12 }}
    >
      <div
        style={{
          background: isUser ? '#1677ff' : '#fff',
          border: isUser ? 'none' : '1px solid #f0f0f0',
          borderRadius: 8,
          color: isUser ? '#fff' : 'inherit',
          maxWidth: '80%',
          padding: '8px 12px',
          // Markdown blocks already handle line breaks; pre-wrap here would
          // turn every source newline into an extra blank line.
          whiteSpace: isUser ? 'pre-wrap' : 'normal',
          wordBreak: 'break-word',
        }}
      >
        {msg.content && (isUser ? <div>{msg.content}</div> : <Markdown content={msg.content} />)}
        {msg.pending_action && (
          <ConfirmCard action={msg.pending_action} disabled={disabled} onDecide={onDecide} />
        )}
      </div>
    </div>
  )
}

export default function ChatConversation() {
  const { message } = App.useApp()
  const [sid, setSid] = useState<number | null>(null)
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [loading, setLoading] = useState(true)
  const [sending, setSending] = useState(false)
  const [deciding, setDeciding] = useState(false)
  const [text, setText] = useState('')
  // Live SSE state: a status line plus the answer tokens received so far.
  const [status, setStatus] = useState('')
  const [liveText, setLiveText] = useState('')
  const localId = useRef(0)
  const listRef = useRef<HTMLDivElement>(null)

  const loadMessages = async (id: number) => {
    const rows = await getMessages(id)
    setMessages(rows)
  }

  useEffect(() => {
    let cancelled = false
    ;(async () => {
      try {
        const sessions = await listSessions()
        const current = sessions.length ? sessions[0] : await createSession()
        if (cancelled) return
        setSid(current.id)
        await loadMessages(current.id)
      } catch {
        // toasted by the axios interceptor (e.g. 503 when ARK_API_KEY is unset)
      } finally {
        if (!cancelled) setLoading(false)
      }
    })()
    return () => { cancelled = true }
  }, [])

  // a pending card blocks composing: a new POST /messages would drop the interrupt (adelete_thread)
  // while leaving the stale pending_action row behind, producing a dead card
  const hasPending = messages.some((m) => m.pending_action)

  const onSend = async () => {
    const content = text.trim()
    if (!sid || !content || sending || hasPending) return
    setSending(true)
    setStatus('正在连接智能助手…')
    setLiveText('')
    // Echo the user's message immediately — the model may take a while, and the
    // backend persists this message before running the graph anyway.
    localId.current -= 1
    const own: ChatMessage = {
      id: localId.current,
      role: 'user',
      content,
      tool_call_id: null,
      tool_name: null,
      pending_action: null,
      sort: Number.MAX_SAFE_INTEGER,
      created_at: new Date().toISOString(),
    }
    setMessages((prev) => [...prev, own])
    setText('')
    try {
      const turn = await streamMessage(sid, content, {
        onProgress: setStatus,
        onToken: (delta) => setLiveText((prev) => prev + delta),
      })
      // `done` carries only the assistant rows persisted for this turn.
      setMessages((prev) => [...prev, ...turn.messages])
    } catch (err) {
      message.error(err instanceof Error ? err.message : '请求失败')
    } finally {
      setSending(false)
      setStatus('')
      setLiveText('')
    }
  }

  const onDecide = async (decision: ChatDecision) => {
    if (!sid || deciding) return
    setDeciding(true)
    setStatus(decision === 'approve' ? '正在执行…' : '正在取消…')
    try {
      await streamResume(sid, decision, { onProgress: setStatus })
      // refetch: the backend clears stale pending_action rows on resume
      await loadMessages(sid)
      message.success(decision === 'approve' ? '已执行' : '已取消')
    } catch (err) {
      message.error(err instanceof Error ? err.message : '请求失败')
    } finally {
      setDeciding(false)
      setStatus('')
    }
  }

  const visible = messages.filter((m) => m.role !== 'tool')

  useEffect(() => {
    const el = listRef.current
    if (el) el.scrollTop = el.scrollHeight
  }, [visible.length, liveText, status])

  return (
    <div style={{ display: 'flex', flexDirection: 'column', flex: 1, minHeight: 0 }}>
      <div ref={listRef} style={{ flex: 1, overflowY: 'auto', paddingRight: 4 }}>
        {loading ? (
          <Spin style={{ display: 'block', margin: '80px auto' }} />
        ) : visible.length ? (
          visible.map((m) => (
            <Bubble key={m.id} msg={m} disabled={deciding} onDecide={onDecide} />
          ))
        ) : (
          <Text type="secondary">还没有消息，试试「帮我建一个仓管角色，能看库存和盘点，不能改商品」。</Text>
        )}
        {liveText && (
          <div
            data-testid="stream-live"
            style={{ display: 'flex', justifyContent: 'flex-start', marginBottom: 12 }}
          >
            <div
              style={{
                background: '#fff', border: '1px solid #f0f0f0', borderRadius: 8,
                maxWidth: '80%', padding: '8px 12px', whiteSpace: 'pre-wrap', wordBreak: 'break-word',
              }}
            >
              <Markdown content={liveText} />
            </div>
          </div>
        )}
        {status && (
          <div
            data-testid="agent-status"
            style={{ display: 'flex', alignItems: 'center', gap: 8, color: '#8c8c8c', fontSize: 12, marginBottom: 8 }}
          >
            <Spin size="small" />
            <span>{status}</span>
          </div>
        )}
      </div>
      {hasPending && (
        <Alert
          type="warning"
          showIcon
          style={{ marginTop: 12 }}
          message="请先处理待确认的操作"
        />
      )}
      <div style={{ display: 'flex', gap: 8, marginTop: 12 }}>
        <Input.TextArea
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="输入你的需求，例如：帮我建一个仓管角色"
          autoSize={{ minRows: 1, maxRows: 4 }}
          maxLength={4000}
          disabled={!sid || sending || hasPending}
        />
        <Button type="primary" onClick={onSend} loading={sending} disabled={!sid || !text.trim() || hasPending}>
          发送
        </Button>
      </div>
    </div>
  )
}
