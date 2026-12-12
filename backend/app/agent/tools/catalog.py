"""Base-data (catalog) tools for the chatbot agent — 19 thin wrappers.

Every tool forwards to the **existing** :mod:`app.services.catalog`: no name
normalisation, uniqueness check, reference check or single-warehouse rule is
reimplemented here (design §5.3). Each wrapper

* receives keyword arguments from the LLM (validated by its ``args_schema``),
* calls the service with the request-scoped ``db`` injected by
  :func:`app.agent.tools.base.run_tool`, and
* returns a compact JSON ``str`` for the model to read back.

The ``required_perm`` strings are the RBAC keys the graph checks before
dispatch (design §6.1) — keep them verbatim. The four ``get_*_options`` tools
only require a login, exactly like the existing options endpoints, and return
``id``/``name`` only: they must never leak status, contact or remark.
"""

from __future__ import annotations

from typing import Any, Callable, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.tools.base import tool_def
from app.agent.tools.common import offset_for_page, to_json
from app.models import Category, Customer, Supplier, Warehouse
from app.schemas.catalog import CategoryIn, CustomerIn, SupplierIn, WarehouseIn
from app.services import catalog as catalog_svc

SessionFactory = Callable[[], Any]

_STATUS_TEXT = {0: "停用", 1: "启用"}
_YES_NO = {0: "否", 1: "是"}

# Shown on every update card: these tools are full overwrites, so a field the
# model left out is reset by the service instead of keeping its stored value.
_OVERWRITE_NOTE = "全量覆盖：未提供的字段将恢复默认/空值"


def _status_text(value: Any) -> str:
    return _STATUS_TEXT.get(value, "未知")


def _yes_no(value: Any) -> str:
    return _YES_NO.get(value, "未知")


def _effective(schema: type[BaseModel], args: dict, field: str) -> Any:
    """Resolve ``field`` exactly as the tool will see it, defaults included.

    The confirm-card hook gets the *raw* model arguments, before ``run_tool``
    validates them against ``args_schema``. A field the model omitted is absent
    here but silently filled with the schema default at execution time
    (``status=1`` / ``is_default=0``), so the card must resolve the value
    through the same schema — otherwise it shows "未知" while the tool actually
    re-enables a disabled record (full-overwrite update).

    Validation failures degrade to the raw value (hence "未知"), because a
    preview must never be able to raise or block the confirm card.
    """
    try:
        return getattr(schema.model_validate(args), field)
    except Exception:  # noqa: BLE001 — a preview must never break the gate
        return args.get(field)


async def lookup_name(
    session_factory: SessionFactory | None, model: Any, row_id: Any
) -> str | None:
    """Best-effort name lookup for a confirm-card summary; never raises.

    Shared with :mod:`app.agent.tools.product`, which needs the same
    old-name resolution for update summaries.

    The gate already falls back to a generic summary when the hook returns
    ``None`` (design §4.3); a preview must never be able to block or crash the
    confirm card, so every DB failure degrades to the id-based wording.
    """
    if session_factory is None or not isinstance(row_id, int):
        return None
    try:
        async with session_factory() as db:
            return (
                await db.execute(select(model.name).where(model.id == row_id))
            ).scalar_one_or_none()
    except Exception:  # noqa: BLE001 — a preview must never break the gate
        return None


# ------------------------------------------------------------------ schemas


class PageIn(BaseModel):
    """Shared page/page_size input for list tools (design §5.1, max 50)."""

    model_config = ConfigDict(extra="forbid")

    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=50)


class NoArgsIn(BaseModel):
    """No-argument input for the list / options tools that take no filters."""

    model_config = ConfigDict(extra="forbid")


class ListSuppliersIn(PageIn):
    name: str | None = None
    status: Literal[0, 1] | None = None


class ListCustomersIn(PageIn):
    name: str | None = None
    status: Literal[0, 1] | None = None


class UpdateCategoryIn(CategoryIn):
    category_id: int = Field(ge=1)


class CategoryIdIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category_id: int = Field(ge=1)


class UpdateSupplierIn(SupplierIn):
    supplier_id: int = Field(ge=1)


class SupplierIdIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    supplier_id: int = Field(ge=1)


class UpdateCustomerIn(CustomerIn):
    customer_id: int = Field(ge=1)


class CustomerIdIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    customer_id: int = Field(ge=1)


class UpdateWarehouseIn(WarehouseIn):
    warehouse_id: int = Field(ge=1)


# --------------------------------------------------------------- summarizers


