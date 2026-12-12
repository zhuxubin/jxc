from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import UTCDateTime

PayMethod = Literal["cash", "wechat", "alipay", "bank"]


class SalesOrderItemIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sku_id: int = Field(ge=1)
    qty: Decimal = Field(gt=0)
    unit_price: Decimal = Field(ge=0)


class SalesOrderIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    customer_id: int | None = Field(default=None, ge=1)
    customer_name: str | None = Field(default=None, max_length=64)
    sales_date: date
    discount_amount: Decimal = Field(default=Decimal("0"))
    paid_amount: Decimal | None = None
    pay_method: PayMethod
    remark: str | None = Field(default=None, max_length=255)
    items: list[SalesOrderItemIn] = Field(min_length=1, max_length=200)

    @field_validator("customer_name", "remark", mode="before")
    @classmethod
    def _empty_to_none(cls, v: object) -> object:
        if isinstance(v, str):
            v = v.strip()
            return v or None
        return v


class SalesOrderItemOut(BaseModel):
    id: int
    sku_id: int
    sku_name: str
    spec: str
    qty: float
    unit_price: float
    amount: float
    returned_qty: float


class SalesOrderOut(BaseModel):
    id: int
    order_no: str
    customer_id: int | None
    customer_name: str | None
    warehouse_id: int
    sales_date: date
    status: int
    total_amount: float
    discount_amount: float
    payable_amount: float
    paid_amount: float
    pay_method: str
    remark: str | None
    created_by: int
    created_at: UTCDateTime
    audited_at: UTCDateTime | None
    audited_by: int | None
    items: list[SalesOrderItemOut]


class SalesReturnItemIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sales_order_item_id: int = Field(ge=1)
    qty: Decimal = Field(gt=0)
    unit_price: Decimal | None = Field(default=None, ge=0)


class SalesReturnIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sales_order_id: int = Field(ge=1)
    return_date: date
    refund_amount: Decimal | None = None
    remark: str | None = Field(default=None, max_length=255)
    items: list[SalesReturnItemIn] = Field(min_length=1, max_length=200)

    @field_validator("remark", mode="before")
    @classmethod
    def _empty_to_none(cls, v: object) -> object:
        if isinstance(v, str):
            v = v.strip()
            return v or None
        return v


class SalesReturnItemOut(BaseModel):
    id: int
    sales_order_item_id: int
    sku_id: int
    sku_name: str
    spec: str
    qty: float
    unit_price: float
    amount: float


class SalesReturnOut(BaseModel):
    id: int
    return_no: str
    sales_order_id: int
    sales_order_no: str
    customer_id: int | None
    customer_name: str | None
    warehouse_id: int
    return_date: date
    status: int
    total_amount: float
    refund_amount: float
    remark: str | None
    created_by: int
    created_at: UTCDateTime
    audited_at: UTCDateTime | None
    audited_by: int | None
    items: list[SalesReturnItemOut]


class ReturnableItemOut(BaseModel):
    sales_order_item_id: int
    sku_id: int
    sku_name: str
    spec: str
    unit_price: float
    ordered_qty: float
    returned_qty: float
    remaining_qty: float
