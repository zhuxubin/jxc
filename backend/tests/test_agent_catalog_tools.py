"""Behaviour tests for the base-data (catalog) agent tools.

Each test drives the tool through :func:`app.agent.tools.run_tool` exactly like
the graph does (schema validation + injected ``db`` session) and asserts the DB
state matches what a direct service call would produce — the wrappers must not
carry any logic of their own. ``BizError`` raised by the service is asserted
through ``run_tool`` because that is the value the graph turns into a
``ToolMessage`` (design §5.3).
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.tools import get_meta, run_tool
from app.core.errors import BizError
from app.models import Category, Customer, PurchaseOrder, Supplier, Warehouse
from tests.conftest import TestSession
from tests.factories import (
    make_category,
    make_customer,
    make_supplier,
    make_warehouse,
    make_product,
)


class _BrokenSessionFactory:
    """Session factory that blows up so summary lookups must degrade."""

    def __call__(self) -> Any:
        raise RuntimeError("db down")


# ---------------------------------------------------------------- categories


async def test_category_create_update_delete_tools(db: AsyncSession) -> None:
    created = json.loads(
        await run_tool("create_category", {"name": "五金", "sort": 2}, db)
    )
    assert created["name"] == "五金" and created["status"] == 1
    row = (
        await db.execute(select(Category).where(Category.id == created["id"]))
    ).scalar_one()
    assert row.name == "五金" and row.sort == 2 and row.parent_id == 0

    updated = json.loads(
        await run_tool(
            "update_category",
            {"category_id": row.id, "name": "五金件", "sort": 3, "status": 0},
            db,
        )
    )
    assert updated["name"] == "五金件" and updated["status"] == 0

    deleted = json.loads(
        await run_tool("delete_category", {"category_id": row.id}, db)
    )
    assert deleted == {"deleted": True, "id": row.id}
    assert (
        await db.execute(select(Category).where(Category.id == row.id))
    ).scalar_one_or_none() is None


async def test_list_categories_flattens_tree_with_pagination_envelope(
    db: AsyncSession,
) -> None:
    parent = await make_category(db, "五金")
    await make_category(db, "螺丝", parent_id=parent.id)

    payload = json.loads(await run_tool("list_categories", {}, db))
    assert set(payload) == {"total", "page", "page_size", "rows"}
    assert payload["total"] == 2
    rows = {row["name"]: row for row in payload["rows"]}
    assert rows["螺丝"]["parent_id"] == parent.id
    assert set(rows["五金"]) == {"id", "name", "parent_id", "status"}


async def test_delete_category_with_products_raises_biz_error(db: AsyncSession) -> None:
    category = await make_category(db, "饮料")
    await make_product(db, code="P001", category_id=category.id)

    with pytest.raises(BizError) as excinfo:
        await run_tool("delete_category", {"category_id": category.id}, db)
    assert excinfo.value.detail == "该分类下还有商品"
    assert (
        await db.execute(select(Category).where(Category.id == category.id))
    ).scalar_one_or_none() is not None


# ----------------------------------------------------------------- suppliers


async def test_supplier_crud_and_listing(db: AsyncSession) -> None:
    created = json.loads(
        await run_tool(
            "create_supplier",
            {"name": "华东食品", "contact": "张三", "phone": "13800000000"},
            db,
        )
    )
    supplier_id = created["id"]
    row = (
        await db.execute(select(Supplier).where(Supplier.id == supplier_id))
    ).scalar_one()
    assert row.contact == "张三" and row.status == 1

    listed = json.loads(
        await run_tool("list_suppliers", {"name": "华东"}, db)
    )
    assert listed["total"] == 1
    assert listed["rows"][0]["phone"] == "13800000000"
    assert set(listed["rows"][0]) == {"id", "name", "contact", "phone", "status"}

    updated = json.loads(
        await run_tool(
            "update_supplier",
            {"supplier_id": supplier_id, "name": "华东食品厂", "status": 0},
            db,
        )
    )
    assert updated["name"] == "华东食品厂" and updated["status"] == 0

    deleted = json.loads(
        await run_tool("delete_supplier", {"supplier_id": supplier_id}, db)
    )
    assert deleted == {"deleted": True, "id": supplier_id}
    assert (
        await db.execute(select(Supplier).where(Supplier.id == supplier_id))
    ).scalar_one_or_none() is None


async def test_supplier_list_paginates(db: AsyncSession) -> None:
    for idx in range(3):
        await make_supplier(db, f"供应商{idx}")

    first = json.loads(
        await run_tool("list_suppliers", {"page": 1, "page_size": 2}, db)
    )
    assert first["total"] == 3
    assert first["page"] == 1 and first["page_size"] == 2
    assert len(first["rows"]) == 2

    second = json.loads(
        await run_tool("list_suppliers", {"page": 2, "page_size": 2}, db)
    )
    assert len(second["rows"]) == 1


async def test_list_size_above_fifty_is_rejected(db: AsyncSession) -> None:
    with pytest.raises(BizError) as excinfo:
        await run_tool("list_suppliers", {"page_size": 51}, db)
    assert "参数不合法" in excinfo.value.detail


async def test_delete_referenced_supplier_raises_biz_error(db: AsyncSession) -> None:
    supplier = await make_supplier(db, "被引用供应商")
    warehouse = await make_warehouse(db, "主仓")
    db.add(
        PurchaseOrder(
            order_no="CG202612120001",
            supplier_id=supplier.id,
            warehouse_id=warehouse.id,
            order_date=date(2026, 12, 12),
        )
    )
    await db.commit()

    with pytest.raises(BizError) as excinfo:
        await run_tool("delete_supplier", {"supplier_id": supplier.id}, db)
    assert excinfo.value.detail == "该供应商已被单据引用，请改为停用"
    assert (
        await db.execute(select(Supplier).where(Supplier.id == supplier.id))
    ).scalar_one_or_none() is not None


# ----------------------------------------------------------------- customers


async def test_customer_crud(db: AsyncSession) -> None:
    created = json.loads(
        await run_tool("create_customer", {"name": "李四", "phone": "13900000000"}, db)
    )
    customer_id = created["id"]
    row = (
        await db.execute(select(Customer).where(Customer.id == customer_id))
    ).scalar_one()
    assert row.phone == "13900000000"

    listed = json.loads(await run_tool("list_customers", {"name": "李"}, db))
    assert listed["total"] == 1
    assert set(listed["rows"][0]) == {"id", "name", "phone", "status"}

    updated = json.loads(
        await run_tool(
            "update_customer",
            {"customer_id": customer_id, "name": "李四四", "status": 0},
            db,
        )
    )
    assert updated["name"] == "李四四" and updated["status"] == 0

    deleted = json.loads(
        await run_tool("delete_customer", {"customer_id": customer_id}, db)
    )
    assert deleted == {"deleted": True, "id": customer_id}


# ---------------------------------------------------------------- warehouses


async def test_warehouse_create_list_update(db: AsyncSession) -> None:
    created = json.loads(
        await run_tool(
            "create_warehouse",
            {"name": "主仓", "code": "MAIN", "is_default": 1},
            db,
        )
    )
    assert created["code"] == "MAIN" and created["is_default"] == 1

    listed = json.loads(await run_tool("list_warehouses", {}, db))
    assert listed["total"] == 1
    assert set(listed["rows"][0]) == {"id", "name", "code", "is_default", "status"}

    updated = json.loads(
        await run_tool(
            "update_warehouse",
            {
                "warehouse_id": created["id"],
                "name": "主仓（新）",
                "code": "MAIN",
                "is_default": 0,
            },
            db,
        )
    )
    assert updated["name"] == "主仓（新）" and updated["is_default"] == 0
    row = (
        await db.execute(select(Warehouse).where(Warehouse.id == created["id"]))
    ).scalar_one()
    assert row.name == "主仓（新）"


async def test_create_second_enabled_warehouse_raises_biz_error(
    db: AsyncSession,
) -> None:
    await make_warehouse(db, "主仓")

    with pytest.raises(BizError) as excinfo:
        await run_tool("create_warehouse", {"name": "分仓", "code": "SUB"}, db)
    assert excinfo.value.detail == "当前版本仅支持单仓库"


# ------------------------------------------------------------------- options


async def test_options_return_only_enabled_id_and_name(db: AsyncSession) -> None:
    await make_supplier(db, "启用供应商", status=1)
    await make_supplier(db, "停用供应商", status=0)
    await make_customer(db, "启用客户", status=1)
    await make_customer(db, "停用客户", status=0)
    await make_category(db, "启用分类", status=1)
    await make_category(db, "停用分类", status=0)
    await make_warehouse(db, "主仓", status=1)

    for tool_name in (
        "get_category_options",
        "get_supplier_options",
        "get_customer_options",
        "get_warehouse_options",
    ):
        payload = json.loads(await run_tool(tool_name, {}, db))
        assert set(payload) == {"total", "page", "page_size", "rows"}
        assert payload["rows"], tool_name
        for row in payload["rows"]:
            assert set(row) == {"id", "name"}, tool_name

    supplier_options = json.loads(await run_tool("get_supplier_options", {}, db))
    assert [row["name"] for row in supplier_options["rows"]] == ["启用供应商"]
    customer_options = json.loads(await run_tool("get_customer_options", {}, db))
    assert [row["name"] for row in customer_options["rows"]] == ["启用客户"]


# --------------------------------------------------------- protocol / errors


async def test_actor_fields_are_rejected_by_schema(db: AsyncSession) -> None:
    for field in ("actor_id", "created_by", "audited_by"):
        with pytest.raises(BizError) as excinfo:
            await run_tool("create_supplier", {"name": "越权", field: 7}, db)
        assert "参数不合法" in excinfo.value.detail


# -------------------------------------------------------------- summarizers


async def test_create_category_summary_names_parent_and_status(
    db: AsyncSession,
) -> None:
    parent = await make_category(db, "五金")
    summarizer = get_meta("create_category").summarizer
    summary = await summarizer(
        {"name": "螺丝", "parent_id": parent.id, "sort": 1, "status": 1}, TestSession
    )
    assert summary is not None
    assert "新增分类「螺丝」" in summary
    assert "上级分类：五金" in summary
    assert "启用" in summary


async def test_update_category_summary_shows_old_and_new_name(
    db: AsyncSession,
) -> None:
    category = await make_category(db, "旧名")
    summarizer = get_meta("update_category").summarizer
    summary = await summarizer(
        {"category_id": category.id, "name": "新名", "status": 1}, TestSession
    )
    assert summary == (
        "将分类「旧名」改名为「新名」（状态：启用，全量覆盖：未提供的字段将恢复默认/空值）"
    )


async def test_create_summary_shows_schema_defaults_instead_of_unknown() -> None:
    """A model that omits optional fields still creates enabled/non-default rows."""
    supplier_summary = await get_meta("create_supplier").summarizer(
        {"name": "新供应商"}, TestSession
    )
    assert supplier_summary == "新增供应商「新供应商」（状态：启用）"

    customer_summary = await get_meta("create_customer").summarizer(
        {"name": "新客户"}, TestSession
    )
    assert customer_summary == "新增客户「新客户」（状态：启用）"

    warehouse_summary = await get_meta("create_warehouse").summarizer(
        {"name": "主仓", "code": "MAIN"}, TestSession
    )
    assert warehouse_summary == "新增仓库「主仓」（编码：MAIN，是否默认：否，状态：启用）"

    category_summary = await get_meta("create_category").summarizer(
        {"name": "五金"}, TestSession
    )
    assert category_summary == "新增分类「五金」（排序 0，状态：启用）"


async def test_update_summary_predicts_full_overwrite_of_disabled_record(
    db: AsyncSession,
) -> None:
    """Omitting ``status`` re-enables a disabled supplier; the card must say so."""
    supplier = await make_supplier(db, "停用供应商", status=0)
    summarizer = get_meta("update_supplier").summarizer

    summary = await summarizer(
        {"supplier_id": supplier.id, "name": "停用供应商", "phone": "13800000000"},
        TestSession,
    )
    assert summary == (
        "修改供应商「停用供应商」（电话：13800000000，状态：启用，"
        "全量覆盖：未提供的字段将恢复默认/空值）"
    )

    # The card is not cosmetic: execution really does reset status to 1.
    await run_tool(
        "update_supplier",
        {"supplier_id": supplier.id, "name": "停用供应商", "phone": "13800000000"},
        db,
    )
    row = (
        await db.execute(select(Supplier).where(Supplier.id == supplier.id))
    ).scalar_one()
    assert row.status == 1


async def test_summary_degrades_when_args_fail_schema_validation() -> None:
    """Invalid raw args must not raise; the card falls back to "未知"."""
    create_summary = await get_meta("create_supplier").summarizer(
        {"name": "供应商", "status": 5}, TestSession
    )
    assert create_summary == "新增供应商「供应商」（状态：未知）"

    update_summary = await get_meta("update_warehouse").summarizer(
        {"warehouse_id": 1, "name": "主仓", "code": "MAIN", "is_default": 2},
        TestSession,
    )
    assert update_summary == (
        "修改仓库「主仓」（编码：MAIN，是否默认：未知，状态：未知，"
        "全量覆盖：未提供的字段将恢复默认/空值）"
    )


async def test_delete_summary_mentions_irreversible(db: AsyncSession) -> None:
    supplier = await make_supplier(db, "待删供应商")
    summarizer = get_meta("delete_supplier").summarizer
    summary = await summarizer({"supplier_id": supplier.id}, TestSession)
    assert summary == f"删除供应商「待删供应商」（id={supplier.id}），删除后不可恢复"


async def test_summary_lookup_failure_degrades_instead_of_raising() -> None:
    delete_summary = await get_meta("delete_customer").summarizer(
        {"customer_id": 42}, _BrokenSessionFactory()
    )
    assert delete_summary == "删除客户（id=42），删除后不可恢复"

    update_summary = await get_meta("update_supplier").summarizer(
        {"supplier_id": 42, "name": "新供应商", "status": 1}, _BrokenSessionFactory()
    )
    assert update_summary is not None
    assert "修改供应商「新供应商」" in update_summary
