import { client } from './client'
import type { Me } from '../types'

export async function login(username: string, password: string): Promise<string> {
  const res = await client.post<{ access_token: string }>('/auth/login', { username, password })
  return res.data.access_token
}

export async function fetchMe(): Promise<Me> {
  const res = await client.get<Me>('/auth/me')
  return res.data
}

export async function changePassword(old_password: string, new_password: string): Promise<void> {
  await client.put('/auth/password', { old_password, new_password })
}
