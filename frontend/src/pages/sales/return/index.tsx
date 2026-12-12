import { PageContainer, ProTable } from '@ant-design/pro-components'
import type { ActionType, ProColumns } from '@ant-design/pro-components'
import { App, Popconfirm, Space, Tag } from 'antd'
import { useRef } from 'react'
import { customerOptions } from '../../../api/catalog'
import { auditSalesReturn, deleteSalesReturn, listSalesReturns } from '../../../api/sales'
import Auth from '../../../components/Auth'
import type { SalesReturnOut } from '../../../types'
import ReturnDrawer, { ReturnDetailDrawer } from './ReturnDrawer'

export default function Page() {
  const actionRef = useRef<ActionType>()
  const { message } = App.useApp()
  const reload = () => actionRef.current?.reload()

  const columns: ProColumns<SalesReturnOut>[] = [
    { title: '单号/客户', dataIndex: 'keyword', hideInTable: true },
    {
      title: '客户',
      dataIndex: 'customer_id',
      valueType: 'select',
      hideInTable: true,
      fieldProps: { showSearch: true, optionFilterProp: 'label' },
      request: async () => (await customerOptions()).map((o) => ({ label: o.name, value: o.id })),
    },
    { title: '日期区间', dataIndex: 'date_range', valueType: 'dateRange', hideInTable: true },
    { title: '退货单号', dataIndex: 'return_no', hideInSearch: true },
    { title: '原销售单', dataIndex: 'sales_order_no', hideInSearch: true },
    {
      title: '客户',
      dataIndex: 'customer_name',
      hideInSearch: true,
      ellipsis: true,
      render: (_, r) => r.customer_name || '散客',
    },
    { title: '退货日期', dataIndex: 'return_date', valueType: 'date', hideInSearch: true },
    {
      title: '退货金额',
      dataIndex: 'total_amount',
      valueType: 'money',
      align: 'right',
      hideInSearch: true,
    },
    {
      title: '退款金额',
      dataIndex: 'refund_amount',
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
              <Auth code="sales:return:edit">
                <ReturnDrawer ret={r} trigger={<a>编辑</a>} onSuccess={reload} />
              </Auth>
              <Auth code="sales:return:audit">
                <Popconfirm
                  title="确定审核该退货单吗？审核后将退回库存且不可修改"
                  onConfirm={async () => {
                    try {
                      await auditSalesReturn(r.id)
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
              <Auth code="sales:return:edit">
                <Popconfirm
                  title="确定删除该退货单吗？"
                  onConfirm={async () => {
                    try {
                      await deleteSalesReturn(r.id)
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
      <ProTable<SalesReturnOut>
        rowKey="id"
        actionRef={actionRef}
        columns={columns}
        search={{ labelWidth: 'auto' }}
        request={async (params) => {
          const range = params.date_range as [string, string] | undefined
          const res = await listSalesReturns({
            page: params.current,
            page_size: params.pageSize,
            keyword: params.keyword || undefined,
            customer_id: params.customer_id ? Number(params.customer_id) : undefined,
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
