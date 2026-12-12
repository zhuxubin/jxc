from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import UTCDateTime


class PurchaseOrderItemIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sku_id: int = Field(ge=1)
    qty: Decimal = Field(gt=0)
    unit_price: Decimal = Field(ge=0)


class PurchaseOrderIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    supplier_id: int = Field(ge=1)
    order_date: date
    remark: str | None = Field(default=None, max_length=255)
    items: list[PurchaseOrderItemIn] = Field(min_length=1, max_length=200)

    @field_validator("remark", mode="before")
    @classmethod
    def _empty_to_none(cls, v: object) -> object:
        if isinstance(v, str):
            v = v.strip()
            return v or None
        return v


class PurchaseOrderItemOut(BaseModel):
    id: int
    sku_id: int
    sku_name: str
    spec: str
    qty: float
    unit: str
    ratio: float
    base_qty: float
    unit_price: float
    amount: float
    returned_base_qty: float


class PurchaseOrderOut(BaseModel):
    id: int
    order_no: str
    supplier_id: int
    supplier_name: str
    warehouse_id: int
    order_date: date
    status: int
    total_amount: float
    remark: str | None
    created_by: int
    created_at: UTCDateTime
    audited_at: UTCDateTime | None
    audited_by: int | None
    items: list[PurchaseOrderItemOut]


class PurchaseReturnItemIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    purchase_order_item_id: int = Field(ge=1)
    qty: Decimal = Field(gt=0)
    unit_price: Decimal | None = Field(default=None, ge=0)


class PurchaseReturnIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    purchase_order_id: int = Field(ge=1)
    return_date: date
    remark: str | None = Field(default=None, max_length=255)
    items: list[PurchaseReturnItemIn] = Field(min_length=1, max_length=200)

    @field_validator("remark", mode="before")
    @classmethod
    def _empty_to_none(cls, v: object) -> object:
        if isinstance(v, str):
            v = v.strip()
            return v or None
        return v


class PurchaseReturnItemOut(BaseModel):
    id: int
    purchase_order_item_id: int
    sku_id: int
    sku_name: str
    spec: str
    qty: float
    unit: str
    ratio: float
    base_qty: float
    unit_price: float
    amount: float


class PurchaseReturnOut(BaseModel):
    id: int
    return_no: str
    purchase_order_id: int
    purchase_order_no: str
    supplier_id: int
    supplier_name: str
    warehouse_id: int
    return_date: date
    status: int
    total_amount: float
    remark: str | None
    created_by: int
    created_at: UTCDateTime
    audited_at: UTCDateTime | None
    audited_by: int | None
    items: list[PurchaseReturnItemOut]


class ReturnableItemOut(BaseModel):
    purchase_order_item_id: int
    sku_id: int
    sku_name: str
    spec: str
    unit: str
    ratio: float
    unit_price: float
    ordered_base_qty: float
    returned_base_qty: float
    remaining_base_qty: float
