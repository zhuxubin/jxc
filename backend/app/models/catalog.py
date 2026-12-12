from decimal import Decimal

from sqlalchemy import BigInteger, ForeignKey, Integer, Numeric, SmallInteger, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base
from app.models.base import TimestampMixin


class Category(TimestampMixin, Base):
    __tablename__ = "biz_category"

    name: Mapped[str] = mapped_column(String(64))
    parent_id: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    sort: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    status: Mapped[int] = mapped_column(SmallInteger, default=1, server_default="1")


class Product(TimestampMixin, Base):
    __tablename__ = "biz_product"

    code: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(128))
    category_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("biz_category.id", ondelete="RESTRICT")
    )
    brand: Mapped[str | None] = mapped_column(String(64))
    unit: Mapped[str] = mapped_column(String(16), default="个", server_default="个")
    remark: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[int] = mapped_column(SmallInteger, default=1, server_default="1")

    skus: Mapped[list["Sku"]] = relationship(back_populates="product", passive_deletes=True)


class Sku(TimestampMixin, Base):
    __tablename__ = "biz_sku"

    product_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("biz_product.id", ondelete="CASCADE")
    )
    code: Mapped[str] = mapped_column(String(64), unique=True)
    spec: Mapped[str] = mapped_column(String(128))
    barcode: Mapped[str | None] = mapped_column(String(64))
    purchase_unit: Mapped[str | None] = mapped_column(String(16))
    purchase_ratio: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), default=1, server_default="1"
    )
    purchase_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, server_default="0")
    retail_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, server_default="0")
    stock_lower: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    status: Mapped[int] = mapped_column(SmallInteger, default=1, server_default="1")

    product: Mapped[Product] = relationship(back_populates="skus")


class Supplier(TimestampMixin, Base):
    __tablename__ = "biz_supplier"

    name: Mapped[str] = mapped_column(String(128))
    contact: Mapped[str | None] = mapped_column(String(64))
    phone: Mapped[str | None] = mapped_column(String(32))
    address: Mapped[str | None] = mapped_column(String(255))
    remark: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[int] = mapped_column(SmallInteger, default=1, server_default="1")


class Customer(TimestampMixin, Base):
    __tablename__ = "biz_customer"

    name: Mapped[str] = mapped_column(String(64))
    phone: Mapped[str | None] = mapped_column(String(32))
    remark: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[int] = mapped_column(SmallInteger, default=1, server_default="1")


class Warehouse(TimestampMixin, Base):
    __tablename__ = "biz_warehouse"

    name: Mapped[str] = mapped_column(String(64), unique=True)
    code: Mapped[str] = mapped_column(String(32), unique=True)
    is_default: Mapped[int] = mapped_column(SmallInteger, default=0, server_default="0")
    status: Mapped[int] = mapped_column(SmallInteger, default=1, server_default="1")
