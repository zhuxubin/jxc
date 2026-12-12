import { client } from './client'
import type { MenuNode } from '../types'

export async function menuTree(): Promise<MenuNode[]> {
  const res = await client.get<MenuNode[]>('/system/menus')
  return res.data
}

export interface MenuBody {
  parent_id: number
  type: 'D' | 'M' | 'B'
  name: string
  perm?: string | null
  path?: string | null
  component?: string | null
  icon?: string | null
  sort?: number
  visible?: 0 | 1
  status?: 0 | 1
}

export async function createMenu(body: MenuBody): Promise<MenuNode> {
  const res = await client.post<MenuNode>('/system/menus', body)
  return res.data
}

export async function updateMenu(id: number, body: MenuBody): Promise<MenuNode> {
  const res = await client.put<MenuNode>(`/system/menus/${id}`, body)
  return res.data
}

export async function deleteMenu(id: number): Promise<void> {
  await client.delete(`/system/menus/${id}`)
}
