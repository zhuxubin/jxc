from datetime import date

from pydantic import BaseModel


class InoutRow(BaseModel):
    sku_id: int
    product_name: str
    sku_code: str
    spec: str
    unit: str
    opening_qty: float
    in_qty: float
    out_qty: float
    closing_qty: float
    purchase_amount: float
    sales_amount: float
    # 估算：销售金额 − 销售数量 × 规格当前参考进价，前端标注「估」
    gross_profit: float


class DaySalesRow(BaseModel):
    sales_date: date
    order_count: int
    qty: float
    amount: float


class SkuSalesRow(BaseModel):
    sku_id: int
    product_name: str
    spec: str
    qty: float
    amount: float
    gross_profit: float
