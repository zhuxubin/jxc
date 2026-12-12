import { describe, expect, it } from 'vitest'
import type { MenuNode } from '../../../types'
import { computeHalfChecked, preservedParents, pruneOnToggle, withAncestors, toCheckedKeys, toSavedIds } from './permTree'

const n = (id: number, children: MenuNode[] = []): MenuNode => ({
  id, parent_id: null, type: children.length ? 'M' : 'B', name: `n${id}`, perm: null, path: null,
  component: null, icon: null, sort: 0, visible: 1, status: 1, is_builtin: false, children,
})
const P = 1, A = 2, B = 3
const tree = [n(P, [n(A), n(B)])]

describe('permTree', () => {
  it('drops partially selected parent', () => {
    expect(toCheckedKeys([P, A], tree)).toEqual([A])
  })
  it('keeps parent when all children saved', () => {
    const r = toCheckedKeys([P, A, B], tree)
    expect(r).toEqual(expect.arrayContaining([A, B]))
  })
  it('toSavedIds is the union', () => {
    expect(new Set(toSavedIds([A], [P]))).toEqual(new Set([A, P]))
  })
  it('handles 3 levels', () => {
    const t = [n(1, [n(2, [n(3), n(4)]), n(5)])]
    // 1,2,3 saved: 4 and 5 missing -> only leaf 3
    expect(toCheckedKeys([1, 2, 3], t)).toEqual([3])
    // 2,3,4 saved: 2 full, 1 not (5 missing)
    expect(new Set(toCheckedKeys([1, 2, 3, 4], t))).toEqual(new Set([2, 3, 4]))
    expect(new Set(toCheckedKeys([1, 2, 3, 4, 5], t))).toEqual(new Set([1, 2, 3, 4, 5]))
  })
  it('computeHalfChecked returns non-full ancestors', () => {
    const t = [n(1, [n(2, [n(3), n(4)]), n(5)])]
    expect(new Set(computeHalfChecked([3], t))).toEqual(new Set([1, 2]))
    expect(new Set(computeHalfChecked([3, 4], t))).toEqual(new Set([1]))
    expect(computeHalfChecked([], t)).toEqual([])
    expect(computeHalfChecked([3, 4, 5], t)).toEqual([])
  })
  it('preserves a saved parent with no saved children', () => {
    expect(toCheckedKeys([P], tree)).toEqual([])
    const pres = preservedParents([P], tree)
    expect(pres).toEqual([P])
    expect(toSavedIds([], [], pres)).toContain(P)
  })
  it('preserves saved dir and page when no buttons saved', () => {
    const t = [n(10, [n(11, [n(12), n(13)])])]
    const pres = preservedParents([10, 11], t)
    expect(new Set(pres)).toEqual(new Set([10, 11]))
    expect(new Set(toSavedIds([], [], pres))).toEqual(new Set([10, 11]))
  })
  it('does not preserve parents that have checked descendants', () => {
    expect(preservedParents([P, A], tree)).toEqual([])
  })
  it('pruneOnToggle', () => {
    const t = [n(1, [n(2, [n(3), n(4)])]), n(5, [n(6)])]
    expect(pruneOnToggle([2], 2, t)).toEqual([])
    expect(pruneOnToggle([2], 3, t)).toEqual([])
    expect(pruneOnToggle([1], 3, t)).toEqual([])
    expect(pruneOnToggle([2], 6, t)).toEqual([2])
  })
  it('withAncestors closes a 3-level set', () => {
    const t = [n(1, [n(2, [n(3), n(4)]), n(5)])]
    expect(new Set(withAncestors([3], t))).toEqual(new Set([1, 2, 3]))
    expect(new Set(withAncestors([5], t))).toEqual(new Set([1, 5]))
  })
  it('D>{P,Q}: toggling Q on then off keeps D and P', () => {
    const t = [n(1, [n(2, [n(4)]), n(3, [n(5)])])] // D=1, P=2, Q=3
    let pres = preservedParents([1, 2], t)
    expect(new Set(pres)).toEqual(new Set([1, 2]))
    pres = pruneOnToggle(pres, 3, t) // toggle Q: prunes D
    expect(pres).toEqual([2])
    // Q toggled off again: checked [], half []
    expect(new Set(withAncestors(toSavedIds([], [], pres), t))).toEqual(new Set([1, 2]))
  })
})
