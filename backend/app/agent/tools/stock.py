"""Stock, stock-log and stock-check tools for the chatbot agent (design §6.4).

Every tool forwards to the **existing** :mod:`app.services.stock_check`: the
instant-stock query, the log filters, the draft-only edit/delete rules and the
audit-time "adjust by difference" transaction all stay in the service (design
§5.3). The wrappers only

* rebuild the shared ``StockCheckIn`` schema from the flat arguments the LLM
  supplies,
* map ``page`` / ``page_size`` to the service's ``offset`` / ``limit``, and
* return a compact JSON ``str`` for the model to read back.

``create_stock_check`` / ``audit_stock_check`` declare ``needs_actor=True``: the
acting user is injected by :func:`app.agent.tools.base.run_tool` and can never
come from the model's arguments (design §4.1).

``update_stock_check`` deliberately keeps the service's "update the submitted
``sku_id`` lines in place" semantics — it must never become a full replacement
of the item list (design §6.4).

Summaries (design §7) are rendered from the *raw* args plus best-effort reads of
the stored check; every DB lookup is wrapped so a preview can never block or
crash the confirm card.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.tools.base import tool_def
from app.agent.tools.catalog import PageIn, SessionFactory
from app.agent.tools.common import offset_for_page, to_json
from app.core.errors import BizError
from app.schemas.stock_check import StockCheckIn
from app.services import stock_check as stock_svc

_STATUS_TEXT = {0: "草稿", 1: "已审核"}
_CHECK_TYPE_TEXT = {0: "日常盘点", 1: "期初盘点"}


def _status_text(value: Any) -> str:
    return _STATUS_TEXT.get(value, "未知")


def _check_type_text(value: Any) -> str:
    return _CHECK_TYPE_TEXT.get(value, "未知")


def _actor(actor_id: int | None) -> int:
    """Return the injected operator id, refusing to write an unattributed row."""
    if actor_id is None:
        raise BizError("缺少操作人，无法执行该操作")
    return actor_id


def _item_count(args: dict) -> int:
    raw = args.get("items")
    return len(raw) if isinstance(raw, list) else 0


def _scope_text(scope: Any) -> str | None:
    """Describe a ``StockCheckScopeIn`` for the card; ``None`` when absent."""
    if not isinstance(scope, dict):
        return None
    parts: list[str] = []
    if scope.get("category_id") is not None:
        parts.append(f"分类 id={scope.get('category_id')}")
    keyword = scope.get("keyword")
    if isinstance(keyword, str) and keyword.strip():
        parts.append(f"关键词 {keyword.strip()}")
    if scope.get("only_below_lower"):
        parts.append("仅低于库存下限")
    return "、".join(parts) if parts else "全部启用规格"


# ------------------------------------------------------------------ schemas


class ListStockIn(PageIn):
    keyword: str | None = None
    category_id: int | None = Field(default=None, ge=1)
    below_lower: bool = False


class ListStockLogsIn(PageIn):
    sku_id: int | None = Field(default=None, ge=1)
    biz_type: str | None = Field(default=None, max_length=16)
    biz_no: str | None = Field(default=None, max_length=32)
    start_date: date | None = None
    end_date: date | None = None


class ListStockChecksIn(PageIn):
    keyword: str | None = None
    status: Literal[0, 1] | None = None
    check_type: Literal[0, 1] | None = None
    start_date: date | None = None
    end_date: date | None = None


class StockCheckIdIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    check_id: int = Field(ge=1)


class UpdateStockCheckIn(StockCheckIn):
    check_id: int = Field(ge=1)


# --------------------------------------------------------------- summarizers


async def _stored_check(
    session_factory: SessionFactory | None, check_id: Any
) -> Any | None:
    """Read the stored check for a card; ``None`` when it cannot be read."""
    if session_factory is None or not isinstance(check_id, int):
        return None
    try:
        async with session_factory() as db:
            return await stock_svc.get_check(db, check_id)
    except Exception:  # noqa: BLE001 — a preview must never break the gate
        return None


def _date_text(args: dict, stored: Any | None) -> str:
    pending = args.get("check_date")
    shown = "未指定" if pending in (None, "") else str(pending)
    if stored is not None and pending not in (None, "") and str(stored.check_date) != shown:
        return f"{shown}（原 {stored.check_date}）"
    return shown


def _type_text(args: dict, stored: Any | None) -> str:
    pending = args.get("check_type", 0)
    shown = _check_type_text(pending)
    if stored is not None and stored.check_type != pending:
        return f"{shown}（原 {_check_type_text(stored.check_type)}）"
    return shown


def _scope_or_count(args: dict) -> str:
    scope = _scope_text(args.get("scope"))
    if scope is not None:
        return f"范围：{scope}"
    return f"提交明细 {_item_count(args)} 行"


async def _summary_check_create(args: dict, session_factory: SessionFactory) -> str | None:
    try:
        parts = [
            f"类型：{_type_text(args, None)}",
            f"盘点日期：{_date_text(args, None)}",
            _scope_or_count(args),
        ]
        return f"新增盘点单（{'，'.join(parts)}）"
    except Exception:  # noqa: BLE001 — a preview must never break the gate
        return "新增盘点单（请核对盘点类型、日期与明细）"


async def _summary_check_update(args: dict, session_factory: SessionFactory) -> str | None:
    try:
        stored = await _stored_check(session_factory, args.get("check_id"))
        number = stored.check_no if stored is not None else f"id={args.get('check_id')}"
        parts = [
            f"盘点单：{number}",
            f"类型：{_type_text(args, stored)}",
            f"盘点日期：{_date_text(args, stored)}",
            _scope_or_count(args),
        ]
        head = f"修改盘点单（{'，'.join(parts)}）"
        return f"{head}，按 sku_id 就地更新提交行的实盘数量，未提交的行保持原值"
    except Exception:  # noqa: BLE001 — a preview must never break the gate
        return "修改盘点单（按 sku_id 就地更新实盘数量，未提交的行保持原值）"


async def _summary_check_delete(args: dict, session_factory: SessionFactory) -> str | None:
    try:
        stored = await _stored_check(session_factory, args.get("check_id"))
        if stored is None:
            head = f"删除盘点单 id={args.get('check_id')}"
        else:
            head = (
                f"删除盘点单 {stored.check_no}"
                f"（{_check_type_text(stored.check_type)}，盘点日期 {stored.check_date}）"
            )
        return f"{head}，仅草稿可删除，删除后不可恢复"
    except Exception:  # noqa: BLE001 — a preview must never break the gate
        return "删除盘点单，仅草稿可删除，删除后不可恢复"


async def _summary_check_audit(args: dict, session_factory: SessionFactory) -> str | None:
    try:
        stored = await _stored_check(session_factory, args.get("check_id"))
        if stored is None:
            return f"审核盘点单 id={args.get('check_id')}，按差异调整库存"
        gains = sum(1 for item in stored.items if item.diff_qty > 0)
        losses = sum(1 for item in stored.items if item.diff_qty < 0)
        same = sum(1 for item in stored.items if item.diff_qty == 0)
        blanks = sum(1 for item in stored.items if item.actual_qty is None)
        head = (
            f"审核盘点单 {stored.check_no}"
            f"（{_check_type_text(stored.check_type)}，盘盈 {gains} 行、盘亏 {losses} 行、"
            f"无差异 {same} 行）"
        )
        if blanks:
            return f"{head}，按差异调整库存；另有 {blanks} 行未填实盘数量（审核将失败）"
        return f"{head}，按差异调整库存"
    except Exception:  # noqa: BLE001 — a preview must never break the gate
        return "审核盘点单，按差异调整库存"


# -------------------------------------------------------------------- payloads


def _check_payload(row: Any) -> dict:
    return {
        "id": row.id,
        "check_no": row.check_no,
        "warehouse_id": row.warehouse_id,
        "check_type": row.check_type,
        "check_type_text": _check_type_text(row.check_type),
        "check_date": row.check_date,
        "status": row.status,
        "status_text": _status_text(row.status),
        "remark": row.remark,
        "created_by": row.created_by,
        "created_at": row.created_at,
        "audited_at": row.audited_at,
        "audited_by": row.audited_by,
        "item_count": len(row.items),
        "items": [
            {
                "id": item.id,
                "sku_id": item.sku_id,
                "sku_name": item.sku_name,
                "spec": item.spec,
                "book_qty": item.book_qty,
                "actual_qty": item.actual_qty,
                "diff_qty": item.diff_qty,
            }
            for item in row.items
        ],
    }


# -------------------------------------------------------------------- tools


@tool_def(
    "list_stock",
    "分页查询即时库存（仅启用商品/规格，无库存行按 0 出现），可按关键词、分类筛选，"
    "below_lower=true 只看现存量低于库存下限的规格；返回 sku_id/商品名/编码/规格/单位/现存量/库存下限。",
    required_perm="stock:stock:list",
    kind="read",
    args_schema=ListStockIn,
)
async def list_stock(
    db: AsyncSession,
    keyword: str | None = None,
    category_id: int | None = None,
    below_lower: bool = False,
    page: int = 1,
    page_size: int = 20,
) -> str:
    rows, total = await stock_svc.list_stock(
        db,
        keyword=keyword,
        category_id=category_id,
        below_lower=below_lower,
        offset=offset_for_page(page, page_size),
        limit=page_size,
    )
    data = [
        {
            "sku_id": row.sku_id,
            "product_name": row.product_name,
            "sku_code": row.sku_code,
            "spec": row.spec,
            "unit": row.unit,
            "qty": row.qty,
            "stock_lower": row.stock_lower,
        }
        for row in rows
    ]
    return to_json({"total": total, "page": page, "page_size": page_size, "rows": data})


@tool_def(
    "list_stock_logs",
    "分页查询库存流水，可按 sku_id、业务类型（如 采购入库/销售出库/盘盈/盘亏/期初建账）、"
    "业务单号和业务日期区间筛选；返回每次变化的变动数量、变动前后存量与金额。",
    required_perm="stock:log:list",
    kind="read",
    args_schema=ListStockLogsIn,
)
async def list_stock_logs(
    db: AsyncSession,
    sku_id: int | None = None,
    biz_type: str | None = None,
    biz_no: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    page: int = 1,
    page_size: int = 20,
) -> str:
    rows, total = await stock_svc.list_logs(
        db,
        sku_id=sku_id,
        biz_type=biz_type,
        biz_no=biz_no,
        start_date=start_date,
        end_date=end_date,
        offset=offset_for_page(page, page_size),
        limit=page_size,
    )
    data = [
        {
            "id": row.id,
            "sku_id": row.sku_id,
            "product_name": row.product_name,
            "sku_code": row.sku_code,
            "spec": row.spec,
            "unit": row.unit,
            "biz_type": row.biz_type,
            "biz_no": row.biz_no,
            "biz_date": row.biz_date,
            "change_qty": row.change_qty,
            "before_qty": row.before_qty,
            "after_qty": row.after_qty,
            "amount": row.amount,
            "remark": row.remark,
        }
        for row in rows
    ]
    return to_json({"total": total, "page": page, "page_size": page_size, "rows": data})


@tool_def(
    "list_stock_checks",
    "分页查询盘点单，可按单号关键词、审核状态（0 草稿/1 已审核）、盘点类型"
    "（0 日常盘点/1 期初盘点）和盘点日期区间筛选；返回 id/check_no/盘点类型/日期/状态/明细行数。",
    required_perm="stock:check:list",
    kind="read",
    args_schema=ListStockChecksIn,
)
async def list_stock_checks(
    db: AsyncSession,
    keyword: str | None = None,
    status: Literal[0, 1] | None = None,
    check_type: Literal[0, 1] | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    page: int = 1,
    page_size: int = 20,
) -> str:
    rows, total = await stock_svc.list_checks(
        db,
        keyword=keyword,
        status=status,
        check_type=check_type,
        start_date=start_date,
        end_date=end_date,
        offset=offset_for_page(page, page_size),
        limit=page_size,
    )
    data = [
        {
            "id": row.id,
            "check_no": row.check_no,
            "check_type": row.check_type,
            "check_type_text": _check_type_text(row.check_type),
            "check_date": row.check_date,
            "status": row.status,
            "status_text": _status_text(row.status),
            "item_count": len(row.items),
            "remark": row.remark,
        }
        for row in rows
    ]
    return to_json({"total": total, "page": page, "page_size": page_size, "rows": data})


@tool_def(
    "get_stock_check",
    "按 check_id 查询盘点单详情，返回表头字段与全部明细行（账面数量、实盘数量、差异数量）。",
    required_perm="stock:check:list",
    kind="read",
    args_schema=StockCheckIdIn,
)
async def get_stock_check(db: AsyncSession, check_id: int) -> str:
    return to_json(_check_payload(await stock_svc.get_check(db, check_id)))


@tool_def(
    "create_stock_check",
    "新建盘点单草稿（审核前不影响库存）。必填 check_date（YYYY-MM-DD）；"
    "可给 scope（category_id/keyword/only_below_lower）按范围自动生成明细（账面取当前库存），"
    "或直接给 items（每行 sku_id、可选 actual_qty）。check_type=1 为期初建账。可选 remark。",
    required_perm="stock:check:add",
    kind="write",
    args_schema=StockCheckIn,
    needs_actor=True,
    summarizer=_summary_check_create,
)
async def create_stock_check(
    db: AsyncSession,
    check_date: date,
    check_type: int = 0,
    remark: str | None = None,
    items: list[Any] | None = None,
    scope: Any | None = None,
    actor_id: int | None = None,
) -> str:
    data = StockCheckIn(
        check_type=check_type,
        check_date=check_date,
        remark=remark,
        scope=scope,
        items=items or [],
    )
    return to_json(_check_payload(await stock_svc.create_check(db, data, _actor(actor_id))))


@tool_def(
    "update_stock_check",
    "修改盘点单草稿：按提交的 items 中每个 sku_id **就地更新**对应行的实盘数量并重算差异，"
    "未提交的行保持原值（不会整单替换明细）。需 check_id 和完整表头字段；已审核的单据会被拒绝。"
    "scope 仅在创建时生效。",
    required_perm="stock:check:edit",
    kind="write",
    args_schema=UpdateStockCheckIn,
    summarizer=_summary_check_update,
)
async def update_stock_check(
    db: AsyncSession,
    check_id: int,
    check_date: date,
    check_type: int = 0,
    remark: str | None = None,
    items: list[Any] | None = None,
    scope: Any | None = None,
) -> str:
    data = StockCheckIn(
        check_type=check_type,
        check_date=check_date,
        remark=remark,
        scope=scope,
        items=items or [],
    )
    return to_json(_check_payload(await stock_svc.update_check(db, check_id, data)))


@tool_def(
    "delete_stock_check",
    "删除盘点单，仅草稿可删除；已审核的单据会被拒绝且库存不变。",
    required_perm="stock:check:edit",
    kind="write",
    args_schema=StockCheckIdIn,
    summarizer=_summary_check_delete,
)
async def delete_stock_check(db: AsyncSession, check_id: int) -> str:
    await stock_svc.delete_check(db, check_id)
    return to_json({"deleted": True, "id": check_id})


@tool_def(
    "audit_stock_check",
    "审核盘点单：单据状态变为已审核，并在同一事务内按每行差异（实盘−账面）调整库存、"
    "写入盘盈/盘亏流水；未填实盘数量或已处理过的单据会被拒绝。",
    required_perm="stock:check:audit",
    kind="write",
    args_schema=StockCheckIdIn,
    needs_actor=True,
    summarizer=_summary_check_audit,
)
async def audit_stock_check(
    db: AsyncSession, check_id: int, actor_id: int | None = None
) -> str:
    row = await stock_svc.audit_check(db, check_id, _actor(actor_id))
    gains = sum(1 for item in row.items if item.diff_qty > 0)
    losses = sum(1 for item in row.items if item.diff_qty < 0)
    same = sum(1 for item in row.items if item.diff_qty == 0)
    return to_json(
        {
            "id": row.id,
            "check_no": row.check_no,
            "check_type": row.check_type,
            "check_type_text": _check_type_text(row.check_type),
            "status": row.status,
            "status_text": _status_text(row.status),
            "audited_by": row.audited_by,
            "audited_at": row.audited_at,
            "gain_count": gains,
            "loss_count": losses,
            "same_count": same,
            "stock_effect": "审核后已按差异调整库存",
        }
    )
