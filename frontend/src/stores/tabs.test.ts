import { beforeEach, describe, expect, it } from 'vitest'
import { HOME_TAB, useTabsStore } from './tabs'

const reset = () => {
  sessionStorage.clear()
  useTabsStore.setState({ tabs: [HOME_TAB] })
}

describe('tabs store', () => {
  beforeEach(reset)

  it('opens each path once and keeps insertion order', () => {
    const { open } = useTabsStore.getState()
    open('/purchase/order', '采购订单')
    open('/stock/stock', '库存查询')
    open('/purchase/order', '采购订单')

    expect(useTabsStore.getState().tabs.map((t) => t.path)).toEqual([
      '/', '/purchase/order', '/stock/stock',
    ])
  })

  it('ignores the home path because it is always present', () => {
    useTabsStore.getState().open('/', '首页')
    expect(useTabsStore.getState().tabs).toEqual([HOME_TAB])
  })

  it('closing the active tab returns the right neighbour, or the left one at the end', () => {
    const s = useTabsStore.getState()
    s.open('/a', 'A')
    s.open('/b', 'B')

    expect(useTabsStore.getState().close('/a', '/a')).toBe('/b')
    // /b is now the last tab → fall back to home
    expect(useTabsStore.getState().close('/b', '/b')).toBe('/')
  })

  it('closing an inactive tab does not navigate', () => {
    const s = useTabsStore.getState()
    s.open('/a', 'A')
    s.open('/b', 'B')

    expect(useTabsStore.getState().close('/a', '/b')).toBeNull()
    expect(useTabsStore.getState().tabs.map((t) => t.path)).toEqual(['/', '/b'])
  })

  it('never closes the home tab', () => {
    expect(useTabsStore.getState().close('/', '/')).toBeNull()
    expect(useTabsStore.getState().tabs).toEqual([HOME_TAB])
  })

  it('closeOthers keeps home and the active tab', () => {
    const s = useTabsStore.getState()
    s.open('/a', 'A')
    s.open('/b', 'B')
    s.closeOthers('/b')

    expect(useTabsStore.getState().tabs.map((t) => t.path)).toEqual(['/', '/b'])
  })

  it('closeAll keeps only home and navigates when needed', () => {
    const s = useTabsStore.getState()
    s.open('/a', 'A')

    expect(useTabsStore.getState().closeAll('/a')).toBe('/')
    expect(useTabsStore.getState().tabs).toEqual([HOME_TAB])
    expect(useTabsStore.getState().closeAll('/')).toBeNull()
  })

  it('prune drops forbidden tabs and reports when the active one was removed', () => {
    const s = useTabsStore.getState()
    s.open('/a', 'A')
    s.open('/b', 'B')

    expect(useTabsStore.getState().prune(new Set(['/a']), '/b')).toBe(true)
    expect(useTabsStore.getState().tabs.map((t) => t.path)).toEqual(['/', '/a'])
    expect(useTabsStore.getState().prune(new Set(['/a']), '/a')).toBe(false)
  })

  it('persists tabs to sessionStorage', () => {
    useTabsStore.getState().open('/a', 'A')
    expect(JSON.parse(sessionStorage.getItem('jxc_tabs') ?? '[]')).toEqual([
      { path: '/', title: '首页' },
      { path: '/a', title: 'A' },
    ])
  })
})
