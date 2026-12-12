import { PageContainer, ProTable } from '@ant-design/pro-components'
import type { ActionType, ProColumns } from '@ant-design/pro-components'
import { App, Badge, Button, Popconfirm, Space, Tag } from 'antd'
import { useRef, useState } from 'react'
import { deleteMenu, menuTree } from '../../../api/menus'
import Auth from '../../../components/Auth'
import IconByName from '../../../components/IconByName'
import { useAuthStore } from '../../../stores/auth'
import type { MenuNode } from '../../../types'
import MenuForm from './MenuForm'

const TYPE_TAG = {
  D: { text: '目录', color: 'blue' },
  M: { text: '页面', color: 'green' },
  B: { text: '按钮', color: 'default' },
} as const

function nonLeafIds(nodes: MenuNode[]): number[] {
  return nodes.flatMap((n) => (n.children?.length ? [n.id, ...nonLeafIds(n.children)] : []))
}

export default function Page() {
  const actionRef = useRef<ActionType>()
  const { message } = App.useApp()
  const fetchMe = useAuthStore((s) => s.fetchMe)
  const [tree, setTree] = useState<MenuNode[]>([])
  const [expanded, setExpanded] = useState<React.Key[]>([])
  const seen = useRef(new Set<number>())

  const reload = () => actionRef.current?.reload()

  const columns: ProColumns<MenuNode>[] = [
    {
      title: '名称',
      dataIndex: 'name',
      render: (_, r) => (
        <Space>
          <IconByName name={r.icon} />
          {r.name}
        </Space>
      ),
    },
    {
      title: '类型',
      dataIndex: 'type',
      render: (_, r) => <Tag color={TYPE_TAG[r.type].color}>{TYPE_TAG[r.type].text}</Tag>,
    },
    { title: '权限码', dataIndex: 'perm' },
    { title: '路径', dataIndex: 'path' },
    { title: '组件', dataIndex: 'component' },
    { title: '排序', dataIndex: 'sort' },
    { title: '显示', dataIndex: 'visible', render: (_, r) => (r.visible === 1 ? '显示' : '隐藏') },
    {
      title: '状态',
      dataIndex: 'status',
      render: (_, r) =>
        r.status === 1 ? <Badge status="success" text="启用" /> : <Badge status="default" text="停用" />,
    },
    {
      title: '操作',
      valueType: 'option',
      render: (_, r) => (
        <Space>
          {r.type !== 'B' && (
            <Auth code="system:menu:add">
              <MenuForm
                mode="create"
                tree={tree}
                parentId={r.id}
                defaultType={r.type === 'D' ? 'M' : 'B'}
                trigger={<a>新增下级</a>}
                onSuccess={reload}
              />
            </Auth>
          )}
          <Auth code="system:menu:edit">
            <MenuForm mode="edit" tree={tree} node={r} trigger={<a>编辑</a>} onSuccess={reload} />
          </Auth>
          {!r.is_builtin && (
            <Auth code="system:menu:delete">
              <Popconfirm
                title="确定删除该菜单吗？"
                onConfirm={async () => {
                  try {
                    await deleteMenu(r.id)
                    message.success('删除成功')
                    fetchMe().catch(() => undefined)
                  } catch {
                    // toasted by the axios interceptor
                  }
                  reload()
                }}
              >
                <a>删除</a>
              </Popconfirm>
            </Auth>
          )}
        </Space>
      ),
    },
  ]

  return (
    <PageContainer>
      <ProTable<MenuNode>
        rowKey="id"
        actionRef={actionRef}
        columns={columns}
        search={false}
        pagination={false}
        expandable={{ expandedRowKeys: expanded, onExpandedRowsChange: (keys) => setExpanded([...keys]) }}
        toolBarRender={() => [
          <Auth key="add" code="system:menu:add">
            <MenuForm mode="create" tree={tree} trigger={<Button type="primary">新增</Button>} onSuccess={reload} />
          </Auth>,
        ]}
        request={async () => {
          const data = await menuTree()
          setTree(data)
          const fresh = nonLeafIds(data).filter((id) => !seen.current.has(id))
          fresh.forEach((id) => seen.current.add(id))
          setExpanded((prev) => [...prev, ...fresh])
          return { data, success: true }
        }}
      />
    </PageContainer>
  )
}
