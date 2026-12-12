"""库存内核：默认仓库、按行加锁的数量调整与流水。

`adjust_stock` 不 commit，由调用方（审核接口）在自己的事务里提交。
并发正确性靠 MySQL 行锁串行：确保库存行存在 → `SELECT ... FOR UPDATE` → 校验 → 更新 → 写流水。
"""

from datetime import date
from decimal import Decimal

from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BizError
from app.models import Product, Sku, Stock, StockLog, Warehouse


async def default_warehouse_id(db: AsyncSession) -> int:
    warehouse_id = (
        await db.execute(
            select(Warehouse.id)
            .where(Warehouse.status == 1)
            .order_by(Warehouse.id)
            .limit(1)
        )
    ).scalar_one_or_none()
    if warehouse_id is None:
        raise BizError("未配置仓库")
    return warehouse_id


async def _sku_label(db: AsyncSession, sku_id: int) -> str:
    row = (
        await db.execute(
            select(Product.name, Sku.spec)
            .join(Sku, Sku.product_id == Product.id)
            .where(Sku.id == sku_id)
        )
    ).first()
    if row is None:
        return f"规格 {sku_id}"
    name, spec = row
    return f"{name} {spec}".strip()


async def _ensure_stock_row(db: AsyncSession, warehouse_id: int, sku_id: int) -> None:
    # INSERT IGNORE 让并发首插不报唯一键冲突，已存在时什么都不做
    await db.execute(
        insert(Stock)
        .prefix_with("IGNORE")
        .values(warehouse_id=warehouse_id, sku_id=sku_id, qty=Decimal("0"))
    )


async def adjust_stock(
    db: AsyncSession,
    *,
    warehouse_id: int,
    sku_id: int,
    change_qty: Decimal,
    biz_type: str,
    biz_no: str | None,
    biz_date: date,
    amount: Decimal | None = None,
    remark: str | None = None,
    created_by: int,
) -> Decimal:
    """按 change_qty 加减现存量并写一条流水，返回调整后的现存量。"""
    change_qty = Decimal(change_qty)
    await _ensure_stock_row(db, warehouse_id, sku_id)

    before_qty = (
        await db.execute(
            select(Stock.qty)
            .where(Stock.warehouse_id == warehouse_id, Stock.sku_id == sku_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if before_qty is None:
        raise BizError("库存行不存在，请检查规格是否有效")

    after_qty = before_qty + change_qty
    if after_qty < 0:
        raise BizError(f"库存不足：{await _sku_label(db, sku_id)} 现存量 {before_qty}")

    await db.execute(
        update(Stock)
        .where(Stock.warehouse_id == warehouse_id, Stock.sku_id == sku_id)
        .values(qty=after_qty)
    )
    db.add(
        StockLog(
            warehouse_id=warehouse_id,
            sku_id=sku_id,
            biz_type=biz_type,
            biz_no=biz_no,
            biz_date=biz_date,
            change_qty=change_qty,
            amount=amount,
            before_qty=before_qty,
            after_qty=after_qty,
            remark=remark,
            created_by=created_by,
        )
    )
    return after_qty
