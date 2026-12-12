import { client } from './client'
import type { Page, RoleOption, RoleOut } from '../types'

export async function roleOptions(): Promise<RoleOption[]> {
  const res = await client.get<RoleOption[]>('/system/roles/options')
  return res.data
}

export interface RoleListParams {
  page?: number
  page_size?: number
  name?: string
  status?: number
}

export interface RoleCreateBody {
  name: string
  code: string
  sort?: number
  status?: number
  remark?: string | null
}

export interface RoleUpdateBody {
  name: string
  sort: number
  status: number
  remark: string | null
}

export async function listRoles(params: RoleListParams): Promise<Page<RoleOut>> {
  const res = await client.get<Page<RoleOut>>('/system/roles', { params })
  return res.data
}

export async function createRole(body: RoleCreateBody): Promise<RoleOut> {
  const res = await client.post<RoleOut>('/system/roles', body)
  return res.data
}

export async function updateRole(id: number, body: RoleUpdateBody): Promise<RoleOut> {
  const res = await client.put<RoleOut>(`/system/roles/${id}`, body)
  return res.data
}

export async function deleteRole(id: number): Promise<void> {
  await client.delete(`/system/roles/${id}`)
}

export async function setRoleStatus(id: number, status: number): Promise<RoleOut> {
  const res = await client.put<RoleOut>(`/system/roles/${id}/status`, { status })
  return res.data
}

export async function getRoleMenus(id: number): Promise<number[]> {
  const res = await client.get<{ menu_ids: number[] }>(`/system/roles/${id}/menus`)
  return res.data.menu_ids
}

export async function setRoleMenus(id: number, menu_ids: number[]): Promise<void> {
  await client.put(`/system/roles/${id}/menus`, { menu_ids })
}
