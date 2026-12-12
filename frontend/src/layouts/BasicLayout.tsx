import { LogoutOutlined, KeyOutlined } from '@ant-design/icons'
import { ProLayout } from '@ant-design/pro-components'
import { Dropdown } from 'antd'
import { useState } from 'react'
import { Link, Outlet, useLocation, useNavigate } from 'react-router-dom'
import ChatWidget from '../components/ChatWidget'
import IconByName from '../components/IconByName'
import PageTabs from '../components/PageTabs'
import { useAuthStore } from '../stores/auth'
import type { MenuNode } from '../types'
import ChangePasswordModal from './ChangePasswordModal'

interface ProRoute {
  path?: string
  name: string
  icon: React.ReactNode
  hideInMenu: boolean
  children?: ProRoute[]
}

function toProRoutes(menus: MenuNode[]): ProRoute[] {
  return menus
    .filter((m) => m.type !== 'B')
    .map((m) => ({
      path: m.path ?? undefined,
      name: m.name,
      icon: <IconByName name={m.icon} />,
      hideInMenu: m.visible !== 1,
      children: m.children?.length ? toProRoutes(m.children) : undefined,
    }))
}

export default function BasicLayout() {
  const me = useAuthStore((s) => s.me)!
  const logout = useAuthStore((s) => s.logout)
  const { pathname } = useLocation()
  const navigate = useNavigate()
  const [pwdOpen, setPwdOpen] = useState(false)

  return (
    <>
      <ProLayout
        layout="mix"
        title="进销存系统"
        logo={false}
        route={{ path: '/', children: toProRoutes(me.menus) }}
        location={{ pathname }}
        menuItemRender={(item, dom) => (item.path ? <Link to={item.path}>{dom}</Link> : dom)}
        avatarProps={{
          title: me.user.nickname,
          render: (_, dom) => (
            <Dropdown
              menu={{
                items: [
                  { key: 'pwd', icon: <KeyOutlined />, label: '修改密码', onClick: () => setPwdOpen(true) },
                  {
                    key: 'logout', icon: <LogoutOutlined />, label: '退出登录',
                    onClick: () => { logout(); navigate('/login') },
                  },
                ],
              }}
            >
              {dom}
            </Dropdown>
          ),
        }}
      >
        <div style={{ background: '#fff', borderRadius: 8, marginBottom: 12, padding: '2px 12px 0' }}>
          <PageTabs />
        </div>
        <Outlet />
      </ProLayout>
      <ChatWidget />
      <ChangePasswordModal open={pwdOpen} onClose={() => setPwdOpen(false)} />
    </>
  )
}
