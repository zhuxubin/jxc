import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { beforeEach, describe, expect, it } from 'vitest'
import { useAuthStore } from '../stores/auth'
import { HOME_TAB, useTabsStore } from '../stores/tabs'
import type { Me, MenuNode } from '../types'
import PageTabs from './PageTabs'

const page = (id: number, name: string, path: string): MenuNode => ({
  id, parent_id: null, type: 'M', name, perm: null, path, component: null,
  icon: null, sort: 0, visible: 1, status: 1, is_builtin: false, children: [],
})

const mkMe = (menus: MenuNode[]): Me => ({
  user: { id: 1, username: 'u', nickname: 'U', is_superuser: false },
  perms: [],
  menus,
})

const LocationProbe = () => {
  const { pathname } = useLocation()
  return <div data-testid="loc">{pathname}</div>
}

const renderTabs = (path: string) =>
  render(
    <MemoryRouter initialEntries={[path]}>
      <PageTabs />
      <LocationProbe />
    </MemoryRouter>,
  )

const loc = () => screen.getByTestId('loc').textContent

describe('PageTabs', () => {
  beforeEach(() => {
    sessionStorage.clear()
    useTabsStore.setState({ tabs: [HOME_TAB] })
    useAuthStore.setState({
      me: mkMe([page(1, '采购订单', '/purchase/order'), page(2, '库存查询', '/stock/stock')]),
    })
  })

  it('opens a tab for the visited page, with its menu title', async () => {
    const { container } = renderTabs('/purchase/order')

    await waitFor(() => expect(screen.getByRole('tab', { name: '采购订单' })).toBeInTheDocument())
    expect(screen.getByRole('tab', { name: '首页' })).toBeInTheDocument()
    expect(loc()).toBe('/purchase/order')
    // exactly two tabs: home + the current page
    expect(container.querySelectorAll('.ant-tabs-tab')).toHaveLength(2)
  })

  it('switches pages when a tab is clicked', async () => {
    renderTabs('/purchase/order')
    await waitFor(() => expect(screen.getByRole('tab', { name: '采购订单' })).toBeInTheDocument())

    fireEvent.click(screen.getByRole('tab', { name: '首页' }))

    await waitFor(() => expect(loc()).toBe('/'))
  })

  it('closing the active tab navigates to the remaining tab', async () => {
    const { container } = renderTabs('/purchase/order')
    await waitFor(() => expect(screen.getByRole('tab', { name: '采购订单' })).toBeInTheDocument())

    // home is not closable, so the only remove button belongs to the page tab
    const remove = container.querySelector('.ant-tabs-tab-remove')
    expect(remove).not.toBeNull()
    fireEvent.click(remove!)

    await waitFor(() => expect(loc()).toBe('/'))
    expect(screen.queryByRole('tab', { name: '采购订单' })).toBeNull()
  })

  it('keeps home as a fixed, non-closable tab', () => {
    const { container } = renderTabs('/')
    expect(screen.getByRole('tab', { name: '首页' })).toBeInTheDocument()
    expect(container.querySelectorAll('.ant-tabs-tab-remove')).toHaveLength(0)
  })

  it('does not create tabs for unknown paths', async () => {
    const { container } = renderTabs('/nope')
    await waitFor(() => expect(screen.getByRole('tab', { name: '首页' })).toBeInTheDocument())
    expect(container.querySelectorAll('.ant-tabs-tab')).toHaveLength(1)
  })
})
