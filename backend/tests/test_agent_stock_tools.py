"""Behaviour tests for the stock / stock-check agent tools (Task 4).

Tools are driven through :func:`app.agent.tools.run_tool` (schema validation +
injected ``db``) exactly like the graph does. The instant-stock query, the log
filters, the draft-only edit/delete rules and the audit-time "adjust by
difference" transaction stay inside :mod:`app.services.stock_check`; these
tests prove the wrappers forward arguments faithfully, inject the operator,
preserve the in-place update semantics and return compact JSON.
"""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.tools import get_meta, run_tool
from app.core.errors import BizError
from app.models import Stock, StockCheck, StockCheckItem, StockLog
from app.services.stock import adjust_stock
from tests.conftest import TestSession
from tests.factories import (
    make_category,
    make_product,
    make_sku,
    make_user,
    make_warehouse,
)

BIZ_DATE = date(2026, 12, 12)


class _BrokenSessionFactory:
    """Session factory that blows up so summary lookups must degrade."""

    def __call__(self) -> Any:
        raise RuntimeError("db down")


async def _fixtures(db: AsyncSession, *, stock_lower: str = "5") -> tuple[int, int, int]:
    """主仓库 id + 分类 id + 「航空笼 60×45×50cm 灰色」规格 id。"""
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
        stock_lower=stock_lower,
    )
    return warehouse.id, category.id, sku.id


async def _second_sku(
    db: AsyncSession, *, stock_lower: str = "0", name: str = "猫爬架"
) -> tuple[int, int]:
    """另一个分类下的第二个规格：分类 id + 规格 id。"""
    category = await make_category(db, name=f"{name}分类")
    product = await make_product(db, code=f"P-{name}", name=name, category_id=category.id)
    sku = await make_sku(
        db,
        product,
        code=f"S-{name}",
        spec="标准",
        purchase_unit=None,
        purchase_ratio="1",
        stock_lower=stock_lower,
    )
    return category.id, sku.id


async def _seed_stock(
    db: AsyncSession,
    warehouse_id: int,
    sku_id: int,
    qty: object,
    *,
    biz_type: str = "采购入库",
    biz_no: str = "CG202612120001",
    biz_date: date = BIZ_DATE,
    amount: object | None = None,
) -> None:
    """用库存内核造一条真实的现存量 + 流水。"""
    await adjust_stock(
        db,
        warehouse_id=warehouse_id,
        sku_id=sku_id,
        change_qty=Decimal(str(qty)),
        biz_type=biz_type,
        biz_no=biz_no,
        biz_date=biz_date,
        amount=None if amount is None else Decimal(str(amount)),
        created_by=1,
    )
    await db.commit()


async def _qty(db: AsyncSession, warehouse_id: int, sku_id: int) -> Decimal:
    row = (
        await db.execute(
            select(Stock).where(Stock.warehouse_id == warehouse_id, Stock.sku_id == sku_id)
        )
    ).scalar_one_or_none()
    return row.qty if row else Decimal("0")


async def _logs(db: AsyncSession, sku_id: int) -> list[StockLog]:
    return list(
        (
            await db.execute(
                select(StockLog).where(StockLog.sku_id == sku_id).order_by(StockLog.id)
            )
        ).scalars()
    )


async def _create_check(db: AsyncSession, actor_id: int, items: list[dict], **over: object) -> dict:
    args: dict[str, object] = {"check_date": BIZ_DATE.isoformat(), "items": items}
    args.update(over)
    return json.loads(await run_tool("create_stock_check", args, db, actor_id=actor_id))


# ------------------------------------------------------------------ read paths


