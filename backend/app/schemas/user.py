from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.schemas.auth import PasswordStr
from app.schemas.common import UTCDateTime


class UserOut(BaseModel):
    id: int
    username: str
    nickname: str
    phone: str | None
    email: str | None
    dept_id: int | None
    status: int
    is_superuser: bool
    created_at: UTCDateTime
    role_ids: list[int]


class UserCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9_]+$")
    password: PasswordStr
    nickname: str = Field(min_length=1, max_length=64)
    phone: str | None = Field(default=None, max_length=32)
    email: EmailStr | None = Field(default=None, max_length=128)
    dept_id: int | None = None
    status: Literal[0, 1] = 1


class UserUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nickname: str = Field(min_length=1, max_length=64)
    phone: str | None = Field(default=None, max_length=32)
    email: EmailStr | None = Field(default=None, max_length=128)


class UserStatusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal[0, 1]


class UserPasswordIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: PasswordStr


class UserRolesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role_ids: list[int]
