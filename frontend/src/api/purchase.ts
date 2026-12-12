import { client } from './client'
import type {
  Page,
  PurchaseOrderInput,
  PurchaseOrderListParams,
  PurchaseOrderOut,
  PurchaseReturnInput,
  PurchaseReturnListParams,
  PurchaseReturnOut,
  PurchaseReturnableItem,
} from '../types'

export async function listPurchaseOrders(
  params: PurchaseOrderListParams,
): Promise<Page<PurchaseOrderOut>> {
  const res = await client.get<Page<PurchaseOrderOut>>('/purchase/orders', { params })
  return res.data
}

export async function getPurchaseOrder(id: number): Promise<PurchaseOrderOut> {
  const res = await client.get<PurchaseOrderOut>(`/purchase/orders/${id}`)
  return res.data
}

export async function createPurchaseOrder(body: PurchaseOrderInput): Promise<PurchaseOrderOut> {
  const res = await client.post<PurchaseOrderOut>('/purchase/orders', body)
  return res.data
}

export async function updatePurchaseOrder(
  id: number,
  body: PurchaseOrderInput,
): Promise<PurchaseOrderOut> {
  const res = await client.put<PurchaseOrderOut>(`/purchase/orders/${id}`, body)
  return res.data
}

export async function deletePurchaseOrder(id: number): Promise<void> {
  await client.delete(`/purchase/orders/${id}`)
}

export async function auditPurchaseOrder(id: number): Promise<PurchaseOrderOut> {
  const res = await client.post<PurchaseOrderOut>(`/purchase/orders/${id}/audit`)
  return res.data
}

export async function listPurchaseReturnable(
  orderId: number,
): Promise<PurchaseReturnableItem[]> {
  const res = await client.get<PurchaseReturnableItem[]>(
    `/purchase/orders/${orderId}/returnable`,
  )
  return res.data
}

export async function listPurchaseReturns(
  params: PurchaseReturnListParams,
): Promise<Page<PurchaseReturnOut>> {
  const res = await client.get<Page<PurchaseReturnOut>>('/purchase/returns', { params })
  return res.data
}

export async function getPurchaseReturn(id: number): Promise<PurchaseReturnOut> {
  const res = await client.get<PurchaseReturnOut>(`/purchase/returns/${id}`)
  return res.data
}

export async function createPurchaseReturn(body: PurchaseReturnInput): Promise<PurchaseReturnOut> {
  const res = await client.post<PurchaseReturnOut>('/purchase/returns', body)
  return res.data
}

export async function updatePurchaseReturn(
  id: number,
  body: PurchaseReturnInput,
): Promise<PurchaseReturnOut> {
  const res = await client.put<PurchaseReturnOut>(`/purchase/returns/${id}`, body)
  return res.data
}

export async function deletePurchaseReturn(id: number): Promise<void> {
  await client.delete(`/purchase/returns/${id}`)
}

export async function auditPurchaseReturn(id: number): Promise<PurchaseReturnOut> {
  const res = await client.post<PurchaseReturnOut>(`/purchase/returns/${id}/audit`)
  return res.data
}
