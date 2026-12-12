import {
  ModalForm, PageContainer, ProFormDigit, ProFormRadio, ProFormText, ProFormTreeSelect, ProTable,
} from '@ant-design/pro-components'
import type { ActionType, ProColumns } from '@ant-design/pro-components'
import { App, Button, Popconfirm, Space } from 'antd'
import type { JSX, Key } from 'react'
import { useRef, useState } from 'react'
import { createCategory, deleteCategory, listCategories, updateCategory } from '../../../api/catalog'
import Auth from '../../../components/Auth'
import type { CategoryInput, CategoryNode } from '../../../types'

interface TreeOpt {
  value: number
  title: string
  children?: TreeOpt[]
}

function toTreeOptions(nodes: CategoryNode[], excludeId?: number): TreeOpt[] {
  return nodes
    .filter((n) => n.id !== excludeId)
    .map((n) => ({ value: n.id, title: n.name, children: toTreeOptions(n.children ?? [], excludeId) }))
}

function nonLeafIds(nodes: CategoryNode[]): number[] {
  return nodes.flatMap((n) => (n.children?.length ? [n.id, ...nonLeafIds(n.children)] : []))
}

interface CategoryFormValues {
  name: string
  parent_id: number
  sort: number
  status: 0 | 1
}

interface CategoryFormProps {
  mode: 'create' | 'edit'
  tree: CategoryNode[]
  node?: CategoryNode
  parentId?: number
  trigger: JSX.Element
  onSuccess: () => void
}

function CategoryForm({ mode, tree, node, parentId, trigger, onSuccess }: CategoryFormProps) {
  const { message } = App.useApp()
  const isEdit = mode === 'edit' && !!node
  const options = [{ value: 0, title: '根分类', children: toTreeOptions(tree, node?.id) }]
  const initial: Partial<CategoryFormValues> = isEdit
    ? { name: node!.name, parent_id: node!.parent_id, sort: node!.sort, status: node!.status }
    : { name: '', parent_id: parentId ?? 0, sort: 0, status: 1 }

  return (
    <ModalForm<CategoryFormValues>
      title={isEdit ? '编辑分类' : '新增分类'}
      trigger={trigger}
      width={480}
      layout="vertical"
      modalProps={{ destroyOnHidden: true }}
      initialValues={initial}
      onFinish={async (v) => {
        const body: CategoryInput = {
          name: v.name,
          parent_id: v.parent_id ?? 0,
          sort: v.sort ?? 0,
          status: v.status,
        }
        try {
          if (isEdit && node) {
            await updateCategory(node.id, body)
            message.success('保存成功')
          } else {
            await createCategory(body)
            message.success('新增成功')
          }
        } catch {
          return false
        }
        onSuccess()
        return true
      }}
    >
      <ProFormTreeSelect
        name="parent_id"
        label="上级分类"
        fieldProps={{ treeData: options, treeDefaultExpandAll: true, showSearch: true, treeNodeFilterProp: 'title' }}
      />
      <ProFormText name="name" label="分类名称" rules={[{ required: true, message: '请输入分类名称' }]} />
      <ProFormDigit name="sort" label="排序" min={0} fieldProps={{ precision: 0 }} />
      <ProFormRadio.Group
        name="status"
        label="状态"
        options={[
          { label: '启用', value: 1 },
          { label: '停用', value: 0 },
        ]}
      />
    </ModalForm>
  )
}

export default function Page() {
  const actionRef = useRef<ActionType>()
  const { message } = App.useApp()
  const [tree, setTree] = useState<CategoryNode[]>([])
  const [expanded, setExpanded] = useState<Key[]>([])
  const reload = () => actionRef.current?.reload()

  const columns: ProColumns<CategoryNode>[] = [
    { title: '分类名称', dataIndex: 'name' },
    { title: '排序', dataIndex: 'sort', width: 80 },
    {
      title: '状态',
      dataIndex: 'status',
      width: 100,
      valueEnum: {
        1: { text: '启用', status: 'Success' },
        0: { text: '停用', status: 'Default' },
      },
    },
    {
      title: '操作',
      valueType: 'option',
      width: 220,
      render: (_, r) => (
        <Space>
          <Auth code="base:category:add">
            <CategoryForm mode="create" tree={tree} parentId={r.id} trigger={<a>新增子分类</a>} onSuccess={reload} />
          </Auth>
          <Auth code="base:category:edit">
            <CategoryForm mode="edit" tree={tree} node={r} trigger={<a>编辑</a>} onSuccess={reload} />
          </Auth>
          <Auth code="base:category:delete">
            <Popconfirm
              title="确定删除该分类吗？"
              onConfirm={async () => {
                try {
                  await deleteCategory(r.id)
                  message.success('删除成功')
                } catch {
                  // toasted by the axios interceptor
                }
                reload()
              }}
            >
              <a>删除</a>
            </Popconfirm>
          </Auth>
        </Space>
      ),
    },
  ]

  return (
    <PageContainer>
      <ProTable<CategoryNode>
        rowKey="id"
        actionRef={actionRef}
        columns={columns}
        search={false}
        pagination={false}
        expandable={{ expandedRowKeys: expanded, onExpandedRowsChange: (keys) => setExpanded([...keys]) }}
        toolBarRender={() => [
          <Auth key="add" code="base:category:add">
            <CategoryForm mode="create" tree={tree} trigger={<Button type="primary">新增分类</Button>} onSuccess={reload} />
          </Auth>,
        ]}
        request={async () => {
          const data = await listCategories()
          setTree(data)
          setExpanded(nonLeafIds(data))
          return { data, success: true }
        }}
      />
    </PageContainer>
  )
}
