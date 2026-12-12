import { PageContainer, ProTable } from '@ant-design/pro-components'
import type { ProColumns } from '@ant-design/pro-components'
import { Segmented } from 'antd'
import { useState } from 'react'
import { getSalesReport } from '../../../api/reports'
import type { DaySalesRow, SkuSalesRow } from '../../../types'

type GroupBy = 'day' | 'sku'
type SalesRow = DaySalesRow | SkuSalesRow

function isSkuRow(row: SalesRow): row is SkuSalesRow {
  return 'sku_id' in row
}

export default function Page() {
  const [groupBy, setGroupBy] = useState<GroupBy>('day')

  const rangeColumn: ProColumns<SalesRow> = {
    title: '日期区间',
    dataIndex: 'date_range',
    valueType: 'dateRange',
    hideInTable: true,
  }

  const dayColumns: ProColumns<SalesRow>[] = [
    { title: '日期', dataIndex: 'sales_date', valueType: 'date', hideInSearch: true, width: 140 },
    { title: '单数', dataIndex: 'order_count', hideInSearch: true, align: 'right', width: 100 },
    { title: '数量', dataIndex: 'qty', hideInSearch: true, align: 'right', width: 110 },
    {
      title: '金额',
      dataIndex: 'amount',
      valueType: 'money',
      hideInSearch: true,
      align: 'right',
      width: 130,
    },
  ]

  const skuColumns: ProColumns<SalesRow>[] = [
    { title: '商品', dataIndex: 'product_name', hideInSearch: true, ellipsis: true },
    { title: '规格', dataIndex: 'spec', hideInSearch: true },
    { title: '数量', dataIndex: 'qty', hideInSearch: true, align: 'right', width: 110 },
    {
      title: '金额',
      dataIndex: 'amount',
      valueType: 'money',
      hideInSearch: true,
      align: 'right',
      width: 130,
    },
    {
      title: '毛利（估算）',
      dataIndex: 'gross_profit',
      valueType: 'money',
      hideInSearch: true,
      align: 'right',
      width: 130,
      tooltip: '估算：销售金额 − 数量 × 规格当前参考进价',
    },
  ]

  const columns = [rangeColumn, ...(groupBy === 'sku' ? skuColumns : dayColumns)]

  return (
    <PageContainer>
      <ProTable<SalesRow>
        rowKey={(row) => (isSkuRow(row) ? `sku-${row.sku_id}` : row.sales_date)}
        columns={columns}
        params={{ group_by: groupBy }}
        pagination={false}
        search={{ labelWidth: 'auto' }}
        toolBarRender={() => [
          <Segmented
            key="group_by"
            value={groupBy}
            options={[
              { label: '按日', value: 'day' },
              { label: '按规格', value: 'sku' },
            ]}
            onChange={(value) => setGroupBy(value === 'sku' ? 'sku' : 'day')}
          />,
        ]}
        request={async (params) => {
          const range = params.date_range as [string, string] | undefined
          const rows = await getSalesReport({
            start_date: range?.[0] || undefined,
            end_date: range?.[1] || undefined,
            group_by: groupBy,
          })
          const data =
            groupBy === 'sku'
              ? rows.filter((row): row is SkuSalesRow => isSkuRow(row))
              : rows.filter((row): row is DaySalesRow => !isSkuRow(row))
          return { data, success: true }
        }}
      />
    </PageContainer>
  )
}
