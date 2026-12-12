from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class MenuNode(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    parent_id: int
    type: str
    name: str
    perm: str | None = None
    path: str | None = None
    component: str | None = None
    icon: str | None = None
    sort: int
    visible: int
    status: int
    is_builtin: bool
    children: list["MenuNode"] = []


class MenuUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    parent_id: int = Field(default=0, ge=0)
    type: Literal["D", "M", "B"]
    name: str = Field(min_length=1, max_length=64)
    perm: str | None = Field(default=None, max_length=128)
    path: str | None = Field(default=None, max_length=255)
    component: str | None = Field(default=None, max_length=255)
    icon: str | None = Field(default=None, max_length=64)
    sort: int = 0
    visible: Literal[0, 1] = 1
    status: Literal[0, 1] = 1

    @field_validator("perm", "path", "component", "icon", mode="before")
    @classmethod
    def _empty_to_none(cls, v: object) -> object:
        if isinstance(v, str):
            v = v.strip()
            return v or None
        return v


class MenuCreate(MenuUpdate):
    pass
