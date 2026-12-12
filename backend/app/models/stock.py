from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    SmallInteger,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base
from app.models.base import TimestampMixin


class Stock(TimestampMixin, Base):
    __tablename__ = "biz_stock"
    __table_args__ = (
        UniqueConstraint("warehouse_id", "sku_id", name="uq_stock_wh_sku"),
        CheckConstraint("qty >= 0", name="ck_stock_qty_non_negative"),
    )

    warehouse_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("biz_warehouse.id", ondelete="RESTRICT")
    )
    sku_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("biz_sku.id", ondelete="RESTRICT"))
    qty: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0, server_default="0")


class StockLog(TimestampMixin, Base):
    __tablename__ = "biz_stock_log"
    __table_args__ = (
        Index("ix_stock_log_sku_date", "sku_id", "biz_date"),
        Index("ix_stock_log_biz", "biz_type", "biz_no"),
    )

    warehouse_id: Mapped[int] = mapped_column(BigInteger)
    sku_id: Mapped[int] = mapped_column(BigInteger)
    biz_type: Mapped[str] = mapped_column(String(16))
    biz_no: Mapped[str | None] = mapped_column(String(32))
    biz_date: Mapped[date] = mapped_column(Date)
    change_qty: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    before_qty: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    after_qty: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    remark: Mapped[str | None] = mapped_column(String(255))
    created_by: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")


class StockCheck(TimestampMixin, Base):
    __tablename__ = "biz_stock_check"

    check_no: Mapped[str] = mapped_column(String(32), unique=True)
    warehouse_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("biz_warehouse.id", ondelete="RESTRICT")
    )
    check_type: Mapped[int] = mapped_column(SmallInteger, default=0, server_default="0")
    check_date: Mapped[date] = mapped_column(Date)
    status: Mapped[int] = mapped_column(SmallInteger, default=0, server_default="0")
    remark: Mapped[str | None] = mapped_column(String(255))
    created_by: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    audited_at: Mapped[datetime | None] = mapped_column(DateTime)
    audited_by: Mapped[int | None] = mapped_column(BigInteger)

    items: Mapped[list["StockCheckItem"]] = relationship(
        back_populates="check", cascade="all, delete-orphan", passive_deletes=True
    )


class StockCheckItem(TimestampMixin, Base):
    __tablename__ = "biz_stock_check_item"

    check_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("biz_stock_check.id", ondelete="CASCADE")
    )
    sku_id: Mapped[int] = mapped_column(BigInteger)
    sku_name: Mapped[str] = mapped_column(String(128))
    spec: Mapped[str] = mapped_column(String(128))
    book_qty: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    actual_qty: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    diff_qty: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0, server_default="0")

    check: Mapped[StockCheck] = relationship(back_populates="items")
