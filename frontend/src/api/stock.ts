import { client } from './client'
import type {
  Page,
  StockCheckInput,
  StockCheckListParams,
  StockCheckOut,
  StockListItem,
  StockListParams,
  StockLogItem,
  StockLogListParams,
} from '../types'

export async function listStock(params: StockListParams): Promise<Page<StockListItem>> {
  const res = await client.get<Page<StockListItem>>('/stock', { params })
  return res.data
}

export async function listStockLogs(params: StockLogListParams): Promise<Page<StockLogItem>> {
  const res = await client.get<Page<StockLogItem>>('/stock/logs', { params })
  return res.data
}

export async function listStockChecks(
  params: StockCheckListParams,
): Promise<Page<StockCheckOut>> {
  const res = await client.get<Page<StockCheckOut>>('/stock/checks', { params })
  return res.data
}

export async function getStockCheck(id: number): Promise<StockCheckOut> {
  const res = await client.get<StockCheckOut>(`/stock/checks/${id}`)
  return res.data
}

export async function createStockCheck(body: StockCheckInput): Promise<StockCheckOut> {
  const res = await client.post<StockCheckOut>('/stock/checks', body)
  return res.data
}

export async function updateStockCheck(id: number, body: StockCheckInput): Promise<StockCheckOut> {
  const res = await client.put<StockCheckOut>(`/stock/checks/${id}`, body)
  return res.data
}

export async function deleteStockCheck(id: number): Promise<void> {
  await client.delete(`/stock/checks/${id}`)
}

export async function auditStockCheck(id: number): Promise<StockCheckOut> {
  const res = await client.post<StockCheckOut>(`/stock/checks/${id}/audit`)
  return res.data
}
