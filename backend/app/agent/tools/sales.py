"""Sales order / sales return tools for the chatbot agent (design §6.3).

Every tool forwards to the **existing** :mod:`app.services.sales`: customer
snapshots (walk-in names included), discount / payable / paid resolution,
base-unit-only lines, draft-only edit/delete, audit-time stock deduction and the
return-quantity cap all stay in the service (design §5.3). The wrappers only

* rebuild the shared ``SalesOrderIn`` / ``SalesReturnIn`` schemas from the flat
  arguments the LLM supplies,
* map ``page`` / ``page_size`` to the service's ``offset`` / ``limit``, and
* return a compact JSON ``str`` for the model to read back.

The four operator-recording tools (``create_*`` / ``audit_*``) declare
``needs_actor=True``: the acting user is injected by
:func:`app.agent.tools.base.run_tool` and can never come from the model's
arguments (design §4.1). ``list_sales_returnable_items`` is guarded by
``any_of_perms`` because either "see sales orders" or "create a return" is
enough to open the return form.

Summaries (design §7) are rendered from the *raw* args plus best-effort name
lookups; every DB lookup is wrapped so a preview can never block or crash the
confirm card. Amounts shown for a to-be-created document are the preview sum of
its lines and are labelled as such — the service stays the single authority.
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
from app.models import Customer, Product, SalesOrder, SalesOrderItem, SalesReturn, Sku
from app.schemas.sales import (
    PayMethod,
    SalesOrderIn,
    SalesOrderItemIn,
    SalesReturnIn,
    SalesReturnItemIn,
)
from app.services import sales as sales_svc

_STATUS_TEXT = {0: "草稿", 1: "已审核"}

# The confirm card shows at most this many document lines (design §7).
_PREVIEW_LIMIT = 10

# A walk-in sale stores no ``customer_name``; the card must still say so.
_WALK_IN = "散客（未登记）"


def _status_text(value: Any) -> str:
    return _STATUS_TEXT.get(value, "未知")


def _actor(actor_id: int | None) -> int:
    """Return the injected operator id, refusing to write an unattributed row."""
    if actor_id is None:
        raise BizError("缺少操作人，无法执行该操作")
    return actor_id


# ------------------------------------------------------------------ schemas


class ListSalesOrdersIn(PageIn):
    keyword: str | None = None
    customer_id: int | None = Field(default=None, ge=1)
    status: Literal[0, 1] | None = None
    start_date: date | None = None
    end_date: date | None = None


class ListSalesReturnsIn(PageIn):
    keyword: str | None = None
    customer_id: int | None = Field(default=None, ge=1)
    status: Literal[0, 1] | None = None
    start_date: date | None = None
    end_date: date | None = None


class SalesOrderIdIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: int = Field(ge=1)


class UpdateSalesOrderIn(SalesOrderIn):
    order_id: int = Field(ge=1)


class SalesReturnIdIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    return_id: int = Field(ge=1)


class UpdateSalesReturnIn(SalesReturnIn):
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


def _money_extras(args: dict) -> list[str]:
    """Discount / paid amount exactly as supplied; the service recomputes both."""
    parts: list[str] = []
    discount = _decimal(args.get("discount_amount"))
    if discount is not None and discount != 0:
        parts.append(f"折扣 {_money(discount)}")
    paid = _decimal(args.get("paid_amount"))
    if paid is not None:
        parts.append(f"实收 {_money(paid)}")
    return parts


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
    """``sales_order_item_id -> (商品名, 规格, 原单价)`` for return previews."""
    ids = sorted({iid for iid in item_ids if isinstance(iid, int)})
    if session_factory is None or not ids:
        return {}
    try:
        async with session_factory() as db:
            rows = (
                await db.execute(
                    select(
                        SalesOrderItem.id,
                        SalesOrderItem.sku_name,
                        SalesOrderItem.spec,
                        SalesOrderItem.unit_price,
                    ).where(SalesOrderItem.id.in_(ids))
                )
            ).all()
    except Exception:  # noqa: BLE001 — a preview must never break the gate
        return {}
    return {iid: (name, spec, price) for iid, name, spec, price in rows}


async def _order_info(
    session_factory: SessionFactory | None, order_id: Any
) -> tuple[str, str | None, Decimal, Decimal, Decimal, int] | None:
    """``(销售单号, 客户名, 合计, 应收, 实收, 状态)``; ``None`` when unreadable."""
    if session_factory is None or not isinstance(order_id, int):
        return None
    try:
        async with session_factory() as db:
            row = (
                await db.execute(
                    select(
                        SalesOrder.order_no,
                        SalesOrder.customer_name,
                        SalesOrder.total_amount,
                        SalesOrder.payable_amount,
                        SalesOrder.paid_amount,
                        SalesOrder.status,
                    ).where(SalesOrder.id == order_id)
                )
            ).first()
    except Exception:  # noqa: BLE001 — a preview must never break the gate
        return None
    if row is None:
        return None
    order_no, customer_name, total, payable, paid, status = row
    return order_no, customer_name, total, payable, paid, status


async def _return_info(
    session_factory: SessionFactory | None, return_id: Any
) -> tuple[str, str, str | None, Decimal, Decimal, int] | None:
    """``(退货单号, 原销售单号, 客户名, 合计, 退款, 状态)``; never raises."""
    if session_factory is None or not isinstance(return_id, int):
        return None
    try:
        async with session_factory() as db:
            row = (
                await db.execute(
                    select(
                        SalesReturn.return_no,
                        SalesOrder.order_no,
                        SalesReturn.customer_name,
                        SalesReturn.total_amount,
                        SalesReturn.refund_amount,
                        SalesReturn.status,
                    )
                    .join(SalesOrder, SalesOrder.id == SalesReturn.sales_order_id)
                    .where(SalesReturn.id == return_id)
                )
            ).first()
    except Exception:  # noqa: BLE001 — a preview must never break the gate
        return None
    if row is None:
        return None
    return_no, order_no, customer_name, total, refund, status = row
    return return_no, order_no, customer_name, total, refund, status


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
        item_id = line.get("sales_order_item_id")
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


def _customer_text(name: str | None, raw_id: Any) -> str:
    if name:
        return name
    if raw_id is not None:
        return f"id={raw_id}"
    return _WALK_IN


async def _pending_customer(args: dict, session_factory: SessionFactory) -> str:
    """The customer the document is *about to* carry (args win, design §7)."""
    customer_id = args.get("customer_id")
    if customer_id is not None:
        return _customer_text(
            await lookup_name(session_factory, Customer, customer_id), customer_id
        )
    walk_in_name = args.get("customer_name")
    return f"散客（{walk_in_name}）" if walk_in_name else _WALK_IN


def _stored_customer(name: str | None) -> str:
    return name or _WALK_IN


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
        customer = await _pending_customer(args, session_factory)
        texts, total, count = _order_lines(args, labels)
        parts = [
            f"客户：{customer}",
            f"业务日期：{_date_text(args.get('sales_date'))}",
            _line_total(texts, total, count),
            *_money_extras(args),
        ]
        head = f"新增销售单（{'，'.join(parts)}）"
        detail = _preview(texts)
        return f"{head}：{detail}" if detail else head
    except Exception:  # noqa: BLE001 — a preview must never break the gate
        return "新增销售单（请核对客户、业务日期与明细）"


async def _summary_order_update(args: dict, session_factory: SessionFactory) -> str | None:
    try:
        labels = await _sku_labels(
            session_factory, [line.get("sku_id") for line in _lines(args)]
        )
        info = await _order_info(session_factory, args.get("order_id"))
        number = info[0] if info else f"id={args.get('order_id')}"
        # The card follows the args that are about to be written; the stored
        # customer is only kept as "(原 …)" or as a fallback when args are thin.
        pending = await _pending_customer(args, session_factory)
        stored = _stored_customer(info[1]) if info else None
        customer = _with_previous(pending, stored) or _WALK_IN
        texts, total, count = _order_lines(args, labels)
        parts = [
            f"原单号：{number}",
            f"客户：{customer}",
            f"业务日期：{_date_text(args.get('sales_date'))}",
            _line_total(texts, total, count),
            *_money_extras(args),
        ]
        head = f"修改销售单（{'，'.join(parts)}）"
        detail = _preview(texts)
        return f"{head}：{detail}" if detail else head
    except Exception:  # noqa: BLE001 — a preview must never break the gate
        return "修改销售单（请核对客户、业务日期与明细）"


async def _summary_order_delete(args: dict, session_factory: SessionFactory) -> str | None:
    try:
        info = await _order_info(session_factory, args.get("order_id"))
        if info is None:
            head = f"删除销售单 id={args.get('order_id')}"
        else:
            head = (
                f"删除销售单 {info[0]}（客户：{_stored_customer(info[1])}，"
                f"总金额 {_money(info[2])}）"
            )
        return f"{head}，仅草稿可删除，删除后不可恢复"
    except Exception:  # noqa: BLE001 — a preview must never break the gate
        return "删除销售单，仅草稿可删除，删除后不可恢复"


async def _summary_order_audit(args: dict, session_factory: SessionFactory) -> str | None:
    try:
        info = await _order_info(session_factory, args.get("order_id"))
        if info is None:
            head = f"审核销售单 id={args.get('order_id')}"
        else:
            head = (
                f"审核销售单 {info[0]}（客户：{_stored_customer(info[1])}，"
                f"应收 {_money(info[3])}，实收 {_money(info[4])}）"
            )
        return f"{head}，审核后扣减库存，不足会失败"
    except Exception:  # noqa: BLE001 — a preview must never break the gate
        return "审核销售单，审核后扣减库存，不足会失败"


async def _summary_return_create(args: dict, session_factory: SessionFactory) -> str | None:
    try:
        labels = await _order_item_labels(
            session_factory,
            [line.get("sales_order_item_id") for line in _lines(args)],
        )
        order = await _order_info(session_factory, args.get("sales_order_id"))
        if order is None:
            origin = f"id={args.get('sales_order_id')}"
            customer = "未指定"
        else:
            origin = order[0]
            customer = _stored_customer(order[1])
        texts, total, count = _return_lines(args, labels)
        parts = [
            f"原销售单：{origin}",
            f"客户：{customer}",
            f"退货日期：{_date_text(args.get('return_date'))}",
            _line_total(texts, total, count),
        ]
        refund = _decimal(args.get("refund_amount"))
        if refund is not None:
            parts.append(f"退款 {_money(refund)}")
        head = f"新增销售退货单（{'，'.join(parts)}）"
        detail = _preview(texts)
        return f"{head}：{detail}" if detail else head
    except Exception:  # noqa: BLE001 — a preview must never break the gate
        return "新增销售退货单（请核对原销售单、退货日期与明细）"


async def _summary_return_update(args: dict, session_factory: SessionFactory) -> str | None:
    try:
        labels = await _order_item_labels(
            session_factory,
            [line.get("sales_order_item_id") for line in _lines(args)],
        )
        info = await _return_info(session_factory, args.get("return_id"))
        number = info[0] if info else f"id={args.get('return_id')}"
        # ``sales_order_id`` may change on update, so resolve the pending
        # original order and keep the stored one only as "(原 …)"/fallback.
        target = await _order_info(session_factory, args.get("sales_order_id"))
        origin = _with_previous(
            target[0] if target else None, info[1] if info else None
        ) or f"id={args.get('sales_order_id')}"
        customer = _with_previous(
            _stored_customer(target[1]) if target else None,
            _stored_customer(info[2]) if info else None,
        ) or "未指定"
        texts, total, count = _return_lines(args, labels)
        parts = [
            f"原单号：{number}",
            f"原销售单：{origin}",
            f"客户：{customer}",
            f"退货日期：{_date_text(args.get('return_date'))}",
            _line_total(texts, total, count),
        ]
        refund = _decimal(args.get("refund_amount"))
        if refund is not None:
            parts.append(f"退款 {_money(refund)}")
        head = f"修改销售退货单（{'，'.join(parts)}）"
        detail = _preview(texts)
        return f"{head}：{detail}" if detail else head
    except Exception:  # noqa: BLE001 — a preview must never break the gate
        return "修改销售退货单（请核对退货日期与明细）"


async def _summary_return_delete(args: dict, session_factory: SessionFactory) -> str | None:
    try:
        info = await _return_info(session_factory, args.get("return_id"))
        if info is None:
            head = f"删除销售退货单 id={args.get('return_id')}"
        else:
            head = (
                f"删除销售退货单 {info[0]}（原销售单：{info[1]}，"
                f"客户：{_stored_customer(info[2])}，退款 {_money(info[4])}）"
            )
        return f"{head}，仅草稿可删除，删除后不可恢复"
    except Exception:  # noqa: BLE001 — a preview must never break the gate
        return "删除销售退货单，仅草稿可删除，删除后不可恢复"


async def _summary_return_audit(args: dict, session_factory: SessionFactory) -> str | None:
    try:
        info = await _return_info(session_factory, args.get("return_id"))
        if info is None:
            head = f"审核销售退货单 id={args.get('return_id')}"
        else:
            head = (
                f"审核销售退货单 {info[0]}（原销售单：{info[1]}，"
                f"客户：{_stored_customer(info[2])}，退款 {_money(info[4])}）"
            )
        return f"{head}，审核后增加库存"
    except Exception:  # noqa: BLE001 — a preview must never break the gate
        return "审核销售退货单，审核后增加库存"


# -------------------------------------------------------------------- payloads


def _order_payload(order: Any) -> dict:
    data = order.model_dump()
    data["status_text"] = _status_text(order.status)
    data["item_count"] = len(order.items)
    return data


def _return_payload(row: Any) -> dict:
    data = row.model_dump()
    data["status_text"] = _status_text(row.status)
    data["item_count"] = len(row.items)
    return data


# -------------------------------------------------------------------- tools


@tool_def(
    "list_sales_orders",
    "分页查询销售单，可按单号/客户关键词、客户、审核状态和业务日期区间筛选；"
    "返回 id/order_no/customer_id/customer_name/sales_date/status/total_amount。",
    required_perm="sales:order:list",
    kind="read",
    args_schema=ListSalesOrdersIn,
)
async def list_sales_orders(
    db: AsyncSession,
    keyword: str | None = None,
    customer_id: int | None = None,
    status: Literal[0, 1] | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    page: int = 1,
    page_size: int = 20,
) -> str:
    rows, total = await sales_svc.list_orders(
        db,
        keyword=keyword,
        customer_id=customer_id,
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
            "customer_id": row.customer_id,
            "customer_name": row.customer_name,
            "sales_date": row.sales_date,
            "status": row.status,
            "status_text": _status_text(row.status),
            "total_amount": row.total_amount,
            "payable_amount": row.payable_amount,
            "paid_amount": row.paid_amount,
        }
        for row in rows
    ]
    return to_json({"total": total, "page": page, "page_size": page_size, "rows": data})


@tool_def(
    "get_sales_order",
    "按 order_id 查询销售单详情，返回表头字段（含折扣、应收、实收、支付方式）"
    "与全部明细行（含规格、数量、单价、金额、已退数量）。",
    required_perm="sales:order:list",
    kind="read",
    args_schema=SalesOrderIdIn,
)
async def get_sales_order(db: AsyncSession, order_id: int) -> str:
    return to_json(_order_payload(await sales_svc.get_order(db, order_id)))


@tool_def(
    "create_sales_order",
    "新建销售单草稿（审核前不影响库存）。必填 sales_date（YYYY-MM-DD）、pay_method"
    "（cash/wechat/alipay/bank）、items（每行 sku_id、qty、unit_price，按基本单位，至少 1 行）；"
    "客户可传 customer_id 或散客 customer_name（可都不传），可选 discount_amount、"
    "paid_amount（缺省等于应收）、remark。仓库由系统默认仓库决定。",
    required_perm="sales:order:add",
    kind="write",
    args_schema=SalesOrderIn,
    needs_actor=True,
    summarizer=_summary_order_create,
)
async def create_sales_order(
    db: AsyncSession,
    sales_date: date,
    pay_method: PayMethod,
    items: list[SalesOrderItemIn],
    customer_id: int | None = None,
    customer_name: str | None = None,
    discount_amount: Decimal = Decimal("0"),
    paid_amount: Decimal | None = None,
    remark: str | None = None,
    actor_id: int | None = None,
) -> str:
    order = await sales_svc.create_order(
        db,
        SalesOrderIn(
            customer_id=customer_id,
            customer_name=customer_name,
            sales_date=sales_date,
            discount_amount=discount_amount,
            paid_amount=paid_amount,
            pay_method=pay_method,
            remark=remark,
            items=items,
        ),
        _actor(actor_id),
    )
    return to_json(_order_payload(order))


@tool_def(
    "update_sales_order",
    "修改销售单草稿（全量覆盖：items 会替换原明细，未传的可选字段会恢复默认/清空）。"
    "需 order_id 和完整销售单字段；已审核的单据会被拒绝。",
    required_perm="sales:order:edit",
    kind="write",
    args_schema=UpdateSalesOrderIn,
    summarizer=_summary_order_update,
)
async def update_sales_order(
    db: AsyncSession,
    order_id: int,
    sales_date: date,
    pay_method: PayMethod,
    items: list[SalesOrderItemIn],
    customer_id: int | None = None,
    customer_name: str | None = None,
    discount_amount: Decimal = Decimal("0"),
    paid_amount: Decimal | None = None,
    remark: str | None = None,
) -> str:
    order = await sales_svc.update_order(
        db,
        order_id,
        SalesOrderIn(
            customer_id=customer_id,
            customer_name=customer_name,
            sales_date=sales_date,
            discount_amount=discount_amount,
            paid_amount=paid_amount,
            pay_method=pay_method,
            remark=remark,
            items=items,
        ),
    )
    return to_json(_order_payload(order))


@tool_def(
    "delete_sales_order",
    "删除销售单，仅草稿可删除；已审核的单据会被拒绝且库存不变。",
    required_perm="sales:order:edit",
    kind="write",
    args_schema=SalesOrderIdIn,
    summarizer=_summary_order_delete,
)
async def delete_sales_order(db: AsyncSession, order_id: int) -> str:
    await sales_svc.delete_order(db, order_id)
    return to_json({"deleted": True, "id": order_id})


@tool_def(
    "audit_sales_order",
    "审核销售单：单据状态变为已审核，并在同一事务内按明细扣减库存、写入库存流水；"
    "已处理过的单据或库存不足会被拒绝并回滚。",
    required_perm="sales:order:audit",
    kind="write",
    args_schema=SalesOrderIdIn,
    needs_actor=True,
    summarizer=_summary_order_audit,
)
async def audit_sales_order(
    db: AsyncSession, order_id: int, actor_id: int | None = None
) -> str:
    order = await sales_svc.audit_order(db, order_id, _actor(actor_id))
    return to_json(
        {
            "id": order.id,
            "order_no": order.order_no,
            "status": order.status,
            "status_text": _status_text(order.status),
            "customer_id": order.customer_id,
            "customer_name": order.customer_name,
            "total_amount": order.total_amount,
            "payable_amount": order.payable_amount,
            "paid_amount": order.paid_amount,
            "audited_by": order.audited_by,
            "audited_at": order.audited_at,
            "stock_effect": "审核后已扣减库存",
        }
    )


@tool_def(
    "list_sales_returnable_items",
    "查询指定销售单（必须已审核）的可退明细：每行返回 sales_order_item_id、"
    "商品名/规格、原单价、已售/已退/剩余可退数量（基本单位）。创建销售退货前先用它取明细 ID。",
    required_perm=None,
    any_of_perms=["sales:order:list", "sales:return:add"],
    kind="read",
    args_schema=SalesOrderIdIn,
)
async def list_sales_returnable_items(db: AsyncSession, order_id: int) -> str:
    rows = await sales_svc.list_returnable(db, order_id)
    data = [row.model_dump() for row in rows]
    return to_json(
        {"total": len(data), "page": 1, "page_size": len(data), "rows": data}
    )


@tool_def(
    "list_sales_returns",
    "分页查询销售退货单，可按单号/客户关键词、客户、审核状态和退货日期区间筛选；"
    "返回 id/return_no/sales_order_no/customer_name/return_date/status/total_amount。",
    required_perm="sales:return:list",
    kind="read",
    args_schema=ListSalesReturnsIn,
)
async def list_sales_returns(
    db: AsyncSession,
    keyword: str | None = None,
    customer_id: int | None = None,
    status: Literal[0, 1] | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    page: int = 1,
    page_size: int = 20,
) -> str:
    rows, total = await sales_svc.list_returns(
        db,
        keyword=keyword,
        customer_id=customer_id,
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
            "sales_order_id": row.sales_order_id,
            "sales_order_no": row.sales_order_no,
            "customer_id": row.customer_id,
            "customer_name": row.customer_name,
            "return_date": row.return_date,
            "status": row.status,
            "status_text": _status_text(row.status),
            "total_amount": row.total_amount,
            "refund_amount": row.refund_amount,
        }
        for row in rows
    ]
    return to_json({"total": total, "page": page, "page_size": page_size, "rows": data})


@tool_def(
    "get_sales_return",
    "按 return_id 查询销售退货单详情，返回表头字段、原销售单号和全部退货明细行。",
    required_perm="sales:return:list",
    kind="read",
    args_schema=SalesReturnIdIn,
)
async def get_sales_return(db: AsyncSession, return_id: int) -> str:
    return to_json(_return_payload(await sales_svc.get_return(db, return_id)))


@tool_def(
    "create_sales_return",
    "新建销售退货单草稿（审核后才增加库存）。必填 sales_order_id（已审核原单）、"
    "return_date（YYYY-MM-DD）、items（每行 sales_order_item_id、qty，可选 unit_price，"
    "至少 1 行）；数量不能超过剩余可退数量，可选 refund_amount、remark。",
    required_perm="sales:return:add",
    kind="write",
    args_schema=SalesReturnIn,
    needs_actor=True,
    summarizer=_summary_return_create,
)
async def create_sales_return(
    db: AsyncSession,
    sales_order_id: int,
    return_date: date,
    items: list[SalesReturnItemIn],
    refund_amount: Decimal | None = None,
    remark: str | None = None,
    actor_id: int | None = None,
) -> str:
    row = await sales_svc.create_return(
        db,
        SalesReturnIn(
            sales_order_id=sales_order_id,
            return_date=return_date,
            refund_amount=refund_amount,
            remark=remark,
            items=items,
        ),
        _actor(actor_id),
    )
    return to_json(_return_payload(row))


@tool_def(
    "update_sales_return",
    "修改销售退货单草稿（全量覆盖：items 会替换原明细）。需 return_id 和完整退货单字段；"
    "已审核的单据会被拒绝。",
    required_perm="sales:return:edit",
    kind="write",
    args_schema=UpdateSalesReturnIn,
    summarizer=_summary_return_update,
)
async def update_sales_return(
    db: AsyncSession,
    return_id: int,
    sales_order_id: int,
    return_date: date,
    items: list[SalesReturnItemIn],
    refund_amount: Decimal | None = None,
    remark: str | None = None,
) -> str:
    row = await sales_svc.update_return(
        db,
        return_id,
        SalesReturnIn(
            sales_order_id=sales_order_id,
            return_date=return_date,
            refund_amount=refund_amount,
            remark=remark,
            items=items,
        ),
    )
    return to_json(_return_payload(row))


@tool_def(
    "delete_sales_return",
    "删除销售退货单，仅草稿可删除；已审核的单据会被拒绝且库存不变。",
    required_perm="sales:return:edit",
    kind="write",
    args_schema=SalesReturnIdIn,
    summarizer=_summary_return_delete,
)
async def delete_sales_return(db: AsyncSession, return_id: int) -> str:
    await sales_svc.delete_return(db, return_id)
    return to_json({"deleted": True, "id": return_id})


@tool_def(
    "audit_sales_return",
    "审核销售退货单：单据状态变为已审核，并在同一事务内按明细增加库存、写入库存流水，"
    "同时累计原销售行的已退数量；超过可退数量会被拒绝并回滚。",
    required_perm="sales:return:audit",
    kind="write",
    args_schema=SalesReturnIdIn,
    needs_actor=True,
    summarizer=_summary_return_audit,
)
async def audit_sales_return(
    db: AsyncSession, return_id: int, actor_id: int | None = None
) -> str:
    row = await sales_svc.audit_return(db, return_id, _actor(actor_id))
    return to_json(
        {
            "id": row.id,
            "return_no": row.return_no,
            "sales_order_id": row.sales_order_id,
            "sales_order_no": row.sales_order_no,
            "status": row.status,
            "status_text": _status_text(row.status),
            "customer_id": row.customer_id,
            "customer_name": row.customer_name,
            "total_amount": row.total_amount,
            "refund_amount": row.refund_amount,
            "audited_by": row.audited_by,
            "audited_at": row.audited_at,
            "stock_effect": "审核后已增加库存",
        }
    )
