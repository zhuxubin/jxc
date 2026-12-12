import {
  App,
  Button,
  Card,
  Col,
  DatePicker,
  Descriptions,
  Drawer,
  Input,
  InputNumber,
  Row,
  Select,
  Space,
  Table,
  Tag,
  Typography,
} from 'antd'
import type { TableProps } from 'antd'
import dayjs from 'dayjs'
import { cloneElement, useRef, useState } from 'react'
import type { JSX } from 'react'
import { customerOptions } from '../../../api/catalog'
import { searchSkus } from '../../../api/product'
import { auditSalesOrder, createSalesOrder, updateSalesOrder } from '../../../api/sales'
import Auth from '../../../components/Auth'
import type {
  Option,
  PayMethod,
  SalesOrderInput,
  SalesOrderOut,
  SkuSearchItem,
} from '../../../types'
import { lineAmount, round2 } from '../../../utils/money'

const PAY_METHOD_LABEL: Record<PayMethod, string> = {
  cash: '现金',
  wechat: '微信',
  alipay: '支付宝',
  bank: '银行转账',
}

const PAY_METHOD_OPTIONS = (Object.keys(PAY_METHOD_LABEL) as PayMethod[]).map((value) => ({
  value,
  label: PAY_METHOD_LABEL[value],
}))

interface CartLine {
  key: string
  sku_id: number
  sku_name: string
  spec: string
  qty: number
  unit_price: number
}

function cartLines(order: SalesOrderOut): CartLine[] {
  return order.items.map((item) => ({
    key: `item-${item.id}`,
    sku_id: item.sku_id,
    sku_name: item.sku_name,
    spec: item.spec,
    qty: item.qty,
    unit_price: item.unit_price,
  }))
}

interface OrderDrawerProps {
  mode: 'create' | 'edit'
  order?: SalesOrderOut
  trigger: JSX.Element
  onSuccess: () => void
}

