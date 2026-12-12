import {
  DrawerForm,
  ProForm,
  ProFormDatePicker,
  ProFormDigit,
  ProFormTextArea,
} from '@ant-design/pro-components'
import { App, Button, Descriptions, Drawer, InputNumber, Table, Tag, Typography } from 'antd'
import type { TableProps } from 'antd'
import dayjs from 'dayjs'
import { cloneElement, useRef, useState } from 'react'
import type { JSX } from 'react'
import {
  auditSalesReturn,
  createSalesReturn,
  listSalesReturnable,
  updateSalesReturn,
} from '../../../api/sales'
import Auth from '../../../components/Auth'
import type {
  SalesOrderOut,
  SalesReturnInput,
  SalesReturnOut,
  SalesReturnableItem,
} from '../../../types'
import { lineAmount, round2 } from '../../../utils/money'

interface ReturnLine {
  sales_order_item_id: number
  sku_name: string
  spec: string
  unit_price: number
  max_qty: number
  qty: number
  checked: boolean
}

function buildLines(items: SalesReturnableItem[], existing?: SalesReturnOut): ReturnLine[] {
  const existingMap = new Map((existing?.items ?? []).map((item) => [item.sales_order_item_id, item]))
  return items.map((item) => {
    const prev = existingMap.get(item.sales_order_item_id)
    return {
      sales_order_item_id: item.sales_order_item_id,
      sku_name: item.sku_name,
      spec: item.spec,
      unit_price: prev ? prev.unit_price : item.unit_price,
      max_qty: item.remaining_qty,
      qty: prev ? prev.qty : item.remaining_qty,
      // 编辑草稿时只保留原草稿已选中的行，其余可退行不默认勾选（避免误追加）
      checked: existing ? !!prev : item.remaining_qty > 0,
    }
  })
}

interface LinesTableProps {
  lines: ReturnLine[]
  loading: boolean
  onChange: (lines: ReturnLine[]) => void
}

function LinesTable({ lines, loading, onChange }: LinesTableProps) {
  const update = (index: number, patch: Partial<ReturnLine>) => {
    onChange(lines.map((line, i) => (i === index ? { ...line, ...patch } : line)))
  }

  const columns: TableProps<ReturnLine>['columns'] = [
    { title: '商品名称', dataIndex: 'sku_name', ellipsis: true },
    { title: '规格', dataIndex: 'spec' },
    {
      title: '单价',
      dataIndex: 'unit_price',
      width: 90,
      render: (v: number) => `¥${v.toFixed(2)}`,
    },
    { title: '可退数量', dataIndex: 'max_qty', width: 100 },
    {
      title: '退货数量',
      dataIndex: 'qty',
      width: 120,
      render: (v: number, r, i) => (
        <InputNumber
          value={v}
          min={0}
          max={r.max_qty}
          precision={2}
          disabled={!r.checked}
          style={{ width: '100%' }}
          onChange={(n) => update(i, { qty: n ?? 0 })}
        />
      ),
    },
    {
      title: '金额',
      width: 110,
      align: 'right',
      render: (_v, r) => `¥${lineAmount(r.qty, r.unit_price).toFixed(2)}`,
    },
  ]

  const checked = lines.filter((line) => line.checked)
  const total = round2(checked.reduce((sum, line) => sum + lineAmount(line.qty, line.unit_price), 0))

  return (
    <Table<ReturnLine>
      rowKey="sales_order_item_id"
      size="small"
      loading={loading}
      pagination={false}
      dataSource={lines}
      columns={columns}
      scroll={{ x: 760 }}
      rowSelection={{
        selectedRowKeys: checked.map((line) => line.sales_order_item_id),
        onChange: (keys) =>
          onChange(
            lines.map((line) => ({
              ...line,
              checked: keys.includes(line.sales_order_item_id),
            })),
          ),
        getCheckboxProps: (line) => ({ disabled: line.max_qty <= 0 }),
      }}
      summary={() =>
        checked.length > 0 ? (
          <Table.Summary.Row>
            <Table.Summary.Cell index={0} />
            <Table.Summary.Cell index={1} colSpan={4}>
              退货合计
            </Table.Summary.Cell>
            <Table.Summary.Cell index={2}>¥{total.toFixed(2)}</Table.Summary.Cell>
          </Table.Summary.Row>
        ) : null
      }
    />
  )
}

interface ReturnDrawerProps {
  order?: SalesOrderOut
  ret?: SalesReturnOut
  trigger: JSX.Element
  onSuccess: () => void
}

interface FormValues {
  return_date: string
  refund_amount?: number
  remark?: string
}

