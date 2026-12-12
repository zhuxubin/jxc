import { DrawerForm, ProForm, ProFormRadio, ProFormSelect, ProFormText, ProFormTextArea } from '@ant-design/pro-components'
import { App, Button, Input, InputNumber, Select, Table } from 'antd'
import type { TableProps } from 'antd'
import type { JSX } from 'react'
import { categoryOptions } from '../../../api/catalog'
import { createProduct, updateProduct } from '../../../api/product'
import type { ProductInput, ProductOut, SkuInput } from '../../../types'

type SkuRow = SkuInput

interface FormValues {
  code: string
  name: string
  category_id: number
  brand?: string
  unit: string
  remark?: string
  status: 0 | 1
  skus: SkuRow[]
}

function defaultSku(): SkuRow {
  return {
    code: '',
    spec: '',
    purchase_unit: null,
    purchase_ratio: 1,
    purchase_price: 0,
    retail_price: 0,
    stock_lower: 0,
    status: 1,
  }
}

function SkuTable({ value = [], onChange }: { value?: SkuRow[]; onChange?: (rows: SkuRow[]) => void }) {
  const update = (index: number, patch: Partial<SkuRow>) => {
    onChange?.(value.map((row, i) => (i === index ? { ...row, ...patch } : row)))
  }

  const columns: TableProps<SkuRow>['columns'] = [
    {
      title: '编码',
      dataIndex: 'code',
      width: 150,
      render: (v: string | undefined, _r, i) => (
        <Input
          value={v ?? ''}
          placeholder="规格编码"
          onChange={(e) => update(i, { code: e.target.value })}
        />
      ),
    },
    {
      title: '规格',
      dataIndex: 'spec',
      width: 150,
      render: (v: string | undefined, _r, i) => (
        <Input value={v ?? ''} placeholder="规格" onChange={(e) => update(i, { spec: e.target.value })} />
      ),
    },
    {
      title: '采购单位',
      dataIndex: 'purchase_unit',
      width: 110,
      render: (v: string | null | undefined, _r, i) => (
        <Input
          value={v ?? ''}
          placeholder="如 箱"
          onChange={(e) => update(i, { purchase_unit: e.target.value })}
        />
      ),
    },
    {
      title: '换算率',
      dataIndex: 'purchase_ratio',
      width: 100,
      render: (v: number | undefined, _r, i) => (
        <InputNumber
          value={v}
          min={0}
          style={{ width: '100%' }}
          onChange={(n) => update(i, { purchase_ratio: n ?? 1 })}
        />
      ),
    },
    {
      title: '参考进价',
      dataIndex: 'purchase_price',
      width: 110,
      render: (v: number | undefined, _r, i) => (
        <InputNumber
          value={v}
          min={0}
          precision={2}
          style={{ width: '100%' }}
          onChange={(n) => update(i, { purchase_price: n ?? 0 })}
        />
      ),
    },
    {
      title: '零售价',
      dataIndex: 'retail_price',
      width: 110,
      render: (v: number | undefined, _r, i) => (
        <InputNumber
          value={v}
          min={0}
          precision={2}
          style={{ width: '100%' }}
          onChange={(n) => update(i, { retail_price: n ?? 0 })}
        />
      ),
    },
    {
      title: '库存下限',
      dataIndex: 'stock_lower',
      width: 110,
      render: (v: number | undefined, _r, i) => (
        <InputNumber
          value={v}
          min={0}
          style={{ width: '100%' }}
          onChange={(n) => update(i, { stock_lower: n ?? 0 })}
        />
      ),
    },
    {
      title: '状态',
      dataIndex: 'status',
      width: 100,
      render: (v: 0 | 1 | undefined, _r, i) => (
        <Select
          value={v ?? 1}
          style={{ width: '100%' }}
          options={[
            { label: '启用', value: 1 },
            { label: '停用', value: 0 },
          ]}
          onChange={(n: 0 | 1) => update(i, { status: n })}
        />
      ),
    },
    {
      title: '操作',
      width: 80,
      render: (_v, _r, i) => (
        <Button type="link" danger size="small" disabled={value.length <= 1} onClick={() => onChange?.(value.filter((_, j) => j !== i))}>
          删除
        </Button>
      ),
    },
  ]

  return (
    <div>
      <Table<SkuRow>
        rowKey={(r, i) => (r.id != null ? `sku-${r.id}` : `row-${i}`)}
        size="small"
        pagination={false}
        dataSource={value}
        columns={columns}
        scroll={{ x: 920 }}
      />
      <Button type="dashed" block style={{ marginTop: 8 }} onClick={() => onChange?.([...value, defaultSku()])}>
        添加规格
      </Button>
    </div>
  )
}

