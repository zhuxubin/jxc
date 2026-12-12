import { PageContainer, ProTable } from '@ant-design/pro-components'
import type { ActionType, ProColumns } from '@ant-design/pro-components'
import { App, Button, Popconfirm, Space } from 'antd'
import { useEffect, useRef, useState } from 'react'
import { categoryOptions } from '../../../api/catalog'
import { listProducts, setProductStatus } from '../../../api/product'
import Auth from '../../../components/Auth'
import type { ProductOut } from '../../../types'
import ProductForm from './ProductForm'

export default function Page() {
  const actionRef = useRef<ActionType>()
  const { message } = App.useApp()
  const [categoryNames, setCategoryNames] = useState<Record<number, string>>({})
  const reload = () => actionRef.current?.reload()

  useEffect(() => {
    categoryOptions()
      .then((list) => setCategoryNames(Object.fromEntries(list.map((o) => [o.id, o.name]))))
      .catch(() => undefined)
  }, [])

  const columns: ProColumns<ProductOut>[] = [
    { title: '名称/编码', dataIndex: 'keyword', hideInTable: true },
    { title: '商品编码', dataIndex: 'code', hideInSearch: true },
    { title: '商品名称', dataIndex: 'name', hideInSearch: true, ellipsis: true },
    {
      title: '分类',
      dataIndex: 'category_id',
      valueType: 'select',
      fieldProps: { showSearch: true, optionFilterProp: 'label' },
      request: async () => (await categoryOptions()).map((o) => ({ label: o.name, value: o.id })),
      render: (_, r) => categoryNames[r.category_id] ?? `分类#${r.category_id}`,
    },
    { title: '品牌', dataIndex: 'brand', hideInSearch: true },
    { title: '基本单位', dataIndex: 'unit', hideInSearch: true },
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
          <Auth code="base:product:edit">
            <ProductForm mode="edit" product={r} trigger={<a>编辑</a>} onSuccess={reload} />
          </Auth>
          <Auth code="base:product:status">
            <Popconfirm
              title={r.status === 1 ? '确定停用该商品吗？' : '确定启用该商品吗？'}
              onConfirm={async () => {
                try {
                  await setProductStatus(r.id, r.status === 1 ? 0 : 1)
                  message.success('状态已更新')
                } catch {
                  // toasted by the axios interceptor
                }
                reload()
              }}
            >
              <a>{r.status === 1 ? '停用' : '启用'}</a>
            </Popconfirm>
          </Auth>
        </Space>
      ),
    },
  ]

  return (
    <PageContainer>
      <ProTable<ProductOut>
        rowKey="id"
        actionRef={actionRef}
        columns={columns}
        search={{ labelWidth: 'auto' }}
        toolBarRender={() => [
          <Auth key="add" code="base:product:add">
            <ProductForm mode="create" trigger={<Button type="primary">新增</Button>} onSuccess={reload} />
          </Auth>,
        ]}
        request={async (params) => {
          const res = await listProducts({
            page: params.current,
            page_size: params.pageSize,
            keyword: params.keyword || undefined,
            category_id: params.category_id ? Number(params.category_id) : undefined,
            status:
              params.status === undefined || params.status === '' ? undefined : (Number(params.status) as 0 | 1),
          })
          return { data: res.items, total: res.total, success: true }
        }}
      />
    </PageContainer>
  )
}
