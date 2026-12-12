import { PageContainer, ProTable } from '@ant-design/pro-components'
import type { ProColumns } from '@ant-design/pro-components'
import { Typography } from 'antd'
import { categoryOptions } from '../../../api/catalog'
import { getInoutReport } from '../../../api/reports'
import type { InoutReportRow } from '../../../types'

export default function Page() {
  const columns: ProColumns<InoutReportRow>[] = [
    { title: '关键词', dataIndex: 'keyword', hideInTable: true },
    {
      title: '分类',
      dataIndex: 'category_id',
      valueType: 'select',
      hideInTable: true,
      fieldProps: { showSearch: true, optionFilterProp: 'label' },
      request: async () => (await categoryOptions()).map((o) => ({ label: o.name, value: o.id })),
    },
    { title: '日期区间', dataIndex: 'date_range', valueType: 'dateRange', hideInTable: true },
    { title: '商品', dataIndex: 'product_name', hideInSearch: true, ellipsis: true },
    { title: '规格', dataIndex: 'spec', hideInSearch: true },
    { title: '单位', dataIndex: 'unit', hideInSearch: true, width: 80 },
    { title: '期初', dataIndex: 'opening_qty', hideInSearch: true, align: 'right', width: 100 },
    { title: '入库', dataIndex: 'in_qty', hideInSearch: true, align: 'right', width: 100 },
    { title: '出库', dataIndex: 'out_qty', hideInSearch: true, align: 'right', width: 100 },
    { title: '期末', dataIndex: 'closing_qty', hideInSearch: true, align: 'right', width: 110 },
    {
      title: '采购金额',
      dataIndex: 'purchase_amount',
      valueType: 'money',
      hideInSearch: true,
      align: 'right',
      width: 120,
    },
    {
      title: '销售金额',
      dataIndex: 'sales_amount',
      valueType: 'money',
      hideInSearch: true,
      align: 'right',
      width: 120,
    },
  ]

  return (
    <PageContainer>
      <Typography.Paragraph type="secondary">期末 = 期初 + 入库 − 出库</Typography.Paragraph>
      <ProTable<InoutReportRow>
        rowKey="sku_id"
        columns={columns}
        pagination={false}
        search={{ labelWidth: 'auto' }}
        request={async (params) => {
          const range = params.date_range as [string, string] | undefined
          const data = await getInoutReport({
            start_date: range?.[0] || undefined,
            end_date: range?.[1] || undefined,
            category_id: params.category_id ? Number(params.category_id) : undefined,
            keyword: params.keyword || undefined,
          })
          return { data, success: true }
        }}
      />
    </PageContainer>
  )
}
