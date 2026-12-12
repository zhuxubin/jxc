import { client } from './client'
import type { Page, UserOut } from '../types'

export interface UserListParams {
  page?: number
  page_size?: number
  username?: string
  status?: number
}

export interface UserCreateBody {
  username: string
  password: string
  nickname: string
  phone?: string | null
  email?: string | null
  status?: number
}

export interface UserUpdateBody {
  nickname: string
  phone?: string | null
  email?: string | null
}

export async function listUsers(params: UserListParams): Promise<Page<UserOut>> {
  const res = await client.get<Page<UserOut>>('/system/users', { params })
  return res.data
}

export async function getUser(id: number): Promise<UserOut> {
  const res = await client.get<UserOut>(`/system/users/${id}`)
  return res.data
}

export async function createUser(body: UserCreateBody): Promise<UserOut> {
  const res = await client.post<UserOut>('/system/users', body)
  return res.data
}

export async function updateUser(id: number, body: UserUpdateBody): Promise<UserOut> {
  const res = await client.put<UserOut>(`/system/users/${id}`, body)
  return res.data
}

export async function deleteUser(id: number): Promise<void> {
  await client.delete(`/system/users/${id}`)
}

export async function setUserStatus(id: number, status: number): Promise<UserOut> {
  const res = await client.put<UserOut>(`/system/users/${id}/status`, { status })
  return res.data
}

export async function resetUserPassword(id: number, password: string): Promise<void> {
  await client.put(`/system/users/${id}/password`, { password })
}

export async function setUserRoles(id: number, role_ids: number[]): Promise<UserOut> {
  const res = await client.put<UserOut>(`/system/users/${id}/roles`, { role_ids })
  return res.data
}
