import { DrawerForm, ProForm, ProFormDatePicker, ProFormTextArea } from '@ant-design/pro-components'
import { App, Button, Descriptions, Drawer, InputNumber, Select, Table, Tag } from 'antd'
import type { TableProps } from 'antd'
import dayjs from 'dayjs'
import { cloneElement, useRef, useState } from 'react'
import type { JSX } from 'react'
import {
  auditPurchaseReturn,
  createPurchaseReturn,
  listPurchaseOrders,
  listPurchaseReturnable,
  updatePurchaseReturn,
} from '../../../api/purchase'
import Auth from '../../../components/Auth'
import type {
  PurchaseOrderOut,
  PurchaseReturnInput,
  PurchaseReturnOut,
  PurchaseReturnableItem,
} from '../../../types'
import { lineAmount, round2 } from '../../../utils/money'

interface ReturnLine {
  purchase_order_item_id: number
  sku_name: string
  spec: string
  unit: string
  unit_price: number
  max_qty: number
  qty: number
  checked: boolean
}

function buildLines(items: PurchaseReturnableItem[], existing?: PurchaseReturnOut): ReturnLine[] {
  const existingMap = new Map(
    (existing?.items ?? []).map((item) => [item.purchase_order_item_id, item]),
  )
  return items.map((item) => {
    const maxQty =
      item.ratio > 0 ? round2(item.remaining_base_qty / item.ratio) : round2(item.remaining_base_qty)
    const prev = existingMap.get(item.purchase_order_item_id)
    return {
      purchase_order_item_id: item.purchase_order_item_id,
      sku_name: item.sku_name,
      spec: item.spec,
      unit: item.unit,
      unit_price: prev ? prev.unit_price : item.unit_price,
      max_qty: maxQty,
      qty: prev ? prev.qty : maxQty,
      checked: prev ? true : maxQty > 0,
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
    { title: '单位', dataIndex: 'unit', width: 80 },
    {
      title: '单价',
      dataIndex: 'unit_price',
      width: 110,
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
      render: (_v, r) => `¥${lineAmount(r.qty, r.unit_price).toFixed(2)}`,
    },
  ]

  const checked = lines.filter((line) => line.checked)
  const total = round2(checked.reduce((sum, line) => sum + lineAmount(line.qty, line.unit_price), 0))

  return (
    <Table<ReturnLine>
      rowKey="purchase_order_item_id"
      size="small"
      loading={loading}
      pagination={false}
      dataSource={lines}
      columns={columns}
      scroll={{ x: 820 }}
      rowSelection={{
        selectedRowKeys: checked.map((line) => line.purchase_order_item_id),
        onChange: (keys) =>
          onChange(
            lines.map((line) => ({
              ...line,
              checked: keys.includes(line.purchase_order_item_id),
            })),
          ),
        getCheckboxProps: (line) => ({ disabled: line.max_qty <= 0 }),
      }}
      summary={() =>
        checked.length > 0 ? (
          <Table.Summary.Row>
            <Table.Summary.Cell index={0} />
            <Table.Summary.Cell index={1} colSpan={6}>
              合计
            </Table.Summary.Cell>
            <Table.Summary.Cell index={2}>¥{total.toFixed(2)}</Table.Summary.Cell>
          </Table.Summary.Row>
        ) : null
      }
    />
  )
}

interface OrderOption {
  label: string
  value: number
}

interface ReturnDrawerProps {
  order?: PurchaseOrderOut
  ret?: PurchaseReturnOut
  trigger: JSX.Element
  onSuccess: () => void
}

interface FormValues {
  return_date: string
  remark?: string
}

export default function ReturnDrawer({ order, ret, trigger, onSuccess }: ReturnDrawerProps) {
  const { message } = App.useApp()
  const presetOrderId = order?.id ?? ret?.purchase_order_id
  const presetOption: OrderOption | undefined = order
    ? { label: `${order.order_no} / ${order.supplier_name}`, value: order.id }
    : ret
      ? { label: `${ret.purchase_order_no} / ${ret.supplier_name}`, value: ret.purchase_order_id }
      : undefined
  const [currentOrderId, setCurrentOrderId] = useState<number | undefined>(presetOrderId)
  const [orderOptions, setOrderOptions] = useState<OrderOption[]>(
    presetOption ? [presetOption] : [],
  )
  const [lines, setLines] = useState<ReturnLine[]>([])
  const [loading, setLoading] = useState(false)
  const auditRef = useRef(false)

  const initial: Partial<FormValues> = {
    return_date: ret?.return_date ?? dayjs().format('YYYY-MM-DD'),
    remark: ret?.remark ?? undefined,
  }

  const searchOrders = async (keyword?: string) => {
    try {
      const res = await listPurchaseOrders({
        page: 1,
        page_size: 20,
        status: 1,
        keyword: keyword || undefined,
      })
      const options = res.items.map((o) => ({
        label: `${o.order_no} / ${o.supplier_name}`,
        value: o.id,
      }))
      if (presetOption && !options.some((o) => o.value === presetOption.value)) {
        options.unshift(presetOption)
      }
      setOrderOptions(options)
    } catch {
      // toasted by the axios interceptor
    }
  }

  const loadLines = async (orderId: number, existing?: PurchaseReturnOut) => {
    setLoading(true)
    try {
      const items = await listPurchaseReturnable(orderId)
      setLines(buildLines(items, existing))
    } catch {
      setLines([])
    } finally {
      setLoading(false)
    }
  }

  return (
    <DrawerForm<FormValues>
      title={ret ? '编辑采购退货单' : '采购退货'}
      trigger={trigger}
      width="80%"
      layout="vertical"
      drawerProps={{ destroyOnHidden: true }}
      initialValues={initial}
      onOpenChange={(open) => {
        if (!open) return
        auditRef.current = false
        setCurrentOrderId(presetOrderId)
        void searchOrders()
        if (presetOrderId) {
          void loadLines(presetOrderId, ret)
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
          <Auth key="audit" code="purchase:return:audit">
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
        if (!currentOrderId) {
          message.error('请选择原采购单')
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
        const body: PurchaseReturnInput = {
          purchase_order_id: currentOrderId,
          return_date: dayjs(v.return_date).format('YYYY-MM-DD'),
          remark: v.remark?.trim() || null,
          items: rows.map((line) => ({
            purchase_order_item_id: line.purchase_order_item_id,
            qty: line.qty,
            unit_price: line.unit_price,
          })),
        }
        const shouldAudit = auditRef.current
        let saved: PurchaseReturnOut
        try {
          saved = ret ? await updatePurchaseReturn(ret.id, body) : await createPurchaseReturn(body)
        } catch {
          return false
        }
        if (shouldAudit) {
          try {
            await auditPurchaseReturn(saved.id)
          } catch {
            onSuccess()
            return true
          }
        }
        message.success(shouldAudit ? '审核成功' : '保存成功')
        onSuccess()
        return true
      }}
    >
      <ProForm.Item label="原采购单" required extra="仅可对已审核的采购单退货">
        <Select
          showSearch
          allowClear
          placeholder="搜索采购单号/供应商"
          filterOption={false}
          value={currentOrderId}
          options={orderOptions}
          style={{ width: '100%' }}
          onSearch={(keyword) => void searchOrders(keyword)}
          onChange={(v?: number) => {
            setCurrentOrderId(v)
            if (v) {
              void loadLines(v)
            } else {
              setLines([])
            }
          }}
        />
      </ProForm.Item>
      <ProForm.Group>
        <ProFormDatePicker
          name="return_date"
          label="退货日期"
          width="sm"
          rules={[{ required: true, message: '请选择退货日期' }]}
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
  ret: PurchaseReturnOut
  trigger: JSX.Element
}

export function ReturnDetailDrawer({ ret, trigger }: ReturnDetailDrawerProps) {
  const [open, setOpen] = useState(false)
  const columns: TableProps<PurchaseReturnOut['items'][number]>['columns'] = [
    { title: '商品名称', dataIndex: 'sku_name', ellipsis: true },
    { title: '规格', dataIndex: 'spec' },
    { title: '单位', dataIndex: 'unit', width: 80 },
    { title: '数量', dataIndex: 'qty', width: 90 },
    { title: '换算率', dataIndex: 'ratio', width: 90 },
    { title: '退货数量', dataIndex: 'base_qty', width: 100 },
    { title: '单价', dataIndex: 'unit_price', width: 100 },
    { title: '金额', dataIndex: 'amount', width: 110, render: (v: number) => `¥${v.toFixed(2)}` },
  ]

  return (
    <>
      {cloneElement(trigger, { onClick: () => setOpen(true) })}
      <Drawer
        title={`采购退货单 ${ret.return_no}`}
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
            { key: 'orderNo', label: '原采购单', children: ret.purchase_order_no },
            { key: 'supplier', label: '供应商', children: ret.supplier_name },
            { key: 'date', label: '退货日期', children: ret.return_date },
            {
              key: 'status',
              label: '状态',
              children: ret.status === 1 ? <Tag color="success">已审核</Tag> : <Tag>草稿</Tag>,
            },
            { key: 'total', label: '合计金额', children: `¥${ret.total_amount.toFixed(2)}` },
            { key: 'remark', label: '备注', children: ret.remark || '-' },
          ]}
        />
        <Table<PurchaseReturnOut['items'][number]>
          rowKey="id"
          size="small"
          pagination={false}
          dataSource={ret.items}
          columns={columns}
          scroll={{ x: 860 }}
        />
      </Drawer>
    </>
  )
}
