from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.common import UTCDateTime


class SkuIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int | None = None
    code: str = Field(min_length=1, max_length=64)
    spec: str = Field(min_length=1, max_length=128)
    barcode: str | None = Field(default=None, max_length=64)
    purchase_unit: str | None = Field(default=None, max_length=16)
    purchase_ratio: Decimal = Field(default=Decimal("1"), gt=0)
    purchase_price: Decimal = Field(default=Decimal("0"), ge=0)
    retail_price: Decimal = Field(default=Decimal("0"), ge=0)
    stock_lower: Decimal = Field(default=Decimal("0"), ge=0)
    status: Literal[0, 1] = 1

    @field_validator("code", "spec", mode="before")
    @classmethod
    def _strip(cls, v: object) -> object:
        if isinstance(v, str):
            return v.strip()
        return v

    @field_validator("barcode", "purchase_unit", mode="before")
    @classmethod
    def _empty_to_none(cls, v: object) -> object:
        if isinstance(v, str):
            v = v.strip()
            return v or None
        return v

    @model_validator(mode="after")
    def _ratio_without_purchase_unit(self) -> "SkuIn":
        if self.purchase_unit is None:
            self.purchase_ratio = Decimal("1")
        return self


class ProductIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=128)
    category_id: int = Field(ge=1)
    brand: str | None = Field(default=None, max_length=64)
    unit: str = Field(default="个", min_length=1, max_length=16)
    remark: str | None = Field(default=None, max_length=255)
    status: Literal[0, 1] = 1
    skus: list[SkuIn] = Field(min_length=1)

    @field_validator("code", "name", "unit", mode="before")
    @classmethod
    def _strip(cls, v: object) -> object:
        if isinstance(v, str):
            return v.strip()
        return v

    @field_validator("brand", "remark", mode="before")
    @classmethod
    def _empty_to_none(cls, v: object) -> object:
        if isinstance(v, str):
            v = v.strip()
            return v or None
        return v


class ProductStatusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal[0, 1]


class SkuOut(BaseModel):
    id: int
    code: str
    spec: str
    barcode: str | None
    purchase_unit: str | None
    purchase_ratio: float
    purchase_price: float
    retail_price: float
    stock_lower: float
    status: int
    created_at: UTCDateTime


class ProductOut(BaseModel):
    id: int
    code: str
    name: str
    category_id: int
    brand: str | None
    unit: str
    remark: str | None
    status: int
    created_at: UTCDateTime
    skus: list[SkuOut]


class SkuSearchOut(BaseModel):
    id: int
    product_name: str
    code: str
    spec: str
    retail_price: float
    purchase_unit: str | None
    purchase_ratio: float
    unit: str
