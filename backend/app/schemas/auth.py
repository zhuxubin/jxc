from typing import Annotated

from pydantic import AfterValidator, BaseModel, Field

from app.schemas.menu import MenuNode


def _max_72_bytes(v: str) -> str:
    if len(v.encode("utf-8")) > 72:
        raise ValueError("password exceeds bcrypt 72-byte limit")
    return v


# 6-64 chars and <=72 UTF-8 bytes (bcrypt limit); reuse for any password that gets hashed.
PasswordStr = Annotated[str, Field(min_length=6, max_length=64), AfterValidator(_max_72_bytes)]


class LoginIn(BaseModel):
    username: str
    password: str = Field(max_length=128)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"


class ChangePasswordIn(BaseModel):
    old_password: str = Field(max_length=128)
    new_password: PasswordStr


class MeUser(BaseModel):
    id: int
    username: str
    nickname: str | None = None
    is_superuser: bool


class MeOut(BaseModel):
    user: MeUser
    perms: list[str]
    menus: list[MenuNode]
