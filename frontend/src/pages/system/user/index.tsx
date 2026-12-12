import { PageContainer, ProTable } from '@ant-design/pro-components'
import type { ActionType, ProColumns } from '@ant-design/pro-components'
import { App, Button, Popconfirm, Space, Switch } from 'antd'
import { useRef } from 'react'
import { deleteUser, listUsers, setUserStatus } from '../../../api/users'
import Auth from '../../../components/Auth'
import { usePermission } from '../../../hooks/usePermission'
import { useAuthStore } from '../../../stores/auth'
import type { UserOut } from '../../../types'
import UserForm, { AssignRolesForm, ResetPasswordForm } from './UserForm'

export default function Page() {
  const actionRef = useRef<ActionType>()
  const { message } = App.useApp()
  const { hasPerm } = usePermission()
  const currentId = useAuthStore((s) => s.me?.user.id)
  const meIsSuper = useAuthStore((s) => s.me?.user.is_superuser) ?? false
  const reload = () => actionRef.current?.reload()

  const columns: ProColumns<UserOut>[] = [
    { title: '用户名', dataIndex: 'username' },
    { title: '昵称', dataIndex: 'nickname', hideInSearch: true },
    { title: '手机', dataIndex: 'phone', hideInSearch: true },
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
          disabled={!hasPerm('system:user:edit') || r.is_superuser || r.id === currentId}
          onChange={async (checked) => {
            try {
              await setUserStatus(r.id, checked ? 1 : 0)
              message.success('状态已更新')
            } catch {
              // toasted by the axios interceptor
            }
            reload()
          }}
        />
      ),
    },
    { title: '创建时间', dataIndex: 'created_at', valueType: 'dateTime', hideInSearch: true },
    {
      title: '操作',
      valueType: 'option',
      render: (_, r) => (
        <Space>
          <Auth code="system:user:edit">
            <UserForm mode="edit" initialValues={r} trigger={<a>编辑</a>} onSuccess={reload} />
          </Auth>
          {(meIsSuper || !r.is_superuser) && (
            <>
              <Auth code="system:user:reset-pwd">
                <ResetPasswordForm user={r} trigger={<a>重置密码</a>} onSuccess={reload} />
              </Auth>
              <Auth code="system:user:assign-role">
                <AssignRolesForm user={r} trigger={<a>分配角色</a>} onSuccess={reload} />
              </Auth>
            </>
          )}
          {!r.is_superuser && r.id !== currentId && (
            <Auth code="system:user:delete">
              <Popconfirm
                title="确定删除该用户吗？"
                onConfirm={async () => {
                  try {
                    await deleteUser(r.id)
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
          )}
        </Space>
      ),
    },
  ]

  return (
    <PageContainer>
      <ProTable<UserOut>
        rowKey="id"
        actionRef={actionRef}
        columns={columns}
        search={{ labelWidth: 'auto' }}
        toolBarRender={() => [
          <Auth key="add" code="system:user:add">
            <UserForm mode="create" trigger={<Button type="primary">新增</Button>} onSuccess={reload} />
          </Auth>,
        ]}
        request={async (params) => {
          const res = await listUsers({
            page: params.current,
            page_size: params.pageSize,
            username: params.username || undefined,
            status: params.status === undefined || params.status === '' ? undefined : Number(params.status),
          })
          return { data: res.items, total: res.total, success: true }
        }}
      />
    </PageContainer>
  )
}