export default function OrderDrawer({ mode, order, trigger, onSuccess }: OrderDrawerProps) {
  const { message } = App.useApp()
  const isEdit = mode === 'edit' && !!order
  const savePerm = isEdit ? 'sales:order:edit' : 'sales:order:add'

  const [open, setOpen] = useState(false)
  const [saving, setSaving] = useState(false)
  const [currentId, setCurrentId] = useState<number>()
  const [lines, setLines] = useState<CartLine[]>([])
  const [customerId, setCustomerId] = useState<number>()
  const [salesDate, setSalesDate] = useState(dayjs().format('YYYY-MM-DD'))
  const [payMethod, setPayMethod] = useState<PayMethod>('cash')
  const [discount, setDiscount] = useState(0)
  const [paid, setPaid] = useState<number | null>(null)
  const [remark, setRemark] = useState('')

  const [keyword, setKeyword] = useState('')
  const [results, setResults] = useState<SkuSearchItem[]>([])
  const [customers, setCustomers] = useState<Option[]>([])
  const timer = useRef<number>()

  const loadCustomers = async () => {
    try {
      const list = await customerOptions()
      if (order?.customer_id && !list.some((c) => c.id === order.customer_id)) {
        list.unshift({ id: order.customer_id, name: `${order.customer_name ?? '客户'}（历史）` })
      }
      setCustomers(list)
    } catch {
      // toasted by the axios interceptor
    }
  }

  const reset = () => {
    setCurrentId(isEdit ? order?.id : undefined)
    setLines(isEdit && order ? cartLines(order) : [])
    setCustomerId(isEdit ? (order?.customer_id ?? undefined) : undefined)
    setSalesDate(isEdit && order ? order.sales_date : dayjs().format('YYYY-MM-DD'))
    setPayMethod(isEdit && order ? order.pay_method : 'cash')
    setDiscount(isEdit && order ? order.discount_amount : 0)
    setPaid(isEdit && order ? order.paid_amount : null)
    setRemark(isEdit && order ? (order.remark ?? '') : '')
    setKeyword('')
    setResults([])
  }

  const runSearch = async (value: string): Promise<SkuSearchItem[]> => {
    try {
      const list = await searchSkus(value.trim() || undefined)
      setResults(list)
      return list
    } catch {
      setResults([])
      return []
    }
  }

  const handleSearch = (value: string) => {
    setKeyword(value)
    window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => void runSearch(value), 300)
  }

  const pickFirst = async () => {
    const kw = keyword.trim()
    if (!kw) return
    const list = await runSearch(kw)
    if (list.length === 0) {
      message.warning('未找到匹配的商品')
      return
    }
    addToCart(list[0])
    setKeyword('')
    setResults([])
  }

  const addToCart = (item: SkuSearchItem) => {
    setLines((prev) => {
      const found = prev.find((line) => line.sku_id === item.id)
      if (found) {
        return prev.map((line) =>
          line.sku_id === item.id ? { ...line, qty: round2(line.qty + 1) } : line,
        )
      }
      return [
        ...prev,
        {
          key: `sku-${item.id}`,
          sku_id: item.id,
          sku_name: item.product_name,
          spec: item.spec,
          qty: 1,
          unit_price: item.retail_price,
        },
      ]
    })
  }

  const updateLine = (index: number, patch: Partial<CartLine>) => {
    setLines((prev) => prev.map((line, i) => (i === index ? { ...line, ...patch } : line)))
  }

  const total = round2(lines.reduce((sum, line) => sum + lineAmount(line.qty, line.unit_price), 0))
  const payable = round2(total - discount)

  const handleSubmit = async (checkout: boolean) => {
    if (lines.length === 0) {
      message.error('请先添加商品')
      return
    }
    if (lines.some((line) => !(line.qty > 0))) {
      message.error('数量必须大于 0')
      return
    }
    if (lines.some((line) => line.unit_price < 0)) {
      message.error('单价不能为负')
      return
    }
    if (discount < 0 || discount > total) {
      message.error('整单折扣需在 0 到合计金额之间')
      return
    }
    const body: SalesOrderInput = {
      customer_id: customerId ?? null,
      customer_name: null,
      sales_date: salesDate,
      discount_amount: discount,
      paid_amount: paid,
      pay_method: payMethod,
      remark: remark.trim() || null,
      items: lines.map((line) => ({
        sku_id: line.sku_id,
        qty: line.qty,
        unit_price: line.unit_price,
      })),
    }
    setSaving(true)
    let saved: SalesOrderOut
    try {
      saved = currentId
        ? await updateSalesOrder(currentId, body)
        : await createSalesOrder(body)
    } catch {
      setSaving(false)
      return
    }
    setCurrentId(saved.id)
    if (checkout) {
      try {
        await auditSalesOrder(saved.id)
      } catch {
        setSaving(false)
        message.warning('草稿已保存，审核未通过，请处理后重试结账')
        return
      }
      message.success('结账成功')
    } else {
      message.success('草稿已保存')
    }
    setSaving(false)
    onSuccess()
    setOpen(false)
  }

  const columns: TableProps<CartLine>['columns'] = [
    {
      title: '商品/规格',
      dataIndex: 'sku_name',
      ellipsis: true,
      render: (_v, r) => `${r.sku_name} / ${r.spec}`,
    },
    {
      title: '数量',
      dataIndex: 'qty',
      width: 110,
      render: (v: number, _r, i) => (
        <InputNumber
          value={v}
          min={0}
          precision={2}
          style={{ width: '100%' }}
          onChange={(n) => updateLine(i, { qty: n ?? 0 })}
        />
      ),
    },
    {
      title: '单价',
      dataIndex: 'unit_price',
      width: 120,
      render: (v: number, _r, i) => (
        <InputNumber
          value={v}
          min={0}
          precision={2}
          style={{ width: '100%' }}
          onChange={(n) => updateLine(i, { unit_price: n ?? 0 })}
        />
      ),
    },
    {
      title: '金额',
      width: 110,
      align: 'right',
      render: (_v, r) => `¥${lineAmount(r.qty, r.unit_price).toFixed(2)}`,
    },
    {
      title: '',
      width: 70,
      render: (_v, _r, i) => (
        <Button
          type="link"
          danger
          size="small"
          onClick={() => setLines((prev) => prev.filter((_, j) => j !== i))}
        >
          删除
        </Button>
      ),
    },
  ]

  return (
    <>
      {cloneElement(trigger, {
        onClick: () => {
          reset()
          void loadCustomers()
          setOpen(true)
        },
      })}
      <Drawer
        title={isEdit ? '编辑销售单' : '销售开单'}
        width="92%"
        open={open}
        onClose={() => setOpen(false)}
        destroyOnHidden
        footer={
          <Space style={{ float: 'right' }}>
            <Button onClick={() => setOpen(false)}>取消</Button>
            <Auth code={savePerm}>
              <Button loading={saving} onClick={() => void handleSubmit(false)}>
                保存草稿
              </Button>
            </Auth>
            <Auth code={savePerm}>
              <Auth code="sales:order:audit">
                <Button type="primary" loading={saving} onClick={() => void handleSubmit(true)}>
                  结账（保存并审核）
                </Button>
              </Auth>
            </Auth>
          </Space>
        }
      >
        <Row gutter={16}>
          <Col flex="auto">
            <Input
              value={keyword}
              placeholder="输入商品名称/编码/规格搜索，回车加入购物车"
              onChange={(e) => handleSearch(e.target.value)}
              onPressEnter={() => void pickFirst()}
              allowClear
              style={{ marginBottom: 12 }}
            />
            {keyword.trim() && results.length > 0 && (
              <div
                style={{
                  maxHeight: 240,
                  overflowY: 'auto',
                  border: '1px solid #f0f0f0',
                  borderRadius: 4,
                  marginBottom: 12,
                }}
              >
                {results.map((s) => (
                  <div
                    key={s.id}
                    style={{
                      padding: '6px 12px',
                      cursor: 'pointer',
                      display: 'flex',
                      justifyContent: 'space-between',
                    }}
                    onClick={() => {
                      addToCart(s)
                      setKeyword('')
                      setResults([])
                    }}
                  >
                    <span>
                      {s.product_name} / {s.spec} ({s.code})
                    </span>
                    <span>¥{s.retail_price.toFixed(2)}</span>
                  </div>
                ))}
              </div>
            )}
            <Table<CartLine>
              rowKey="key"
              size="small"
              pagination={false}
              dataSource={lines}
              columns={columns}
              scroll={{ x: 700 }}
              locale={{ emptyText: '购物车为空，请先搜索商品加入' }}
            />
          </Col>
          <Col flex="340px">
            <Card size="small" title="结算">
              <Space direction="vertical" size="middle" style={{ width: '100%' }}>
                <div>
                  <Typography.Text type="secondary">客户（散客留空）</Typography.Text>
                  <Select<number>
                    allowClear
                    showSearch
                    placeholder="散客"
                    optionFilterProp="label"
                    value={customerId}
                    options={customers.map((c) => ({ label: c.name, value: c.id }))}
                    onChange={(v) => setCustomerId(v)}
                    style={{ width: '100%', marginTop: 4 }}
                  />
                </div>
                <div>
                  <Typography.Text type="secondary">销售日期</Typography.Text>
                  <DatePicker
                    allowClear={false}
                    value={dayjs(salesDate)}
                    onChange={(v) => v && setSalesDate(v.format('YYYY-MM-DD'))}
                    style={{ width: '100%', marginTop: 4 }}
                  />
                </div>
                <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                  <Typography.Text type="secondary">合计</Typography.Text>
                  <Typography.Text strong>¥{total.toFixed(2)}</Typography.Text>
                </div>
                <div>
                  <Typography.Text type="secondary">整单折扣</Typography.Text>
                  <InputNumber
                    value={discount}
                    min={0}
                    max={Math.max(total, 0)}
                    precision={2}
                    style={{ width: '100%', marginTop: 4 }}
                    onChange={(n) => setDiscount(n ?? 0)}
                  />
                </div>
                <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                  <Typography.Text type="secondary">应付</Typography.Text>
                  <Typography.Text strong>¥{payable.toFixed(2)}</Typography.Text>
                </div>
                <div>
                  <Typography.Text type="secondary">实收（默认等于应付）</Typography.Text>
                  <InputNumber
                    value={paid ?? payable}
                    min={0}
                    precision={2}
                    style={{ width: '100%', marginTop: 4 }}
                    onChange={(n) => setPaid(n)}
                  />
                </div>
                <div>
                  <Typography.Text type="secondary">支付方式</Typography.Text>
                  <Select<PayMethod>
                    value={payMethod}
                    options={PAY_METHOD_OPTIONS}
                    onChange={(v) => setPayMethod(v)}
                    style={{ width: '100%', marginTop: 4 }}
                  />
                </div>
                <div>
                  <Typography.Text type="secondary">备注</Typography.Text>
                  <Input.TextArea
                    value={remark}
                    rows={2}
                    maxLength={255}
                    style={{ marginTop: 4 }}
                    onChange={(e) => setRemark(e.target.value)}
                  />
                </div>
              </Space>
            </Card>
          </Col>
        </Row>
      </Drawer>
    </>
  )
}