interface ProductFormProps {
  mode: 'create' | 'edit'
  product?: ProductOut
  trigger: JSX.Element
  onSuccess: () => void
}

export default function ProductForm({ mode, product, trigger, onSuccess }: ProductFormProps) {
  const { message } = App.useApp()
  const isEdit = mode === 'edit' && !!product
  const initial: Partial<FormValues> = isEdit
    ? {
        code: product!.code,
        name: product!.name,
        category_id: product!.category_id,
        brand: product!.brand ?? undefined,
        unit: product!.unit,
        remark: product!.remark ?? undefined,
        status: product!.status,
        skus: product!.skus.map((s) => ({
          id: s.id,
          code: s.code,
          spec: s.spec,
          barcode: s.barcode,
          purchase_unit: s.purchase_unit,
          purchase_ratio: s.purchase_ratio,
          purchase_price: s.purchase_price,
          retail_price: s.retail_price,
          stock_lower: s.stock_lower,
          status: s.status,
        })),
      }
    : { unit: '个', status: 1, skus: [defaultSku()] }

  return (
    <DrawerForm<FormValues>
      title={isEdit ? '编辑商品' : '新增商品'}
      trigger={trigger}
      width="80%"
      layout="vertical"
      drawerProps={{ destroyOnHidden: true }}
      initialValues={initial}
      onFinish={async (v) => {
        const skus = v.skus ?? []
        if (skus.length === 0) {
          message.error('请至少添加一条规格')
          return false
        }
        if (skus.some((s) => !s.code?.trim() || !s.spec?.trim())) {
          message.error('请填写完整的规格编码和规格')
          return false
        }
        if (skus.some((s) => (s.purchase_ratio ?? 1) <= 0)) {
          message.error('换算率必须大于 0')
          return false
        }
        const body: ProductInput = {
          code: v.code,
          name: v.name,
          category_id: v.category_id,
          brand: v.brand?.trim() || null,
          unit: v.unit || '个',
          remark: v.remark?.trim() || null,
          status: v.status,
          skus: skus.map((s) => {
            const purchaseUnit = s.purchase_unit?.trim() || null
            return {
              id: s.id ?? undefined,
              code: s.code.trim(),
              spec: s.spec.trim(),
              barcode: s.barcode ?? null,
              purchase_unit: purchaseUnit,
              purchase_ratio: purchaseUnit ? (s.purchase_ratio ?? 1) : 1,
              purchase_price: s.purchase_price ?? 0,
              retail_price: s.retail_price ?? 0,
              stock_lower: s.stock_lower ?? 0,
              status: s.status ?? 1,
            }
          }),
        }
        try {
          if (isEdit && product) {
            await updateProduct(product.id, body)
            message.success('保存成功')
          } else {
            await createProduct(body)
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
        <ProFormText
          name="code"
          label="商品编码"
          width="sm"
          rules={[{ required: true, message: '请输入商品编码' }, { max: 64, message: '编码长度为 1-64 位' }]}
        />
        <ProFormText
          name="name"
          label="商品名称"
          width="sm"
          rules={[{ required: true, message: '请输入商品名称' }, { max: 128, message: '名称长度为 1-128 位' }]}
        />
        <ProFormSelect
          name="category_id"
          label="所属分类"
          width="sm"
          showSearch
          rules={[{ required: true, message: '请选择所属分类' }]}
          request={async () => (await categoryOptions()).map((o) => ({ label: o.name, value: o.id }))}
        />
        <ProFormText name="brand" label="品牌" width="sm" />
        <ProFormText
          name="unit"
          label="基本单位"
          width="sm"
          rules={[{ required: true, message: '请输入基本单位' }, { max: 16, message: '单位长度不超过 16 位' }]}
        />
        <ProFormRadio.Group
          name="status"
          label="状态"
          width="sm"
          options={[
            { label: '启用', value: 1 },
            { label: '停用', value: 0 },
          ]}
        />
      </ProForm.Group>
      <ProFormTextArea name="remark" label="备注" />
      <ProForm.Item
        name="skus"
        label="规格"
        rules={[
          {
            validator: async (_: unknown, rows: SkuRow[]) => {
              if (!rows || rows.length === 0) throw new Error('请至少添加一条规格')
            },
          },
        ]}
      >
        <SkuTable />
      </ProForm.Item>
    </DrawerForm>
  )
}