async def _summary_category_create(args: dict, session_factory: SessionFactory) -> str | None:
    name = args.get("name")
    if not isinstance(name, str) or not name.strip():
        return None
    details = []
    parent_id = args.get("parent_id") or 0
    if parent_id:
        parent_name = await lookup_name(session_factory, Category, parent_id)
        details.append(f"上级分类：{parent_name or parent_id}")
    details.append(f"排序 {args.get('sort', 0)}")
    details.append(f"状态：{_status_text(_effective(CategoryIn, args, 'status'))}")
    return f"新增分类「{name}」（{'，'.join(details)}）"


async def _summary_category_update(args: dict, session_factory: SessionFactory) -> str | None:
    name = args.get("name")
    if not isinstance(name, str) or not name.strip():
        return None
    old_name = await lookup_name(session_factory, Category, args.get("category_id"))
    details = f"状态：{_status_text(_effective(UpdateCategoryIn, args, 'status'))}，{_OVERWRITE_NOTE}"
    if old_name and old_name != name:
        return f"将分类「{old_name}」改名为「{name}」（{details}）"
    return f"修改分类「{name}」（{details}）"


async def _summary_category_delete(args: dict, session_factory: SessionFactory) -> str | None:
    category_id = args.get("category_id")
    name = await lookup_name(session_factory, Category, category_id)
    label = f"「{name}」" if name else ""
    return f"删除分类{label}（id={category_id}），删除后不可恢复"


def _supplier_detail(
    args: dict, schema: type[BaseModel], *, overwrite: bool = False
) -> str:
    details = []
    if args.get("contact"):
        details.append(f"联系人：{args['contact']}")
    if args.get("phone"):
        details.append(f"电话：{args['phone']}")
    details.append(f"状态：{_status_text(_effective(schema, args, 'status'))}")
    if overwrite:
        details.append(_OVERWRITE_NOTE)
    return "，".join(details)


async def _summary_supplier_create(args: dict, session_factory: SessionFactory) -> str | None:
    name = args.get("name")
    if not isinstance(name, str) or not name.strip():
        return None
    return f"新增供应商「{name}」（{_supplier_detail(args, SupplierIn)}）"


async def _summary_supplier_update(args: dict, session_factory: SessionFactory) -> str | None:
    name = args.get("name")
    if not isinstance(name, str) or not name.strip():
        return None
    old_name = await lookup_name(session_factory, Supplier, args.get("supplier_id"))
    details = _supplier_detail(args, UpdateSupplierIn, overwrite=True)
    if old_name and old_name != name:
        return f"将供应商「{old_name}」改名为「{name}」（{details}）"
    return f"修改供应商「{name}」（{details}）"


async def _summary_supplier_delete(args: dict, session_factory: SessionFactory) -> str | None:
    supplier_id = args.get("supplier_id")
    name = await lookup_name(session_factory, Supplier, supplier_id)
    label = f"「{name}」" if name else ""
    return f"删除供应商{label}（id={supplier_id}），删除后不可恢复"


def _customer_detail(
    args: dict, schema: type[BaseModel], *, overwrite: bool = False
) -> str:
    details = []
    if args.get("phone"):
        details.append(f"电话：{args['phone']}")
    details.append(f"状态：{_status_text(_effective(schema, args, 'status'))}")
    if overwrite:
        details.append(_OVERWRITE_NOTE)
    return "，".join(details)


async def _summary_customer_create(args: dict, session_factory: SessionFactory) -> str | None:
    name = args.get("name")
    if not isinstance(name, str) or not name.strip():
        return None
    return f"新增客户「{name}」（{_customer_detail(args, CustomerIn)}）"


async def _summary_customer_update(args: dict, session_factory: SessionFactory) -> str | None:
    name = args.get("name")
    if not isinstance(name, str) or not name.strip():
        return None
    old_name = await lookup_name(session_factory, Customer, args.get("customer_id"))
    details = _customer_detail(args, UpdateCustomerIn, overwrite=True)
    if old_name and old_name != name:
        return f"将客户「{old_name}」改名为「{name}」（{details}）"
    return f"修改客户「{name}」（{details}）"


async def _summary_customer_delete(args: dict, session_factory: SessionFactory) -> str | None:
    customer_id = args.get("customer_id")
    name = await lookup_name(session_factory, Customer, customer_id)
    label = f"「{name}」" if name else ""
    return f"删除客户{label}（id={customer_id}），删除后不可恢复"


def _warehouse_detail(
    args: dict, schema: type[BaseModel], *, overwrite: bool = False
) -> str:
    details = [
        f"编码：{args.get('code')}",
        f"是否默认：{_yes_no(_effective(schema, args, 'is_default'))}",
        f"状态：{_status_text(_effective(schema, args, 'status'))}",
    ]
    if overwrite:
        details.append(_OVERWRITE_NOTE)
    return "，".join(details)


