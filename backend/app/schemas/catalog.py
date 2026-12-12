from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import UTCDateTime


class CategoryOut(BaseModel):
    id: int
    name: str
    parent_id: int
    sort: int
    status: int
    children: list["CategoryOut"] = []


class CategoryIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=64)
    parent_id: int = Field(default=0, ge=0)
    sort: int = 0
    status: Literal[0, 1] = 1

    @field_validator("name", mode="before")
    @classmethod
    def _strip_name(cls, v: object) -> object:
        if isinstance(v, str):
            return v.strip()
        return v


class SupplierIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=128)
    contact: str | None = Field(default=None, max_length=64)
    phone: str | None = Field(default=None, max_length=32)
    address: str | None = Field(default=None, max_length=255)
    remark: str | None = Field(default=None, max_length=255)
    status: Literal[0, 1] = 1

    @field_validator("name", mode="before")
    @classmethod
    def _strip_name(cls, v: object) -> object:
        if isinstance(v, str):
            return v.strip()
        return v

    @field_validator("contact", "phone", "address", "remark", mode="before")
    @classmethod
    def _empty_to_none(cls, v: object) -> object:
        if isinstance(v, str):
            v = v.strip()
            return v or None
        return v


class SupplierOut(BaseModel):
    id: int
    name: str
    contact: str | None
    phone: str | None
    address: str | None
    remark: str | None
    status: int
    created_at: UTCDateTime


class CustomerIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=64)
    phone: str | None = Field(default=None, max_length=32)
    remark: str | None = Field(default=None, max_length=255)
    status: Literal[0, 1] = 1

    @field_validator("name", mode="before")
    @classmethod
    def _strip_name(cls, v: object) -> object:
        if isinstance(v, str):
            return v.strip()
        return v

    @field_validator("phone", "remark", mode="before")
    @classmethod
    def _empty_to_none(cls, v: object) -> object:
        if isinstance(v, str):
            v = v.strip()
            return v or None
        return v


class CustomerOut(BaseModel):
    id: int
    name: str
    phone: str | None
    remark: str | None
    status: int
    created_at: UTCDateTime


class WarehouseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=64)
    code: str = Field(min_length=1, max_length=32)
    is_default: Literal[0, 1] = 0
    status: Literal[0, 1] = 1

    @field_validator("name", "code", mode="before")
    @classmethod
    def _strip(cls, v: object) -> object:
        if isinstance(v, str):
            return v.strip()
        return v


class WarehouseOut(BaseModel):
    id: int
    name: str
    code: str
    is_default: int
    status: int
    created_at: UTCDateTime


class OptionOut(BaseModel):
    id: int
    name: str
