import { PageContainer, ProTable } from '@ant-design/pro-components'
import type { ProColumns } from '@ant-design/pro-components'
import { Typography } from 'antd'
import { categoryOptions } from '../../../api/catalog'
import { listStock } from '../../../api/stock'
import type { StockListItem } from '../../../types'

const { Text } = Typography

export default function Page() {
  const columns: ProColumns<StockListItem>[] = [
    { title: '关键词', dataIndex: 'keyword', hideInTable: true },
    {
      title: '分类',
      dataIndex: 'category_id',
      valueType: 'select',
      hideInTable: true,
      fieldProps: { showSearch: true, optionFilterProp: 'label' },
      request: async () => (await categoryOptions()).map((o) => ({ label: o.name, value: o.id })),
    },
    {
      title: '仅低于下限',
      dataIndex: 'below_lower',
      valueType: 'switch',
      hideInTable: true,
    },
    { title: '商品', dataIndex: 'product_name', hideInSearch: true, ellipsis: true },
    { title: '规格编码', dataIndex: 'sku_code', hideInSearch: true, copyable: true },
    { title: '规格', dataIndex: 'spec', hideInSearch: true },
    { title: '单位', dataIndex: 'unit', hideInSearch: true, width: 80 },
    {
      title: '现存量',
      dataIndex: 'qty',
      hideInSearch: true,
      align: 'right',
      width: 110,
      render: (_, r) =>
        r.qty < r.stock_lower ? (
          <Text type="danger">{r.qty}</Text>
        ) : (
          <Text>{r.qty}</Text>
        ),
    },
    {
      title: '库存下限',
      dataIndex: 'stock_lower',
      hideInSearch: true,
      align: 'right',
      width: 110,
    },
  ]

  return (
    <PageContainer>
      <ProTable<StockListItem>
        rowKey="sku_id"
        columns={columns}
        search={{ labelWidth: 'auto' }}
        request={async (params) => {
          const res = await listStock({
            page: params.current,
            page_size: params.pageSize,
            keyword: params.keyword || undefined,
            category_id: params.category_id ? Number(params.category_id) : undefined,
            below_lower: params.below_lower === true,
          })
          return { data: res.items, total: res.total, success: true }
        }}
      />
    </PageContainer>
  )
}
