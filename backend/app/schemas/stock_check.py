from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import UTCDateTime


class StockCheckScopeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category_id: int | None = Field(default=None, ge=1)
    keyword: str | None = Field(default=None, max_length=64)
    only_below_lower: bool = False


class StockCheckItemIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sku_id: int = Field(ge=1)
    actual_qty: Decimal | None = Field(default=None, ge=0)


class StockCheckIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    check_type: int = Field(default=0, ge=0, le=1)
    check_date: date
    remark: str | None = Field(default=None, max_length=255)
    scope: StockCheckScopeIn | None = None
    items: list[StockCheckItemIn] = Field(default_factory=list, max_length=2000)

    @field_validator("remark", mode="before")
    @classmethod
    def _empty_to_none(cls, v: object) -> object:
        if isinstance(v, str):
            v = v.strip()
            return v or None
        return v


class StockCheckItemOut(BaseModel):
    id: int
    sku_id: int
    sku_name: str
    spec: str
    book_qty: float
    actual_qty: float | None
    diff_qty: float


class StockCheckOut(BaseModel):
    id: int
    check_no: str
    warehouse_id: int
    check_type: int
    check_date: date
    status: int
    remark: str | None
    created_by: int
    created_at: UTCDateTime
    audited_at: UTCDateTime | None
    audited_by: int | None
    items: list[StockCheckItemOut]


class StockListOut(BaseModel):
    sku_id: int
    product_name: str
    sku_code: str
    spec: str
    unit: str
    qty: float
    stock_lower: float


class StockLogOut(BaseModel):
    id: int
    sku_id: int
    product_name: str
    sku_code: str
    spec: str
    unit: str
    biz_type: str
    biz_no: str | None
    biz_date: date
    change_qty: float
    before_qty: float
    after_qty: float
    amount: float | None
    remark: str | None
    created_by: int
    created_at: UTCDateTime
