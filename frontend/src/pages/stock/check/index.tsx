import { PageContainer, ProTable } from '@ant-design/pro-components'
import type { ActionType, ProColumns } from '@ant-design/pro-components'
import { App, Button, Popconfirm, Space, Tag } from 'antd'
import { useRef } from 'react'
import { auditStockCheck, deleteStockCheck, listStockChecks } from '../../../api/stock'
import Auth from '../../../components/Auth'
import type { StockCheckOut } from '../../../types'
import CheckDrawer from './CheckDrawer'

export default function Page() {
  const actionRef = useRef<ActionType>()
  const { message } = App.useApp()
  const reload = () => actionRef.current?.reload()

  const columns: ProColumns<StockCheckOut>[] = [
    { title: '单号', dataIndex: 'keyword', hideInTable: true },
    {
      title: '类型',
      dataIndex: 'check_type',
      valueType: 'select',
      hideInTable: false,
      valueEnum: {
        0: { text: '普通盘点' },
        1: { text: '期初建账' },
      },
      render: (_, r) =>
        r.check_type === 1 ? <Tag color="purple">期初建账</Tag> : <Tag color="blue">普通盘点</Tag>,
    },
    {
      title: '状态',
      dataIndex: 'status',
      valueEnum: {
        0: { text: '草稿' },
        1: { text: '已审核', status: 'Success' },
      },
      render: (_, r) => (r.status === 1 ? <Tag color="success">已审核</Tag> : <Tag>草稿</Tag>),
    },
    { title: '日期区间', dataIndex: 'date_range', valueType: 'dateRange', hideInTable: true },
    { title: '单号', dataIndex: 'check_no', hideInSearch: true },
    {
      title: '盘点日期',
      dataIndex: 'check_date',
      valueType: 'date',
      hideInSearch: true,
      width: 120,
    },
    { title: '明细数', dataIndex: 'items', hideInSearch: true, width: 90, render: (_, r) => r.items.length },
    { title: '备注', dataIndex: 'remark', hideInSearch: true, ellipsis: true },
    { title: '创建时间', dataIndex: 'created_at', valueType: 'dateTime', hideInSearch: true },
    {
      title: '操作',
      valueType: 'option',
      width: 180,
      render: (_, r) => (
        <Space>
          <CheckDrawer mode="view" check={r} trigger={<a>查看</a>} onSuccess={reload} />
          {r.status === 0 && (
            <>
              <Auth code="stock:check:edit">
                <CheckDrawer mode="edit" check={r} trigger={<a>编辑</a>} onSuccess={reload} />
              </Auth>
              <Auth code="stock:check:audit">
                <Popconfirm
                  title="确定完成该盘点单吗？完成后将按差异调整库存且不可修改"
                  onConfirm={async () => {
                    try {
                      await auditStockCheck(r.id)
                      message.success('盘点完成')
                    } catch {
                      // toasted by the axios interceptor
                    }
                    reload()
                  }}
                >
                  <a>审核</a>
                </Popconfirm>
              </Auth>
              <Auth code="stock:check:edit">
                <Popconfirm
                  title="确定删除该盘点单吗？"
                  onConfirm={async () => {
                    try {
                      await deleteStockCheck(r.id)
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
      <ProTable<StockCheckOut>
        rowKey="id"
        actionRef={actionRef}
        columns={columns}
        search={{ labelWidth: 'auto' }}
        toolBarRender={() => [
          <Auth key="add" code="stock:check:add">
            <CheckDrawer
              mode="create"
              trigger={<Button type="primary">新增盘点</Button>}
              onSuccess={reload}
            />
          </Auth>,
        ]}
        request={async (params) => {
          const range = params.date_range as [string, string] | undefined
          const res = await listStockChecks({
            page: params.current,
            page_size: params.pageSize,
            keyword: params.keyword || undefined,
            status:
              params.status === undefined || params.status === ''
                ? undefined
                : (Number(params.status) as 0 | 1),
            check_type:
              params.check_type === undefined || params.check_type === ''
                ? undefined
                : (Number(params.check_type) as 0 | 1),
            start_date: range?.[0] || undefined,
            end_date: range?.[1] || undefined,
          })
          return { data: res.items, total: res.total, success: true }
        }}
      />
    </PageContainer>
  )
}