export default function ReturnDrawer({ order, ret, trigger, onSuccess }: ReturnDrawerProps) {
  const { message } = App.useApp()
  const orderId = order?.id ?? ret?.sales_order_id
  const orderLabel = order
    ? `${order.order_no} / ${order.customer_name || '散客'}`
    : ret
      ? `${ret.sales_order_no} / ${ret.customer_name || '散客'}`
      : '-'
  const [lines, setLines] = useState<ReturnLine[]>([])
  const [loading, setLoading] = useState(false)
  const auditRef = useRef(false)

  const initial: Partial<FormValues> = {
    return_date: ret?.return_date ?? dayjs().format('YYYY-MM-DD'),
    refund_amount: ret?.refund_amount,
    remark: ret?.remark ?? undefined,
  }

  const loadLines = async (id: number, existing?: SalesReturnOut) => {
    setLoading(true)
    try {
      const items = await listSalesReturnable(id)
      setLines(buildLines(items, existing))
    } catch {
      setLines([])
    } finally {
      setLoading(false)
    }
  }

  return (
    <DrawerForm<FormValues>
      title={ret ? '编辑销售退货单' : '销售退货'}
      trigger={trigger}
      width="80%"
      layout="vertical"
      drawerProps={{ destroyOnHidden: true }}
      initialValues={initial}
      onOpenChange={(open) => {
        if (!open) return
        auditRef.current = false
        if (orderId) {
          void loadLines(orderId, ret)
        } else {
          setLines([])
        }
      }}
      submitter={{
        render: (props, doms) => [
          doms[0],
          <Button
            key="draft"
            onClick={() => {
              auditRef.current = false
              props.submit()
            }}
          >
            保存草稿
          </Button>,
          <Auth key="audit" code="sales:return:audit">
            <Button
              type="primary"
              onClick={() => {
                auditRef.current = true
                props.submit()
              }}
            >
              保存并审核
            </Button>
          </Auth>,
        ],
      }}
      onFinish={async (v) => {
        if (!orderId) {
          message.error('请从已审核的销售单进入退货')
          return false
        }
        const rows = lines.filter((line) => line.checked)
        if (rows.length === 0) {
          message.error('请勾选退货明细')
          return false
        }
        if (rows.some((line) => line.qty <= 0)) {
          message.error('退货数量必须大于 0')
          return false
        }
        const over = rows.find((line) => line.qty > line.max_qty)
        if (over) {
          message.error(`${over.sku_name} ${over.spec} 退货数量超过可退数量 ${over.max_qty}`)
          return false
        }
        const body: SalesReturnInput = {
          sales_order_id: orderId,
          return_date: dayjs(v.return_date).format('YYYY-MM-DD'),
          refund_amount: v.refund_amount ?? null,
          remark: v.remark?.trim() || null,
          items: rows.map((line) => ({
            sales_order_item_id: line.sales_order_item_id,
            qty: line.qty,
            unit_price: line.unit_price,
          })),
        }
        const shouldAudit = auditRef.current
        let saved: SalesReturnOut
        try {
          saved = ret ? await updateSalesReturn(ret.id, body) : await createSalesReturn(body)
        } catch {
          return false
        }
        if (shouldAudit) {
          try {
            await auditSalesReturn(saved.id)
          } catch {
            onSuccess()
            return true
          }
        }
        message.success(shouldAudit ? '审核成功' : '草稿已保存')
        onSuccess()
        return true
      }}
    >
      <ProForm.Item label="原销售单">
        <Typography.Text>{orderLabel}</Typography.Text>
      </ProForm.Item>
      <ProForm.Group>
        <ProFormDatePicker
          name="return_date"
          label="退货日期"
          width="sm"
          rules={[{ required: true, message: '请选择退货日期' }]}
        />
        <ProFormDigit
          name="refund_amount"
          label="退款金额"
          width="sm"
          min={0}
          fieldProps={{ precision: 2 }}
          extra="留空则按退货合计退款"
        />
      </ProForm.Group>
      <ProFormTextArea name="remark" label="备注" />
      <ProForm.Item label="退货明细" required>
        <LinesTable lines={lines} loading={loading} onChange={setLines} />
      </ProForm.Item>
    </DrawerForm>
  )
}

interface ReturnDetailDrawerProps {
  ret: SalesReturnOut
  trigger: JSX.Element
}

export function ReturnDetailDrawer({ ret, trigger }: ReturnDetailDrawerProps) {
  const [open, setOpen] = useState(false)
  const columns: TableProps<SalesReturnOut['items'][number]>['columns'] = [
    { title: '商品名称', dataIndex: 'sku_name', ellipsis: true },
    { title: '规格', dataIndex: 'spec' },
    { title: '数量', dataIndex: 'qty', width: 90 },
    { title: '单价', dataIndex: 'unit_price', width: 100 },
    { title: '金额', dataIndex: 'amount', width: 110, render: (v: number) => `¥${v.toFixed(2)}` },
  ]

  return (
    <>
      {cloneElement(trigger, { onClick: () => setOpen(true) })}
      <Drawer
        title={`销售退货单 ${ret.return_no}`}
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
            { key: 'no', label: '退货单号', children: ret.return_no },
            { key: 'orderNo', label: '原销售单', children: ret.sales_order_no },
            { key: 'customer', label: '客户', children: ret.customer_name || '散客' },
            { key: 'date', label: '退货日期', children: ret.return_date },
            {
              key: 'status',
              label: '状态',
              children: ret.status === 1 ? <Tag color="success">已审核</Tag> : <Tag>草稿</Tag>,
            },
            { key: 'total', label: '退货金额', children: `¥${ret.total_amount.toFixed(2)}` },
            { key: 'refund', label: '退款金额', children: `¥${ret.refund_amount.toFixed(2)}` },
            { key: 'remark', label: '备注', children: ret.remark || '-' },
          ]}
        />
        <Table<SalesReturnOut['items'][number]>
          rowKey="id"
          size="small"
          pagination={false}
          dataSource={ret.items}
          columns={columns}
          scroll={{ x: 700 }}
        />
      </Drawer>
    </>
  )
}