async def test_list_stock_filters_and_paginates(db: AsyncSession) -> None:
    warehouse_id, category_id, sku_id = await _fixtures(db, stock_lower="5")
    other_category_id, other_sku_id = await _second_sku(db, stock_lower="3")
    await _seed_stock(db, warehouse_id, sku_id, "10")
    await _seed_stock(db, warehouse_id, other_sku_id, "1")

    payload = json.loads(await run_tool("list_stock", {}, db))
    assert payload["total"] == 2 and payload["page"] == 1 and payload["page_size"] == 20
    assert {row["sku_id"] for row in payload["rows"]} == {sku_id, other_sku_id}
    row = next(row for row in payload["rows"] if row["sku_id"] == sku_id)
    assert (row["product_name"], row["sku_code"], row["unit"]) == (
        "航空笼",
        "S001",
        "个",
    )
    assert (row["qty"], row["stock_lower"]) == (10.0, 5.0)

    page2 = json.loads(await run_tool("list_stock", {"page": 2, "page_size": 1}, db))
    assert page2["total"] == 2 and len(page2["rows"]) == 1

    below = json.loads(await run_tool("list_stock", {"below_lower": True}, db))
    assert below["total"] == 1 and below["rows"][0]["sku_id"] == other_sku_id

    by_category = json.loads(await run_tool("list_stock", {"category_id": category_id}, db))
    assert by_category["total"] == 1 and by_category["rows"][0]["sku_id"] == sku_id

    by_keyword = json.loads(await run_tool("list_stock", {"keyword": "猫爬架"}, db))
    assert by_keyword["total"] == 1 and by_keyword["rows"][0]["sku_id"] == other_sku_id

    empty = json.loads(await run_tool("list_stock", {"category_id": other_category_id + 999}, db))
    assert empty["total"] == 0 and empty["rows"] == []


async def test_list_stock_logs_filters_and_paginates(db: AsyncSession) -> None:
    warehouse_id, _category_id, sku_id = await _fixtures(db)
    _other_category_id, other_sku_id = await _second_sku(db)
    await _seed_stock(
        db, warehouse_id, sku_id, "10", biz_no="CG001", biz_date=date(2026, 12, 1), amount="200"
    )
    await _seed_stock(
        db,
        warehouse_id,
        sku_id,
        "-2",
        biz_type="销售出库",
        biz_no="XS001",
        biz_date=date(2026, 12, 5),
        amount="70",
    )
    await _seed_stock(
        db, warehouse_id, sku_id, "-1", biz_type="盘亏", biz_no="PD001", biz_date=date(2026, 12, 8)
    )
    await _seed_stock(
        db, warehouse_id, other_sku_id, "3", biz_no="CG002", biz_date=date(2026, 12, 5)
    )

    by_sku = json.loads(await run_tool("list_stock_logs", {"sku_id": sku_id}, db))
    assert by_sku["total"] == 3
    assert [row["biz_type"] for row in by_sku["rows"]] == ["盘亏", "销售出库", "采购入库"]
    purchase = by_sku["rows"][-1]
    assert (purchase["biz_no"], purchase["change_qty"], purchase["before_qty"]) == (
        "CG001",
        10.0,
        0.0,
    )
    assert (purchase["after_qty"], purchase["amount"]) == (10.0, 200.0)

    page2 = json.loads(
        await run_tool("list_stock_logs", {"sku_id": sku_id, "page": 2, "page_size": 2}, db)
    )
    assert page2["total"] == 3 and [row["biz_no"] for row in page2["rows"]] == ["CG001"]

    by_type = json.loads(
        await run_tool("list_stock_logs", {"sku_id": sku_id, "biz_type": "销售出库"}, db)
    )
    assert by_type["total"] == 1 and by_type["rows"][0]["biz_no"] == "XS001"

    by_no = json.loads(await run_tool("list_stock_logs", {"biz_no": "PD001"}, db))
    assert by_no["total"] == 1 and by_no["rows"][0]["sku_id"] == sku_id

    by_period = json.loads(
        await run_tool(
            "list_stock_logs",
            {"start_date": "2026-12-05", "end_date": "2026-12-05"},
            db,
        )
    )
    assert by_period["total"] == 2
    assert {row["sku_id"] for row in by_period["rows"]} == {sku_id, other_sku_id}


