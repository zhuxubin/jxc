import {
  ModalForm, PageContainer, ProFormRadio, ProFormText, ProFormTextArea, ProTable,
} from '@ant-design/pro-components'
import type { ActionType, ProColumns } from '@ant-design/pro-components'
import { App, Button, Popconfirm, Space } from 'antd'
import type { JSX } from 'react'
import { useRef } from 'react'
import { createCustomer, deleteCustomer, listCustomers, updateCustomer } from '../../../api/catalog'
import Auth from '../../../components/Auth'
import type { CustomerInput, CustomerOut } from '../../../types'

interface CustomerFormValues {
  name: string
  phone?: string
  remark?: string
  status: 0 | 1
}

interface CustomerFormProps {
  mode: 'create' | 'edit'
  customer?: CustomerOut
  trigger: JSX.Element
  onSuccess: () => void
}

function CustomerForm({ mode, customer, trigger, onSuccess }: CustomerFormProps) {
  const { message } = App.useApp()
  const isEdit = mode === 'edit' && !!customer
  const initial: Partial<CustomerFormValues> = isEdit
    ? {
        name: customer!.name,
        phone: customer!.phone ?? undefined,
        remark: customer!.remark ?? undefined,
        status: customer!.status,
      }
    : { status: 1 }

  return (
    <ModalForm<CustomerFormValues>
      title={isEdit ? '编辑客户' : '新增客户'}
      trigger={trigger}
      width={520}
      layout="vertical"
      modalProps={{ destroyOnHidden: true }}
      initialValues={initial}
      onFinish={async (v) => {
        const body: CustomerInput = {
          name: v.name,
          phone: v.phone?.trim() || null,
          remark: v.remark?.trim() || null,
          status: v.status,
        }
        try {
          if (isEdit && customer) {
            await updateCustomer(customer.id, body)
            message.success('保存成功')
          } else {
            await createCustomer(body)
            message.success('新增成功')
          }
        } catch {
          return false
        }
        onSuccess()
        return true
      }}
    >
      <ProFormText name="name" label="名称" rules={[{ required: true, message: '请输入客户名称' }]} />
      <ProFormText name="phone" label="电话" />
      <ProFormTextArea name="remark" label="备注" />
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
  const { message } = App.useApp()
  const reload = () => actionRef.current?.reload()

  const columns: ProColumns<CustomerOut>[] = [
    { title: '名称', dataIndex: 'name' },
    { title: '电话', dataIndex: 'phone', hideInSearch: true },
    { title: '备注', dataIndex: 'remark', hideInSearch: true, ellipsis: true },
    {
      title: '状态',
      dataIndex: 'status',
      valueEnum: {
        1: { text: '启用', status: 'Success' },
        0: { text: '停用', status: 'Default' },
      },
    },
    { title: '创建时间', dataIndex: 'created_at', valueType: 'dateTime', hideInSearch: true },
    {
      title: '操作',
      valueType: 'option',
      render: (_, r) => (
        <Space>
          <Auth code="base:customer:edit">
            <CustomerForm mode="edit" customer={r} trigger={<a>编辑</a>} onSuccess={reload} />
          </Auth>
          <Auth code="base:customer:delete">
            <Popconfirm
              title="确定删除该客户吗？"
              onConfirm={async () => {
                try {
                  await deleteCustomer(r.id)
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
      <ProTable<CustomerOut>
        rowKey="id"
        actionRef={actionRef}
        columns={columns}
        search={{ labelWidth: 'auto' }}
        toolBarRender={() => [
          <Auth key="add" code="base:customer:add">
            <CustomerForm mode="create" trigger={<Button type="primary">新增</Button>} onSuccess={reload} />
          </Auth>,
        ]}
        request={async (params) => {
          const res = await listCustomers({
            page: params.current,
            page_size: params.pageSize,
            name: params.name || undefined,
            status:
              params.status === undefined || params.status === '' ? undefined : (Number(params.status) as 0 | 1),
          })
          return { data: res.items, total: res.total, success: true }
        }}
      />
    </PageContainer>
  )
}
