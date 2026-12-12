import {
  ModalForm, PageContainer, ProFormRadio, ProFormText, ProFormTextArea, ProTable,
} from '@ant-design/pro-components'
import type { ActionType, ProColumns } from '@ant-design/pro-components'
import { App, Button, Popconfirm, Space } from 'antd'
import type { JSX } from 'react'
import { useRef } from 'react'
import { createSupplier, deleteSupplier, listSuppliers, updateSupplier } from '../../../api/catalog'
import Auth from '../../../components/Auth'
import type { SupplierInput, SupplierOut } from '../../../types'

interface SupplierFormValues {
  name: string
  contact?: string
  phone?: string
  address?: string
  remark?: string
  status: 0 | 1
}

interface SupplierFormProps {
  mode: 'create' | 'edit'
  supplier?: SupplierOut
  trigger: JSX.Element
  onSuccess: () => void
}

function SupplierForm({ mode, supplier, trigger, onSuccess }: SupplierFormProps) {
  const { message } = App.useApp()
  const isEdit = mode === 'edit' && !!supplier
  const initial: Partial<SupplierFormValues> = isEdit
    ? {
        name: supplier!.name,
        contact: supplier!.contact ?? undefined,
        phone: supplier!.phone ?? undefined,
        address: supplier!.address ?? undefined,
        remark: supplier!.remark ?? undefined,
        status: supplier!.status,
      }
    : { status: 1 }

  return (
    <ModalForm<SupplierFormValues>
      title={isEdit ? '编辑供应商' : '新增供应商'}
      trigger={trigger}
      width={520}
      layout="vertical"
      modalProps={{ destroyOnHidden: true }}
      initialValues={initial}
      onFinish={async (v) => {
        const body: SupplierInput = {
          name: v.name,
          contact: v.contact?.trim() || null,
          phone: v.phone?.trim() || null,
          address: v.address?.trim() || null,
          remark: v.remark?.trim() || null,
          status: v.status,
        }
        try {
          if (isEdit && supplier) {
            await updateSupplier(supplier.id, body)
            message.success('保存成功')
          } else {
            await createSupplier(body)
            message.success('新增成功')
          }
        } catch {
          return false
        }
        onSuccess()
        return true
      }}
    >
      <ProFormText name="name" label="名称" rules={[{ required: true, message: '请输入供应商名称' }]} />
      <ProFormText name="contact" label="联系人" />
      <ProFormText name="phone" label="电话" />
      <ProFormText name="address" label="地址" />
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

  const columns: ProColumns<SupplierOut>[] = [
    { title: '名称', dataIndex: 'name' },
    { title: '联系人', dataIndex: 'contact', hideInSearch: true },
    { title: '电话', dataIndex: 'phone', hideInSearch: true },
    { title: '地址', dataIndex: 'address', hideInSearch: true, ellipsis: true },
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
          <Auth code="base:supplier:edit">
            <SupplierForm mode="edit" supplier={r} trigger={<a>编辑</a>} onSuccess={reload} />
          </Auth>
          <Auth code="base:supplier:delete">
            <Popconfirm
              title="确定删除该供应商吗？"
              onConfirm={async () => {
                try {
                  await deleteSupplier(r.id)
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
      <ProTable<SupplierOut>
        rowKey="id"
        actionRef={actionRef}
        columns={columns}
        search={{ labelWidth: 'auto' }}
        toolBarRender={() => [
          <Auth key="add" code="base:supplier:add">
            <SupplierForm mode="create" trigger={<Button type="primary">新增</Button>} onSuccess={reload} />
          </Auth>,
        ]}
        request={async (params) => {
          const res = await listSuppliers({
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
