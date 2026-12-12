import axios from 'axios'
import { message } from 'antd'

export const TOKEN_KEY = 'jxc_token'

let unauthorizedHandler: (() => void) | null = null
/** Registered by the auth store to clear its state on 401 (avoids an import cycle). */
export function onUnauthorized(cb: () => void) {
  unauthorizedHandler = cb
}

export const client = axios.create({ baseURL: '/api' })

client.interceptors.request.use((config) => {
  const token = localStorage.getItem(TOKEN_KEY)
  if (token) config.headers.Authorization = `Bearer ${token}`
  return config
})

client.interceptors.response.use(
  (res) => res,
  (error) => {
    const status = error.response?.status
    if (status === 401) {
      const isLoginReq = error.config?.url === '/auth/login'
      const onLoginPage = window.location.pathname === '/login'
      localStorage.removeItem(TOKEN_KEY)
      unauthorizedHandler?.()
      if (!isLoginReq && !onLoginPage) {
        const here = window.location.pathname + window.location.search
        window.location.assign('/login?redirect=' + encodeURIComponent(here))
        return Promise.reject(error)
      }
    }
    const detail = error.response?.data?.detail
    message.error(typeof detail === 'string' ? detail : '请求失败')
    return Promise.reject(error)
  },
)
