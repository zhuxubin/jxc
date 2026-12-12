import { create } from 'zustand'

const STORAGE_KEY = 'jxc_tabs'

export interface PageTab {
  path: string
  title: string
}

export const HOME_TAB: PageTab = { path: '/', title: '首页' }

function load(): PageTab[] {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY)
    if (raw) {
      const parsed: unknown = JSON.parse(raw)
      if (Array.isArray(parsed)) {
        const valid = parsed.filter(
          (t): t is PageTab =>
            typeof t === 'object' && t !== null &&
            typeof (t as PageTab).path === 'string' &&
            typeof (t as PageTab).title === 'string',
        )
        // Home is always the first, fixed tab.
        return [HOME_TAB, ...valid.filter((t) => t.path !== '/')]
      }
    }
  } catch {
    // corrupted storage → fall back to the default
  }
  return [HOME_TAB]
}

function persist(tabs: PageTab[]): void {
  try {
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify(tabs))
  } catch {
    // storage unavailable (private mode / quota) → tabs still work in memory
  }
}

interface TabsState {
  tabs: PageTab[]
  /** Open (or focus) a tab; duplicate paths are ignored. */
  open: (path: string, title: string) => void
  /**
   * Close a tab. When it was the active one, returns the neighbour path to
   * navigate to; otherwise returns null.
   */
  close: (path: string, activePath: string) => string | null
  /** Keep home + the given path. */
  closeOthers: (path: string) => void
  /** Keep only home; returns '/' when the active tab was closed. */
  closeAll: (activePath: string) => string | null
  /**
   * Drop tabs the user can no longer access. Returns true when the active path
   * was removed and the caller should navigate home.
   */
  prune: (allowed: Set<string>, activePath: string) => boolean
  reset: () => void
}

export const useTabsStore = create<TabsState>((set, get) => ({
  tabs: load(),

  open: (path, title) => {
    if (path === '/' || get().tabs.some((t) => t.path === path)) return
    const next = [...get().tabs, { path, title }]
    set({ tabs: next })
    persist(next)
  },

  close: (path, activePath) => {
    if (path === '/') return null
    const tabs = get().tabs
    const index = tabs.findIndex((t) => t.path === path)
    if (index < 0) return null
    const next = tabs.filter((t) => t.path !== path)
    set({ tabs: next })
    persist(next)
    if (path !== activePath) return null
    return next[Math.min(index, next.length - 1)]?.path ?? '/'
  },

  closeOthers: (path) => {
    const next = path === '/' ? [HOME_TAB] : [HOME_TAB, ...get().tabs.filter((t) => t.path === path)]
    set({ tabs: next })
    persist(next)
  },

  closeAll: (activePath) => {
    set({ tabs: [HOME_TAB] })
    persist([HOME_TAB])
    return activePath === '/' ? null : '/'
  },

  prune: (allowed, activePath) => {
    const tabs = get().tabs
    const next = tabs.filter((t) => t.path === '/' || allowed.has(t.path))
    if (next.length !== tabs.length) {
      set({ tabs: next })
      persist(next)
    }
    return !next.some((t) => t.path === activePath)
  },

  reset: () => {
    set({ tabs: [HOME_TAB] })
    persist([HOME_TAB])
  },
}))
