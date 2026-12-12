import { PageContainer, ProTable } from '@ant-design/pro-components'
import type { ActionType, ProColumns } from '@ant-design/pro-components'
import { App, Button, Popconfirm, Space, Switch } from 'antd'
import { useRef, useState } from 'react'
import { deleteRole, listRoles, setRoleStatus } from '../../../api/roles'
import Auth from '../../../components/Auth'
import { usePermission } from '../../../hooks/usePermission'
import type { RoleOut } from '../../../types'
import PermDrawer from './PermDrawer'
import RoleForm from './RoleForm'

export default function Page() {
  const actionRef = useRef<ActionType>()
  const { message } = App.useApp()
  const { hasPerm } = usePermission()
  const [permRole, setPermRole] = useState<RoleOut | null>(null)
  const reload = () => actionRef.current?.reload()

  const columns: ProColumns<RoleOut>[] = [
    { title: '名称', dataIndex: 'name' },
    { title: '编码', dataIndex: 'code', hideInSearch: true },
    { title: '排序', dataIndex: 'sort', hideInSearch: true },
    {
      title: '状态',
      dataIndex: 'status',
      valueEnum: {
        1: { text: '启用', status: 'Success' },
        0: { text: '停用', status: 'Default' },
      },
      render: (_, r) => (
        <Switch
          checked={r.status === 1}
          disabled={!hasPerm('system:role:edit')}
          onChange={async (checked) => {
            try {
              await setRoleStatus(r.id, checked ? 1 : 0)
              message.success('状态已更新')
            } catch {
              // toasted by the axios interceptor
            }
            reload()
          }}
        />
      ),
    },
    { title: '备注', dataIndex: 'remark', hideInSearch: true, ellipsis: true },
    { title: '创建时间', dataIndex: 'created_at', valueType: 'dateTime', hideInSearch: true },
    {
      title: '操作',
      valueType: 'option',
      render: (_, r) => (
        <Space>
          <Auth code="system:role:edit">
            <RoleForm mode="edit" initialValues={r} trigger={<a>编辑</a>} onSuccess={reload} />
          </Auth>
          <Auth code="system:role:assign-perm">
            <a onClick={() => setPermRole(r)}>分配权限</a>
          </Auth>
          <Auth code="system:role:delete">
            <Popconfirm
              title="确定删除该角色吗？"
              onConfirm={async () => {
                try {
                  await deleteRole(r.id)
                  message.success('删除成功')
                } catch {
                  // toasted by the axios interceptor
                }
                reload()
              }}
            >
              <a>删除</a>
            </Popconfirm>
          </Auth>
        </Space>
      ),
    },
  ]

  return (
    <PageContainer>
      <ProTable<RoleOut>
        rowKey="id"
        actionRef={actionRef}
        columns={columns}
        search={{ labelWidth: 'auto' }}
        toolBarRender={() => [
          <Auth key="add" code="system:role:add">
            <RoleForm mode="create" trigger={<Button type="primary">新增</Button>} onSuccess={reload} />
          </Auth>,
        ]}
        request={async (params) => {
          const res = await listRoles({
            page: params.current,
            page_size: params.pageSize,
            name: params.name || undefined,
            status: params.status === undefined || params.status === '' ? undefined : Number(params.status),
          })
          return { data: res.items, total: res.total, success: true }
        }}
      />
      <PermDrawer role={permRole} onClose={() => setPermRole(null)} />
    </PageContainer>
  )
}
