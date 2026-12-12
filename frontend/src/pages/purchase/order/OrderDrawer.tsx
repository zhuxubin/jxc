import {
  DrawerForm,
  ProForm,
  ProFormDatePicker,
  ProFormSelect,
  ProFormTextArea,
} from '@ant-design/pro-components'
import { App, Button, Descriptions, Drawer, InputNumber, Select, Table, Tag } from 'antd'
import type { TableProps } from 'antd'
import dayjs from 'dayjs'
import { cloneElement, useRef, useState } from 'react'
import type { JSX } from 'react'
import { supplierOptions } from '../../../api/catalog'
import { searchSkus } from '../../../api/product'
import { createPurchaseOrder, updatePurchaseOrder } from '../../../api/purchase'
import type { PurchaseOrderInput, PurchaseOrderOut, SkuSearchItem } from '../../../types'
import { lineAmount, round2, toBaseQty } from '../../../utils/money'

interface OrderLine {
  key: string
  sku_id?: number
  sku_label?: string
  unit: string
  ratio: number
  qty: number
  unit_price: number
}

function emptyLine(): OrderLine {
  return {
    key: `new-${Math.random().toString(36).slice(2)}`,
    unit: '',
    ratio: 1,
    qty: 1,
    unit_price: 0,
  }
}

function orderLines(order: PurchaseOrderOut): OrderLine[] {
  return order.items.map((item) => ({
    key: `item-${item.id}`,
    sku_id: item.sku_id,
    sku_label: `${item.sku_name} / ${item.spec}`,
    unit: item.unit,
    ratio: item.ratio,
    qty: item.qty,
    unit_price: item.unit_price,
  }))
}

interface SkuOption {
  label: string
  value: number
  item?: SkuSearchItem
}

interface SkuSelectProps {
  value?: number
  label?: string
  onChange?: (item: SkuSearchItem | undefined) => void
}

function SkuSelect({ value, label, onChange }: SkuSelectProps) {
  const [options, setOptions] = useState<SkuOption[]>([])
  const timer = useRef<number>()

  const handleSearch = (keyword: string) => {
    window.clearTimeout(timer.current)
    timer.current = window.setTimeout(async () => {
      try {
        const list = await searchSkus(keyword.trim() || undefined)
        setOptions(
          list.map((s) => ({
            label: `${s.product_name} / ${s.spec} (${s.code})`,
            value: s.id,
            item: s,
          })),
        )
      } catch {
        // toasted by the axios interceptor
      }
    }, 300)
  }

  const merged: SkuOption[] =
    value && !options.some((o) => o.value === value)
      ? [{ label: label ?? `规格#${value}`, value }, ...options]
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
      onChange={(v) => onChange?.(v ? merged.find((o) => o.value === v)?.item : undefined)}
      style={{ width: '100%' }}
    />
  )
}

interface ItemsTableProps {
  value: OrderLine[]
  onChange: (rows: OrderLine[]) => void
}

