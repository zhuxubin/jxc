import { ModalForm, ProFormSelect, ProFormText } from '@ant-design/pro-components'
import { App } from 'antd'
import type { JSX } from 'react'
import { roleOptions } from '../../../api/roles'
import { createUser, resetUserPassword, setUserRoles, updateUser } from '../../../api/users'
import type { UserOut } from '../../../types'

const passwordRules = [
  { required: true, message: '请输入密码' },
  { min: 6, max: 64, message: '密码长度为 6-64 位' },
]

interface UserFormProps {
  mode: 'create' | 'edit'
  initialValues?: UserOut
  trigger: JSX.Element
  onSuccess: () => void
}

export default function UserForm({ mode, initialValues, trigger, onSuccess }: UserFormProps) {
  const { message } = App.useApp()
  const isEdit = mode === 'edit'
  return (
    <ModalForm<{ username: string; password: string; nickname: string; phone?: string; email?: string }>
      title={isEdit ? '编辑用户' : '新增用户'}
      trigger={trigger}
      width={480}
      layout="vertical"
      modalProps={{ destroyOnHidden: true }}
      initialValues={initialValues}
      onFinish={async (v) => {
        try {
          if (isEdit && initialValues) {
            await updateUser(initialValues.id, { nickname: v.nickname, phone: v.phone || null, email: v.email || null })
            message.success('保存成功')
          } else {
            await createUser({
              username: v.username,
              password: v.password,
              nickname: v.nickname,
              phone: v.phone || null,
              email: v.email || null,
            })
            message.success('新增成功')
          }
          onSuccess()
          return true
        } catch {
          return false
        }
      }}
    >
      <ProFormText
        name="username"
        label="用户名"
        disabled={isEdit}
        rules={[
          { required: true, message: '请输入用户名' },
          { min: 3, max: 64, message: '用户名长度为 3-64 位' },
          { pattern: /^[A-Za-z0-9_]+$/, message: '用户名只能包含字母、数字和下划线' },
        ]}
      />
      {!isEdit && <ProFormText.Password name="password" label="密码" rules={passwordRules} fieldProps={{ autoComplete: 'new-password' }} />}
      <ProFormText name="nickname" label="昵称" rules={[{ required: true, message: '请输入昵称' }]} />
      <ProFormText name="phone" label="手机" />
      <ProFormText name="email" label="邮箱" rules={[{ type: 'email', message: '邮箱格式不正确' }]} />
    </ModalForm>
  )
}

export function ResetPasswordForm({ user, trigger, onSuccess }: { user: UserOut; trigger: JSX.Element; onSuccess: () => void }) {
  const { message } = App.useApp()
  return (
    <ModalForm<{ password: string }>
      title={`重置密码：${user.username}`}
      trigger={trigger}
      width={420}
      layout="vertical"
      modalProps={{ destroyOnHidden: true }}
      onFinish={async (v) => {
        try {
          await resetUserPassword(user.id, v.password)
          message.success('密码已重置')
          onSuccess()
          return true
        } catch {
          return false
        }
      }}
    >
      <ProFormText.Password name="password" label="新密码" rules={passwordRules} fieldProps={{ autoComplete: 'new-password' }} />
    </ModalForm>
  )
}

export function withMissingRoles(
  opts: { label: string; value: number }[],
  assigned: number[],
): { label: string; value: number }[] {
  const have = new Set(opts.map((o) => o.value))
  const extra = assigned.filter((id) => !have.has(id)).map((id) => ({ label: `角色#${id}（已停用）`, value: id }))
  return [...opts, ...extra]
}

export function AssignRolesForm({ user, trigger, onSuccess }: { user: UserOut; trigger: JSX.Element; onSuccess: () => void }) {
  const { message } = App.useApp()
  return (
    <ModalForm<{ role_ids: number[] }>
      title={`分配角色：${user.username}`}
      trigger={trigger}
      width={420}
      layout="vertical"
      modalProps={{ destroyOnHidden: true }}
      initialValues={{ role_ids: user.role_ids }}
      onFinish={async (v) => {
        try {
          await setUserRoles(user.id, v.role_ids ?? [])
          message.success('角色已更新')
          onSuccess()
          return true
        } catch {
          return false
        }
      }}
    >
      <ProFormSelect
        name="role_ids"
        label="角色"
        mode="multiple"
        request={async () => withMissingRoles((await roleOptions()).map((r) => ({ label: r.name, value: r.id })), user.role_ids)}
      />
    </ModalForm>
  )
}
