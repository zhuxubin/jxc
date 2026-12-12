import {
  App,
  Button,
  DatePicker,
  Descriptions,
  Divider,
  Drawer,
  Form,
  Input,
  InputNumber,
  Popconfirm,
  Radio,
  Select,
  Space,
  Spin,
  Switch,
  Table,
  Tag,
  Typography,
} from 'antd'
import type { TableProps } from 'antd'
import dayjs from 'dayjs'
import type { Dayjs } from 'dayjs'
import { cloneElement, useEffect, useState } from 'react'
import type { JSX } from 'react'
import { categoryOptions } from '../../../api/catalog'
import {
  auditStockCheck,
  createStockCheck,
  getStockCheck,
  updateStockCheck,
} from '../../../api/stock'
import Auth from '../../../components/Auth'
import type { Option, StockCheckInput, StockCheckOut } from '../../../types'
import { round2 } from '../../../utils/money'

const { Text } = Typography

interface CheckLine {
  sku_id: number
  sku_name: string
  spec: string
  book_qty: number
  actual_qty: number | null
}

function toLines(check: StockCheckOut): CheckLine[] {
  return check.items.map((item) => ({
    sku_id: item.sku_id,
    sku_name: item.sku_name,
    spec: item.spec,
    book_qty: item.book_qty,
    actual_qty: item.actual_qty,
  }))
}

interface CreateValues {
  check_type: 0 | 1
  check_date: Dayjs
  remark?: string
  category_id?: number
  keyword?: string
  only_below_lower?: boolean
}

interface CheckDrawerProps {
  mode: 'create' | 'edit' | 'view'
  check?: StockCheckOut
  trigger: JSX.Element
  onSuccess: () => void
}