function ItemsTable({ value, onChange }: ItemsTableProps) {
  const update = (index: number, patch: Partial<OrderLine>) => {
    onChange(value.map((row, i) => (i === index ? { ...row, ...patch } : row)))
  }

  const handleSkuChange = (index: number, item: SkuSearchItem | undefined) => {
    if (!item) {
      update(index, { sku_id: undefined, sku_label: undefined, unit: '', ratio: 1 })
      return
    }
    update(index, {
      sku_id: item.id,
      sku_label: `${item.product_name} / ${item.spec} (${item.code})`,
      unit: item.purchase_unit ?? item.unit,
      ratio: item.purchase_ratio,
    })
  }

  const columns: TableProps<OrderLine>['columns'] = [
    {
      title: '商品规格',
      dataIndex: 'sku_id',
      width: 280,
      render: (_v, r, i) => (
        <SkuSelect value={r.sku_id} label={r.sku_label} onChange={(item) => handleSkuChange(i, item)} />
      ),
    },
    {
      title: '采购单位',
      dataIndex: 'unit',
      width: 90,
      render: (v: string) => v || '-',
    },
    {
      title: '数量',
      dataIndex: 'qty',
      width: 110,
      render: (v: number, _r, i) => (
        <InputNumber
          value={v}
          min={0}
          step={1}
          precision={2}
          style={{ width: '100%' }}
          onChange={(n) => update(i, { qty: n ?? 0 })}
        />
      ),
    },
    {
      title: '单价（箱价）',
      dataIndex: 'unit_price',
      width: 120,
      render: (v: number, _r, i) => (
        <InputNumber
          value={v}
          min={0}
          precision={2}
          style={{ width: '100%' }}
          onChange={(n) => update(i, { unit_price: n ?? 0 })}
        />
      ),
    },
    {
      title: '入库数量',
      width: 110,
      render: (_v, r) => toBaseQty(r.qty, r.ratio),
    },
    {
      title: '金额',
      width: 110,
      render: (_v, r) => `¥${lineAmount(r.qty, r.unit_price).toFixed(2)}`,
    },
    {
      title: '操作',
      width: 80,
      render: (_v, _r, i) => (
        <Button
          type="link"
          danger
          size="small"
          disabled={value.length <= 1}
          onClick={() => onChange(value.filter((_, j) => j !== i))}
        >
          删除
        </Button>
      ),
    },
  ]

  const total = round2(value.reduce((sum, row) => sum + lineAmount(row.qty, row.unit_price), 0))

  return (
    <div>
      <Table<OrderLine>
        rowKey="key"
        size="small"
        pagination={false}
        dataSource={value}
        columns={columns}
        scroll={{ x: 900 }}
        summary={() => (
          <Table.Summary.Row>
            <Table.Summary.Cell index={0} colSpan={5}>
              合计
            </Table.Summary.Cell>
            <Table.Summary.Cell index={1}>¥{total.toFixed(2)}</Table.Summary.Cell>
            <Table.Summary.Cell index={2} />
          </Table.Summary.Row>
        )}
      />
      <Button type="dashed" block style={{ marginTop: 8 }} onClick={() => onChange([...value, emptyLine()])}>
        添加明细
      </Button>
    </div>
  )
}

interface OrderDrawerProps {
  mode: 'create' | 'edit'
  order?: PurchaseOrderOut
  trigger: JSX.Element
  onSuccess: () => void
}

interface FormValues {
  supplier_id: number
  order_date: string
  remark?: string
}

