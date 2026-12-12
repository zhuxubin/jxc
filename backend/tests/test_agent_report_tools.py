"""Behaviour tests for the report agent tools (Task 4).

The tools are thin wrappers over :mod:`app.services.report`; these tests prove
the filters / ``group_by`` reach the service unchanged and that non-paginated
output is capped at :data:`REPORT_LIMIT` while still reporting the *true*
``total`` and a ``truncated`` flag (design §5.2).
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.tools import run_tool
from app.agent.tools.common import REPORT_LIMIT
from app.core.errors import BizError
from app.models import SalesOrder, SalesOrderItem
from app.services.stock import adjust_stock
from tests.factories import (
    make_category,
    make_product,
    make_sku,
    make_warehouse,
)


async def _cage(db: AsyncSession) -> tuple[int, int, int, int]:
    """主仓库 id + 分类 id + 商品 id + 规格 id（参考进价 20/个）。"""
    warehouse = await make_warehouse(db)
    category = await make_category(db)
    product = await make_product(db, code="P001", name="航空笼", category_id=category.id)
    sku = await make_sku(
        db,
        product,
        code="S001",
        spec="60×45×50cm 灰色",
        purchase_unit=None,
        purchase_ratio="1",
        purchase_price="20",
        retail_price="35",
    )
    return warehouse.id, category.id, product.id, sku.id


async def _seed_log(
    db: AsyncSession,
    warehouse_id: int,
    sku_id: int,
    change_qty: object,
    *,
    biz_type: str,
    biz_date: date,
    amount: object | None = None,
    biz_no: str | None = None,
) -> None:
    await adjust_stock(
        db,
        warehouse_id=warehouse_id,
        sku_id=sku_id,
        change_qty=Decimal(str(change_qty)),
        biz_type=biz_type,
        biz_no=biz_no,
        biz_date=biz_date,
        amount=None if amount is None else Decimal(str(amount)),
        created_by=1,
    )
    await db.commit()


async def _sale(
    db: AsyncSession,
    warehouse_id: int,
    sku_id: int,
    *,
    order_no: str,
    sales_date: date,
    qty: str,
    unit_price: str,
    paid: str,
    status: int = 1,
) -> SalesOrder:
    amount = Decimal(qty) * Decimal(unit_price)
    order = SalesOrder(
        order_no=order_no,
        customer_name="散客",
        warehouse_id=warehouse_id,
        sales_date=sales_date,
        total_amount=amount,
        discount_amount=Decimal("0"),
        payable_amount=amount,
        paid_amount=Decimal(paid),
        pay_method="cash",
        status=status,
        created_by=1,
    )
    db.add(order)
    await db.flush()
    db.add(
        SalesOrderItem(
            order_id=order.id,
            sku_id=sku_id,
            sku_name="航空笼",
            spec="60×45×50cm 灰色",
            qty=Decimal(qty),
            unit_price=Decimal(unit_price),
            amount=amount,
        )
    )
    await db.commit()
    return order


async def test_inout_report_filters_and_uses_biz_date(db: AsyncSession) -> None:
    warehouse_id, category_id, product_id, sku_id = await _cage(db)
    await _seed_log(
        db,
        warehouse_id,
        sku_id,
        "10",
        biz_type="期初建账",
        biz_date=date(2026, 12, 1),
        biz_no="PD202612010001",
    )
    await _seed_log(
        db,
        warehouse_id,
        sku_id,
        "4",
        biz_type="采购入库",
        biz_date=date(2026, 12, 5),
        amount="80",
        biz_no="CG001",
    )
    await _seed_log(
        db,
        warehouse_id,
        sku_id,
        "-2",
        biz_type="销售出库",
        biz_date=date(2026, 12, 6),
        amount="70",
        biz_no="XS001",
    )

    payload = json.loads(
        await run_tool(
            "get_inout_report",
            {"start_date": "2026-12-05", "end_date": "2026-12-31"},
            db,
        )
    )
    assert payload["total"] == 1 and payload["truncated"] is False
    assert payload["row_limit"] == REPORT_LIMIT
    assert "参考进价" in payload["note"]
    row = payload["rows"][0]
    assert (row["sku_id"], row["product_name"], row["sku_code"]) == (
        sku_id,
        "航空笼",
        "S001",
    )
    assert (row["opening_qty"], row["in_qty"], row["out_qty"], row["closing_qty"]) == (
        10.0,
        4.0,
        2.0,
        12.0,
    )
    assert (row["purchase_amount"], row["sales_amount"]) == (80.0, 70.0)
    assert row["gross_profit"] == 30.0

    whole = json.loads(await run_tool("get_inout_report", {}, db))
    whole_row = whole["rows"][0]
    assert (whole_row["opening_qty"], whole_row["in_qty"], whole_row["closing_qty"]) == (
        0.0,
        14.0,
        12.0,
    )

    by_keyword = json.loads(await run_tool("get_inout_report", {"keyword": "航空笼"}, db))
    assert by_keyword["total"] == 1
    assert json.loads(await run_tool("get_inout_report", {"keyword": "不存在"}, db))["total"] == 0

    by_category = json.loads(
        await run_tool("get_inout_report", {"category_id": category_id}, db)
    )
    assert by_category["total"] == 1
    other = json.loads(
        await run_tool("get_inout_report", {"category_id": category_id + 999}, db)
    )
    assert other["total"] == 0 and other["rows"] == []
    assert product_id  # 商品仅用于提供可读名称，筛选走分类/关键词


async def test_sales_report_group_by_day_and_sku(db: AsyncSession) -> None:
    warehouse_id, _category_id, _product_id, sku_id = await _cage(db)
    await _sale(
        db,
        warehouse_id,
        sku_id,
        order_no="XS001",
        sales_date=date(2026, 12, 5),
        qty="2",
        unit_price="50",
        paid="100",
    )
    await _sale(
        db,
        warehouse_id,
        sku_id,
        order_no="XS002",
        sales_date=date(2026, 12, 6),
        qty="1",
        unit_price="60",
        paid="60",
    )
    await _sale(
        db,
        warehouse_id,
        sku_id,
        order_no="XS003",
        sales_date=date(2026, 12, 6),
        qty="5",
        unit_price="99",
        paid="495",
        status=0,
    )

    by_day = json.loads(await run_tool("get_sales_report", {"group_by": "day"}, db))
    assert by_day["total"] == 2 and by_day["truncated"] is False
    assert [row["sales_date"] for row in by_day["rows"]] == ["2026-12-05", "2026-12-06"]
    first, second = by_day["rows"]
    assert (first["order_count"], first["qty"], first["amount"]) == (1, 2.0, 100.0)
    assert (second["order_count"], second["qty"], second["amount"]) == (1, 1.0, 60.0)

    filtered = json.loads(
        await run_tool(
            "get_sales_report",
            {"group_by": "day", "start_date": "2026-12-06", "end_date": "2026-12-06"},
            db,
        )
    )
    assert filtered["total"] == 1 and filtered["rows"][0]["amount"] == 60.0

    by_sku = json.loads(await run_tool("get_sales_report", {"group_by": "sku"}, db))
    assert by_sku["total"] == 1 and "参考进价" in by_sku["note"]
    sku_row = by_sku["rows"][0]
    assert (sku_row["sku_id"], sku_row["product_name"], sku_row["spec"]) == (
        sku_id,
        "航空笼",
        "60×45×50cm 灰色",
    )
    assert (sku_row["qty"], sku_row["amount"], sku_row["gross_profit"]) == (3.0, 160.0, 100.0)

    default_group = json.loads(await run_tool("get_sales_report", {}, db))
    assert default_group["total"] == 2

    with pytest.raises(BizError):
        await run_tool("get_sales_report", {"group_by": "month"}, db)


async def test_report_truncates_at_limit_with_true_total(db: AsyncSession) -> None:
    warehouse_id, _category_id, _product_id, sku_id = await _cage(db)
    start = date(2026, 1, 1)
    rows = [
        SalesOrder(
            order_no=f"XS{i:04d}",
            customer_name="散客",
            warehouse_id=warehouse_id,
            sales_date=start + timedelta(days=i),
            total_amount=Decimal("10"),
            discount_amount=Decimal("0"),
            payable_amount=Decimal("10"),
            paid_amount=Decimal("10"),
            pay_method="cash",
            status=1,
            created_by=1,
        )
        for i in range(REPORT_LIMIT + 1)
    ]
    db.add_all(rows)
    await db.commit()
    assert sku_id  # 报表按单据头按日聚合，明细不是必需

    payload = json.loads(await run_tool("get_sales_report", {"group_by": "day"}, db))
    assert payload["total"] == REPORT_LIMIT + 1
    assert payload["truncated"] is True
    assert payload["row_limit"] == REPORT_LIMIT
    assert len(payload["rows"]) == REPORT_LIMIT