interface OrderDetailDrawerProps {
  order: SalesOrderOut
  trigger: JSX.Element
}

export function OrderDetailDrawer({ order, trigger }: OrderDetailDrawerProps) {
  const [open, setOpen] = useState(false)
  const columns: TableProps<SalesOrderOut['items'][number]>['columns'] = [
    { title: '商品名称', dataIndex: 'sku_name', ellipsis: true },
    { title: '规格', dataIndex: 'spec' },
    { title: '数量', dataIndex: 'qty', width: 90 },
    { title: '单价', dataIndex: 'unit_price', width: 100 },
    { title: '金额', dataIndex: 'amount', width: 110, render: (v: number) => `¥${v.toFixed(2)}` },
    { title: '已退数量', dataIndex: 'returned_qty', width: 100 },
  ]

  return (
    <>
      {cloneElement(trigger, { onClick: () => setOpen(true) })}
      <Drawer
        title={`销售单 ${order.order_no}`}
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
            { key: 'customer', label: '客户', children: order.customer_name || '散客' },
            { key: 'date', label: '单据日期', children: order.sales_date },
            {
              key: 'status',
              label: '状态',
              children: order.status === 1 ? <Tag color="success">已审核</Tag> : <Tag>草稿</Tag>,
            },
            { key: 'total', label: '合计金额', children: `¥${order.total_amount.toFixed(2)}` },
            { key: 'discount', label: '整单折扣', children: `¥${order.discount_amount.toFixed(2)}` },
            { key: 'payable', label: '应付金额', children: `¥${order.payable_amount.toFixed(2)}` },
            {
              key: 'paid',
              label: '实收金额',
              children: `¥${order.paid_amount.toFixed(2)}（${PAY_METHOD_LABEL[order.pay_method]}）`,
            },
            { key: 'remark', label: '备注', children: order.remark || '-' },
          ]}
        />
        <Table<SalesOrderOut['items'][number]>
          rowKey="id"
          size="small"
          pagination={false}
          dataSource={order.items}
          columns={columns}
          scroll={{ x: 760 }}
        />
      </Drawer>
    </>
  )
}
