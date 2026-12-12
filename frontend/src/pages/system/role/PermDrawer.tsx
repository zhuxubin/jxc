import { Alert, App, Button, Drawer, Space, Spin, Tag, Tree, Typography } from 'antd'
import type { DataNode } from 'antd/es/tree'
import type { Key } from 'react'
import { useEffect, useMemo, useState } from 'react'
import { menuTree } from '../../../api/menus'
import { getRoleMenus, setRoleMenus } from '../../../api/roles'
import type { MenuNode, RoleOut } from '../../../types'
import { computeHalfChecked, preservedParents, pruneOnToggle, toCheckedKeys, toSavedIds, withAncestors } from './permTree'

function toTreeData(nodes: MenuNode[], preserved: Set<number>): DataNode[] {
  return nodes.map((n) => ({
    key: n.id,
    title: (
      <>
        {n.name}
        {n.type === 'B' && n.perm && (
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {' '}
            {n.perm}
          </Typography.Text>
        )}
        {n.status === 0 && '（已停用）'}
        {preserved.has(n.id) && (
          <Tag style={{ marginLeft: 8 }} color="blue">
            （仅页面）
          </Tag>
        )}
      </>
    ),
    children: toTreeData(n.children, preserved),
  }))
}

interface PermDrawerProps {
  role: RoleOut | null
  onClose: () => void
}

export default function PermDrawer({ role, onClose }: PermDrawerProps) {
  const { message } = App.useApp()
  const [tree, setTree] = useState<MenuNode[]>([])
  const [preserved, setPreserved] = useState<number[]>([])
  const [loaded, setLoaded] = useState(false)
  const [loadError, setLoadError] = useState(false)
  const [reloadKey, setReloadKey] = useState(0)
  const [checked, setChecked] = useState<number[]>([])
  const [half, setHalf] = useState<number[]>([])
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    if (!role) return
    let cancelled = false
    setLoading(true)
    setLoaded(false)
    setLoadError(false)
    setTree([])
    Promise.all([menuTree(), getRoleMenus(role.id)])
      .then(([tree, ids]) => {
        if (cancelled) return
        const c = toCheckedKeys(ids, tree)
        setTree(tree)
        setPreserved(preservedParents(ids, tree))
        setChecked(c)
        setHalf(computeHalfChecked(c, tree))
        setLoaded(true)
      })
      .catch(() => {
        if (!cancelled) setLoadError(true)
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [role, reloadKey])

  const treeData = useMemo(() => toTreeData(tree, new Set(preserved)), [tree, preserved])

  const save = async () => {
    if (!role) return
    setSaving(true)
    try {
      await setRoleMenus(role.id, withAncestors(toSavedIds(checked, half, preserved), tree))
      message.success('权限已保存')
      onClose()
    } catch {
      // toasted by the axios interceptor
    } finally {
      setSaving(false)
    }
  }

  return (
    <Drawer
      open={!!role}
      width={480}
      title={`分配权限 - ${role?.name ?? ''}`}
      onClose={onClose}
      destroyOnHidden
      footer={
        <Space style={{ float: 'right' }}>
          <Button onClick={onClose}>取消</Button>
          <Button type="primary" loading={saving} disabled={loading || !loaded} onClick={save}>
            保存
          </Button>
        </Space>
      }
    >
      {loadError && (
        <Alert
          type="error"
          message="加载失败"
          action={
            <Button size="small" onClick={() => setReloadKey((k) => k + 1)}>
              重试
            </Button>
          }
        />
      )}
      <Spin spinning={loading}>
        {treeData.length > 0 && (
          <Tree
            checkable
            defaultExpandAll
            treeData={treeData}
            checkedKeys={checked}
            onCheck={(keys, info) => {
              setChecked((Array.isArray(keys) ? keys : keys.checked) as number[])
              setHalf((info.halfCheckedKeys ?? []) as Key[] as number[])
              setPreserved((pr) => pruneOnToggle(pr, info.node.key as number, tree))
            }}
          />
        )}
      </Spin>
    </Drawer>
  )
}