async def _summary_warehouse_create(args: dict, session_factory: SessionFactory) -> str | None:
    name = args.get("name")
    if not isinstance(name, str) or not name.strip():
        return None
    return f"新增仓库「{name}」（{_warehouse_detail(args, WarehouseIn)}）"


async def _summary_warehouse_update(args: dict, session_factory: SessionFactory) -> str | None:
    name = args.get("name")
    if not isinstance(name, str) or not name.strip():
        return None
    details = _warehouse_detail(args, UpdateWarehouseIn, overwrite=True)
    old_name = await lookup_name(session_factory, Warehouse, args.get("warehouse_id"))
    if old_name and old_name != name:
        return f"将仓库「{old_name}」改名为「{name}」（{details}）"
    return f"修改仓库「{name}」（{details}）"


# -------------------------------------------------------------------- tools


@tool_def(
    "list_categories",
    "查询全部商品分类（树展平），返回 id/name/parent_id/status。创建商品或按分类筛选前，先用它把分类名解析成 category_id。",
    required_perm="base:category:list",
    kind="read",
    args_schema=NoArgsIn,
)
async def list_categories(db: AsyncSession) -> str:
    roots = await catalog_svc.list_categories(db)
    rows: list[dict[str, Any]] = []

    def walk(nodes: list[Any]) -> None:
        for node in nodes:
            rows.append(
                {
                    "id": node.id,
                    "name": node.name,
                    "parent_id": node.parent_id,
                    "status": node.status,
                }
            )
            walk(node.children)

    walk(roots)
    return to_json(
        {"total": len(rows), "page": 1, "page_size": len(rows), "rows": rows}
    )


@tool_def(
    "create_category",
    "新增商品分类。必填 name；可选 parent_id（0 表示顶级分类）、sort、status（1 启用 / 0 停用）。",
    required_perm="base:category:add",
    kind="write",
    args_schema=CategoryIn,
    summarizer=_summary_category_create,
)
async def create_category(
    db: AsyncSession,
    name: str,
    parent_id: int = 0,
    sort: int = 0,
    status: Literal[0, 1] = 1,
) -> str:
    row = await catalog_svc.create_category(
        db, CategoryIn(name=name, parent_id=parent_id, sort=sort, status=status)
    )
    return to_json(
        {
            "id": row.id,
            "name": row.name,
            "parent_id": row.parent_id,
            "sort": row.sort,
            "status": row.status,
        }
    )


@tool_def(
    "update_category",
    "修改商品分类（全量覆盖：未传的可选字段会恢复默认值）。需 category_id 和分类字段。",
    required_perm="base:category:edit",
    kind="write",
    args_schema=UpdateCategoryIn,
    summarizer=_summary_category_update,
)
async def update_category(
    db: AsyncSession,
    category_id: int,
    name: str,
    parent_id: int = 0,
    sort: int = 0,
    status: Literal[0, 1] = 1,
) -> str:
    row = await catalog_svc.update_category(
        db,
        category_id,
        CategoryIn(name=name, parent_id=parent_id, sort=sort, status=status),
    )
    return to_json(
        {
            "id": row.id,
            "name": row.name,
            "parent_id": row.parent_id,
            "sort": row.sort,
            "status": row.status,
        }
    )


@tool_def(
    "delete_category",
    "删除商品分类。有子分类或已被商品引用时 service 会拒绝并返回中文原因。",
    required_perm="base:category:delete",
    kind="write",
    args_schema=CategoryIdIn,
    summarizer=_summary_category_delete,
)
async def delete_category(db: AsyncSession, category_id: int) -> str:
    await catalog_svc.delete_category(db, category_id)
    return to_json({"deleted": True, "id": category_id})


@tool_def(
    "list_suppliers",
    "分页查询供应商，可按名称模糊搜索和状态筛选；返回 id/name/contact/phone/status。",
    required_perm="base:supplier:list",
    kind="read",
    args_schema=ListSuppliersIn,
)
async def list_suppliers(
    db: AsyncSession,
    name: str | None = None,
    status: Literal[0, 1] | None = None,
    page: int = 1,
    page_size: int = 20,
) -> str:
    rows, total = await catalog_svc.list_suppliers(
        db,
        name=name,
        status=status,
        offset=offset_for_page(page, page_size),
        limit=page_size,
    )
    data = [
        {
            "id": row.id,
            "name": row.name,
            "contact": row.contact,
            "phone": row.phone,
            "status": row.status,
        }
        for row in rows
    ]
    return to_json({"total": total, "page": page, "page_size": page_size, "rows": data})


