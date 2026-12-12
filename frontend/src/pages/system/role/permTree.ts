import type { MenuNode } from '../../../types'

/**
 * Keep only leaves and fully-checked parents. Passing a half-checked parent
 * as checked would make antd Tree select all of its children.
 */
export function toCheckedKeys(savedIds: number[], tree: MenuNode[]): number[] {
  const saved = new Set(savedIds)
  const out: number[] = []
  const walk = (node: MenuNode): boolean => {
    if (node.children.length === 0) {
      const ok = saved.has(node.id)
      if (ok) out.push(node.id)
      return ok
    }
    const full = node.children.map(walk).every(Boolean)
    if (full) out.push(node.id)
    return full
  }
  tree.forEach(walk)
  return out
}

export function toSavedIds(checked: number[], halfChecked: number[], preserved: number[] = []): number[] {
  return Array.from(new Set([...checked, ...halfChecked, ...preserved]))
}

/**
 * Saved non-leaf nodes with no checked descendant: the tree would show them as
 * unchecked and the save would silently drop them.
 */
export function preservedParents(savedIds: number[], tree: MenuNode[]): number[] {
  const saved = new Set(savedIds)
  const checked = new Set(toCheckedKeys(savedIds, tree))
  const out: number[] = []
  const walk = (node: MenuNode): boolean => {
    // returns whether node or any descendant is checked
    let any = checked.has(node.id)
    for (const c of node.children) if (walk(c)) any = true
    if (node.children.length > 0 && saved.has(node.id) && !any) out.push(node.id)
    return any
  }
  tree.forEach(walk)
  return out
}

/** Drop preserved ids that are the toggled node, its ancestors or its descendants. */
export function pruneOnToggle(preserved: number[], toggledKey: number, tree: MenuNode[]): number[] {
  const related = new Set<number>()
  const collect = (node: MenuNode) => {
    related.add(node.id)
    node.children.forEach(collect)
  }
  const find = (nodes: MenuNode[], trail: number[]): boolean => {
    for (const n of nodes) {
      if (n.id === toggledKey) {
        trail.forEach((id) => related.add(id))
        collect(n)
        return true
      }
      if (find(n.children, [...trail, n.id])) return true
    }
    return false
  }
  find(tree, [])
  return preserved.filter((id) => !related.has(id))
}

/** Ancestors that have some, but not all, descendants checked. */
export function computeHalfChecked(checked: number[], tree: MenuNode[]): number[] {
  const set = new Set(checked)
  const out: number[] = []
  const walk = (node: MenuNode): { any: boolean; full: boolean } => {
    if (node.children.length === 0) {
      const ok = set.has(node.id)
      return { any: ok, full: ok }
    }
    const rs = node.children.map(walk)
    const any = rs.some((r) => r.any)
    const full = rs.every((r) => r.full)
    if (any && !full) out.push(node.id)
    return { any, full }
  }
  tree.forEach(walk)
  return out
}

/** Add every ancestor of each id so the saved set is ancestor-closed. */
export function withAncestors(ids: number[], tree: MenuNode[]): number[] {
  const want = new Set(ids)
  const out = new Set(ids)
  const walk = (node: MenuNode, trail: number[]) => {
    if (want.has(node.id)) trail.forEach((a) => out.add(a))
    node.children.forEach((c) => walk(c, [...trail, node.id]))
  }
  tree.forEach((n) => walk(n, []))
  return Array.from(out)
}
