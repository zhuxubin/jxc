import { describe, expect, it } from 'vitest'
import { flattenPages, resolveUnmatched } from './utils'
import type { MenuNode } from '../types'

const n = (id: number, type: 'D' | 'M' | 'B', children: MenuNode[] = []): MenuNode => ({
  id, parent_id: null, type, name: String(id), perm: null, path: null, component: null,
  icon: null, sort: 0, visible: 1, status: 1, is_builtin: false, children,
})

describe('router utils', () => {
  it('resolveUnmatched', () => {
    expect(resolveUnmatched('/system/user')).toBe('403')
    expect(resolveUnmatched('/abc')).toBe('404')
  })
  it('flattenPages returns only M nodes from nested tree', () => {
    const tree = [n(1, 'D', [n(2, 'M'), n(3, 'D', [n(4, 'M')])]), n(5, 'M')]
    expect(flattenPages(tree).map((x) => x.id)).toEqual([2, 4, 5])
  })
})
