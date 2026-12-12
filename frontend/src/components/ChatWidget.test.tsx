import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { App as AntApp } from 'antd'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useAuthStore } from '../stores/auth'
import type { Me } from '../types'

const api = vi.hoisted(() => ({
  createSession: vi.fn(),
  listSessions: vi.fn(),
  getMessages: vi.fn(),
  streamMessage: vi.fn(),
  streamResume: vi.fn(),
}))

vi.mock('../api/chat', () => api)

import ChatWidget from './ChatWidget'

const mkMe = (perms: string[], isSuperuser = false): Me => ({
  user: { id: 1, username: 'u', nickname: 'U', is_superuser: isSuperuser },
  perms,
  menus: [],
})

const renderWidget = (path = '/stock/stock') =>
  render(
    <MemoryRouter initialEntries={[path]}>
      <AntApp><ChatWidget /></AntApp>
    </MemoryRouter>,
  )

describe('chat widget', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    api.listSessions.mockResolvedValue([{ id: 7, title: null, status: 0, created_at: '2026-12-12T00:00:00Z' }])
    api.getMessages.mockResolvedValue([])
  })

  it('hides the launcher without chat permission', () => {
    useAuthStore.setState({ me: mkMe([]) })
    renderWidget()
    expect(screen.queryByRole('button', { name: '打开智能助手' })).toBeNull()
  })

  it('toggles the floating panel and keeps the conversation', async () => {
    useAuthStore.setState({ me: mkMe(['chat:chat:list']) })
    renderWidget()

    fireEvent.click(screen.getByRole('button', { name: '打开智能助手' }))

    expect(await screen.findByTestId('chat-widget-panel')).toBeInTheDocument()
    await waitFor(() => expect(api.getMessages).toHaveBeenCalledWith(7))
    expect(screen.getByPlaceholderText(/输入/)).toBeInTheDocument()

    // larger default panel with a manual resize grip
    const panel = screen.getByTestId('chat-widget-panel')
    expect(panel).toHaveStyle({ width: '480px', height: '640px' })
    expect(screen.getByRole('separator', { name: '调整窗口大小' })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: '收起智能助手' }))
    expect(screen.queryByTestId('chat-widget-panel')).toBeNull()
  })

  it('shows the pending confirm card inside the panel', async () => {
    useAuthStore.setState({ me: mkMe([], true) })
    api.getMessages.mockResolvedValue([{
      id: 3,
      role: 'assistant',
      content: '',
      tool_call_id: null,
      tool_name: null,
      pending_action: {
        tool_name: 'create_role',
        args: { name: '仓管' },
        summary: '创建角色「仓管」',
        required_perm: 'system:role:add',
      },
      sort: 3,
      created_at: '2026-12-12T00:00:00Z',
    }])
    renderWidget()

    fireEvent.click(screen.getByRole('button', { name: '打开智能助手' }))

    expect(await screen.findByTestId('pending-action-card')).toBeInTheDocument()
    expect(screen.getByText('创建角色「仓管」')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /确认\s*执行/ })).toBeInTheDocument()
  })

  it('is hidden on the dedicated chat page', () => {
    useAuthStore.setState({ me: mkMe(['chat:chat:list']) })
    renderWidget('/chat')
    expect(screen.queryByRole('button', { name: '打开智能助手' })).toBeNull()
  })
})
