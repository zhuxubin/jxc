import { create } from 'zustand'
import { fetchMe as apiFetchMe, login as apiLogin } from '../api/auth'
import { onUnauthorized, TOKEN_KEY } from '../api/client'
import type { Me } from '../types'
import { useTabsStore } from './tabs'

interface AuthState {
  token: string | null
  me: Me | null
  login: (username: string, password: string) => Promise<void>
  fetchMe: () => Promise<void>
  logout: () => void
}

export const useAuthStore = create<AuthState>((set) => ({
  token: localStorage.getItem(TOKEN_KEY),
  me: null,
  login: async (username, password) => {
    const token = await apiLogin(username, password)
    localStorage.setItem(TOKEN_KEY, token)
    set({ token })
    try {
      set({ me: await apiFetchMe() })
    } catch (e) {
      useAuthStore.getState().logout()
      throw e
    }
  },
  fetchMe: async () => {
    set({ me: await apiFetchMe() })
  },
  logout: () => {
    localStorage.removeItem(TOKEN_KEY)
    set({ token: null, me: null })
    // Tabs are per-user; never leak them to the next login.
    useTabsStore.getState().reset()
  },
}))

onUnauthorized(() => useAuthStore.getState().logout())