export default function OrderDrawer({ mode, order, trigger, onSuccess }: OrderDrawerProps) {
  const { message } = App.useApp()
  const isEdit = mode === 'edit' && !!order
  const [lines, setLines] = useState<OrderLine[]>(() => (order ? orderLines(order) : [emptyLine()]))

  const initial: Partial<FormValues> = isEdit
    ? {
        supplier_id: order!.supplier_id,
        order_date: order!.order_date,
        remark: order!.remark ?? undefined,
      }
    : { order_date: dayjs().format('YYYY-MM-DD') }

  return (
    <DrawerForm<FormValues>
      title={isEdit ? '编辑采购单' : '新增采购单'}
      trigger={trigger}
      width="80%"
      layout="vertical"
      drawerProps={{ destroyOnHidden: true }}
      initialValues={initial}
      onOpenChange={(open) => {
        if (open) setLines(order ? orderLines(order) : [emptyLine()])
      }}
      onFinish={async (v) => {
        const rows = lines.filter((row) => row.sku_id != null)
        if (rows.length === 0) {
          message.error('请至少添加一条明细')
          return false
        }
        if (rows.some((row) => !row.qty || row.qty <= 0)) {
          message.error('采购数量必须大于 0')
          return false
        }
        if (rows.some((row) => row.unit_price < 0)) {
          message.error('单价不能为负数')
          return false
        }
        const body: PurchaseOrderInput = {
          supplier_id: v.supplier_id,
          order_date: dayjs(v.order_date).format('YYYY-MM-DD'),
          remark: v.remark?.trim() || null,
          items: rows.map((row) => ({
            sku_id: row.sku_id!,
            qty: row.qty,
            unit_price: row.unit_price,
          })),
        }
        try {
          if (isEdit && order) {
            await updatePurchaseOrder(order.id, body)
            message.success('保存成功')
          } else {
            await createPurchaseOrder(body)
            message.success('新增成功')
          }
          onSuccess()
          return true
        } catch {
          return false
        }
      }}
    >
      <ProForm.Group>
        <ProFormSelect
          name="supplier_id"
          label="供应商"
          width="sm"
          showSearch
          rules={[{ required: true, message: '请选择供应商' }]}
          fieldProps={{ optionFilterProp: 'label' }}
          request={async () => {
            const list = (await supplierOptions()).map((o) => ({ label: o.name, value: o.id }))
            if (isEdit && order && !list.some((o) => o.value === order.supplier_id)) {
              list.unshift({ label: `${order.supplier_name}（已停用）`, value: order.supplier_id })
            }
            return list
          }}
        />
        <ProFormDatePicker
          name="order_date"
          label="单据日期"
          width="sm"
          rules={[{ required: true, message: '请选择单据日期' }]}
        />
      </ProForm.Group>
      <ProFormTextArea name="remark" label="备注" />
      <ProForm.Item label="采购明细" required>
        <ItemsTable value={lines} onChange={setLines} />
      </ProForm.Item>
    </DrawerForm>
  )
}

interface OrderDetailDrawerProps {
  order: PurchaseOrderOut
  trigger: JSX.Element
}

export function OrderDetailDrawer({ order, trigger }: OrderDetailDrawerProps) {
  const [open, setOpen] = useState(false)
  const columns: TableProps<PurchaseOrderOut['items'][number]>['columns'] = [
    { title: '商品名称', dataIndex: 'sku_name', ellipsis: true },
    { title: '规格', dataIndex: 'spec' },
    { title: '采购单位', dataIndex: 'unit', width: 90 },
    { title: '数量', dataIndex: 'qty', width: 90 },
    { title: '换算率', dataIndex: 'ratio', width: 90 },
    { title: '入库数量', dataIndex: 'base_qty', width: 100 },
    { title: '单价', dataIndex: 'unit_price', width: 100 },
    { title: '金额', dataIndex: 'amount', width: 110, render: (v: number) => `¥${v.toFixed(2)}` },
    { title: '已退数量', dataIndex: 'returned_base_qty', width: 100 },
  ]

  return (
    <>
      {cloneElement(trigger, { onClick: () => setOpen(true) })}
      <Drawer
        title={`采购单 ${order.order_no}`}
        width="70%"
        open={open}
        onClose={() => setOpen(false)}
      >
        <Descriptions
          size="small"
          column={2}
          bordered
          style={{ marginBottom: 16 }}
          items={[
            { key: 'no', label: '单号', children: order.order_no },
            { key: 'supplier', label: '供应商', children: order.supplier_name },
            { key: 'date', label: '单据日期', children: order.order_date },
            {
              key: 'status',
              label: '状态',
              children:
                order.status === 1 ? <Tag color="success">已审核</Tag> : <Tag>草稿</Tag>,
            },
            { key: 'total', label: '合计金额', children: `¥${order.total_amount.toFixed(2)}` },
            { key: 'remark', label: '备注', children: order.remark || '-' },
          ]}
        />
        <Table<PurchaseOrderOut['items'][number]>
          rowKey="id"
          size="small"
          pagination={false}
          dataSource={order.items}
          columns={columns}
          scroll={{ x: 900 }}
        />
      </Drawer>
    </>
  )
}
