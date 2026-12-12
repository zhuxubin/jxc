from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import UTCDateTime


class RoleOut(BaseModel):
    id: int
    name: str
    code: str
    sort: int
    status: int
    remark: str | None
    created_at: UTCDateTime


class RoleOption(BaseModel):
    id: int
    name: str


class RoleCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=64)
    code: str = Field(min_length=2, max_length=64, pattern=r"^[A-Za-z0-9_]+$")
    sort: int = 0
    status: Literal[0, 1] = 1
    remark: str | None = Field(default=None, max_length=255)


class RoleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=64)
    sort: int = 0
    status: Literal[0, 1] = 1
    remark: str | None = Field(default=None, max_length=255)


class RoleStatusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal[0, 1]


class RoleMenusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    menu_ids: list[int]


class RoleMenusOut(BaseModel):
    menu_ids: list[int]