async def test_list_stock_checks_filters_and_paginates(db: AsyncSession) -> None:
    _warehouse_id, _category_id, sku_id = await _fixtures(db)
    actor = await make_user(db, "keeper")
    await _create_check(db, actor.id, [{"sku_id": sku_id, "actual_qty": "1"}])
    await _create_check(db, actor.id, [{"sku_id": sku_id, "actual_qty": "2"}])

    payload = json.loads(await run_tool("list_stock_checks", {}, db))
    assert payload["total"] == 2
    assert all(row["status"] == 0 and row["status_text"] == "草稿" for row in payload["rows"])
    assert all(row["check_type_text"] == "日常盘点" for row in payload["rows"])
    assert all(row["item_count"] == 1 for row in payload["rows"])

    page = json.loads(await run_tool("list_stock_checks", {"page": 2, "page_size": 1}, db))
    assert page["total"] == 2 and len(page["rows"]) == 1

    newest_id = payload["rows"][0]["id"]
    created = json.loads(await run_tool("get_stock_check", {"check_id": newest_id}, db))
    assert created["check_no"].startswith("PD")
    assert created["items"][0]["sku_name"] == "航空笼"
    assert (created["items"][0]["book_qty"], created["items"][0]["actual_qty"]) == (0.0, 2.0)

    await run_tool(
        "audit_stock_check", {"check_id": newest_id}, db, actor_id=actor.id
    )
    audited = json.loads(
        await run_tool("list_stock_checks", {"status": 1, "keyword": "PD"}, db)
    )
    assert audited["total"] == 1
    assert json.loads(await run_tool("list_stock_checks", {"check_type": 1}, db))["total"] == 0


# ------------------------------------------------------------- create / update


async def test_create_stock_check_writes_draft_and_summary(db: AsyncSession) -> None:
    warehouse_id, _category_id, sku_id = await _fixtures(db)
    await _seed_stock(db, warehouse_id, sku_id, "10")
    actor = await make_user(db, "keeper")
    actor_id = actor.id

    created = await _create_check(db, actor_id, [{"sku_id": sku_id, "actual_qty": "8"}])
    assert created["check_no"].startswith("PD")
    assert created["status"] == 0 and created["status_text"] == "草稿"
    assert created["check_type"] == 0 and created["check_type_text"] == "日常盘点"
    assert created["created_by"] == actor_id and created["audited_by"] is None
    item = created["items"][0]
    assert (item["sku_name"], item["book_qty"], item["actual_qty"], item["diff_qty"]) == (
        "航空笼",
        10.0,
        8.0,
        -2.0,
    )

    await db.rollback()
    check = (await db.execute(select(StockCheck))).scalar_one()
    db_item = (await db.execute(select(StockCheckItem))).scalar_one()
    assert check.status == 0 and check.created_by == actor_id
    assert (db_item.book_qty, db_item.actual_qty, db_item.diff_qty) == (
        Decimal("10"),
        Decimal("8"),
        Decimal("-2"),
    )
    # 创建草稿不动库存、不写流水
    assert await _qty(db, warehouse_id, sku_id) == Decimal("10")
    assert len(await _logs(db, sku_id)) == 1

    summary = await get_meta("create_stock_check").summarizer(
        {
            "check_type": 0,
            "check_date": "2026-12-12",
            "items": [{"sku_id": sku_id, "actual_qty": "8"}],
        },
        TestSession,
    )
    assert summary is not None
    assert "新增盘点单" in summary
    assert "日常盘点" in summary
    assert "2026-12-12" in summary
    assert "提交明细 1 行" in summary


async def test_create_stock_check_by_scope_reports_scope_in_summary(db: AsyncSession) -> None:
    _warehouse_id, category_id, sku_id = await _fixtures(db)
    actor = await make_user(db, "keeper")

    created = await _create_check(
        db, actor.id, [], scope={"category_id": category_id, "only_below_lower": True}
    )
    assert len(created["items"]) == 1 and created["items"][0]["sku_id"] == sku_id

    summary = await get_meta("create_stock_check").summarizer(
        {
            "check_type": 0,
            "check_date": "2026-12-12",
            "scope": {"category_id": category_id, "only_below_lower": True},
        },
        TestSession,
    )
    assert summary is not None
    assert f"分类 id={category_id}" in summary
    assert "仅低于库存下限" in summary


