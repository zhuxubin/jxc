import { lazy } from 'react'
import type { ComponentType, LazyExoticComponent } from 'react'

export const componentRegistry: Record<string, LazyExoticComponent<ComponentType>> = {
  'system/user': lazy(() => import('../pages/system/user/index')),
  'system/role': lazy(() => import('../pages/system/role/index')),
  'system/menu': lazy(() => import('../pages/system/menu/index')),
  'base/category': lazy(() => import('../pages/base/category/index')),
  'base/product': lazy(() => import('../pages/base/product/index')),
  'base/supplier': lazy(() => import('../pages/base/supplier/index')),
  'base/customer': lazy(() => import('../pages/base/customer/index')),
  'base/warehouse': lazy(() => import('../pages/base/warehouse/index')),
  'purchase/order': lazy(() => import('../pages/purchase/order/index')),
  'purchase/return': lazy(() => import('../pages/purchase/return/index')),
  'sales/order': lazy(() => import('../pages/sales/order/index')),
  'sales/return': lazy(() => import('../pages/sales/return/index')),
  'stock/stock': lazy(() => import('../pages/stock/stock/index')),
  'stock/log': lazy(() => import('../pages/stock/log/index')),
  'stock/check': lazy(() => import('../pages/stock/check/index')),
  'report/inout': lazy(() => import('../pages/report/inout/index')),
  'report/sales': lazy(() => import('../pages/report/sales/index')),
  'chat/index': lazy(() => import('../pages/chat/index')),
}
