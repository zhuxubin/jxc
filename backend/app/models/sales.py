from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import BigInteger, Date, DateTime, ForeignKey, Numeric, SmallInteger, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base
from app.models.base import TimestampMixin


class SalesOrder(TimestampMixin, Base):
    __tablename__ = "biz_sales_order"

    order_no: Mapped[str] = mapped_column(String(32), unique=True)
    # 散客不建档，customer_id 与 customer_name 均为空
    customer_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("biz_customer.id"))
    customer_name: Mapped[str | None] = mapped_column(String(64))
    warehouse_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("biz_warehouse.id"))
    sales_date: Mapped[date] = mapped_column(Date)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    # 整单折扣/抹零，0 ≤ discount ≤ total
    discount_amount: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), default=0, server_default="0"
    )
    # 应付 = 合计 − 折扣；实收默认等于应付但可改，只记录实收不做应收台账
    payable_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    paid_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    pay_method: Mapped[str] = mapped_column(String(16))
    status: Mapped[int] = mapped_column(SmallInteger, default=0, server_default="0")
    remark: Mapped[str | None] = mapped_column(String(255))
    created_by: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    audited_at: Mapped[datetime | None] = mapped_column(DateTime)
    audited_by: Mapped[int | None] = mapped_column(BigInteger)

    items: Mapped[list["SalesOrderItem"]] = relationship(
        back_populates="order", cascade="all, delete-orphan", passive_deletes=True
    )


class SalesOrderItem(TimestampMixin, Base):
    __tablename__ = "biz_sales_order_item"

    order_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("biz_sales_order.id", ondelete="CASCADE")
    )
    sku_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("biz_sku.id"))
    sku_name: Mapped[str] = mapped_column(String(128))
    spec: Mapped[str] = mapped_column(String(128))
    # 销售永远按基本单位，不参与单位换算
    qty: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    # 已退货的基本单位数量，用于退货上限校验
    returned_qty: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0, server_default="0")

    order: Mapped[SalesOrder] = relationship(back_populates="items")


class SalesReturn(TimestampMixin, Base):
    __tablename__ = "biz_sales_return"

    return_no: Mapped[str] = mapped_column(String(32), unique=True)
    sales_order_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("biz_sales_order.id"))
    customer_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("biz_customer.id"))
    customer_name: Mapped[str | None] = mapped_column(String(64))
    warehouse_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("biz_warehouse.id"))
    return_date: Mapped[date] = mapped_column(Date)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    refund_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    status: Mapped[int] = mapped_column(SmallInteger, default=0, server_default="0")
    remark: Mapped[str | None] = mapped_column(String(255))
    created_by: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    audited_at: Mapped[datetime | None] = mapped_column(DateTime)
    audited_by: Mapped[int | None] = mapped_column(BigInteger)

    items: Mapped[list["SalesReturnItem"]] = relationship(
        back_populates="return_", cascade="all, delete-orphan", passive_deletes=True
    )


class SalesReturnItem(TimestampMixin, Base):
    __tablename__ = "biz_sales_return_item"

    return_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("biz_sales_return.id", ondelete="CASCADE")
    )
    sales_order_item_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("biz_sales_order_item.id")
    )
    sku_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("biz_sku.id"))
    sku_name: Mapped[str] = mapped_column(String(128))
    spec: Mapped[str] = mapped_column(String(128))
    qty: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))

    return_: Mapped[SalesReturn] = relationship(back_populates="items")