async def test_update_stock_check_updates_submitted_lines_in_place(db: AsyncSession) -> None:
    warehouse_id, _category_id, sku_id = await _fixtures(db)
    _other_category_id, other_sku_id = await _second_sku(db)
    await _seed_stock(db, warehouse_id, sku_id, "10")
    await _seed_stock(db, warehouse_id, other_sku_id, "4")
    actor = await make_user(db, "keeper")

    created = await _create_check(
        db,
        actor.id,
        [{"sku_id": sku_id}, {"sku_id": other_sku_id}],
    )
    assert len(created["items"]) == 2

    # 摘要钩子在执行前渲染：此时库里仍是旧日期，卡片要显示「新（原 旧）」
    summary = await get_meta("update_stock_check").summarizer(
        {
            "check_id": created["id"],
            "check_type": 0,
            "check_date": "2026-12-13",
            "items": [{"sku_id": sku_id, "actual_qty": "6"}],
        },
        TestSession,
    )
    assert summary is not None
    assert created["check_no"] in summary
    assert "就地更新" in summary
    assert "2026-12-13（原 2026-12-12）" in summary

    updated = json.loads(
        await run_tool(
            "update_stock_check",
            {
                "check_id": created["id"],
                "check_date": "2026-12-13",
                "items": [{"sku_id": sku_id, "actual_qty": "6"}],
            },
            db,
        )
    )
    # 只提交 sku_id 的那一行被就地更新，另一行仍保留（不是整单替换）
    assert len(updated["items"]) == 2
    by_sku = {item["sku_id"]: item for item in updated["items"]}
    assert (by_sku[sku_id]["actual_qty"], by_sku[sku_id]["diff_qty"]) == (6.0, -4.0)
    assert by_sku[other_sku_id]["actual_qty"] is None
    assert by_sku[other_sku_id]["diff_qty"] == 0.0
    assert updated["check_date"] == "2026-12-13"


# ------------------------------------------------------------- delete / audit


async def test_delete_stock_check_only_draft(db: AsyncSession) -> None:
    _warehouse_id, _category_id, sku_id = await _fixtures(db)
    actor = await make_user(db, "keeper")
    draft = await _create_check(db, actor.id, [{"sku_id": sku_id, "actual_qty": "0"}])

    deleted = json.loads(await run_tool("delete_stock_check", {"check_id": draft["id"]}, db))
    assert deleted == {"deleted": True, "id": draft["id"]}
    await db.rollback()
    assert (await db.execute(select(StockCheck))).scalar_one_or_none() is None

    audited = await _create_check(db, actor.id, [{"sku_id": sku_id, "actual_qty": "0"}])
    await run_tool(
        "audit_stock_check", {"check_id": audited["id"]}, db, actor_id=actor.id
    )
    with pytest.raises(BizError) as exc:
        await run_tool("delete_stock_check", {"check_id": audited["id"]}, db)
    assert "不可删除" in str(exc.value)
    await db.rollback()
    assert (await db.execute(select(StockCheck))).scalar_one().status == 1

    summary = await get_meta("delete_stock_check").summarizer(
        {"check_id": audited["id"]}, TestSession
    )
    assert summary is not None
    assert audited["check_no"] in summary
    assert "仅草稿可删除" in summary


