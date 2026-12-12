export interface MenuNode {
  id: number
  parent_id: number | null
  type: 'D' | 'M' | 'B'
  name: string
  perm: string | null
  path: string | null
  component: string | null
  icon: string | null
  sort: number
  visible: 0 | 1
  status: 0 | 1
  is_builtin: boolean
  children: MenuNode[]
}

export interface Me {
  user: { id: number; username: string; nickname: string; is_superuser: boolean }
  perms: string[]
  menus: MenuNode[]
}

export interface UserOut {
  id: number
  username: string
  nickname: string
  phone: string | null
  email: string | null
  dept_id: number | null
  status: number
  is_superuser: boolean
  created_at: string
  role_ids: number[]
}

export interface Page<T> {
  items: T[]
  total: number
}

export interface RoleOption {
  id: number
  name: string
}

export interface RoleOut {
  id: number
  name: string
  code: string
  sort: number
  status: number
  remark: string | null
  created_at: string
}

/* ---------- 基础资料 ---------- */

export interface CategoryNode {
  id: number
  name: string
  parent_id: number
  sort: number
  status: 0 | 1
  children: CategoryNode[]
}

export interface CategoryInput {
  name: string
  parent_id?: number
  sort?: number
  status?: 0 | 1
}

export interface SupplierOut {
  id: number
  name: string
  contact: string | null
  phone: string | null
  address: string | null
  remark: string | null
  status: 0 | 1
  created_at: string
}

export interface SupplierInput {
  name: string
  contact?: string | null
  phone?: string | null
  address?: string | null
  remark?: string | null
  status?: 0 | 1
}

export interface CustomerOut {
  id: number
  name: string
  phone: string | null
  remark: string | null
  status: 0 | 1
  created_at: string
}

export interface CustomerInput {
  name: string
  phone?: string | null
  remark?: string | null
  status?: 0 | 1
}

export interface WarehouseOut {
  id: number
  name: string
  code: string
  is_default: 0 | 1
  status: 0 | 1
  created_at: string
}

export interface WarehouseInput {
  name: string
  code: string
  is_default?: 0 | 1
  status?: 0 | 1
}

export interface Option {
  id: number
  name: string
}

export interface SupplierListParams {
  page?: number
  page_size?: number
  name?: string
  status?: 0 | 1
}

export interface CustomerListParams {
  page?: number
  page_size?: number
  name?: string
  status?: 0 | 1
}

/* ---------- 商品与规格 ---------- */

export interface SkuOut {
  id: number
  code: string
  spec: string
  barcode: string | null
  purchase_unit: string | null
  purchase_ratio: number
  purchase_price: number
  retail_price: number
  stock_lower: number
  status: 0 | 1
  created_at: string
}

export interface ProductOut {
  id: number
  code: string
  name: string
  category_id: number
  brand: string | null
  unit: string
  remark: string | null
  status: 0 | 1
  created_at: string
  skus: SkuOut[]
}

export interface SkuInput {
  id?: number | null
  code: string
  spec: string
  barcode?: string | null
  purchase_unit?: string | null
  purchase_ratio?: number
  purchase_price?: number
  retail_price?: number
  stock_lower?: number
  status?: 0 | 1
}

export interface ProductInput {
  code: string
  name: string
  category_id: number
  brand?: string | null
  unit?: string
  remark?: string | null
  status?: 0 | 1
  skus: SkuInput[]
}

export interface ProductListParams {
  page?: number
  page_size?: number
  keyword?: string
  category_id?: number
  status?: 0 | 1
}

export interface SkuSearchItem {
  id: number
  product_name: string
  code: string
  spec: string
  retail_price: number
  purchase_unit: string | null
  purchase_ratio: number
  unit: string
}

/* ---------- 采购 ---------- */

export interface PurchaseOrderItemInput {
  sku_id: number
  qty: number
  unit_price: number
}

export interface PurchaseOrderInput {
  supplier_id: number
  order_date: string
  remark?: string | null
  items: PurchaseOrderItemInput[]
}

export interface PurchaseOrderItemOut {
  id: number
  sku_id: number
  sku_name: string
  spec: string
  qty: number
  unit: string
  ratio: number
  base_qty: number
  unit_price: number
  amount: number
  returned_base_qty: number
}

export interface PurchaseOrderOut {
  id: number
  order_no: string
  supplier_id: number
  supplier_name: string
  warehouse_id: number
  order_date: string
  status: 0 | 1
  total_amount: number
  remark: string | null
  created_by: number
  created_at: string
  audited_at: string | null
  audited_by: number | null
  items: PurchaseOrderItemOut[]
}

export interface PurchaseOrderListParams {
  page?: number
  page_size?: number
  keyword?: string
  supplier_id?: number
  status?: 0 | 1
  start_date?: string
  end_date?: string
}

export interface PurchaseReturnItemInput {
  purchase_order_item_id: number
  qty: number
  unit_price?: number | null
}

export interface PurchaseReturnInput {
  purchase_order_id: number
  return_date: string
  remark?: string | null
  items: PurchaseReturnItemInput[]
}

export interface PurchaseReturnItemOut {
  id: number
  purchase_order_item_id: number
  sku_id: number
  sku_name: string
  spec: string
  qty: number
  unit: string
  ratio: number
  base_qty: number
  unit_price: number
  amount: number
}

export interface PurchaseReturnOut {
  id: number
  return_no: string
  purchase_order_id: number
  purchase_order_no: string
  supplier_id: number
  supplier_name: string
  warehouse_id: number
  return_date: string
  status: 0 | 1
  total_amount: number
  remark: string | null
  created_by: number
  created_at: string
  audited_at: string | null
  audited_by: number | null
  items: PurchaseReturnItemOut[]
}

