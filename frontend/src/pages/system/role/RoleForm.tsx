import { ModalForm, ProFormDigit, ProFormRadio, ProFormText, ProFormTextArea } from '@ant-design/pro-components'
import { App } from 'antd'
import type { JSX } from 'react'
import { createRole, updateRole } from '../../../api/roles'
import type { RoleOut } from '../../../types'

interface RoleFormProps {
  mode: 'create' | 'edit'
  initialValues?: RoleOut
  trigger: JSX.Element
  onSuccess: () => void
}

interface FormValues {
  name: string
  code: string
  sort: number
  status: number
  remark?: string
}

export default function RoleForm({ mode, initialValues, trigger, onSuccess }: RoleFormProps) {
  const { message } = App.useApp()
  const isEdit = mode === 'edit'
  return (
    <ModalForm<FormValues>
      title={isEdit ? '编辑角色' : '新增角色'}
      trigger={trigger}
      width={480}
      layout="vertical"
      modalProps={{ destroyOnHidden: true }}
      initialValues={initialValues ?? { sort: 0, status: 1 }}
      onFinish={async (v) => {
        try {
          if (isEdit && initialValues) {
            await updateRole(initialValues.id, {
              name: v.name,
              sort: v.sort ?? 0,
              status: v.status,
              remark: v.remark || null,
            })
            message.success('保存成功')
          } else {
            await createRole({
              name: v.name,
              code: v.code,
              sort: v.sort ?? 0,
              status: v.status,
              remark: v.remark || null,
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
      <ProFormText name="name" label="名称" rules={[{ required: true, message: '请输入名称' }]} />
      <ProFormText
        name="code"
        label="编码"
        disabled={isEdit}
        rules={[
          { required: true, message: '请输入编码' },
          { min: 2, max: 64, message: '编码长度为 2-64 位' },
          { pattern: /^[A-Za-z0-9_]+$/, message: '编码只能包含字母、数字和下划线' },
        ]}
      />
      <ProFormDigit name="sort" label="排序" min={0} fieldProps={{ precision: 0 }} />
      <ProFormRadio.Group
        name="status"
        label="状态"
        options={[
          { label: '启用', value: 1 },
          { label: '停用', value: 0 },
        ]}
      />
      <ProFormTextArea name="remark" label="备注" />
    </ModalForm>
  )
}