@tool_def(
    "create_supplier",
    "新增供应商。必填 name；可选 contact、phone、address、remark、status（1 启用 / 0 停用）。",
    required_perm="base:supplier:add",
    kind="write",
    args_schema=SupplierIn,
    summarizer=_summary_supplier_create,
)
async def create_supplier(
    db: AsyncSession,
    name: str,
    contact: str | None = None,
    phone: str | None = None,
    address: str | None = None,
    remark: str | None = None,
    status: Literal[0, 1] = 1,
) -> str:
    row = await catalog_svc.create_supplier(
        db,
        SupplierIn(
            name=name,
            contact=contact,
            phone=phone,
            address=address,
            remark=remark,
            status=status,
        ),
    )
    return to_json({"id": row.id, "name": row.name, "status": row.status})


@tool_def(
    "update_supplier",
    "修改供应商（全量覆盖：未传的可选字段会被清空）。需 supplier_id 和供应商字段。",
    required_perm="base:supplier:edit",
    kind="write",
    args_schema=UpdateSupplierIn,
    summarizer=_summary_supplier_update,
)
async def update_supplier(
    db: AsyncSession,
    supplier_id: int,
    name: str,
    contact: str | None = None,
    phone: str | None = None,
    address: str | None = None,
    remark: str | None = None,
    status: Literal[0, 1] = 1,
) -> str:
    row = await catalog_svc.update_supplier(
        db,
        supplier_id,
        SupplierIn(
            name=name,
            contact=contact,
            phone=phone,
            address=address,
            remark=remark,
            status=status,
        ),
    )
    return to_json({"id": row.id, "name": row.name, "status": row.status})


@tool_def(
    "delete_supplier",
    "删除供应商。已被采购单或采购退货单引用时 service 会拒绝并建议改为停用。",
    required_perm="base:supplier:delete",
    kind="write",
    args_schema=SupplierIdIn,
    summarizer=_summary_supplier_delete,
)
async def delete_supplier(db: AsyncSession, supplier_id: int) -> str:
    await catalog_svc.delete_supplier(db, supplier_id)
    return to_json({"deleted": True, "id": supplier_id})


@tool_def(
    "list_customers",
    "分页查询客户，可按名称模糊搜索和状态筛选；返回 id/name/phone/status。",
    required_perm="base:customer:list",
    kind="read",
    args_schema=ListCustomersIn,
)
async def list_customers(
    db: AsyncSession,
    name: str | None = None,
    status: Literal[0, 1] | None = None,
    page: int = 1,
    page_size: int = 20,
) -> str:
    rows, total = await catalog_svc.list_customers(
        db,
        name=name,
        status=status,
        offset=offset_for_page(page, page_size),
        limit=page_size,
    )
    data = [
        {"id": row.id, "name": row.name, "phone": row.phone, "status": row.status}
        for row in rows
    ]
    return to_json({"total": total, "page": page, "page_size": page_size, "rows": data})


@tool_def(
    "create_customer",
    "新增客户。必填 name；可选 phone、remark、status（1 启用 / 0 停用）。",
    required_perm="base:customer:add",
    kind="write",
    args_schema=CustomerIn,
    summarizer=_summary_customer_create,
)
async def create_customer(
    db: AsyncSession,
    name: str,
    phone: str | None = None,
    remark: str | None = None,
    status: Literal[0, 1] = 1,
) -> str:
    row = await catalog_svc.create_customer(
        db, CustomerIn(name=name, phone=phone, remark=remark, status=status)
    )
    return to_json({"id": row.id, "name": row.name, "status": row.status})


@tool_def(
    "update_customer",
    "修改客户（全量覆盖：未传的可选字段会被清空）。需 customer_id 和客户字段。",
    required_perm="base:customer:edit",
    kind="write",
    args_schema=UpdateCustomerIn,
    summarizer=_summary_customer_update,
)
async def update_customer(
    db: AsyncSession,
    customer_id: int,
    name: str,
    phone: str | None = None,
    remark: str | None = None,
    status: Literal[0, 1] = 1,
) -> str:
    row = await catalog_svc.update_customer(
        db, customer_id, CustomerIn(name=name, phone=phone, remark=remark, status=status)
    )
    return to_json({"id": row.id, "name": row.name, "status": row.status})


