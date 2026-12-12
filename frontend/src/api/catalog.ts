import { client } from './client'
import type {
  CategoryInput,
  CategoryNode,
  CustomerInput,
  CustomerListParams,
  CustomerOut,
  Option,
  Page,
  SupplierInput,
  SupplierListParams,
  SupplierOut,
  WarehouseInput,
  WarehouseOut,
} from '../types'

export async function listCategories(): Promise<CategoryNode[]> {
  const res = await client.get<CategoryNode[]>('/base/categories')
  return res.data
}

export async function createCategory(body: CategoryInput): Promise<CategoryNode> {
  const res = await client.post<CategoryNode>('/base/categories', body)
  return res.data
}

export async function updateCategory(id: number, body: CategoryInput): Promise<CategoryNode> {
  const res = await client.put<CategoryNode>(`/base/categories/${id}`, body)
  return res.data
}

export async function deleteCategory(id: number): Promise<void> {
  await client.delete(`/base/categories/${id}`)
}

export async function listSuppliers(params: SupplierListParams): Promise<Page<SupplierOut>> {
  const res = await client.get<Page<SupplierOut>>('/base/suppliers', { params })
  return res.data
}

export async function createSupplier(body: SupplierInput): Promise<SupplierOut> {
  const res = await client.post<SupplierOut>('/base/suppliers', body)
  return res.data
}

export async function updateSupplier(id: number, body: SupplierInput): Promise<SupplierOut> {
  const res = await client.put<SupplierOut>(`/base/suppliers/${id}`, body)
  return res.data
}

export async function deleteSupplier(id: number): Promise<void> {
  await client.delete(`/base/suppliers/${id}`)
}

export async function listCustomers(params: CustomerListParams): Promise<Page<CustomerOut>> {
  const res = await client.get<Page<CustomerOut>>('/base/customers', { params })
  return res.data
}

export async function createCustomer(body: CustomerInput): Promise<CustomerOut> {
  const res = await client.post<CustomerOut>('/base/customers', body)
  return res.data
}

export async function updateCustomer(id: number, body: CustomerInput): Promise<CustomerOut> {
  const res = await client.put<CustomerOut>(`/base/customers/${id}`, body)
  return res.data
}

export async function deleteCustomer(id: number): Promise<void> {
  await client.delete(`/base/customers/${id}`)
}

export async function listWarehouses(): Promise<WarehouseOut[]> {
  const res = await client.get<WarehouseOut[]>('/base/warehouses')
  return res.data
}

export async function createWarehouse(body: WarehouseInput): Promise<WarehouseOut> {
  const res = await client.post<WarehouseOut>('/base/warehouses', body)
  return res.data
}

export async function updateWarehouse(id: number, body: WarehouseInput): Promise<WarehouseOut> {
  const res = await client.put<WarehouseOut>(`/base/warehouses/${id}`, body)
  return res.data
}

export async function categoryOptions(): Promise<Option[]> {
  const res = await client.get<Option[]>('/base/options/categories')
  return res.data
}

export async function supplierOptions(): Promise<Option[]> {
  const res = await client.get<Option[]>('/base/options/suppliers')
  return res.data
}

export async function customerOptions(): Promise<Option[]> {
  const res = await client.get<Option[]>('/base/options/customers')
  return res.data
}

export async function warehouseOptions(): Promise<Option[]> {
  const res = await client.get<Option[]>('/base/options/warehouses')
  return res.data
}
