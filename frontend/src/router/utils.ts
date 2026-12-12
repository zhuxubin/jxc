import type { MenuNode } from '../types'
import { componentRegistry } from './registry'

export function flattenPages(menus: MenuNode[]): MenuNode[] {
  return menus.flatMap((m) => [...(m.type === 'M' ? [m] : []), ...flattenPages(m.children ?? [])])
}

export function resolveUnmatched(pathname: string): '403' | '404' {
  return pathname.slice(1) in componentRegistry ? '403' : '404'
}