export default function CheckDrawer({ mode, check: current, trigger, onSuccess }: CheckDrawerProps) {
  const { message } = App.useApp()
  const [open, setOpen] = useState(false)
  const [check, setCheck] = useState<StockCheckOut | null>(current ?? null)
  const [lines, setLines] = useState<CheckLine[]>(() => (current ? toLines(current) : []))
  const [categories, setCategories] = useState<Option[]>([])
  const [loading, setLoading] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [form] = Form.useForm<CreateValues>()

  const isCreate = mode === 'create'
  const readonly = mode === 'view' || check?.status === 1

  useEffect(() => {
    if (!open) return
    if (isCreate) {
      setCheck(null)
      setLines([])
      categoryOptions()
        .then(setCategories)
        .catch(() => undefined)
      return
    }
    if (!current) return
    setCheck(current)
    setLines(toLines(current))
    setLoading(true)
    getStockCheck(current.id)
      .then((res) => {
        setCheck(res)
        setLines(toLines(res))
      })
      .catch(() => undefined)
      .finally(() => setLoading(false))
  }, [open])

  const payload = (): StockCheckInput => ({
    check_type: check!.check_type,
    check_date: check!.check_date,
    remark: check!.remark,
    items: lines.map((line) => ({ sku_id: line.sku_id, actual_qty: line.actual_qty })),
  })

  const handleGenerate = async () => {
    let values: CreateValues
    try {
      values = await form.validateFields()
    } catch {
      return
    }
    setSubmitting(true)
    try {
      const res = await createStockCheck({
        check_type: values.check_type,
        check_date: dayjs(values.check_date).format('YYYY-MM-DD'),
        remark: values.remark?.trim() || null,
        scope: {
          category_id: values.category_id ?? null,
          keyword: values.keyword?.trim() || null,
          only_below_lower: !!values.only_below_lower,
        },
      })
      setCheck(res)
      setLines(toLines(res))
      message.success('盘点明细已生成')
      onSuccess()
    } catch {
      // toasted by the axios interceptor
    } finally {
      setSubmitting(false)
    }
  }

  const handleSave = async () => {
    if (!check) return
    setSubmitting(true)
    try {
      const res = await updateStockCheck(check.id, payload())
      setCheck(res)
      setLines(toLines(res))
      message.success('保存成功')
      onSuccess()
    } catch {
      // toasted by the axios interceptor
    } finally {
      setSubmitting(false)
    }
  }

  const handleAudit = async () => {
    if (!check) return
    if (lines.some((line) => line.actual_qty == null)) {
      message.error('请先填写全部实盘数量')
      return
    }
    setSubmitting(true)
    try {
      await updateStockCheck(check.id, payload())
      const res = await auditStockCheck(check.id)
      setCheck(res)
      setLines(toLines(res))
      message.success('盘点完成')
      onSuccess()
      setOpen(false)
    } catch {
      // toasted by the axios interceptor
    } finally {
      setSubmitting(false)
    }
  }

  const columns: TableProps<CheckLine>['columns'] = [
    { title: '商品', dataIndex: 'sku_name', ellipsis: true },
    { title: '规格', dataIndex: 'spec', width: 140 },
    { title: '账面数', dataIndex: 'book_qty', width: 100, align: 'right' },
    {
      title: '实盘数',
      dataIndex: 'actual_qty',
      width: 130,
      render: (_value, row, index) =>
        readonly ? (
          row.actual_qty == null ? (
            '-'
          ) : (
            row.actual_qty
          )
        ) : (
          <InputNumber
            value={row.actual_qty ?? undefined}
            min={0}
            precision={2}
            style={{ width: '100%' }}
            onChange={(value) =>
              setLines((prev) =>
                prev.map((line, i) => (i === index ? { ...line, actual_qty: value ?? null } : line)),
              )
            }
          />
        ),
    },
    {
      title: '差异',
      dataIndex: 'diff_qty',
      width: 100,
      align: 'right',
      render: (_value, row) => {
        if (row.actual_qty == null) return <Text type="secondary">-</Text>
        const diff = round2(row.actual_qty - row.book_qty)
        if (diff > 0) return <Text type="success">{`+${diff}`}</Text>
        if (diff < 0) return <Text type="danger">{diff}</Text>
        return <Text>{diff}</Text>
      },
    },
  ]

  const title = check ? `盘点单 ${check.check_no}` : '新增盘点'

  const footer = readonly ? (
    <Button onClick={() => setOpen(false)}>关闭</Button>
  ) : (
    <Space>
      <Button onClick={() => setOpen(false)}>取消</Button>
      {check ? (
        <>
          <Auth code="stock:check:edit">
            <Button loading={submitting} onClick={handleSave}>
              保存草稿
            </Button>
          </Auth>
          <Auth code="stock:check:audit">
            <Popconfirm
              title="完成盘点后将按差异调整库存，且不可修改，确定继续吗？"
              onConfirm={handleAudit}
            >
              <Button type="primary" loading={submitting}>
                完成盘点
              </Button>
            </Popconfirm>
          </Auth>
        </>
      ) : (
        <Button type="primary" loading={submitting} onClick={handleGenerate}>
          生成明细
        </Button>
      )}
    </Space>
  )

  return (
    <>
      {cloneElement(trigger, { onClick: () => setOpen(true) })}
      <Drawer
        title={title}
        width="70%"
        open={open}
        onClose={() => setOpen(false)}
        destroyOnHidden
        footer={footer}
      >
        <Spin spinning={loading}>
          {check ? (
            <>
              <Descriptions
                size="small"
                column={2}
                bordered
                style={{ marginBottom: 16 }}
                items={[
                  { key: 'no', label: '单号', children: check.check_no },
                  {
                    key: 'type',
                    label: '类型',
                    children:
                      check.check_type === 1 ? (
                        <Tag color="purple">期初建账</Tag>
                      ) : (
                        <Tag color="blue">普通盘点</Tag>
                      ),
                  },
                  { key: 'date', label: '盘点日期', children: check.check_date },
                  {
                    key: 'status',
                    label: '状态',
                    children:
                      check.status === 1 ? <Tag color="success">已审核</Tag> : <Tag>草稿</Tag>,
                  },
                  { key: 'remark', label: '备注', children: check.remark || '-' },
                  { key: 'created', label: '创建时间', children: check.created_at },
                ]}
              />
              <Table<CheckLine>
                rowKey="sku_id"
                size="small"
                pagination={false}
                dataSource={lines}
                columns={columns}
                scroll={{ x: 700 }}
              />
            </>
          ) : (
            <Form<CreateValues>
              form={form}
              layout="vertical"
              initialValues={{ check_type: 0, check_date: dayjs(), only_below_lower: false }}
            >
              <Form.Item name="check_type" label="盘点类型" rules={[{ required: true }]}>
                <Radio.Group
                  options={[
                    { label: '普通盘点', value: 0 },
                    { label: '期初建账', value: 1 },
                  ]}
                />
              </Form.Item>
              <Form.Item
                name="check_date"
                label="盘点日期"
                rules={[{ required: true, message: '请选择盘点日期' }]}
              >
                <DatePicker style={{ width: '100%' }} />
              </Form.Item>
              <Form.Item name="remark" label="备注">
                <Input maxLength={255} placeholder="选填" />
              </Form.Item>
              <Divider orientation="left" plain>
                盘点范围
              </Divider>
              <Form.Item name="category_id" label="分类">
                <Select
                  allowClear
                  showSearch
                  optionFilterProp="label"
                  placeholder="全部分类"
                  options={categories.map((o) => ({ label: o.name, value: o.id }))}
                />
              </Form.Item>
              <Form.Item name="keyword" label="关键词">
                <Input allowClear placeholder="商品名称 / 编码 / 规格" />
              </Form.Item>
              <Form.Item name="only_below_lower" label="仅低于库存下限" valuePropName="checked">
                <Switch />
              </Form.Item>
            </Form>
          )}
        </Spin>
      </Drawer>
    </>
  )
}
