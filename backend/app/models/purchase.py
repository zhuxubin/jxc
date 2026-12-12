from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import BigInteger, Date, DateTime, ForeignKey, Numeric, SmallInteger, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base
from app.models.base import TimestampMixin


class PurchaseOrder(TimestampMixin, Base):
    __tablename__ = "biz_purchase_order"

    order_no: Mapped[str] = mapped_column(String(32), unique=True)
    supplier_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("biz_supplier.id", ondelete="RESTRICT")
    )
    warehouse_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("biz_warehouse.id", ondelete="RESTRICT")
    )
    order_date: Mapped[date] = mapped_column(Date)
    status: Mapped[int] = mapped_column(SmallInteger, default=0, server_default="0")
    total_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    remark: Mapped[str | None] = mapped_column(String(255))
    created_by: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    audited_at: Mapped[datetime | None] = mapped_column(DateTime)
    audited_by: Mapped[int | None] = mapped_column(BigInteger)

    items: Mapped[list["PurchaseOrderItem"]] = relationship(
        back_populates="order", cascade="all, delete-orphan", passive_deletes=True
    )


class PurchaseOrderItem(TimestampMixin, Base):
    __tablename__ = "biz_purchase_order_item"

    order_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("biz_purchase_order.id", ondelete="CASCADE")
    )
    sku_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("biz_sku.id", ondelete="RESTRICT"))
    sku_name: Mapped[str] = mapped_column(String(128))
    spec: Mapped[str] = mapped_column(String(128))
    # 以下数量按采购单位记录，base_qty 为换算后的基本单位数量
    qty: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    unit: Mapped[str] = mapped_column(String(16))
    ratio: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    base_qty: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    # 已退货的基本单位数量，用于退货上限校验
    returned_base_qty: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), default=0, server_default="0"
    )

    order: Mapped[PurchaseOrder] = relationship(back_populates="items")


class PurchaseReturn(TimestampMixin, Base):
    __tablename__ = "biz_purchase_return"

    return_no: Mapped[str] = mapped_column(String(32), unique=True)
    purchase_order_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("biz_purchase_order.id", ondelete="RESTRICT")
    )
    supplier_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("biz_supplier.id", ondelete="RESTRICT")
    )
    warehouse_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("biz_warehouse.id", ondelete="RESTRICT")
    )
    return_date: Mapped[date] = mapped_column(Date)
    status: Mapped[int] = mapped_column(SmallInteger, default=0, server_default="0")
    total_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    remark: Mapped[str | None] = mapped_column(String(255))
    created_by: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    audited_at: Mapped[datetime | None] = mapped_column(DateTime)
    audited_by: Mapped[int | None] = mapped_column(BigInteger)

    items: Mapped[list["PurchaseReturnItem"]] = relationship(
        back_populates="return_", cascade="all, delete-orphan", passive_deletes=True
    )


class PurchaseReturnItem(TimestampMixin, Base):
    __tablename__ = "biz_purchase_return_item"

    return_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("biz_purchase_return.id", ondelete="CASCADE")
    )
    purchase_order_item_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("biz_purchase_order_item.id", ondelete="RESTRICT")
    )
    sku_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("biz_sku.id", ondelete="RESTRICT"))
    sku_name: Mapped[str] = mapped_column(String(128))
    spec: Mapped[str] = mapped_column(String(128))
    qty: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    unit: Mapped[str] = mapped_column(String(16))
    ratio: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    base_qty: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))

    return_: Mapped[PurchaseReturn] = relationship(back_populates="items")
