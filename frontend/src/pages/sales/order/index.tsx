import { PageContainer, ProTable } from '@ant-design/pro-components'
import type { ActionType, ProColumns } from '@ant-design/pro-components'
import { App, Button, Popconfirm, Space, Tag } from 'antd'
import { useRef } from 'react'
import { customerOptions } from '../../../api/catalog'
import { auditSalesOrder, deleteSalesOrder, listSalesOrders } from '../../../api/sales'
import Auth from '../../../components/Auth'
import type { PayMethod, SalesOrderOut } from '../../../types'
import ReturnDrawer from '../return/ReturnDrawer'
import OrderDrawer, { OrderDetailDrawer } from './OrderDrawer'

const PAY_METHOD_LABEL: Record<PayMethod, string> = {
  cash: '现金',
  wechat: '微信',
  alipay: '支付宝',
  bank: '银行转账',
}

export default function Page() {
  const actionRef = useRef<ActionType>()
  const { message } = App.useApp()
  const reload = () => actionRef.current?.reload()

  const columns: ProColumns<SalesOrderOut>[] = [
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
    { title: '单号', dataIndex: 'order_no', hideInSearch: true },
    {
      title: '客户',
      dataIndex: 'customer_name',
      hideInSearch: true,
      ellipsis: true,
      render: (_, r) => r.customer_name || '散客',
    },
    { title: '单据日期', dataIndex: 'sales_date', valueType: 'date', hideInSearch: true },
    {
      title: '合计',
      dataIndex: 'total_amount',
      valueType: 'money',
      align: 'right',
      hideInSearch: true,
    },
    {
      title: '折扣',
      dataIndex: 'discount_amount',
      valueType: 'money',
      align: 'right',
      hideInSearch: true,
    },
    {
      title: '应付',
      dataIndex: 'payable_amount',
      valueType: 'money',
      align: 'right',
      hideInSearch: true,
    },
    {
      title: '实收',
      dataIndex: 'paid_amount',
      valueType: 'money',
      align: 'right',
      hideInSearch: true,
    },
    {
      title: '支付方式',
      dataIndex: 'pay_method',
      hideInSearch: true,
      render: (_, r) => PAY_METHOD_LABEL[r.pay_method],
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
          <OrderDetailDrawer order={r} trigger={<a>查看</a>} />
          {r.status === 0 && (
            <>
              <Auth code="sales:order:edit">
                <OrderDrawer mode="edit" order={r} trigger={<a>编辑</a>} onSuccess={reload} />
              </Auth>
              <Auth code="sales:order:audit">
                <Popconfirm
                  title="确定审核该销售单吗？审核后将出库且不可修改"
                  onConfirm={async () => {
                    try {
                      await auditSalesOrder(r.id)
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
              <Auth code="sales:order:edit">
                <Popconfirm
                  title="确定删除该销售单吗？"
                  onConfirm={async () => {
                    try {
                      await deleteSalesOrder(r.id)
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
          {r.status === 1 && (
            <Auth code="sales:return:add">
              <ReturnDrawer order={r} trigger={<a>退货</a>} onSuccess={reload} />
            </Auth>
          )}
        </Space>
      ),
    },
  ]

  return (
    <PageContainer>
      <ProTable<SalesOrderOut>
        rowKey="id"
        actionRef={actionRef}
        columns={columns}
        search={{ labelWidth: 'auto' }}
        toolBarRender={() => [
          <Auth key="add" code="sales:order:add">
            <OrderDrawer
              mode="create"
              trigger={<Button type="primary">新增销售单</Button>}
              onSuccess={reload}
            />
          </Auth>,
        ]}
        request={async (params) => {
          const range = params.date_range as [string, string] | undefined
          const res = await listSalesOrders({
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
