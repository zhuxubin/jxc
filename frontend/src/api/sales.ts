import { client } from './client'
import type {
  Page,
  SalesOrderInput,
  SalesOrderListParams,
  SalesOrderOut,
  SalesReturnInput,
  SalesReturnListParams,
  SalesReturnOut,
  SalesReturnableItem,
} from '../types'

export async function listSalesOrders(
  params: SalesOrderListParams,
): Promise<Page<SalesOrderOut>> {
  const res = await client.get<Page<SalesOrderOut>>('/sales/orders', { params })
  return res.data
}

export async function getSalesOrder(id: number): Promise<SalesOrderOut> {
  const res = await client.get<SalesOrderOut>(`/sales/orders/${id}`)
  return res.data
}

export async function createSalesOrder(body: SalesOrderInput): Promise<SalesOrderOut> {
  const res = await client.post<SalesOrderOut>('/sales/orders', body)
  return res.data
}

export async function updateSalesOrder(id: number, body: SalesOrderInput): Promise<SalesOrderOut> {
  const res = await client.put<SalesOrderOut>(`/sales/orders/${id}`, body)
  return res.data
}

export async function deleteSalesOrder(id: number): Promise<void> {
  await client.delete(`/sales/orders/${id}`)
}

export async function auditSalesOrder(id: number): Promise<SalesOrderOut> {
  const res = await client.post<SalesOrderOut>(`/sales/orders/${id}/audit`)
  return res.data
}

export async function listSalesReturnable(orderId: number): Promise<SalesReturnableItem[]> {
  const res = await client.get<SalesReturnableItem[]>(`/sales/orders/${orderId}/returnable`)
  return res.data
}

export async function listSalesReturns(
  params: SalesReturnListParams,
): Promise<Page<SalesReturnOut>> {
  const res = await client.get<Page<SalesReturnOut>>('/sales/returns', { params })
  return res.data
}

export async function getSalesReturn(id: number): Promise<SalesReturnOut> {
  const res = await client.get<SalesReturnOut>(`/sales/returns/${id}`)
  return res.data
}

export async function createSalesReturn(body: SalesReturnInput): Promise<SalesReturnOut> {
  const res = await client.post<SalesReturnOut>('/sales/returns', body)
  return res.data
}

export async function updateSalesReturn(
  id: number,
  body: SalesReturnInput,
): Promise<SalesReturnOut> {
  const res = await client.put<SalesReturnOut>(`/sales/returns/${id}`, body)
  return res.data
}

export async function deleteSalesReturn(id: number): Promise<void> {
  await client.delete(`/sales/returns/${id}`)
}

export async function auditSalesReturn(id: number): Promise<SalesReturnOut> {
  const res = await client.post<SalesReturnOut>(`/sales/returns/${id}/audit`)
  return res.data
}
