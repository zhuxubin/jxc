"""Purchase order / purchase return tools for the chatbot agent (design §6.2).

Every tool forwards to the **existing** :mod:`app.services.purchase`: snapshot
pricing, unit conversion, draft-only edit/delete, audit-time stock changes and
the return-quantity cap all stay in the service (design §5.3). The wrappers only

* rebuild the shared ``PurchaseOrderIn`` / ``PurchaseReturnIn`` schemas from the
  flat arguments the LLM supplies,
* map ``page`` / ``page_size`` to the service's ``offset`` / ``limit``, and
* return a compact JSON ``str`` for the model to read back.

The four operator-recording tools (``create_*`` / ``audit_*``) declare
``needs_actor=True``: the acting user is injected by
:func:`app.agent.tools.base.run_tool` and can never come from the model's
arguments (design §4.1). ``list_purchase_returnable_items`` is guarded by
``any_of_perms`` because either "see purchase orders" or "create a return" is
enough to open the return form.

Summaries (design §7) are rendered from the *raw* args plus best-effort name
lookups; every DB lookup is wrapped so a preview can never block or crash the
confirm card.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.tools.base import tool_def
from app.agent.tools.catalog import PageIn, SessionFactory, lookup_name
from app.agent.tools.common import offset_for_page, to_json
from app.core.errors import BizError
from app.models import (
    Product,
    PurchaseOrder,
    PurchaseOrderItem,
    PurchaseReturn,
    Sku,
    Supplier,
)
from app.schemas.purchase import (
    PurchaseOrderIn,
    PurchaseOrderItemIn,
    PurchaseReturnIn,
    PurchaseReturnItemIn,
)
from app.services import purchase as purchase_svc

_STATUS_TEXT = {0: "草稿", 1: "已审核"}

# The confirm card shows at most this many document lines (design §7).
_PREVIEW_LIMIT = 10


def _status_text(value: Any) -> str:
    return _STATUS_TEXT.get(value, "未知")


def _actor(actor_id: int | None) -> int:
    """Return the injected operator id, refusing to write an unattributed row."""
    if actor_id is None:
        raise BizError("缺少操作人，无法执行该操作")
    return actor_id


# ------------------------------------------------------------------ schemas


class ListPurchaseOrdersIn(PageIn):
    keyword: str | None = None
    supplier_id: int | None = Field(default=None, ge=1)
    status: Literal[0, 1] | None = None
    start_date: date | None = None
    end_date: date | None = None


class ListPurchaseReturnsIn(PageIn):
    keyword: str | None = None
    supplier_id: int | None = Field(default=None, ge=1)
    status: Literal[0, 1] | None = None
    start_date: date | None = None
    end_date: date | None = None


class PurchaseOrderIdIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: int = Field(ge=1)


class UpdatePurchaseOrderIn(PurchaseOrderIn):
    order_id: int = Field(ge=1)


class PurchaseReturnIdIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    return_id: int = Field(ge=1)


class UpdatePurchaseReturnIn(PurchaseReturnIn):
    return_id: int = Field(ge=1)


# --------------------------------------------------------------- summarizers


def _lines(args: dict) -> list[dict]:
    """Raw ``items`` as dicts; anything malformed degrades to an empty list."""
    raw = args.get("items")
    if not isinstance(raw, list):
        return []
    return [line for line in raw if isinstance(line, dict)]


def _decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return Decimal(str(value))
    except (ArithmeticError, ValueError):
        return None


def _num(value: Decimal) -> str:
    return f"{value.normalize():f}"


def _money(value: Decimal) -> str:
    return f"{value.quantize(Decimal('0.01'))}"


def _date_text(value: Any) -> str:
    return "未指定" if value in (None, "") else str(value)


def _preview(texts: list[str]) -> str:
    """Join at most ``_PREVIEW_LIMIT`` lines and note how many were hidden."""
    shown = texts[:_PREVIEW_LIMIT]
    hidden = len(texts) - len(shown)
    joined = "；".join(shown)
    if hidden:
        return f"{joined}（另 {hidden} 行未展开）"
    return joined


def _line_total(texts: list[str], total: Decimal | None, count: int) -> str:
    """``共 N 行明细，总金额约 X（以服务端为准）`` — never claim authority."""
    head = f"共 {count} 行明细"
    if total is None:
        return f"{head}，总金额以服务端计算结果为准"
    return f"{head}，总金额约 {_money(total)}（以服务端为准）"


async def _sku_labels(
    session_factory: SessionFactory | None, sku_ids: list[Any]
) -> dict[int, tuple[str, str]]:
    """``sku_id -> (商品名, 规格)`` for the preview; never raises."""
    ids = sorted({sid for sid in sku_ids if isinstance(sid, int)})
    if session_factory is None or not ids:
        return {}
    try:
        async with session_factory() as db:
            rows = (
                await db.execute(
                    select(Sku.id, Product.name, Sku.spec)
                    .join(Product, Product.id == Sku.product_id)
                    .where(Sku.id.in_(ids))
                )
            ).all()
    except Exception:  # noqa: BLE001 — a preview must never break the gate
        return {}
    return {sid: (name, spec) for sid, name, spec in rows}


async def _order_item_labels(
    session_factory: SessionFactory | None, item_ids: list[Any]
) -> dict[int, tuple[str, str, Decimal]]:
    """``purchase_order_item_id -> (商品名, 规格, 原单价)`` for return previews."""
    ids = sorted({iid for iid in item_ids if isinstance(iid, int)})
    if session_factory is None or not ids:
        return {}
    try:
        async with session_factory() as db:
            rows = (
                await db.execute(
                    select(
                        PurchaseOrderItem.id,
                        PurchaseOrderItem.sku_name,
                        PurchaseOrderItem.spec,
                        PurchaseOrderItem.unit_price,
                    ).where(PurchaseOrderItem.id.in_(ids))
                )
            ).all()
    except Exception:  # noqa: BLE001 — a preview must never break the gate
        return {}
    return {iid: (name, spec, price) for iid, name, spec, price in rows}


async def _order_info(
    session_factory: SessionFactory | None, order_id: Any
) -> tuple[str, str, Decimal, int] | None:
    """``(采购单号, 供应商名, 总金额, 状态)``; ``None`` when it cannot be read."""
    if session_factory is None or not isinstance(order_id, int):
        return None
    try:
        async with session_factory() as db:
            row = (
                await db.execute(
                    select(
                        PurchaseOrder.order_no,
                        Supplier.name,
                        PurchaseOrder.total_amount,
                        PurchaseOrder.status,
                    )
                    .join(Supplier, Supplier.id == PurchaseOrder.supplier_id)
                    .where(PurchaseOrder.id == order_id)
                )
            ).first()
    except Exception:  # noqa: BLE001 — a preview must never break the gate
        return None
    if row is None:
        return None
    order_no, supplier_name, total, status = row
    return order_no, supplier_name, total, status


async def _return_info(
    session_factory: SessionFactory | None, return_id: Any
) -> tuple[str, str, str, Decimal, int] | None:
    """``(退货单号, 原采购单号, 供应商名, 总金额, 状态)``; never raises."""
    if session_factory is None or not isinstance(return_id, int):
        return None
    try:
        async with session_factory() as db:
            row = (
                await db.execute(
                    select(
                        PurchaseReturn.return_no,
                        PurchaseOrder.order_no,
                        Supplier.name,
                        PurchaseReturn.total_amount,
                        PurchaseReturn.status,
                    )
                    .join(PurchaseOrder, PurchaseOrder.id == PurchaseReturn.purchase_order_id)
                    .join(Supplier, Supplier.id == PurchaseReturn.supplier_id)
                    .where(PurchaseReturn.id == return_id)
                )
            ).first()
    except Exception:  # noqa: BLE001 — a preview must never break the gate
        return None
    if row is None:
        return None
    return_no, order_no, supplier_name, total, status = row
    return return_no, order_no, supplier_name, total, status


def _order_lines(
    args: dict, labels: dict[int, tuple[str, str]]
) -> tuple[list[str], Decimal | None, int]:
    """Render ``SKU 名（规格） 数量×单价`` per line plus the preview total."""
    lines = _lines(args)
    texts: list[str] = []
    total = Decimal("0")
    complete = bool(lines)
    for line in lines:
        sku_id = line.get("sku_id")
        name, spec = labels.get(sku_id, (f"sku={sku_id}", ""))
        label = f"{name}（{spec}）" if spec else name
        qty = _decimal(line.get("qty"))
        price = _decimal(line.get("unit_price"))
        if qty is None or price is None:
            complete = False
            texts.append(label)
            continue
        total += qty * price
        texts.append(f"{label} {_num(qty)}×{_money(price)}")
    return texts, (total if complete else None), len(lines)


def _return_lines(
    args: dict, labels: dict[int, tuple[str, str, Decimal]]
) -> tuple[list[str], Decimal | None, int]:
    """Render return lines; a missing unit price falls back to the original one."""
    lines = _lines(args)
    texts: list[str] = []
    total = Decimal("0")
    complete = bool(lines)
    for line in lines:
        item_id = line.get("purchase_order_item_id")
        name, spec, original_price = labels.get(item_id, (f"明细={item_id}", "", None))
        label = f"{name}（{spec}）" if spec else name
        qty = _decimal(line.get("qty"))
        price = _decimal(line.get("unit_price"))
        if price is None:
            price = original_price
        if qty is None or price is None:
            complete = False
            texts.append(label)
            continue
        total += qty * price
        texts.append(f"{label} {_num(qty)}×{_money(price)}")
    return texts, (total if complete else None), len(lines)


def _supplier_text(name: str | None, raw_id: Any) -> str:
    if name:
        return name
    return f"id={raw_id}" if raw_id is not None else "未指定"


def _with_previous(pending: str | None, stored: str | None) -> str | None:
    """``新（原 旧）`` when the pending value replaces a different stored one.

    ``update_*`` overwrites the document wholesale, so the card must show what
    is about to be written (design §7), not the stale stored value.
    """
    if pending and stored and pending != stored:
        return f"{pending}（原 {stored}）"
    return pending or stored


async def _summary_order_create(args: dict, session_factory: SessionFactory) -> str | None:
    try:
        labels = await _sku_labels(
            session_factory, [line.get("sku_id") for line in _lines(args)]
        )
        supplier = await lookup_name(session_factory, Supplier, args.get("supplier_id"))
        texts, total, count = _order_lines(args, labels)
        parts = [
            f"供应商：{_supplier_text(supplier, args.get('supplier_id'))}",
            f"业务日期：{_date_text(args.get('order_date'))}",
            _line_total(texts, total, count),
        ]
        head = f"新增采购单（{'，'.join(parts)}）"
        detail = _preview(texts)
        return f"{head}：{detail}" if detail else head
    except Exception:  # noqa: BLE001 — a preview must never break the gate
        return "新增采购单（请核对供应商、业务日期与明细）"


async def _summary_order_update(args: dict, session_factory: SessionFactory) -> str | None:
    try:
        labels = await _sku_labels(
            session_factory, [line.get("sku_id") for line in _lines(args)]
        )
        info = await _order_info(session_factory, args.get("order_id"))
        if info is None:
            number = f"id={args.get('order_id')}"
        else:
            number = info[0]
        # The card follows the args that are about to be written; the stored
        # supplier is only kept as "(原 …)" or as a fallback when args are thin.
        pending_supplier = (
            await lookup_name(session_factory, Supplier, args.get("supplier_id"))
            if args.get("supplier_id") is not None
            else None
        )
        stored_supplier = info[1] if info else None
        supplier = _with_previous(pending_supplier, stored_supplier) or _supplier_text(
            None, args.get("supplier_id")
        )
        texts, total, count = _order_lines(args, labels)
        parts = [
            f"原单号：{number}",
            f"供应商：{supplier}",
            f"业务日期：{_date_text(args.get('order_date'))}",
            _line_total(texts, total, count),
        ]
        head = f"修改采购单（{'，'.join(parts)}）"
        detail = _preview(texts)
        return f"{head}：{detail}" if detail else head
    except Exception:  # noqa: BLE001 — a preview must never break the gate
        return "修改采购单（请核对业务日期与明细）"


async def _summary_order_delete(args: dict, session_factory: SessionFactory) -> str | None:
    try:
        info = await _order_info(session_factory, args.get("order_id"))
        if info is None:
            head = f"删除采购单 id={args.get('order_id')}"
        else:
            head = f"删除采购单 {info[0]}（供应商：{info[1]}，总金额 {_money(info[2])}）"
        return f"{head}，仅草稿可删除，删除后不可恢复"
    except Exception:  # noqa: BLE001 — a preview must never break the gate
        return "删除采购单，仅草稿可删除，删除后不可恢复"


async def _summary_order_audit(args: dict, session_factory: SessionFactory) -> str | None:
    try:
        info = await _order_info(session_factory, args.get("order_id"))
        if info is None:
            head = f"审核采购单 id={args.get('order_id')}"
        else:
            head = f"审核采购单 {info[0]}（供应商：{info[1]}，总金额 {_money(info[2])}）"
        return f"{head}，审核后增加库存"
    except Exception:  # noqa: BLE001 — a preview must never break the gate
        return "审核采购单，审核后增加库存"


async def _summary_return_create(args: dict, session_factory: SessionFactory) -> str | None:
    try:
        labels = await _order_item_labels(
            session_factory,
            [line.get("purchase_order_item_id") for line in _lines(args)],
        )
        order = await _order_info(session_factory, args.get("purchase_order_id"))
        if order is None:
            origin = f"id={args.get('purchase_order_id')}"
            supplier = "未指定"
        else:
            origin, supplier = order[0], order[1]
        texts, total, count = _return_lines(args, labels)
        parts = [
            f"原采购单：{origin}",
            f"供应商：{supplier}",
            f"退货日期：{_date_text(args.get('return_date'))}",
            _line_total(texts, total, count),
        ]
        head = f"新增采购退货单（{'，'.join(parts)}）"
        detail = _preview(texts)
        return f"{head}：{detail}" if detail else head
    except Exception:  # noqa: BLE001 — a preview must never break the gate
        return "新增采购退货单（请核对原采购单、退货日期与明细）"


async def _summary_return_update(args: dict, session_factory: SessionFactory) -> str | None:
    try:
        labels = await _order_item_labels(
            session_factory,
            [line.get("purchase_order_item_id") for line in _lines(args)],
        )
        info = await _return_info(session_factory, args.get("return_id"))
        number = info[0] if info else f"id={args.get('return_id')}"
        # ``purchase_order_id`` may change on update, so resolve the pending
        # original order and keep the stored one only as "(原 …)"/fallback.
        target = await _order_info(session_factory, args.get("purchase_order_id"))
        origin = _with_previous(
            target[0] if target else None, info[1] if info else None
        ) or f"id={args.get('purchase_order_id')}"
        supplier = _with_previous(
            target[1] if target else None, info[2] if info else None
        ) or "未指定"
        texts, total, count = _return_lines(args, labels)
        parts = [
            f"原单号：{number}",
            f"原采购单：{origin}",
            f"供应商：{supplier}",
            f"退货日期：{_date_text(args.get('return_date'))}",
            _line_total(texts, total, count),
        ]
        head = f"修改采购退货单（{'，'.join(parts)}）"
        detail = _preview(texts)
        return f"{head}：{detail}" if detail else head
    except Exception:  # noqa: BLE001 — a preview must never break the gate
        return "修改采购退货单（请核对退货日期与明细）"


async def _summary_return_delete(args: dict, session_factory: SessionFactory) -> str | None:
    try:
        info = await _return_info(session_factory, args.get("return_id"))
        if info is None:
            head = f"删除采购退货单 id={args.get('return_id')}"
        else:
            head = (
                f"删除采购退货单 {info[0]}（原采购单：{info[1]}，"
                f"供应商：{info[2]}，总金额 {_money(info[3])}）"
            )
        return f"{head}，仅草稿可删除，删除后不可恢复"
    except Exception:  # noqa: BLE001 — a preview must never break the gate
        return "删除采购退货单，仅草稿可删除，删除后不可恢复"


async def _summary_return_audit(args: dict, session_factory: SessionFactory) -> str | None:
    try:
        info = await _return_info(session_factory, args.get("return_id"))
        if info is None:
            head = f"审核采购退货单 id={args.get('return_id')}"
        else:
            head = (
                f"审核采购退货单 {info[0]}（原采购单：{info[1]}，"
                f"供应商：{info[2]}，总金额 {_money(info[3])}）"
            )
        return f"{head}，审核后扣减库存"
    except Exception:  # noqa: BLE001 — a preview must never break the gate
        return "审核采购退货单，审核后扣减库存"


# -------------------------------------------------------------------- payloads


def _order_payload(order: Any) -> dict:
    return {
        "id": order.id,
        "order_no": order.order_no,
        "supplier_id": order.supplier_id,
        "supplier_name": order.supplier_name,
        "warehouse_id": order.warehouse_id,
        "order_date": order.order_date,
        "status": order.status,
        "status_text": _status_text(order.status),
        "total_amount": order.total_amount,
        "remark": order.remark,
        "created_by": order.created_by,
        "created_at": order.created_at,
        "audited_at": order.audited_at,
        "audited_by": order.audited_by,
        "item_count": len(order.items),
        "items": [
            {
                "id": item.id,
                "sku_id": item.sku_id,
                "sku_name": item.sku_name,
                "spec": item.spec,
                "qty": item.qty,
                "unit": item.unit,
                "ratio": item.ratio,
                "base_qty": item.base_qty,
                "unit_price": item.unit_price,
                "amount": item.amount,
                "returned_base_qty": item.returned_base_qty,
            }
            for item in order.items
        ],
    }


def _return_payload(row: Any) -> dict:
    return {
        "id": row.id,
        "return_no": row.return_no,
        "purchase_order_id": row.purchase_order_id,
        "purchase_order_no": row.purchase_order_no,
        "supplier_id": row.supplier_id,
        "supplier_name": row.supplier_name,
        "warehouse_id": row.warehouse_id,
        "return_date": row.return_date,
        "status": row.status,
        "status_text": _status_text(row.status),
        "total_amount": row.total_amount,
        "remark": row.remark,
        "created_by": row.created_by,
        "created_at": row.created_at,
        "audited_at": row.audited_at,
        "audited_by": row.audited_by,
        "item_count": len(row.items),
        "items": [
            {
                "id": item.id,
                "purchase_order_item_id": item.purchase_order_item_id,
                "sku_id": item.sku_id,
                "sku_name": item.sku_name,
                "spec": item.spec,
                "qty": item.qty,
                "unit": item.unit,
                "ratio": item.ratio,
                "base_qty": item.base_qty,
                "unit_price": item.unit_price,
                "amount": item.amount,
            }
            for item in row.items
        ],
    }


# -------------------------------------------------------------------- tools


@tool_def(
    "list_purchase_orders",
    "分页查询采购单，可按单号/供应商关键词、供应商、审核状态和业务日期区间筛选；"
    "返回 id/order_no/supplier_id/supplier_name/order_date/status/total_amount。",
    required_perm="purchase:order:list",
    kind="read",
    args_schema=ListPurchaseOrdersIn,
)
async def list_purchase_orders(
    db: AsyncSession,
    keyword: str | None = None,
    supplier_id: int | None = None,
    status: Literal[0, 1] | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    page: int = 1,
    page_size: int = 20,
) -> str:
    rows, total = await purchase_svc.list_orders(
        db,
        keyword=keyword,
        supplier_id=supplier_id,
        status=status,
        start_date=start_date,
        end_date=end_date,
        offset=offset_for_page(page, page_size),
        limit=page_size,
    )
    data = [
        {
            "id": row.id,
            "order_no": row.order_no,
            "supplier_id": row.supplier_id,
            "supplier_name": row.supplier_name,
            "order_date": row.order_date,
            "status": row.status,
            "status_text": _status_text(row.status),
            "total_amount": row.total_amount,
        }
        for row in rows
    ]
    return to_json({"total": total, "page": page, "page_size": page_size, "rows": data})


@tool_def(
    "get_purchase_order",
    "按 order_id 查询采购单详情，返回表头字段与全部明细行（含规格、采购单位换算、单价、金额、已退数量）。",
    required_perm="purchase:order:list",
    kind="read",
    args_schema=PurchaseOrderIdIn,
)
async def get_purchase_order(db: AsyncSession, order_id: int) -> str:
    return to_json(_order_payload(await purchase_svc.get_order(db, order_id)))


@tool_def(
    "create_purchase_order",
    "新建采购单草稿（审核前不影响库存）。必填 supplier_id、order_date（YYYY-MM-DD）、"
    "items（每行 sku_id、qty、unit_price，至少 1 行）；可选 remark。仓库由系统默认仓库决定。",
    required_perm="purchase:order:add",
    kind="write",
    args_schema=PurchaseOrderIn,
    needs_actor=True,
    summarizer=_summary_order_create,
)
async def create_purchase_order(
    db: AsyncSession,
    supplier_id: int,
    order_date: date,
    items: list[PurchaseOrderItemIn],
    remark: str | None = None,
    actor_id: int | None = None,
) -> str:
    order = await purchase_svc.create_order(
        db,
        PurchaseOrderIn(
            supplier_id=supplier_id,
            order_date=order_date,
            remark=remark,
            items=items,
        ),
        _actor(actor_id),
    )
    return to_json(_order_payload(order))


@tool_def(
    "update_purchase_order",
    "修改采购单草稿（全量覆盖：items 会替换原明细，未传的 remark 会被清空）。"
    "需 order_id 和完整采购单字段；已审核的单据会被拒绝。",
    required_perm="purchase:order:edit",
    kind="write",
    args_schema=UpdatePurchaseOrderIn,
    summarizer=_summary_order_update,
)
async def update_purchase_order(
    db: AsyncSession,
    order_id: int,
    supplier_id: int,
    order_date: date,
    items: list[PurchaseOrderItemIn],
    remark: str | None = None,
) -> str:
    order = await purchase_svc.update_order(
        db,
        order_id,
        PurchaseOrderIn(
            supplier_id=supplier_id,
            order_date=order_date,
            remark=remark,
            items=items,
        ),
    )
    return to_json(_order_payload(order))


@tool_def(
    "delete_purchase_order",
    "删除采购单，仅草稿可删除；已审核的单据会被拒绝且库存不变。",
    required_perm="purchase:order:edit",
    kind="write",
    args_schema=PurchaseOrderIdIn,
    summarizer=_summary_order_delete,
)
async def delete_purchase_order(db: AsyncSession, order_id: int) -> str:
    await purchase_svc.delete_order(db, order_id)
    return to_json({"deleted": True, "id": order_id})


@tool_def(
    "audit_purchase_order",
    "审核采购单：单据状态变为已审核，并在同一事务内按明细增加库存、写入库存流水；"
    "已处理过的单据会被拒绝。",
    required_perm="purchase:order:audit",
    kind="write",
    args_schema=PurchaseOrderIdIn,
    needs_actor=True,
    summarizer=_summary_order_audit,
)
async def audit_purchase_order(
    db: AsyncSession, order_id: int, actor_id: int | None = None
) -> str:
    order = await purchase_svc.audit_order(db, order_id, _actor(actor_id))
    return to_json(
        {
            "id": order.id,
            "order_no": order.order_no,
            "status": order.status,
            "status_text": _status_text(order.status),
            "supplier_name": order.supplier_name,
            "total_amount": order.total_amount,
            "audited_by": order.audited_by,
            "audited_at": order.audited_at,
            "stock_effect": "审核后已增加库存",
        }
    )


@tool_def(
    "list_purchase_returnable_items",
    "查询指定采购单（必须已审核）的可退明细：每行返回 purchase_order_item_id、"
    "商品名/规格、原单价、已订/已退/剩余可退的基本单位数量。创建采购退货前先用它取明细 ID。",
    required_perm=None,
    any_of_perms=["purchase:order:list", "purchase:return:add"],
    kind="read",
    args_schema=PurchaseOrderIdIn,
)
async def list_purchase_returnable_items(db: AsyncSession, order_id: int) -> str:
    rows = await purchase_svc.list_returnable(db, order_id)
    data = [
        {
            "purchase_order_item_id": row.purchase_order_item_id,
            "sku_id": row.sku_id,
            "sku_name": row.sku_name,
            "spec": row.spec,
            "unit": row.unit,
            "ratio": row.ratio,
            "unit_price": row.unit_price,
            "ordered_base_qty": row.ordered_base_qty,
            "returned_base_qty": row.returned_base_qty,
            "remaining_base_qty": row.remaining_base_qty,
        }
        for row in rows
    ]
    return to_json(
        {"total": len(data), "page": 1, "page_size": len(data), "rows": data}
    )


@tool_def(
    "list_purchase_returns",
    "分页查询采购退货单，可按单号/供应商关键词、供应商、审核状态和业务日期区间筛选；"
    "返回 id/return_no/purchase_order_no/supplier_name/return_date/status/total_amount。",
    required_perm="purchase:return:list",
    kind="read",
    args_schema=ListPurchaseReturnsIn,
)
async def list_purchase_returns(
    db: AsyncSession,
    keyword: str | None = None,
    supplier_id: int | None = None,
    status: Literal[0, 1] | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    page: int = 1,
    page_size: int = 20,
) -> str:
    rows, total = await purchase_svc.list_returns(
        db,
        keyword=keyword,
        supplier_id=supplier_id,
        status=status,
        start_date=start_date,
        end_date=end_date,
        offset=offset_for_page(page, page_size),
        limit=page_size,
    )
    data = [
        {
            "id": row.id,
            "return_no": row.return_no,
            "purchase_order_id": row.purchase_order_id,
            "purchase_order_no": row.purchase_order_no,
            "supplier_id": row.supplier_id,
            "supplier_name": row.supplier_name,
            "return_date": row.return_date,
            "status": row.status,
            "status_text": _status_text(row.status),
            "total_amount": row.total_amount,
        }
        for row in rows
    ]
    return to_json({"total": total, "page": page, "page_size": page_size, "rows": data})


@tool_def(
    "get_purchase_return",
    "按 return_id 查询采购退货单详情，返回表头字段、原采购单号和全部退货明细行。",
    required_perm="purchase:return:list",
    kind="read",
    args_schema=PurchaseReturnIdIn,
)
async def get_purchase_return(db: AsyncSession, return_id: int) -> str:
    return to_json(_return_payload(await purchase_svc.get_return(db, return_id)))


@tool_def(
    "create_purchase_return",
    "新建采购退货单草稿（审核后才扣减库存）。必填 purchase_order_id（已审核原单）、"
    "return_date（YYYY-MM-DD）、items（每行 purchase_order_item_id、qty，可选 unit_price，"
    "至少 1 行）；数量不能超过剩余可退数量，可选 remark。",
    required_perm="purchase:return:add",
    kind="write",
    args_schema=PurchaseReturnIn,
    needs_actor=True,
    summarizer=_summary_return_create,
)
async def create_purchase_return(
    db: AsyncSession,
    purchase_order_id: int,
    return_date: date,
    items: list[PurchaseReturnItemIn],
    remark: str | None = None,
    actor_id: int | None = None,
) -> str:
    row = await purchase_svc.create_return(
        db,
        PurchaseReturnIn(
            purchase_order_id=purchase_order_id,
            return_date=return_date,
            remark=remark,
            items=items,
        ),
        _actor(actor_id),
    )
    return to_json(_return_payload(row))


@tool_def(
    "update_purchase_return",
    "修改采购退货单草稿（全量覆盖：items 会替换原明细）。需 return_id 和完整退货单字段；"
    "已审核的单据会被拒绝。",
    required_perm="purchase:return:edit",
    kind="write",
    args_schema=UpdatePurchaseReturnIn,
    summarizer=_summary_return_update,
)
async def update_purchase_return(
    db: AsyncSession,
    return_id: int,
    purchase_order_id: int,
    return_date: date,
    items: list[PurchaseReturnItemIn],
    remark: str | None = None,
) -> str:
    row = await purchase_svc.update_return(
        db,
        return_id,
        PurchaseReturnIn(
            purchase_order_id=purchase_order_id,
            return_date=return_date,
            remark=remark,
            items=items,
        ),
    )
    return to_json(_return_payload(row))


@tool_def(
    "delete_purchase_return",
    "删除采购退货单，仅草稿可删除；已审核的单据会被拒绝且库存不变。",
    required_perm="purchase:return:edit",
    kind="write",
    args_schema=PurchaseReturnIdIn,
    summarizer=_summary_return_delete,
)
async def delete_purchase_return(db: AsyncSession, return_id: int) -> str:
    await purchase_svc.delete_return(db, return_id)
    return to_json({"deleted": True, "id": return_id})


@tool_def(
    "audit_purchase_return",
    "审核采购退货单：单据状态变为已审核，并在同一事务内扣减库存、写入库存流水，"
    "同时累计原采购行的已退数量；超过可退数量或库存不足会被拒绝并回滚。",
    required_perm="purchase:return:audit",
    kind="write",
    args_schema=PurchaseReturnIdIn,
    needs_actor=True,
    summarizer=_summary_return_audit,
)
async def audit_purchase_return(
    db: AsyncSession, return_id: int, actor_id: int | None = None
) -> str:
    row = await purchase_svc.audit_return(db, return_id, _actor(actor_id))
    return to_json(
        {
            "id": row.id,
            "return_no": row.return_no,
            "purchase_order_id": row.purchase_order_id,
            "purchase_order_no": row.purchase_order_no,
            "status": row.status,
            "status_text": _status_text(row.status),
            "supplier_name": row.supplier_name,
            "total_amount": row.total_amount,
            "audited_by": row.audited_by,
            "audited_at": row.audited_at,
            "stock_effect": "审核后已扣减库存",
        }
    )
