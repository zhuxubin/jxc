import {
  ModalForm, ProFormDependency, ProFormDigit, ProFormRadio, ProFormSelect, ProFormSwitch,
  ProFormText, ProFormTreeSelect,
} from '@ant-design/pro-components'
import { App } from 'antd'
import type { JSX } from 'react'
import { useMemo } from 'react'
import { createMenu, updateMenu } from '../../../api/menus'
import type { MenuBody } from '../../../api/menus'
import IconByName, { iconNames } from '../../../components/IconByName'
import { useAuthStore } from '../../../stores/auth'
import type { MenuNode } from '../../../types'

interface MenuFormProps {
  mode: 'create' | 'edit'
  tree: MenuNode[]
  node?: MenuNode // edit target
  parentId?: number // create: default parent
  defaultType?: 'D' | 'M' | 'B'
  trigger: JSX.Element
  onSuccess: () => void
}

interface FormValues {
  parent_id: number
  type: 'D' | 'M' | 'B'
  name: string
  path?: string
  component?: string
  icon?: string
  perm?: string
  sort?: number
  visible: boolean
  status: boolean
}

interface TreeOpt {
  value: number
  title: string
  children?: TreeOpt[]
}

function parentOptions(nodes: MenuNode[], excludeId?: number): TreeOpt[] {
  return nodes
    .filter((n) => n.type !== 'B' && n.id !== excludeId)
    .map((n) => ({ value: n.id, title: n.name, children: parentOptions(n.children ?? [], excludeId) }))
}

export default function MenuForm({ mode, tree, node, parentId, defaultType, trigger, onSuccess }: MenuFormProps) {
  const { message } = App.useApp()
  const fetchMe = useAuthStore((s) => s.fetchMe)
  const isEdit = mode === 'edit' && !!node
  const builtin = isEdit && node!.is_builtin
  const options = useMemo(
    () => [{ value: 0, title: '根目录', children: parentOptions(tree, isEdit ? node!.id : undefined) }],
    [tree, isEdit, node],
  )
  const initial: Partial<FormValues> = isEdit
    ? {
        parent_id: node!.parent_id ?? 0,
        type: node!.type,
        name: node!.name,
        path: node!.path ?? undefined,
        component: node!.component ?? undefined,
        icon: node!.icon ?? undefined,
        perm: node!.perm ?? undefined,
        sort: node!.sort,
        visible: node!.visible === 1,
        status: node!.status === 1,
      }
    : { parent_id: parentId ?? 0, type: defaultType ?? 'D', sort: 0, visible: true, status: true }

  return (
    <ModalForm<FormValues>
      title={isEdit ? '编辑菜单' : '新增菜单'}
      trigger={trigger}
      width={520}
      layout="vertical"
      modalProps={{ destroyOnHidden: true }}
      initialValues={initial}
      onFinish={async (v) => {
        const t = builtin ? node!.type : v.type
        const body: MenuBody = {
          parent_id: v.parent_id ?? 0,
          type: t,
          name: v.name,
          perm: builtin ? (node!.perm ?? null) : t === 'D' ? null : v.perm?.trim() || null,
          path: t !== 'B' ? v.path || null : null,
          component: t === 'M' ? (builtin ? (node!.component ?? null) : v.component || null) : null,
          icon: t !== 'B' ? v.icon || null : null,
          sort: v.sort ?? 0,
          visible: v.visible ? 1 : 0,
          status: builtin && node!.type !== 'B' ? node!.status : v.status ? 1 : 0,
        }
        try {
          if (isEdit) {
            await updateMenu(node!.id, body)
            message.success('保存成功')
          } else {
            await createMenu(body)
            message.success('新增成功')
          }
        } catch {
          return false
        }
        onSuccess()
        try {
          await fetchMe()
        } catch {
          // sidebar refresh is best-effort
        }
        return true
      }}
    >
      <ProFormTreeSelect
        name="parent_id"
        label="上级菜单"
        rules={[{ required: true, message: '请选择上级菜单' }]}
        fieldProps={{ treeData: options, treeDefaultExpandAll: true, showSearch: true, treeNodeFilterProp: 'title' }}
      />
      <ProFormRadio.Group
        name="type"
        label="类型"
        disabled={builtin}
        extra={builtin ? '内置菜单的类型、权限码、组件和状态不可修改' : undefined}
        options={[
          { label: '目录', value: 'D' },
          { label: '页面', value: 'M' },
          { label: '按钮', value: 'B' },
        ]}
      />
      <ProFormText name="name" label="名称" rules={[{ required: true, message: '请输入名称' }]} />
      <ProFormDependency name={['type']}>
        {({ type }) => (
          <>
            {(type === 'D' || type === 'M') && (
              <ProFormText name="path" label="路由路径" rules={[{ required: true, message: '请输入路由路径' }]} />
            )}
            {type === 'M' && (
              <ProFormText name="component" label="组件" disabled={builtin} rules={[{ required: true, message: '请输入组件' }]} />
            )}
            {(type === 'D' || type === 'M') && (
              <ProFormSelect
                name="icon"
                label="图标"
                allowClear
                options={iconNames.map((n) => ({
                  value: n,
                  label: (
                    <span>
                      <IconByName name={n} /> {n}
                    </span>
                  ),
                }))}
              />
            )}
            {(type === 'B' || type === 'M') && (
              <ProFormText
                name="perm"
                label="权限码"
                disabled={builtin}
                placeholder={type === 'M' ? '可选，如 module:resource:list' : '请输入权限码'}
                rules={type === 'B' ? [{ required: true, message: '请输入权限码' }] : []}
              />
            )}
          </>
        )}
      </ProFormDependency>
      <ProFormDigit name="sort" label="排序" min={0} fieldProps={{ precision: 0 }} />
      <ProFormSwitch name="visible" label="显示" />
      <ProFormSwitch name="status" label="状态" disabled={builtin && node!.type !== 'B'} />
    </ModalForm>
  )
}