async def test_audit_stock_check_adjusts_by_diff_and_records_actor(
    db: AsyncSession,
) -> None:
    warehouse_id, _category_id, sku_id = await _fixtures(db)
    await _seed_stock(db, warehouse_id, sku_id, "10")
    keeper = await make_user(db, "keeper")
    manager = await make_user(db, "manager")
    manager_id = manager.id
    created = await _create_check(db, keeper.id, [{"sku_id": sku_id, "actual_qty": "8"}])

    summary = await get_meta("audit_stock_check").summarizer(
        {"check_id": created["id"]}, TestSession
    )
    assert summary is not None
    assert created["check_no"] in summary
    assert "盘亏 1 行" in summary
    assert "盘盈 0 行" in summary and "无差异 0 行" in summary
    assert "按差异调整库存" in summary

    audited = json.loads(
        await run_tool(
            "audit_stock_check", {"check_id": created["id"]}, db, actor_id=manager_id
        )
    )
    assert audited["check_no"] == created["check_no"]
    assert audited["status"] == 1 and audited["status_text"] == "已审核"
    assert audited["audited_by"] == manager_id
    assert (audited["gain_count"], audited["loss_count"], audited["same_count"]) == (0, 1, 0)
    assert "按差异调整库存" in audited["stock_effect"]

    await db.rollback()
    assert await _qty(db, warehouse_id, sku_id) == Decimal("8")
    logs = await _logs(db, sku_id)
    assert [log.biz_type for log in logs] == ["采购入库", "盘亏"]
    assert (logs[-1].biz_no, logs[-1].change_qty) == (created["check_no"], Decimal("-2"))
    assert logs[-1].created_by == manager_id
    check = (await db.execute(select(StockCheck))).scalar_one()
    assert check.audited_by == manager_id and check.status == 1


async def test_audit_stock_check_rejects_missing_actual_qty(db: AsyncSession) -> None:
    warehouse_id, _category_id, sku_id = await _fixtures(db)
    await _seed_stock(db, warehouse_id, sku_id, "10")
    actor = await make_user(db, "keeper")
    created = await _create_check(db, actor.id, [{"sku_id": sku_id}])

    with pytest.raises(BizError) as exc:
        await run_tool(
            "audit_stock_check", {"check_id": created["id"]}, db, actor_id=actor.id
        )
    assert "第 1 行未填写实盘数量" in str(exc.value)

    await db.rollback()
    assert await _qty(db, warehouse_id, sku_id) == Decimal("10")
    assert [log.biz_type for log in await _logs(db, sku_id)] == ["采购入库"]


async def test_initial_check_constraint_still_guards_creation(db: AsyncSession) -> None:
    warehouse_id, _category_id, sku_id = await _fixtures(db)
    actor = await make_user(db, "keeper")
    await _seed_stock(db, warehouse_id, sku_id, "5", biz_no="CG001")

    with pytest.raises(BizError) as exc:
        await _create_check(db, actor.id, [{"sku_id": sku_id, "actual_qty": "5"}], check_type=1)
    assert "已存在进销流水，不能再次期初建账" in str(exc.value)
    await db.rollback()
    assert (await db.execute(select(StockCheck))).scalar_one_or_none() is None


# -------------------------------------------------------- protocol / degraded


@pytest.mark.parametrize("field", ["created_by", "audited_by", "user_id"])
async def test_stock_tools_reject_forged_actor_fields(db: AsyncSession, field: str) -> None:
    _warehouse_id, _category_id, sku_id = await _fixtures(db)
    args = {
        "check_date": "2026-12-12",
        "items": [{"sku_id": sku_id, "actual_qty": "1"}],
        field: 999,
    }
    with pytest.raises(BizError):
        await run_tool("create_stock_check", args, db, actor_id=1)
    await db.rollback()
    assert (await db.execute(select(StockCheck))).scalar_one_or_none() is None


async def test_stock_summaries_degrade_when_db_is_unavailable() -> None:
    for name, args in {
        "update_stock_check": {"check_id": 7, "check_date": "2026-12-12", "items": []},
        "delete_stock_check": {"check_id": 7},
        "audit_stock_check": {"check_id": 7},
    }.items():
        summary = await get_meta(name).summarizer(args, _BrokenSessionFactory())
        assert isinstance(summary, str) and summary
        assert "id=7" in summary or "盘点单" in summary
