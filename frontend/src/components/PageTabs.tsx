import { DownOutlined } from '@ant-design/icons'
import { Button, Dropdown, Tabs } from 'antd'
import { useEffect, useMemo } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { flattenPages } from '../router/utils'
import { useAuthStore } from '../stores/auth'
import { HOME_TAB, useTabsStore } from '../stores/tabs'

/**
 * Multi-page tabs above the routed content. Tabs are driven by the current
 * URL: navigating to a permitted page opens/focuses its tab; closing the
 * active tab moves to the right neighbour (or left / home).
 */
export default function PageTabs() {
  const { pathname } = useLocation()
  const navigate = useNavigate()
  const menus = useAuthStore((s) => s.me?.menus)
  const tabs = useTabsStore((s) => s.tabs)
  const open = useTabsStore((s) => s.open)
  const close = useTabsStore((s) => s.close)
  const closeOthers = useTabsStore((s) => s.closeOthers)
  const closeAll = useTabsStore((s) => s.closeAll)
  const prune = useTabsStore((s) => s.prune)

  const pages = useMemo(() => flattenPages(menus ?? []), [menus])

  useEffect(() => {
    if (pathname === '/') {
      open(HOME_TAB.path, HOME_TAB.title)
      return
    }
    // Only permitted menu pages get a tab: 403/404 paths stay tab-less.
    const page = pages.find((p) => p.path === pathname)
    if (page?.path) open(page.path, page.name)
  }, [pathname, pages, open])

  // Drop tabs whose menu was removed or disabled by the admin.
  useEffect(() => {
    if (!menus) return
    const allowed = new Set(pages.flatMap((p) => (p.path ? [p.path] : [])))
    if (prune(allowed, pathname)) navigate('/', { replace: true })
  }, [menus, pages, pathname, prune, navigate])

  return (
    <Tabs
      type="editable-card"
      hideAdd
      size="small"
      activeKey={pathname}
      items={tabs.map((t) => ({ key: t.path, label: t.title, closable: t.path !== '/' }))}
      onChange={(key) => navigate(key)}
      onEdit={(key, action) => {
        if (action !== 'remove') return
        const next = close(String(key), pathname)
        if (next) navigate(next)
      }}
      tabBarStyle={{ marginBottom: 0 }}
      tabBarExtraContent={
        <Dropdown
          trigger={['click']}
          menu={{
            items: [
              { key: 'others', label: '关闭其他', disabled: tabs.length <= 2 },
              { key: 'all', label: '关闭全部', disabled: tabs.length <= 1 },
            ],
            onClick: ({ key }) => {
              if (key === 'others') {
                closeOthers(pathname)
                return
              }
              const next = closeAll(pathname)
              if (next) navigate(next)
            },
          }}
        >
          <Button type="text" size="small" aria-label="标签操作" icon={<DownOutlined />} />
        </Dropdown>
      }
    />
  )
}
