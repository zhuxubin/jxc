import {
  ModalForm, PageContainer, ProFormRadio, ProFormSwitch, ProFormText, ProTable,
} from '@ant-design/pro-components'
import type { ActionType, ProColumns } from '@ant-design/pro-components'
import { App, Button, Space, Tag } from 'antd'
import type { JSX } from 'react'
import { useRef } from 'react'
import { createWarehouse, listWarehouses, updateWarehouse } from '../../../api/catalog'
import Auth from '../../../components/Auth'
import type { WarehouseInput, WarehouseOut } from '../../../types'

interface WarehouseFormValues {
  name: string
  code: string
  is_default: boolean
  status: 0 | 1
}

interface WarehouseFormProps {
  mode: 'create' | 'edit'
  warehouse?: WarehouseOut
  trigger: JSX.Element
  onSuccess: () => void
}

function WarehouseForm({ mode, warehouse, trigger, onSuccess }: WarehouseFormProps) {
  const { message } = App.useApp()
  const isEdit = mode === 'edit' && !!warehouse
  const initial: Partial<WarehouseFormValues> = isEdit
    ? {
        name: warehouse!.name,
        code: warehouse!.code,
        is_default: warehouse!.is_default === 1,
        status: warehouse!.status,
      }
    : { is_default: false, status: 1 }

  return (
    <ModalForm<WarehouseFormValues>
      title={isEdit ? '编辑仓库' : '新增仓库'}
      trigger={trigger}
      width={480}
      layout="vertical"
      modalProps={{ destroyOnHidden: true }}
      initialValues={initial}
      onFinish={async (v) => {
        const body: WarehouseInput = {
          name: v.name,
          code: v.code,
          is_default: v.is_default ? 1 : 0,
          status: v.status,
        }
        try {
          if (isEdit && warehouse) {
            await updateWarehouse(warehouse.id, body)
            message.success('保存成功')
          } else {
            await createWarehouse(body)
            message.success('新增成功')
          }
        } catch {
          return false
        }
        onSuccess()
        return true
      }}
    >
      <ProFormText name="name" label="名称" rules={[{ required: true, message: '请输入仓库名称' }]} />
      <ProFormText name="code" label="编码" rules={[{ required: true, message: '请输入仓库编码' }]} />
      <ProFormSwitch name="is_default" label="默认仓库" />
      <ProFormRadio.Group
        name="status"
        label="状态"
        options={[
          { label: '启用', value: 1 },
          { label: '停用', value: 0 },
        ]}
      />
    </ModalForm>
  )
}

export default function Page() {
  const actionRef = useRef<ActionType>()
  const reload = () => actionRef.current?.reload()

  const columns: ProColumns<WarehouseOut>[] = [
    { title: '名称', dataIndex: 'name' },
    { title: '编码', dataIndex: 'code' },
    {
      title: '默认',
      dataIndex: 'is_default',
      render: (_, r) => (r.is_default === 1 ? <Tag color="blue">默认</Tag> : '-'),
    },
    {
      title: '状态',
      dataIndex: 'status',
      valueEnum: {
        1: { text: '启用', status: 'Success' },
        0: { text: '停用', status: 'Default' },
      },
    },
    { title: '创建时间', dataIndex: 'created_at', valueType: 'dateTime' },
    {
      title: '操作',
      valueType: 'option',
      render: (_, r) => (
        <Space>
          <Auth code="base:warehouse:edit">
            <WarehouseForm mode="edit" warehouse={r} trigger={<a>编辑</a>} onSuccess={reload} />
          </Auth>
        </Space>
      ),
    },
  ]

  return (
    <PageContainer>
      <ProTable<WarehouseOut>
        rowKey="id"
        actionRef={actionRef}
        columns={columns}
        search={false}
        pagination={false}
        toolBarRender={() => [
          <Auth key="add" code="base:warehouse:add">
            <WarehouseForm mode="create" trigger={<Button type="primary">新增</Button>} onSuccess={reload} />
          </Auth>,
        ]}
        request={async () => {
          const data = await listWarehouses()
          return { data, success: true }
        }}
      />
    </PageContainer>
  )
}
