import { client } from './client'
import type {
  Page,
  ProductInput,
  ProductListParams,
  ProductOut,
  SkuSearchItem,
} from '../types'

export async function listProducts(params: ProductListParams): Promise<Page<ProductOut>> {
  const res = await client.get<Page<ProductOut>>('/base/products', { params })
  return res.data
}

export async function getProduct(id: number): Promise<ProductOut> {
  const res = await client.get<ProductOut>(`/base/products/${id}`)
  return res.data
}

export async function createProduct(body: ProductInput): Promise<ProductOut> {
  const res = await client.post<ProductOut>('/base/products', body)
  return res.data
}

export async function updateProduct(id: number, body: ProductInput): Promise<ProductOut> {
  const res = await client.put<ProductOut>(`/base/products/${id}`, body)
  return res.data
}

export async function setProductStatus(id: number, status: 0 | 1): Promise<ProductOut> {
  const res = await client.put<ProductOut>(`/base/products/${id}/status`, { status })
  return res.data
}

export async function searchSkus(keyword?: string): Promise<SkuSearchItem[]> {
  const res = await client.get<SkuSearchItem[]>('/base/skus/search', { params: { keyword } })
  return res.data
}
