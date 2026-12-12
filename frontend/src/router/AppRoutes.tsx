import { Button, Result, Spin } from 'antd'
import { Suspense, useEffect, useState } from 'react'
import { Navigate, Route, Routes, useLocation } from 'react-router-dom'
import BasicLayout from '../layouts/BasicLayout'
import Forbidden from '../pages/exception/403'
import NotFound from '../pages/exception/404'
import Home from '../pages/home'
import LoginPage from '../pages/login'
import { useAuthStore } from '../stores/auth'
import { componentRegistry } from './registry'
import { flattenPages, resolveUnmatched } from './utils'

const FullSpin = () => <Spin size="large" style={{ display: 'block', margin: '30vh auto' }} />

function RequireAuth({ children }: { children: React.ReactNode }) {
  const token = useAuthStore((s) => s.token)
  const me = useAuthStore((s) => s.me)
  const fetchMe = useAuthStore((s) => s.fetchMe)
  const { pathname, search } = useLocation()
  const [failed, setFailed] = useState(false)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    if (token && !me) {
      setFailed(false)
      fetchMe().catch(() => setFailed(true))
    }
  }, [token, me, fetchMe, attempt])

  if (!token) {
    return <Navigate to={'/login?redirect=' + encodeURIComponent(pathname + search)} replace />
  }
  if (!me) {
    // a 401 clears the token via the store, which redirects above
    return failed ? (
      <Result status="error" title="加载用户信息失败"
        extra={<Button type="primary" onClick={() => setAttempt((a) => a + 1)}>重试</Button>} />
    ) : <FullSpin />
  }
  return <>{children}</>
}

function Unmatched() {
  const { pathname } = useLocation()
  return resolveUnmatched(pathname) === '403' ? <Forbidden /> : <NotFound />
}

export default function AppRoutes() {
  const menus = useAuthStore((s) => s.me?.menus)
  const pages = flattenPages(menus ?? []).filter((p) => p.path)
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route element={<RequireAuth><BasicLayout /></RequireAuth>}>
        <Route path="/" element={<Home />} />
        {pages.map((p) => {
          const C = p.component ? componentRegistry[p.component] : undefined
          return (
            <Route key={p.id} path={p.path!}
              element={C ? <Suspense fallback={<FullSpin />}><C /></Suspense> : <NotFound />} />
          )
        })}
        <Route path="*" element={<Unmatched />} />
      </Route>
    </Routes>
  )
}
