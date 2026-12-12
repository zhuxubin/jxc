"""Behaviour tests for the product / SKU agent tools.

Tools are driven through :func:`app.agent.tools.run_tool` (schema validation +
injected ``db``) so the assertions cover the same path the graph uses. Amounts,
SKU uniqueness and reference protection stay inside
:mod:`app.services.product` — these tests only prove the wrappers forward
arguments faithfully and return compact JSON.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.tools import get_meta, run_tool
from app.core.errors import BizError
from app.models import Product, Sku
from tests.conftest import TestSession
from tests.factories import make_category, make_product, make_sku


class _BrokenSessionFactory:
    """Session factory that blows up so summary lookups must degrade."""

    def __call__(self) -> Any:
        raise RuntimeError("db down")


def _product_args(category_id: int, **overrides: Any) -> dict[str, Any]:
    args: dict[str, Any] = {
        "code": "P001",
        "name": "可乐",
        "category_id": category_id,
        "unit": "瓶",
        "skus": [
            {
                "code": "P001-1",
                "spec": "500ml",
                "purchase_unit": "箱",
                "purchase_ratio": "24",
                "purchase_price": "2.5",
                "retail_price": "3.5",
            }
        ],
    }
    args.update(overrides)
    return args


async def test_create_product_with_one_sku(db: AsyncSession) -> None:
    category = await make_category(db, "饮料")

    created = json.loads(
        await run_tool("create_product", _product_args(category.id), db)
    )
    assert created["code"] == "P001" and created["name"] == "可乐"
    assert created["sku_count"] == 1
    assert created["skus"][0]["spec"] == "500ml"
    assert created["skus"][0]["retail_price"] == 3.5

    product = (
        await db.execute(select(Product).where(Product.code == "P001"))
    ).scalar_one()
    skus = (
        await db.execute(select(Sku).where(Sku.product_id == product.id))
    ).scalars().all()
    assert len(skus) == 1
    assert skus[0].spec == "500ml"
    assert float(skus[0].retail_price) == 3.5


async def test_create_product_rejects_unknown_category(db: AsyncSession) -> None:
    with pytest.raises(BizError) as excinfo:
        await run_tool("create_product", _product_args(9999), db)
    assert excinfo.value.detail == "分类不存在"


async def test_create_product_rejects_duplicate_code(db: AsyncSession) -> None:
    category = await make_category(db, "饮料")
    await run_tool("create_product", _product_args(category.id), db)

    with pytest.raises(BizError) as excinfo:
        await run_tool(
            "create_product", _product_args(category.id, name="可乐（复制）"), db
        )
    assert excinfo.value.detail == "商品编码已存在"


async def test_get_product_returns_sku_details(db: AsyncSession) -> None:
    category = await make_category(db, "饮料")
    created = json.loads(
        await run_tool("create_product", _product_args(category.id), db)
    )

    detail = json.loads(
        await run_tool("get_product", {"product_id": created["id"]}, db)
    )
    assert detail["category_id"] == category.id
    assert detail["unit"] == "瓶"
    assert len(detail["skus"]) == 1
    assert set(detail["skus"][0]) == {
        "id",
        "code",
        "spec",
        "barcode",
        "purchase_unit",
        "purchase_ratio",
        "purchase_price",
        "retail_price",
        "stock_lower",
        "status",
    }


async def test_get_product_unknown_id_raises_biz_error(db: AsyncSession) -> None:
    with pytest.raises(BizError) as excinfo:
        await run_tool("get_product", {"product_id": 404}, db)
    assert excinfo.value.detail == "商品不存在"


async def test_list_products_filters_and_paginates(db: AsyncSession) -> None:
    category = await make_category(db, "饮料")
    other = await make_category(db, "零食")
    for idx in range(3):
        await make_product(db, code=f"P00{idx}", name=f"可乐{idx}", category_id=category.id)
    await make_product(db, code="P100", name="薯片", category_id=other.id)

    first = json.loads(
        await run_tool("list_products", {"page": 1, "page_size": 2}, db)
    )
    assert first["total"] == 4
    assert first["page"] == 1 and first["page_size"] == 2
    assert len(first["rows"]) == 2
    assert set(first["rows"][0]) == {
        "id",
        "code",
        "name",
        "category_id",
        "brand",
        "unit",
        "status",
        "sku_count",
    }

    second = json.loads(
        await run_tool("list_products", {"page": 2, "page_size": 2}, db)
    )
    assert len(second["rows"]) == 2

    filtered = json.loads(
        await run_tool(
            "list_products", {"keyword": "可乐", "category_id": category.id}, db
        )
    )
    assert filtered["total"] == 3
    assert all(row["category_id"] == category.id for row in filtered["rows"])


async def test_update_product_renames_and_adds_sku(db: AsyncSession) -> None:
    category = await make_category(db, "饮料")
    created = json.loads(
        await run_tool("create_product", _product_args(category.id), db)
    )
    sku_id = created["skus"][0]["id"]

    updated = json.loads(
        await run_tool(
            "update_product",
            {
                "product_id": created["id"],
                "code": "P001",
                "name": "可乐（大瓶装）",
                "category_id": category.id,
                "unit": "瓶",
                "skus": [
                    {
                        "id": sku_id,
                        "code": "P001-1",
                        "spec": "500ml",
                        "retail_price": "4",
                    },
                    {"code": "P001-2", "spec": "1L", "retail_price": "6"},
                ],
            },
            db,
        )
    )
    assert updated["name"] == "可乐（大瓶装）"
    assert updated["sku_count"] == 2

    product = (
        await db.execute(select(Product).where(Product.id == created["id"]))
    ).scalar_one()
    skus = (
        await db.execute(select(Sku).where(Sku.product_id == product.id))
    ).scalars().all()
    assert sorted(sku.spec for sku in skus) == ["1L", "500ml"]
    assert float(next(sku for sku in skus if sku.id == sku_id).retail_price) == 4.0


async def test_update_product_rejects_foreign_sku(db: AsyncSession) -> None:
    category = await make_category(db, "饮料")
    first = json.loads(
        await run_tool("create_product", _product_args(category.id), db)
    )
    other_product = await make_product(db, code="P900", name="雪碧", category_id=category.id)
    foreign_sku = await make_sku(db, other_product, code="P900-1", spec="330ml")

    with pytest.raises(BizError) as excinfo:
        await run_tool(
            "update_product",
            {
                "product_id": first["id"],
                "code": "P001",
                "name": "可乐",
                "category_id": category.id,
                "skus": [
                    {"id": foreign_sku.id, "code": "P900-1", "spec": "330ml"}
                ],
            },
            db,
        )
    assert excinfo.value.detail == "规格不属于该商品"


async def test_set_product_status_toggles_and_reports(db: AsyncSession) -> None:
    category = await make_category(db, "饮料")
    created = json.loads(
        await run_tool("create_product", _product_args(category.id), db)
    )

    disabled = json.loads(
        await run_tool(
            "set_product_status", {"product_id": created["id"], "status": 0}, db
        )
    )
    assert disabled == {
        "id": created["id"],
        "code": "P001",
        "name": "可乐",
        "status": 0,
    }
    product = (
        await db.execute(select(Product).where(Product.id == created["id"]))
    ).scalar_one()
    assert product.status == 0


async def test_set_product_status_unknown_id_raises_biz_error(
    db: AsyncSession,
) -> None:
    with pytest.raises(BizError) as excinfo:
        await run_tool("set_product_status", {"product_id": 404, "status": 0}, db)
    assert excinfo.value.detail == "商品不存在"


async def test_search_skus_returns_enabled_skus_only(db: AsyncSession) -> None:
    category = await make_category(db, "饮料")
    enabled = await make_product(db, code="P001", name="可乐", category_id=category.id)
    await make_sku(db, enabled, code="P001-1", spec="500ml")
    disabled = await make_product(
        db, code="P002", name="停产可乐", category_id=category.id, status=0
    )
    await make_sku(db, disabled, code="P002-1", spec="500ml")

    payload = json.loads(await run_tool("search_skus", {"keyword": "可乐"}, db))
    assert payload["total"] == 1
    row = payload["rows"][0]
    assert row["product_name"] == "可乐" and row["code"] == "P001-1"
    assert set(row) == {
        "id",
        "product_name",
        "code",
        "spec",
        "retail_price",
        "purchase_unit",
        "purchase_ratio",
        "unit",
    }

    limited = json.loads(await run_tool("search_skus", {"keyword": "可乐", "limit": 1}, db))
    assert limited["page_size"] == 1
    assert len(limited["rows"]) <= 1


async def test_search_skus_rejects_limit_above_thirty(db: AsyncSession) -> None:
    with pytest.raises(BizError) as excinfo:
        await run_tool("search_skus", {"limit": 31}, db)
    assert "参数不合法" in excinfo.value.detail


# -------------------------------------------------------------- summarizers


async def test_create_product_summary_names_code_and_sku_count() -> None:
    summarizer = get_meta("create_product").summarizer
    summary = await summarizer(
        {
            "code": "P001",
            "name": "可乐",
            "category_id": 1,
            "skus": [{"code": "P001-1", "spec": "500ml"}, {"code": "P001-2", "spec": "1L"}],
        },
        TestSession,
    )
    assert summary == "新增商品「可乐」（编码：P001，共 2 个规格（500ml、1L））"


async def test_update_product_summary_shows_old_name(db: AsyncSession) -> None:
    category = await make_category(db, "饮料")
    product = await make_product(db, code="P001", name="旧可乐", category_id=category.id)
    summarizer = get_meta("update_product").summarizer

    summary = await summarizer(
        {
            "product_id": product.id,
            "code": "P001",
            "name": "新可乐",
            "category_id": category.id,
            "skus": [{"code": "P001-1", "spec": "500ml"}],
        },
        TestSession,
    )
    assert summary == (
        "将商品「旧可乐」修改为「新可乐」（编码：P001，共 1 个规格（500ml），"
        "全量覆盖：未提供的字段将恢复默认/空值，未列出的规格会被删除）"
    )


async def test_update_product_summary_warns_about_full_overwrite(
    db: AsyncSession,
) -> None:
    """Omitting ``status`` re-enables a disabled product; the card must say so."""
    category = await make_category(db, "饮料")
    product = await make_product(
        db, code="P001", name="可乐", category_id=category.id, status=0
    )
    summarizer = get_meta("update_product").summarizer

    summary = await summarizer(
        {
            "product_id": product.id,
            "code": "P001",
            "name": "可乐",
            "category_id": category.id,
            "skus": [{"code": "P001-1", "spec": "500ml"}],
        },
        TestSession,
    )
    assert summary == (
        "修改商品「可乐」（编码：P001，共 1 个规格（500ml），"
        "全量覆盖：未提供的字段将恢复默认/空值，未列出的规格会被删除）"
    )


async def test_set_product_status_summary_names_product_and_target(
    db: AsyncSession,
) -> None:
    category = await make_category(db, "饮料")
    product = await make_product(db, code="P001", name="可乐", category_id=category.id)
    summarizer = get_meta("set_product_status").summarizer

    summary = await summarizer({"product_id": product.id, "status": 0}, TestSession)
    assert summary == "将商品「可乐」状态改为停用"


async def test_product_summary_lookup_failure_degrades_instead_of_raising() -> None:
    status_summary = await get_meta("set_product_status").summarizer(
        {"product_id": 42, "status": 1}, _BrokenSessionFactory()
    )
    assert status_summary == "将商品 id=42 的状态改为启用"

    update_summary = await get_meta("update_product").summarizer(
        {
            "product_id": 42,
            "code": "P001",
            "name": "可乐",
            "category_id": 1,
            "skus": [{"code": "P001-1", "spec": "500ml"}],
        },
        _BrokenSessionFactory(),
    )
    assert update_summary == (
        "修改商品「可乐」（编码：P001，共 1 个规格（500ml），"
        "全量覆盖：未提供的字段将恢复默认/空值，未列出的规格会被删除）"
    )


async def test_product_summary_tolerates_malformed_raw_args() -> None:
    """The card sees raw args; a malformed payload must degrade, never raise."""
    update_summary = await get_meta("update_product").summarizer(
        {
            "product_id": 42,
            "code": "P001",
            "name": "可乐",
            "category_id": 1,
            "skus": "oops",
        },
        _BrokenSessionFactory(),
    )
    assert update_summary == (
        "修改商品「可乐」（编码：P001，共 0 个规格，"
        "全量覆盖：未提供的字段将恢复默认/空值，未列出的规格会被删除）"
    )