@tool_def(
    "delete_customer",
    "删除客户。已被销售单或销售退货单引用时 service 会拒绝并建议改为停用。",
    required_perm="base:customer:delete",
    kind="write",
    args_schema=CustomerIdIn,
    summarizer=_summary_customer_delete,
)
async def delete_customer(db: AsyncSession, customer_id: int) -> str:
    await catalog_svc.delete_customer(db, customer_id)
    return to_json({"deleted": True, "id": customer_id})


@tool_def(
    "list_warehouses",
    "查询全部仓库，返回 id/name/code/is_default/status。",
    required_perm="base:warehouse:list",
    kind="read",
    args_schema=NoArgsIn,
)
async def list_warehouses(db: AsyncSession) -> str:
    rows = await catalog_svc.list_warehouses(db)
    data = [
        {
            "id": row.id,
            "name": row.name,
            "code": row.code,
            "is_default": row.is_default,
            "status": row.status,
        }
        for row in rows
    ]
    return to_json({"total": len(data), "page": 1, "page_size": len(data), "rows": data})


@tool_def(
    "get_category_options",
    "查询启用中的分类下拉选项，仅返回 id/name，用于按名称解析分类 ID。只需登录。",
    required_perm=None,
    kind="read",
    args_schema=NoArgsIn,
)
async def get_category_options(db: AsyncSession) -> str:
    rows = await catalog_svc.category_options(db)
    data = [{"id": row.id, "name": row.name} for row in rows]
    return to_json({"total": len(data), "page": 1, "page_size": len(data), "rows": data})


@tool_def(
    "get_supplier_options",
    "查询启用中的供应商下拉选项，仅返回 id/name，用于按名称解析供应商 ID。只需登录。",
    required_perm=None,
    kind="read",
    args_schema=NoArgsIn,
)
async def get_supplier_options(db: AsyncSession) -> str:
    rows = await catalog_svc.supplier_options(db)
    data = [{"id": row.id, "name": row.name} for row in rows]
    return to_json({"total": len(data), "page": 1, "page_size": len(data), "rows": data})


@tool_def(
    "get_customer_options",
    "查询启用中的客户下拉选项，仅返回 id/name，用于按名称解析客户 ID。只需登录。",
    required_perm=None,
    kind="read",
    args_schema=NoArgsIn,
)
async def get_customer_options(db: AsyncSession) -> str:
    rows = await catalog_svc.customer_options(db)
    data = [{"id": row.id, "name": row.name} for row in rows]
    return to_json({"total": len(data), "page": 1, "page_size": len(data), "rows": data})


@tool_def(
    "get_warehouse_options",
    "查询启用中的仓库下拉选项，仅返回 id/name。只需登录。",
    required_perm=None,
    kind="read",
    args_schema=NoArgsIn,
)
async def get_warehouse_options(db: AsyncSession) -> str:
    rows = await catalog_svc.warehouse_options(db)
    data = [{"id": row.id, "name": row.name} for row in rows]
    return to_json({"total": len(data), "page": 1, "page_size": len(data), "rows": data})


@tool_def(
    "create_warehouse",
    "新增仓库。必填 name、code；可选 is_default（1 设为默认）、status（1 启用 / 0 停用）。当前版本仅支持单仓库。",
    required_perm="base:warehouse:add",
    kind="write",
    args_schema=WarehouseIn,
    summarizer=_summary_warehouse_create,
)
async def create_warehouse(
    db: AsyncSession,
    name: str,
    code: str,
    is_default: Literal[0, 1] = 0,
    status: Literal[0, 1] = 1,
) -> str:
    row = await catalog_svc.create_warehouse(
        db, WarehouseIn(name=name, code=code, is_default=is_default, status=status)
    )
    return to_json(
        {
            "id": row.id,
            "name": row.name,
            "code": row.code,
            "is_default": row.is_default,
            "status": row.status,
        }
    )


@tool_def(
    "update_warehouse",
    "修改仓库（全量覆盖）。需 warehouse_id、name、code；可选 is_default、status。当前版本仅支持单仓库。",
    required_perm="base:warehouse:edit",
    kind="write",
    args_schema=UpdateWarehouseIn,
    summarizer=_summary_warehouse_update,
)
async def update_warehouse(
    db: AsyncSession,
    warehouse_id: int,
    name: str,
    code: str,
    is_default: Literal[0, 1] = 0,
    status: Literal[0, 1] = 1,
) -> str:
    row = await catalog_svc.update_warehouse(
        db,
        warehouse_id,
        WarehouseIn(name=name, code=code, is_default=is_default, status=status),
    )
    return to_json(
        {
            "id": row.id,
            "name": row.name,
            "code": row.code,
            "is_default": row.is_default,
            "status": row.status,
        }
    )
