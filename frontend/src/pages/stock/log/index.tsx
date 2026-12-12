import { PageContainer, ProTable } from '@ant-design/pro-components'
import type { ProColumns } from '@ant-design/pro-components'
import { Select, Tag, Typography } from 'antd'
import { useEffect, useRef, useState } from 'react'
import { searchSkus } from '../../../api/product'
import { listStockLogs } from '../../../api/stock'
import type { StockLogItem } from '../../../types'

const { Text } = Typography

const BIZ_TYPE_COLOR: Record<string, string> = {
  采购入库: 'green',
  采购退货: 'orange',
  销售出库: 'blue',
  销售退货: 'gold',
  盘盈: 'cyan',
  盘亏: 'red',
  期初建账: 'purple',
}

interface SkuOption {
  label: string
  value: number
}

function SkuSearchSelect({
  value,
  onChange,
}: {
  value?: number
  onChange?: (value?: number) => void
}) {
  const [options, setOptions] = useState<SkuOption[]>([])
  const timer = useRef<number>()

  const load = (keyword?: string) => {
    searchSkus(keyword)
      .then((list) => {
        const next = list.map((s) => ({
          label: `${s.product_name} / ${s.spec} (${s.code})`,
          value: s.id,
        }))
        setOptions((prev) => {
          const merged = [...next]
          for (const old of prev) {
            if (!merged.some((o) => o.value === old.value)) merged.push(old)
          }
          return merged
        })
      })
      .catch(() => undefined)
  }

  useEffect(() => {
    load()
    return () => window.clearTimeout(timer.current)
  }, [])

  const handleSearch = (keyword: string) => {
    window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => load(keyword.trim() || undefined), 300)
  }

  const merged: SkuOption[] =
    value && !options.some((o) => o.value === value)
      ? [{ label: `规格#${value}`, value }, ...options]
      : options

  return (
    <Select<number>
      showSearch
      allowClear
      placeholder="搜索商品名称/编码/规格"
      filterOption={false}
      value={value}
      options={merged}
      onSearch={handleSearch}
      onChange={(v) => onChange?.(v)}
      style={{ width: '100%' }}
    />
  )
}

export default function Page() {
  const columns: ProColumns<StockLogItem>[] = [
    {
      title: '商品规格',
      dataIndex: 'sku_id',
      hideInTable: true,
      renderFormItem: () => <SkuSearchSelect />,
    },
    {
      title: '类型',
      dataIndex: 'biz_type',
      valueType: 'select',
      width: 110,
      valueEnum: {
        采购入库: { text: '采购入库' },
        采购退货: { text: '采购退货' },
        销售出库: { text: '销售出库' },
        销售退货: { text: '销售退货' },
        盘盈: { text: '盘盈' },
        盘亏: { text: '盘亏' },
        期初建账: { text: '期初建账' },
      },
      render: (_, r) => <Tag color={BIZ_TYPE_COLOR[r.biz_type]}>{r.biz_type}</Tag>,
    },
    { title: '单号', dataIndex: 'biz_no' },
    { title: '商品', dataIndex: 'product_name', hideInSearch: true, ellipsis: true },
    { title: '规格编码', dataIndex: 'sku_code', hideInSearch: true, width: 120 },
    { title: '规格', dataIndex: 'spec', hideInSearch: true, ellipsis: true },
    { title: '日期区间', dataIndex: 'date_range', valueType: 'dateRange', hideInTable: true },
    { title: '日期', dataIndex: 'biz_date', valueType: 'date', hideInSearch: true, width: 120 },
    {
      title: '变化量',
      dataIndex: 'change_qty',
      hideInSearch: true,
      align: 'right',
      width: 100,
      render: (_, r) => {
        if (r.change_qty > 0) return <Text type="success">{`+${r.change_qty}`}</Text>
        if (r.change_qty < 0) return <Text type="danger">{r.change_qty}</Text>
        return <Text>{r.change_qty}</Text>
      },
    },
    {
      title: '变动前',
      dataIndex: 'before_qty',
      hideInSearch: true,
      align: 'right',
      width: 100,
    },
    {
      title: '变动后',
      dataIndex: 'after_qty',
      hideInSearch: true,
      align: 'right',
      width: 100,
    },
    { title: '备注', dataIndex: 'remark', hideInSearch: true, ellipsis: true },
  ]

  return (
    <PageContainer>
      <ProTable<StockLogItem>
        rowKey="id"
        columns={columns}
        search={{ labelWidth: 'auto' }}
        request={async (params) => {
          const range = params.date_range as [string, string] | undefined
          const res = await listStockLogs({
            page: params.current,
            page_size: params.pageSize,
            sku_id: params.sku_id ? Number(params.sku_id) : undefined,
            biz_type: params.biz_type || undefined,
            biz_no: params.biz_no || undefined,
            start_date: range?.[0] || undefined,
            end_date: range?.[1] || undefined,
          })
          return { data: res.items, total: res.total, success: true }
        }}
      />
    </PageContainer>
  )
}
