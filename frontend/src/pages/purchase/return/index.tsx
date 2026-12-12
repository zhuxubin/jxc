import { PageContainer, ProTable } from '@ant-design/pro-components'
import type { ActionType, ProColumns } from '@ant-design/pro-components'
import { App, Button, Popconfirm, Space, Tag } from 'antd'
import { useRef } from 'react'
import { supplierOptions } from '../../../api/catalog'
import {
  auditPurchaseReturn,
  deletePurchaseReturn,
  listPurchaseReturns,
} from '../../../api/purchase'
import Auth from '../../../components/Auth'
import type { PurchaseReturnOut } from '../../../types'
import ReturnDrawer, { ReturnDetailDrawer } from './ReturnDrawer'

export default function Page() {
  const actionRef = useRef<ActionType>()
  const { message } = App.useApp()
  const reload = () => actionRef.current?.reload()

  const columns: ProColumns<PurchaseReturnOut>[] = [
    { title: '单号/供应商', dataIndex: 'keyword', hideInTable: true },
    {
      title: '供应商',
      dataIndex: 'supplier_id',
      valueType: 'select',
      hideInTable: true,
      fieldProps: { showSearch: true, optionFilterProp: 'label' },
      request: async () => (await supplierOptions()).map((o) => ({ label: o.name, value: o.id })),
    },
    { title: '日期区间', dataIndex: 'date_range', valueType: 'dateRange', hideInTable: true },
    { title: '退货单号', dataIndex: 'return_no', hideInSearch: true },
    { title: '原采购单', dataIndex: 'purchase_order_no', hideInSearch: true },
    { title: '供应商', dataIndex: 'supplier_name', hideInSearch: true, ellipsis: true },
    { title: '退货日期', dataIndex: 'return_date', valueType: 'date', hideInSearch: true },
    {
      title: '金额',
      dataIndex: 'total_amount',
      valueType: 'money',
      align: 'right',
      hideInSearch: true,
    },
    {
      title: '状态',
      dataIndex: 'status',
      valueEnum: {
        0: { text: '草稿' },
        1: { text: '已审核', status: 'Success' },
      },
      render: (_, r) =>
        r.status === 1 ? <Tag color="success">已审核</Tag> : <Tag>草稿</Tag>,
    },
    { title: '备注', dataIndex: 'remark', hideInSearch: true, ellipsis: true },
    { title: '创建时间', dataIndex: 'created_at', valueType: 'dateTime', hideInSearch: true },
    {
      title: '操作',
      valueType: 'option',
      render: (_, r) => (
        <Space>
          <ReturnDetailDrawer ret={r} trigger={<a>查看</a>} />
          {r.status === 0 && (
            <>
              <Auth code="purchase:return:edit">
                <ReturnDrawer ret={r} trigger={<a>编辑</a>} onSuccess={reload} />
              </Auth>
              <Auth code="purchase:return:audit">
                <Popconfirm
                  title="确定审核该退货单吗？审核后将扣减库存且不可修改"
                  onConfirm={async () => {
                    try {
                      await auditPurchaseReturn(r.id)
                      message.success('审核成功')
                    } catch {
                      // toasted by the axios interceptor
                    }
                    reload()
                  }}
                >
                  <a>审核</a>
                </Popconfirm>
              </Auth>
              <Auth code="purchase:return:edit">
                <Popconfirm
                  title="确定删除该退货单吗？"
                  onConfirm={async () => {
                    try {
                      await deletePurchaseReturn(r.id)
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
            </>
          )}
        </Space>
      ),
    },
  ]

  return (
    <PageContainer>
      <ProTable<PurchaseReturnOut>
        rowKey="id"
        actionRef={actionRef}
        columns={columns}
        search={{ labelWidth: 'auto' }}
        toolBarRender={() => [
          <Auth key="add" code="purchase:return:add">
            <ReturnDrawer trigger={<Button type="primary">新增退货单</Button>} onSuccess={reload} />
          </Auth>,
        ]}
        request={async (params) => {
          const range = params.date_range as [string, string] | undefined
          const res = await listPurchaseReturns({
            page: params.current,
            page_size: params.pageSize,
            keyword: params.keyword || undefined,
            supplier_id: params.supplier_id ? Number(params.supplier_id) : undefined,
            status:
              params.status === undefined || params.status === ''
                ? undefined
                : (Number(params.status) as 0 | 1),
            start_date: range?.[0] || undefined,
            end_date: range?.[1] || undefined,
          })
          return { data: res.items, total: res.total, success: true }
        }}
      />
    </PageContainer>
  )
}
