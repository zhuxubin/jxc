import { client } from './client'
import type {
  DaySalesRow,
  InoutReportParams,
  InoutReportRow,
  SalesReportParams,
  SkuSalesRow,
} from '../types'

export async function getInoutReport(params: InoutReportParams): Promise<InoutReportRow[]> {
  const res = await client.get<InoutReportRow[]>('/reports/inout', { params })
  return res.data
}

export async function getSalesReport(
  params: SalesReportParams,
): Promise<(DaySalesRow | SkuSalesRow)[]> {
  const res = await client.get<(DaySalesRow | SkuSalesRow)[]>('/reports/sales', { params })
  return res.data
}