export interface PurchaseReturnListParams {
  page?: number
  page_size?: number
  keyword?: string
  supplier_id?: number
  status?: 0 | 1
  start_date?: string
  end_date?: string
}

export interface PurchaseReturnableItem {
  purchase_order_item_id: number
  sku_id: number
  sku_name: string
  spec: string
  unit: string
  ratio: number
  unit_price: number
  ordered_base_qty: number
  returned_base_qty: number
  remaining_base_qty: number
}

/* ---------- 销售 ---------- */

export type PayMethod = 'cash' | 'wechat' | 'alipay' | 'bank'

export interface SalesOrderItemInput {
  sku_id: number
  qty: number
  unit_price: number
}

export interface SalesOrderInput {
  customer_id?: number | null
  customer_name?: string | null
  sales_date: string
  discount_amount?: number
  paid_amount?: number | null
  pay_method: PayMethod
  remark?: string | null
  items: SalesOrderItemInput[]
}

export interface SalesOrderItemOut {
  id: number
  sku_id: number
  sku_name: string
  spec: string
  qty: number
  unit_price: number
  amount: number
  returned_qty: number
}

export interface SalesOrderOut {
  id: number
  order_no: string
  customer_id: number | null
  customer_name: string | null
  warehouse_id: number
  sales_date: string
  status: 0 | 1
  total_amount: number
  discount_amount: number
  payable_amount: number
  paid_amount: number
  pay_method: PayMethod
  remark: string | null
  created_by: number
  created_at: string
  audited_at: string | null
  audited_by: number | null
  items: SalesOrderItemOut[]
}

export interface SalesOrderListParams {
  page?: number
  page_size?: number
  keyword?: string
  customer_id?: number
  status?: 0 | 1
  start_date?: string
  end_date?: string
}

export interface SalesReturnItemInput {
  sales_order_item_id: number
  qty: number
  unit_price?: number | null
}

export interface SalesReturnInput {
  sales_order_id: number
  return_date: string
  refund_amount?: number | null
  remark?: string | null
  items: SalesReturnItemInput[]
}

export interface SalesReturnItemOut {
  id: number
  sales_order_item_id: number
  sku_id: number
  sku_name: string
  spec: string
  qty: number
  unit_price: number
  amount: number
}

export interface SalesReturnOut {
  id: number
  return_no: string
  sales_order_id: number
  sales_order_no: string
  customer_id: number | null
  customer_name: string | null
  warehouse_id: number
  return_date: string
  status: 0 | 1
  total_amount: number
  refund_amount: number
  remark: string | null
  created_by: number
  created_at: string
  audited_at: string | null
  audited_by: number | null
  items: SalesReturnItemOut[]
}

export interface SalesReturnListParams {
  page?: number
  page_size?: number
  keyword?: string
  customer_id?: number
  status?: 0 | 1
  start_date?: string
  end_date?: string
}

export interface SalesReturnableItem {
  sales_order_item_id: number
  sku_id: number
  sku_name: string
  spec: string
  unit_price: number
  ordered_qty: number
  returned_qty: number
  remaining_qty: number
}

/* ---------- 库存 ---------- */

export interface StockListItem {
  sku_id: number
  product_name: string
  sku_code: string
  spec: string
  unit: string
  qty: number
  stock_lower: number
}

export interface StockListParams {
  page?: number
  page_size?: number
  keyword?: string
  category_id?: number
  below_lower?: boolean
}

export interface StockLogItem {
  id: number
  sku_id: number
  product_name: string
  sku_code: string
  spec: string
  unit: string
  biz_type: string
  biz_no: string | null
  biz_date: string
  change_qty: number
  before_qty: number
  after_qty: number
  amount: number | null
  remark: string | null
  created_by: number
  created_at: string
}

export interface StockLogListParams {
  page?: number
  page_size?: number
  sku_id?: number
  biz_type?: string
  biz_no?: string
  start_date?: string
  end_date?: string
}

export interface StockCheckScopeInput {
  category_id?: number | null
  keyword?: string | null
  only_below_lower?: boolean
}

export interface StockCheckItemInput {
  sku_id: number
  actual_qty?: number | null
}

export interface StockCheckInput {
  check_type?: 0 | 1
  check_date: string
  remark?: string | null
  scope?: StockCheckScopeInput | null
  items?: StockCheckItemInput[]
}

export interface StockCheckItemOut {
  id: number
  sku_id: number
  sku_name: string
  spec: string
  book_qty: number
  actual_qty: number | null
  diff_qty: number
}

export interface StockCheckOut {
  id: number
  check_no: string
  warehouse_id: number
  check_type: 0 | 1
  check_date: string
  status: 0 | 1
  remark: string | null
  created_by: number
  created_at: string
  audited_at: string | null
  audited_by: number | null
  items: StockCheckItemOut[]
}

export interface StockCheckListParams {
  page?: number
  page_size?: number
  keyword?: string
  status?: 0 | 1
  check_type?: 0 | 1
  start_date?: string
  end_date?: string
}

/* ---------- 报表 ---------- */

export interface InoutReportRow {
  sku_id: number
  product_name: string
  sku_code: string
  spec: string
  unit: string
  opening_qty: number
  in_qty: number
  out_qty: number
  closing_qty: number
  purchase_amount: number
  sales_amount: number
  gross_profit: number
}

export interface InoutReportParams {
  start_date?: string
  end_date?: string
  category_id?: number
  keyword?: string
}

export interface DaySalesRow {
  sales_date: string
  order_count: number
  qty: number
  amount: number
}

export interface SkuSalesRow {
  sku_id: number
  product_name: string
  spec: string
  qty: number
  amount: number
  gross_profit: number
}

export interface SalesReportParams {
  start_date?: string
  end_date?: string
  group_by?: 'day' | 'sku'
}
