from typing import Literal

from sqlalchemy import BigInteger, Boolean, Integer, SmallInteger, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.base import TimestampMixin

MenuType = Literal["D", "M", "B"]


class Menu(TimestampMixin, Base):
    __tablename__ = "sys_menu"

    parent_id: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    type: Mapped[str] = mapped_column(String(1))
    name: Mapped[str] = mapped_column(String(64))
    perm: Mapped[str | None] = mapped_column(String(128), unique=True)
    path: Mapped[str | None] = mapped_column(String(255))
    component: Mapped[str | None] = mapped_column(String(255))
    icon: Mapped[str | None] = mapped_column(String(64))
    sort: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    visible: Mapped[int] = mapped_column(SmallInteger, default=1, server_default="1")
    status: Mapped[int] = mapped_column(SmallInteger, default=1, server_default="1")
    seed_key: Mapped[str | None] = mapped_column(String(128), unique=True)
    is_builtin: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
