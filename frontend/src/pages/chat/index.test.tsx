import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { App as AntApp } from 'antd'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { ChatMessage, ChatSession, ChatTurn, PendingAction } from '../../api/chat'

const api = vi.hoisted(() => ({
  createSession: vi.fn(),
  listSessions: vi.fn(),
  getMessages: vi.fn(),
  streamMessage: vi.fn(),
  streamResume: vi.fn(),
}))

vi.mock('../../api/chat', () => api)

// imported after the mock so the page picks up the stubbed module
import Page from './index'

const session = (id: number): ChatSession => ({
  id, title: null, status: 0, created_at: '2026-12-12T00:00:00Z',
})

const msg = (over: Partial<ChatMessage> & { id: number }): ChatMessage => ({
  role: 'assistant',
  content: '',
  tool_call_id: null,
  tool_name: null,
  pending_action: null,
  sort: over.id,
  created_at: '2026-12-12T00:00:00Z',
  ...over,
})

const pending = (over: Partial<PendingAction> = {}): PendingAction => ({
  tool_name: 'create_role',
  args: { name: '仓管', perm_codes: ['stock:stock:list', 'stock:check:list'] },
  summary: '创建角色「仓管」，勾选权限：库存查看、库存盘点',
  required_perm: 'system:role:add',
  ...over,
})

const turn = (messages: ChatMessage[], pending_action: PendingAction | null): ChatTurn => ({
  messages, pending_action,
})

const renderPage = () => render(<AntApp><Page /></AntApp>)

// antd inserts a space between two CJK characters in a button label
const btn = (label: string) =>
  screen.getByRole('button', { name: new RegExp(label.split('').join('\\s*')) })

const typeAndSend = (text: string) => {
  fireEvent.change(screen.getByPlaceholderText(/输入/), { target: { value: text } })
  fireEvent.click(btn('发送'))
}

