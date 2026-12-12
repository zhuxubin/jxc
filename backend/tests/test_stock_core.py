import asyncio
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import BizError
from app.models import PurchaseOrder, SalesOrder, Stock, StockLog
from app.services.seq import next_no
from app.services.stock import adjust_stock, default_warehouse_id
from tests.factories import make_product, make_sku, make_supplier, make_warehouse

TODAY = date.today()
BIZ_DATE = date(2026, 12, 11)


async def _make_warehouse_and_sku(db: AsyncSession) -> tuple[int, int]:
    warehouse = await make_warehouse(db)
    product = await make_product(db, code="P001", name="测试商品")
    sku = await make_sku(db, product, code="S001", spec="10kg")
    return warehouse.id, sku.id


async def test_next_no_increments(db: AsyncSession) -> None:
    warehouse_id = (await make_warehouse(db)).id
    assert await default_warehouse_id(db) == warehouse_id

    assert await next_no(db, "CG", PurchaseOrder.order_no) == f"CG{TODAY:%Y%m%d}0001"
    assert await next_no(db, "CG", PurchaseOrder.order_no) == f"CG{TODAY:%Y%m%d}0002"
    assert await next_no(db, "XS", SalesOrder.order_no) == f"XS{TODAY:%Y%m%d}0001"


async def test_next_no_follows_existing_max(db: AsyncSession) -> None:
    warehouse = await make_warehouse(db)
    supplier = await make_supplier(db)
    db.add(
        PurchaseOrder(
            order_no=f"CG{TODAY:%Y%m%d}0007",
            supplier_id=supplier.id,
            warehouse_id=warehouse.id,
            order_date=TODAY,
        )
    )
    await db.commit()
    assert await next_no(db, "CG", PurchaseOrder.order_no) == f"CG{TODAY:%Y%m%d}0008"


async def test_default_warehouse_id_without_enabled_warehouse(db: AsyncSession) -> None:
    await make_warehouse(db, name="停用仓库", status=0)
    with pytest.raises(BizError) as exc:
        await default_warehouse_id(db)
    assert "未配置仓库" in exc.value.detail


async def test_adjust_stock_writes_log_and_blocks_negative(db: AsyncSession) -> None:
    warehouse_id, sku_id = await _make_warehouse_and_sku(db)

    after = await adjust_stock(
        db,
        warehouse_id=warehouse_id,
        sku_id=sku_id,
        change_qty=Decimal("12"),
        biz_type="采购入库",
        biz_no="CG1",
        biz_date=BIZ_DATE,
        amount=Decimal("240"),
        created_by=1,
    )
    assert after == Decimal("12")
    await db.commit()

    after = await adjust_stock(
        db,
        warehouse_id=warehouse_id,
        sku_id=sku_id,
        change_qty=Decimal("-3"),
        biz_type="销售出库",
        biz_no="XS1",
        biz_date=BIZ_DATE,
        amount=Decimal("105"),
        created_by=1,
    )
    assert after == Decimal("9")
    await db.commit()

    with pytest.raises(BizError) as exc:
        await adjust_stock(
            db,
            warehouse_id=warehouse_id,
            sku_id=sku_id,
            change_qty=Decimal("-10"),
            biz_type="销售出库",
            biz_no="XS2",
            biz_date=BIZ_DATE,
            created_by=1,
        )
    detail = exc.value.detail
    assert "库存不足" in detail
    assert "测试商品" in detail
    assert "9" in detail

    await db.rollback()
    stock = (
        await db.execute(
            select(Stock).where(Stock.warehouse_id == warehouse_id, Stock.sku_id == sku_id)
        )
    ).scalar_one()
    assert stock.qty == Decimal("9")


async def test_stock_row_created_once_and_log_has_before_after(db: AsyncSession) -> None:
    warehouse_id, sku_id = await _make_warehouse_and_sku(db)

    await adjust_stock(
        db,
        warehouse_id=warehouse_id,
        sku_id=sku_id,
        change_qty=Decimal("10"),
        biz_type="采购入库",
        biz_no="CG1",
        biz_date=BIZ_DATE,
        amount=Decimal("200"),
        created_by=1,
    )
    await adjust_stock(
        db,
        warehouse_id=warehouse_id,
        sku_id=sku_id,
        change_qty=Decimal("-4"),
        biz_type="销售出库",
        biz_no="XS1",
        biz_date=BIZ_DATE,
        amount=Decimal("140"),
        created_by=1,
    )
    await db.commit()

    rows = list(
        (
            await db.execute(
                select(Stock).where(
                    Stock.warehouse_id == warehouse_id, Stock.sku_id == sku_id
                )
            )
        ).scalars()
    )
    assert len(rows) == 1
    assert rows[0].qty == Decimal("6")

    logs = list(
        (
            await db.execute(
                select(StockLog).where(StockLog.sku_id == sku_id).order_by(StockLog.id)
            )
        ).scalars()
    )
    assert [(log.before_qty, log.after_qty, log.change_qty, log.amount) for log in logs] == [
        (Decimal("0"), Decimal("10"), Decimal("10"), Decimal("200")),
        (Decimal("10"), Decimal("6"), Decimal("-4"), Decimal("140")),
    ]
    assert [log.biz_type for log in logs] == ["采购入库", "销售出库"]
    assert [log.biz_no for log in logs] == ["CG1", "XS1"]
    assert all(log.biz_date == BIZ_DATE for log in logs)


async def _deduct(session: AsyncSession, warehouse_id: int, sku_id: int) -> Decimal | BizError:
    try:
        after = await adjust_stock(
            session,
            warehouse_id=warehouse_id,
            sku_id=sku_id,
            change_qty=Decimal("-8"),
            biz_type="销售出库",
            biz_no="XS-RACE",
            biz_date=BIZ_DATE,
            created_by=1,
        )
        await session.commit()
        return after
    except BizError as exc:
        await session.rollback()
        return exc


async def test_concurrent_deduct_never_negative(db: AsyncSession) -> None:
    warehouse_id, sku_id = await _make_warehouse_and_sku(db)
    await adjust_stock(
        db,
        warehouse_id=warehouse_id,
        sku_id=sku_id,
        change_qty=Decimal("10"),
        biz_type="采购入库",
        biz_no="CG1",
        biz_date=BIZ_DATE,
        created_by=1,
    )
    await db.commit()

    session_factory = async_sessionmaker(db.bind, expire_on_commit=False)
    async with session_factory() as s1, session_factory() as s2:
        results = await asyncio.gather(
            _deduct(s1, warehouse_id, sku_id),
            _deduct(s2, warehouse_id, sku_id),
        )

    succeeded = [r for r in results if isinstance(r, Decimal)]
    failed = [r for r in results if isinstance(r, BizError)]
    assert succeeded == [Decimal("2")]
    assert len(failed) == 1
    assert "库存不足" in failed[0].detail

    await db.rollback()
    stock = (
        await db.execute(
            select(Stock).where(Stock.warehouse_id == warehouse_id, Stock.sku_id == sku_id)
        )
    ).scalar_one()
    assert stock.qty == Decimal("2")
    logs = list(
        (await db.execute(select(StockLog).where(StockLog.sku_id == sku_id))).scalars()
    )
    assert len(logs) == 2
