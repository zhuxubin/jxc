from sqlalchemy import BigInteger, Column, ForeignKey, Integer, SmallInteger, String, Table
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base
from app.models.base import TimestampMixin
from app.models.menu import Menu

sys_role_menu = Table(
    "sys_role_menu",
    Base.metadata,
    Column("role_id", BigInteger, ForeignKey("sys_role.id", ondelete="CASCADE"), primary_key=True),
    Column("menu_id", BigInteger, ForeignKey("sys_menu.id", ondelete="CASCADE"), primary_key=True),
)


class Role(TimestampMixin, Base):
    __tablename__ = "sys_role"

    name: Mapped[str] = mapped_column(String(64))
    code: Mapped[str] = mapped_column(String(64), unique=True)
    sort: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    status: Mapped[int] = mapped_column(SmallInteger, default=1, server_default="1")
    remark: Mapped[str | None] = mapped_column(String(255))

    menus: Mapped[list[Menu]] = relationship(secondary=sys_role_menu, passive_deletes=True)