describe('chat page', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    api.listSessions.mockResolvedValue([session(7)])
    api.getMessages.mockResolvedValue([])
    api.createSession.mockResolvedValue(session(9))
  })

  it('loads history of the latest session and hides tool messages', async () => {
    api.getMessages.mockResolvedValue([
      msg({ id: 1, role: 'user', content: '帮我建一个仓管角色' }),
      msg({ id: 2, role: 'tool', content: 'TOOL_RAW_OUTPUT', tool_name: 'create_role' }),
      msg({ id: 3, content: '我已准备好创建角色的参数' }),
    ])
    renderPage()

    await waitFor(() => expect(screen.getByText('我已准备好创建角色的参数')).toBeInTheDocument())
    expect(api.getMessages).toHaveBeenCalledWith(7)
    expect(api.createSession).not.toHaveBeenCalled()
    expect(screen.getByText('帮我建一个仓管角色')).toBeInTheDocument()
    expect(screen.queryByText('TOOL_RAW_OUTPUT')).toBeNull()
    expect(screen.getByPlaceholderText(/输入/)).toBeInTheDocument()

    // markdown blocks own the line breaks: assistant bubbles must not be
    // pre-wrap, or every source newline becomes a blank line
    const [userBubble, aiBubble] = screen.getAllByTestId('msg-bubble')
    expect((userBubble.firstElementChild as HTMLElement).style.whiteSpace).toBe('pre-wrap')
    expect((aiBubble.firstElementChild as HTMLElement).style.whiteSpace).toBe('normal')
  })

  it('creates a session when the user has none', async () => {
    api.listSessions.mockResolvedValue([])
    renderPage()

    await waitFor(() => expect(api.createSession).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(api.getMessages).toHaveBeenCalledWith(9))
  })

  it('shows the confirm card for pending_action and refreshes after approve', async () => {
    api.streamMessage.mockResolvedValue(turn([msg({ id: 11, content: '请确认下面的操作', pending_action: pending() })], pending()))
    // second GET happens after resume: backend cleared the stale card
    api.getMessages
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([
        msg({ id: 1, role: 'user', content: '帮我建一个仓管角色' }),
        msg({ id: 12, content: '角色「仓管」已创建' }),
      ])
    api.streamResume.mockResolvedValue(turn([msg({ id: 12, content: '角色「仓管」已创建' })], null))
    renderPage()
    await waitFor(() => expect(api.getMessages).toHaveBeenCalledWith(7))

    typeAndSend('帮我建一个仓管角色')

    await waitFor(() => expect(screen.getByText('创建角色「仓管」，勾选权限：库存查看、库存盘点')).toBeInTheDocument())
    expect(api.streamMessage).toHaveBeenCalledWith(7, '帮我建一个仓管角色', expect.anything())
    expect(screen.getByText('system:role:add')).toBeInTheDocument()

    fireEvent.click(btn('确认执行'))

    await waitFor(() => expect(api.streamResume).toHaveBeenCalledWith(7, 'approve', expect.anything()))
    await waitFor(() => expect(api.getMessages).toHaveBeenCalledTimes(2))
    await waitFor(() => expect(screen.getByText('角色「仓管」已创建')).toBeInTheDocument())
    expect(screen.queryByRole('button', { name: /确认\s*执行/ })).toBeNull()
  })

  it('sends reject on cancel', async () => {
    api.streamMessage.mockResolvedValue(turn([msg({ id: 11, content: '请确认下面的操作', pending_action: pending() })], pending()))
    api.streamResume.mockResolvedValue(turn([msg({ id: 12, content: '已取消' })], null))
    renderPage()
    await waitFor(() => expect(api.getMessages).toHaveBeenCalledWith(7))

    typeAndSend('帮我建一个仓管角色')
    await waitFor(() => expect(btn('取消')).toBeInTheDocument())

    fireEvent.click(btn('取消'))

    await waitFor(() => expect(api.streamResume).toHaveBeenCalledWith(7, 'reject', expect.anything()))
    await waitFor(() => expect(screen.getByText('已取消')).toBeInTheDocument())
  })

  it('does not send blank content', async () => {
    renderPage()
    await waitFor(() => expect(api.getMessages).toHaveBeenCalledWith(7))

    fireEvent.change(screen.getByPlaceholderText(/输入/), { target: { value: '   ' } })
    fireEvent.click(btn('发送'))

    expect(api.streamMessage).not.toHaveBeenCalled()
  })

  it('blocks composing and sending while an action is pending', async () => {
    api.streamMessage.mockResolvedValue(turn([msg({ id: 11, content: '请确认下面的操作', pending_action: pending() })], pending()))
    renderPage()
    await waitFor(() => expect(api.getMessages).toHaveBeenCalledWith(7))

    typeAndSend('帮我建一个仓管角色')
    await waitFor(() => expect(screen.getByTestId('pending-action-card')).toBeInTheDocument())

    const input = screen.getByPlaceholderText(/输入/)
    expect(input).toBeDisabled()
    expect(screen.getByText('请先处理待确认的操作')).toBeInTheDocument()

    // a new POST /messages would drop the interrupt and leave this card orphaned
    fireEvent.change(input, { target: { value: '再来一条' } })
    expect(input).toHaveValue('再来一条')
    expect(btn('发送')).toBeDisabled()
    expect(api.streamMessage).toHaveBeenCalledTimes(1)

    // the decision buttons stay usable
    expect(btn('确认执行')).toBeEnabled()
    expect(btn('取消')).toBeEnabled()
  })

  it('renders no bubble for an empty assistant message without a pending action', async () => {
    api.getMessages.mockResolvedValue([
      msg({ id: 1, role: 'user', content: 'USER_MARKER' }),
      // the tool-call step the interrupt was attached to: persisted with no content
      msg({ id: 2, content: '', pending_action: null }),
      msg({ id: 3, content: 'ASSISTANT_MARKER' }),
    ])
    renderPage()

    await waitFor(() => expect(screen.getByText('ASSISTANT_MARKER')).toBeInTheDocument())
    // 3 rows in, but only the two with text get a bubble shell
    expect(screen.getAllByTestId('msg-bubble')).toHaveLength(2)
    expect(screen.getByText('USER_MARKER')).toBeInTheDocument()
  })

  it('shows live agent progress and streamed tokens until the turn completes', async () => {
    let finish!: (value: ChatTurn) => void
    api.streamMessage.mockImplementation((_sid, _content, handlers) => {
      handlers.onProgress?.('正在查询：库存')
      handlers.onToken?.('正在为你')
      return new Promise<ChatTurn>((resolve) => { finish = resolve })
    })
    renderPage()
    await waitFor(() => expect(api.getMessages).toHaveBeenCalledWith(7))

    typeAndSend('查一下库存')

    // the user's own message is echoed immediately, before the model answers
    await waitFor(() => expect(screen.getByText('查一下库存')).toBeInTheDocument())
    // progress line and partial answer are visible while the request is open
    await waitFor(() => expect(screen.getByTestId('agent-status')).toHaveTextContent('正在查询：库存'))
    expect(screen.getByTestId('stream-live')).toHaveTextContent('正在为你')
    // the final message has not been committed yet
    expect(screen.queryByText('查询完成')).toBeNull()

    finish(turn([msg({ id: 21, content: '查询完成' })], null))

    await waitFor(() => expect(screen.getByText('查询完成')).toBeInTheDocument())
    // no duplicate echo once the turn is committed
    expect(screen.getAllByText('查一下库存')).toHaveLength(1)
    expect(screen.queryByTestId('agent-status')).toBeNull()
    expect(screen.queryByTestId('stream-live')).toBeNull()
  })
})
