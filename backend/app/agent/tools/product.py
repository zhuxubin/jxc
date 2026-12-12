"""Product / SKU tools for the chatbot agent — 6 thin wrappers.

Every tool forwards to the **existing** :mod:`app.services.product`: SKU
uniqueness, category checks, "spec still referenced" protection and status
changes are the service's job (design §5.3). Wrappers only map ``page`` /
``page_size`` to ``offset`` / ``limit``, rebuild the shared ``ProductIn`` /
``ProductStatusIn`` schemas and return compact JSON.

Product tools deliberately do not expose ``warehouse_id``: stock levels are
owned by the stock/audit services (design §6.2, §9).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.tools.base import tool_def
from app.agent.tools.catalog import PageIn, SessionFactory, lookup_name
from app.agent.tools.common import offset_for_page, to_json
from app.models import Product
from app.schemas.product import ProductIn, ProductOut, ProductStatusIn, SkuIn
from app.services import product as product_svc

_STATUS_TEXT = {0: "停用", 1: "启用"}

# Shown on the update card: the service overwrites the product wholesale, so an
# omitted field is reset and an omitted SKU is deleted instead of being kept.
_OVERWRITE_NOTE = "全量覆盖：未提供的字段将恢复默认/空值，未列出的规格会被删除"


def _status_text(value: Any) -> str:
    return _STATUS_TEXT.get(value, "未知")


# ------------------------------------------------------------------ schemas


class ListProductsIn(PageIn):
    keyword: str | None = None
    category_id: int | None = Field(default=None, ge=1)
    status: Literal[0, 1] | None = None


class GetProductIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: int = Field(ge=1)


class SearchSkusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    keyword: str | None = None
    limit: int = Field(default=30, ge=1, le=30)


class UpdateProductIn(ProductIn):
    product_id: int = Field(ge=1)


class SetProductStatusIn(ProductStatusIn):
    product_id: int = Field(ge=1)


# --------------------------------------------------------------- summarizers


def _sku_details(args: dict) -> str:
    """Render ``共 N 个规格（A、B、C 等）`` from the submitted SKU list."""
    skus = args.get("skus")
    specs = [
        sku["spec"]
        for sku in (skus if isinstance(skus, list) else [])
        if isinstance(sku, dict) and isinstance(sku.get("spec"), str)
    ]
    detail = f"共 {len(specs)} 个规格"
    if specs:
        shown = "、".join(specs[:3])
        rest = " 等" if len(specs) > 3 else ""
        detail += f"（{shown}{rest}）"
    return detail


async def _summary_product_create(args: dict, session_factory: SessionFactory) -> str | None:
    name, code = args.get("name"), args.get("code")
    if not isinstance(name, str) or not name.strip():
        return None
    return f"新增商品「{name}」（编码：{code}，{_sku_details(args)}）"


async def _summary_product_update(args: dict, session_factory: SessionFactory) -> str | None:
    name, code = args.get("name"), args.get("code")
    if not isinstance(name, str) or not name.strip():
        return None
    old_name = await lookup_name(session_factory, Product, args.get("product_id"))
    head = (
        f"将商品「{old_name}」修改为「{name}」"
        if old_name and old_name != name
        else f"修改商品「{name}」"
    )
    return f"{head}（编码：{code}，{_sku_details(args)}，{_OVERWRITE_NOTE}）"


async def _summary_product_status(args: dict, session_factory: SessionFactory) -> str | None:
    product_id = args.get("product_id")
    name = await lookup_name(session_factory, Product, product_id)
    target = _status_text(args.get("status"))
    if name:
        return f"将商品「{name}」状态改为{target}"
    return f"将商品 id={product_id} 的状态改为{target}"


# -------------------------------------------------------------------- tools


def _product_payload(product: ProductOut) -> dict:
    """Detail payload: business fields plus the SKU list (no audit columns)."""
    return {
        "id": product.id,
        "code": product.code,
        "name": product.name,
        "category_id": product.category_id,
        "brand": product.brand,
        "unit": product.unit,
        "remark": product.remark,
        "status": product.status,
        "sku_count": len(product.skus),
        "skus": [
            {
                "id": sku.id,
                "code": sku.code,
                "spec": sku.spec,
                "barcode": sku.barcode,
                "purchase_unit": sku.purchase_unit,
                "purchase_ratio": sku.purchase_ratio,
                "purchase_price": sku.purchase_price,
                "retail_price": sku.retail_price,
                "stock_lower": sku.stock_lower,
                "status": sku.status,
            }
            for sku in product.skus
        ],
    }


@tool_def(
    "list_products",
    "分页查询商品，可按编码/名称关键词、分类和状态筛选；返回 id/code/name/category_id/status 及规格数量。",
    required_perm="base:product:list",
    kind="read",
    args_schema=ListProductsIn,
)
async def list_products(
    db: AsyncSession,
    keyword: str | None = None,
    category_id: int | None = None,
    status: Literal[0, 1] | None = None,
    page: int = 1,
    page_size: int = 20,
) -> str:
    rows, total = await product_svc.list_products(
        db,
        keyword=keyword,
        category_id=category_id,
        status=status,
        offset=offset_for_page(page, page_size),
        limit=page_size,
    )
    data = [
        {
            "id": row.id,
            "code": row.code,
            "name": row.name,
            "category_id": row.category_id,
            "brand": row.brand,
            "unit": row.unit,
            "status": row.status,
            "sku_count": len(row.skus),
        }
        for row in rows
    ]
    return to_json({"total": total, "page": page, "page_size": page_size, "rows": data})


@tool_def(
    "get_product",
    "按 product_id 查询商品详情，返回商品字段和全部规格（SKU）明细。",
    required_perm="base:product:list",
    kind="read",
    args_schema=GetProductIn,
)
async def get_product(db: AsyncSession, product_id: int) -> str:
    return to_json(_product_payload(await product_svc.get_product(db, product_id)))


@tool_def(
    "search_skus",
    "按编码/商品名/规格关键词搜索启用中的 SKU（最多 30 条），返回 sku_id、商品名、编码、规格、零售价及采购单位换算。开单前用它把商品规格解析成 sku_id。",
    required_perm=None,
    kind="read",
    args_schema=SearchSkusIn,
)
async def search_skus(db: AsyncSession, keyword: str | None = None, limit: int = 30) -> str:
    rows = await product_svc.search_skus(db, keyword=keyword, limit=limit)
    data = [
        {
            "id": row.id,
            "product_name": row.product_name,
            "code": row.code,
            "spec": row.spec,
            "retail_price": row.retail_price,
            "purchase_unit": row.purchase_unit,
            "purchase_ratio": row.purchase_ratio,
            "unit": row.unit,
        }
        for row in rows
    ]
    return to_json({"total": len(data), "page": 1, "page_size": limit, "rows": data})


@tool_def(
    "create_product",
    "新增商品及其规格。必填 code、name、category_id、skus（至少 1 个规格，每个规格需 code 和 spec）；可选 brand、unit、remark、status。",
    required_perm="base:product:add",
    kind="write",
    args_schema=ProductIn,
    summarizer=_summary_product_create,
)
async def create_product(
    db: AsyncSession,
    code: str,
    name: str,
    category_id: int,
    skus: list[SkuIn],
    brand: str | None = None,
    unit: str = "个",
    remark: str | None = None,
    status: Literal[0, 1] = 1,
) -> str:
    product = await product_svc.create_product(
        db,
        ProductIn(
            code=code,
            name=name,
            category_id=category_id,
            brand=brand,
            unit=unit,
            remark=remark,
            status=status,
            skus=skus,
        ),
    )
    return to_json(_product_payload(product))


@tool_def(
    "update_product",
    "修改商品及其规格（全量覆盖：skus 必须包含保留的规格 id，未传的规格会被删除）。需 product_id 和商品字段。",
    required_perm="base:product:edit",
    kind="write",
    args_schema=UpdateProductIn,
    summarizer=_summary_product_update,
)
async def update_product(
    db: AsyncSession,
    product_id: int,
    code: str,
    name: str,
    category_id: int,
    skus: list[SkuIn],
    brand: str | None = None,
    unit: str = "个",
    remark: str | None = None,
    status: Literal[0, 1] = 1,
) -> str:
    product = await product_svc.update_product(
        db,
        product_id,
        ProductIn(
            code=code,
            name=name,
            category_id=category_id,
            brand=brand,
            unit=unit,
            remark=remark,
            status=status,
            skus=skus,
        ),
    )
    return to_json(_product_payload(product))


@tool_def(
    "set_product_status",
    "启用或停用商品（status：1 启用 / 0 停用）。需 product_id 和 status。",
    required_perm="base:product:status",
    kind="write",
    args_schema=SetProductStatusIn,
    summarizer=_summary_product_status,
)
async def set_product_status(
    db: AsyncSession, product_id: int, status: Literal[0, 1]
) -> str:
    product = await product_svc.update_product_status(
        db, product_id, ProductStatusIn(status=status).status
    )
    return to_json(
        {
            "id": product.id,
            "code": product.code,
            "name": product.name,
            "status": product.status,
        }
    )
