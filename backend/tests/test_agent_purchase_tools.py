"""Behaviour tests for the purchase / purchase-return agent tools (Task 3A).

Tools are driven through :func:`app.agent.tools.run_tool` (schema validation +
injected ``db``) exactly like the graph does, plus real graph interrupt/resume
runs with the real registry to prove a write only happens after ``approve``.
Amounts, unit conversion, stock changes and the return cap stay inside
:mod:`app.services.purchase` — these tests only prove the wrappers forward
arguments faithfully, inject the operator and return compact JSON.
"""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.graph import build_graph
from app.agent.state import PendingAction
from app.agent.tools import get_meta, run_tool
from app.core.errors import BizError
from app.models import (
    PurchaseOrder,
    PurchaseOrderItem,
    PurchaseReturn,
    Stock,
    StockLog,
)
from tests.conftest import TestSession
from tests.factories import (
    make_category,
    make_product,
    make_sku,
    make_supplier,
    make_user,
    make_warehouse,
)

BIZ_DATE = date(2026, 12, 11)


# --------------------------------------------------------------------- fakes


class _BrokenSessionFactory:
    """Session factory that blows up so summary lookups must degrade."""

    def __call__(self) -> Any:
        raise RuntimeError("db down")


class _ScriptedLLM:
    """Returns scripted AIMessages; the graph never hits a real model."""

    def __init__(self, script: list[AIMessage]) -> None:
        self.script = list(script)
        self.i = 0

    def bind_tools(self, tools):  # noqa: ANN001 — signature parity with ChatOpenAI
        return self

    async def ainvoke(self, messages, config=None):  # noqa: ANN001
        msg = self.script[self.i]
        self.i += 1
        return msg


def _tool_call(name: str, args: dict, cid: str = "tc-1") -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": args, "id": cid, "type": "tool_call"}],
    )


async def _allow_all(user_id: int, required_perm: str | None) -> bool:
    return True


def _graph(llm: _ScriptedLLM, authorize=None):  # noqa: ANN001
    return build_graph(
        checkpointer=InMemorySaver(),
        llm=llm,
        tools=(get_meta, run_tool),
        authorize=authorize or _allow_all,
        session_factory=TestSession,
    )


def _state(text: str) -> dict:
    return {
        "messages": [HumanMessage(content=text)],
        "pending_action": None,
        "iterations": 0,
    }


# ------------------------------------------------------------------ fixtures


async def _fixtures(db: AsyncSession) -> tuple[int, int, int]:
    """主仓库 id + 供应商 id + 「航空笼」按箱采购的规格 id（1 箱 = 6 个，单价 120）。"""
    warehouse = await make_warehouse(db)
    supplier = await make_supplier(db, "杭州宠物")
    category = await make_category(db)
    product = await make_product(db, code="P001", name="航空笼", category_id=category.id)
    box = await make_sku(
        db,
        product,
        code="S001",
        spec="60×45×50cm 灰色",
        purchase_unit="箱",
        purchase_ratio="6",
        purchase_price="120",
    )
    return warehouse.id, supplier.id, box.id


def _order_args(
    supplier_id: int, sku_id: int, *, qty: object = "2", price: object = "120"
) -> dict:
    return {
        "supplier_id": supplier_id,
        "order_date": BIZ_DATE.isoformat(),
        "items": [{"sku_id": sku_id, "qty": qty, "unit_price": price}],
    }


def _return_args(
    order_id: int, item_id: int, *, qty: object = "1", **over: object
) -> dict:
    args: dict[str, object] = {
        "purchase_order_id": order_id,
        "return_date": "2026-12-12",
        "items": [{"purchase_order_item_id": item_id, "qty": qty}],
    }
    args.update(over)
    return args


async def _stock_qty(db: AsyncSession, warehouse_id: int, sku_id: int) -> Decimal:
    row = (
        await db.execute(
            select(Stock).where(Stock.warehouse_id == warehouse_id, Stock.sku_id == sku_id)
        )
    ).scalar_one_or_none()
    return row.qty if row else Decimal("0")


async def _logs(db: AsyncSession, sku_id: int) -> list[StockLog]:
    return list(
        (await db.execute(select(StockLog).where(StockLog.sku_id == sku_id))).scalars()
    )


async def _audited_order(
    db: AsyncSession, actor_id: int, supplier_id: int, sku_id: int
) -> dict:
    """Create and audit an order through the tools, then read it back."""
    created = json.loads(
        await run_tool(
            "create_purchase_order",
            _order_args(supplier_id, sku_id),
            db,
            actor_id=actor_id,
        )
    )
    await run_tool("audit_purchase_order", {"order_id": created["id"]}, db, actor_id=actor_id)
    return json.loads(
        await run_tool("get_purchase_order", {"order_id": created["id"]}, db)
    )


# ------------------------------------------------------------ create/approve


async def test_create_purchase_order_waits_for_approval_then_writes_draft(
    db: AsyncSession,
) -> None:
    warehouse_id, supplier_id, sku_id = await _fixtures(db)
    buyer = await make_user(db, "buyer")
    buyer_id = buyer.id
    g = _graph(
        _ScriptedLLM(
            [
                _tool_call(
                    "create_purchase_order", _order_args(supplier_id, sku_id)
                ),
                AIMessage(content="已创建采购草稿，请确认后审核"),
            ]
        )
    )
    cfg = {"configurable": {"thread_id": "t-po-create", "user_id": buyer_id}}

    res = await g.ainvoke(_state("从杭州宠物采购 2 箱航空笼，每箱 120"), cfg)
    assert "__interrupt__" in res
    pending = PendingAction(**res["pending_action"])
    assert pending.tool_name == "create_purchase_order"
    assert pending.required_perm == "purchase:order:add"
    # 摘要必须可核验：供应商、业务日期、行数、总金额、SKU 名/规格/数量/单价
    assert "杭州宠物" in pending.summary
    assert "2026-12-11" in pending.summary
    assert "共 1 行明细" in pending.summary
    assert "总金额约 240.00（以服务端为准）" in pending.summary
    assert "航空笼（60×45×50cm 灰色）" in pending.summary
    assert "2×120.00" in pending.summary

    await db.rollback()
    assert (await db.execute(select(PurchaseOrder))).scalars().all() == []

    res2 = await g.ainvoke(Command(resume={"decision": "approve"}), cfg)
    assert res2["pending_action"] is None
    answers = [m for m in res2["messages"] if isinstance(m, ToolMessage)]
    payload = json.loads(answers[-1].content)
    assert payload["order_no"].startswith("CG")
    assert payload["status"] == 0 and payload["status_text"] == "草稿"
    assert payload["created_by"] == buyer_id

    await db.rollback()
    order = (await db.execute(select(PurchaseOrder))).scalar_one()
    item = (await db.execute(select(PurchaseOrderItem))).scalar_one()
    assert order.id == payload["id"] and order.status == 0
    assert order.created_by == buyer_id
    assert (item.qty, item.base_qty, item.amount) == (
        Decimal("2"),
        Decimal("12"),
        Decimal("240"),
    )
    assert await _stock_qty(db, warehouse_id, sku_id) == Decimal("0")
    assert await _logs(db, sku_id) == []


# ---------------------------------------------------------------- audit paths


async def test_audit_purchase_order_increases_stock_and_records_actor(
    db: AsyncSession,
) -> None:
    warehouse_id, supplier_id, sku_id = await _fixtures(db)
    buyer = await make_user(db, "buyer")
    buyer_id = buyer.id
    manager = await make_user(db, "manager")
    created = json.loads(
        await run_tool(
            "create_purchase_order",
            _order_args(supplier_id, sku_id),
            db,
            actor_id=buyer_id,
        )
    )

    audited = json.loads(
        await run_tool(
            "audit_purchase_order", {"order_id": created["id"]}, db, actor_id=manager.id
        )
    )
    assert audited["order_no"] == created["order_no"]
    assert audited["status"] == 1 and audited["status_text"] == "已审核"
    assert audited["audited_by"] == manager.id
    assert audited["supplier_name"] == "杭州宠物"
    assert audited["total_amount"] == 240.0
    assert "增加库存" in audited["stock_effect"]

    assert await _stock_qty(db, warehouse_id, sku_id) == Decimal("12")
    logs = await _logs(db, sku_id)
    assert len(logs) == 1
    log = logs[0]
    assert (log.biz_type, log.biz_no) == ("采购入库", created["order_no"])
    assert (log.change_qty, log.amount) == (Decimal("12"), Decimal("240"))
    assert log.created_by == manager.id

    order = (
        await db.execute(
            select(PurchaseOrder)
            .where(PurchaseOrder.id == created["id"])
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert order.status == 1 and order.audited_by == manager.id


async def test_audit_purchase_order_reject_keeps_stock_unchanged(
    db: AsyncSession,
) -> None:
    warehouse_id, supplier_id, sku_id = await _fixtures(db)
    buyer = await make_user(db, "buyer")
    buyer_id = buyer.id
    created = json.loads(
        await run_tool(
            "create_purchase_order",
            _order_args(supplier_id, sku_id),
            db,
            actor_id=buyer_id,
        )
    )
    g = _graph(
        _ScriptedLLM(
            [
                _tool_call("audit_purchase_order", {"order_id": created["id"]}),
                AIMessage(content="已取消审核"),
            ]
        )
    )
    cfg = {"configurable": {"thread_id": "t-po-reject", "user_id": buyer_id}}

    res = await g.ainvoke(_state("审核这张采购单"), cfg)
    assert "__interrupt__" in res
    pending = PendingAction(**res["pending_action"])
    assert created["order_no"] in pending.summary
    assert "杭州宠物" in pending.summary
    assert "审核后增加库存" in pending.summary

    res2 = await g.ainvoke(Command(resume={"decision": "reject"}), cfg)
    answers = [m for m in res2["messages"] if isinstance(m, ToolMessage)]
    assert [m.tool_call_id for m in answers] == ["tc-1"]
    assert "取消" in answers[0].content

    await db.rollback()
    order = (
        await db.execute(
            select(PurchaseOrder)
            .where(PurchaseOrder.id == created["id"])
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert order.status == 0 and order.audited_at is None and order.audited_by is None
    assert await _stock_qty(db, warehouse_id, sku_id) == Decimal("0")
    assert await _logs(db, sku_id) == []


async def test_audited_order_rejects_update_and_delete(db: AsyncSession) -> None:
    warehouse_id, supplier_id, sku_id = await _fixtures(db)
    buyer = await make_user(db, "buyer")
    buyer_id = buyer.id
    order = await _audited_order(db, buyer_id, supplier_id, sku_id)

    with pytest.raises(BizError) as edit_exc:
        await run_tool(
            "update_purchase_order",
            {**_order_args(supplier_id, sku_id, qty="1"), "order_id": order["id"]},
            db,
        )
    assert edit_exc.value.detail == "单据已审核，不可修改"
    await db.rollback()

    with pytest.raises(BizError) as delete_exc:
        await run_tool("delete_purchase_order", {"order_id": order["id"]}, db)
    assert delete_exc.value.detail == "单据已审核，不可删除"
    await db.rollback()

    detail = json.loads(
        await run_tool("get_purchase_order", {"order_id": order["id"]}, db)
    )
    assert detail["total_amount"] == 240.0 and len(detail["items"]) == 1
    assert await _stock_qty(db, warehouse_id, sku_id) == Decimal("12")
    assert len(await _logs(db, sku_id)) == 1


# ---------------------------------------------------------------- returnable


async def test_returnable_accepts_either_permission_and_denies_neither(
    db: AsyncSession,
) -> None:
    _warehouse_id, supplier_id, sku_id = await _fixtures(db)
    buyer = await make_user(db, "buyer")
    buyer_id = buyer.id
    order = await _audited_order(db, buyer_id, supplier_id, sku_id)

    async def _run(allowed: set[str], thread: str) -> tuple[list[str], list[str | None]]:
        seen: list[str | None] = []

        async def authorize(user_id: int, perm: str | None) -> bool:
            seen.append(perm)
            return perm in allowed

        g = _graph(
            _ScriptedLLM(
                [
                    _tool_call(
                        "list_purchase_returnable_items", {"order_id": order["id"]}
                    ),
                    AIMessage(content="完成"),
                ]
            ),
            authorize=authorize,
        )
        cfg = {"configurable": {"thread_id": thread, "user_id": buyer_id}}
        res = await g.ainvoke(_state("这张单还能退什么"), cfg)
        return [m.content for m in res["messages"]], seen

    contents, seen = await _run({"purchase:order:list"}, "t-ret-list")
    payload = json.loads(
        next(c for c in contents if c.strip().startswith("{"))
    )
    assert payload["total"] == 1
    row = payload["rows"][0]
    assert row["sku_name"] == "航空笼" and row["spec"] == "60×45×50cm 灰色"
    assert row["remaining_base_qty"] == 12.0
    assert "purchase:order:list" in seen

    contents, seen = await _run({"purchase:return:add"}, "t-ret-add")
    assert any(c.strip().startswith("{") for c in contents)
    assert "purchase:return:add" in seen

    contents, seen = await _run(set(), "t-ret-none")
    assert set(seen) == {"purchase:order:list", "purchase:return:add"}
    assert not any(c.strip().startswith("{") for c in contents)
    assert any("权限" in c for c in contents)


# ------------------------------------------------------------------- returns


async def test_purchase_return_audit_decreases_stock_and_records_actor(
    db: AsyncSession,
) -> None:
    warehouse_id, supplier_id, sku_id = await _fixtures(db)
    buyer = await make_user(db, "buyer")
    buyer_id = buyer.id
    order = await _audited_order(db, buyer_id, supplier_id, sku_id)
    item_id = order["items"][0]["id"]

    ret = json.loads(
        await run_tool(
            "create_purchase_return",
            _return_args(order["id"], item_id, qty="1"),
            db,
            actor_id=buyer_id,
        )
    )
    assert ret["status"] == 0 and ret["status_text"] == "草稿"
    assert ret["created_by"] == buyer_id
    assert ret["purchase_order_id"] == order["id"]
    assert ret["purchase_order_no"] == order["order_no"]
    assert ret["supplier_name"] == "杭州宠物"
    assert ret["total_amount"] == 120.0  # 1 箱 × 原单价 120
    assert ret["items"][0]["base_qty"] == 6.0

    audited = json.loads(
        await run_tool(
            "audit_purchase_return", {"return_id": ret["id"]}, db, actor_id=buyer_id
        )
    )
    assert audited["status"] == 1 and audited["audited_by"] == buyer_id
    assert audited["purchase_order_no"] == order["order_no"]
    assert "扣减库存" in audited["stock_effect"]

    assert await _stock_qty(db, warehouse_id, sku_id) == Decimal("6")  # 12 - 6
    return_logs = [log for log in await _logs(db, sku_id) if log.biz_type == "采购退货"]
    assert len(return_logs) == 1
    assert return_logs[0].biz_no == ret["return_no"]
    assert (return_logs[0].change_qty, return_logs[0].amount) == (
        Decimal("-6"),
        Decimal("120"),
    )
    assert return_logs[0].created_by == buyer_id

    original = (
        await db.execute(
            select(PurchaseOrderItem)
            .where(PurchaseOrderItem.id == item_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert original.returned_base_qty == Decimal("6")


async def test_return_quantity_cap_blocks_audit_and_create(db: AsyncSession) -> None:
    warehouse_id, supplier_id, sku_id = await _fixtures(db)
    buyer = await make_user(db, "buyer")
    buyer_id = buyer.id
    order = await _audited_order(db, buyer_id, supplier_id, sku_id)
    item_id = order["items"][0]["id"]

    first = json.loads(
        await run_tool(
            "create_purchase_return",
            _return_args(order["id"], item_id, qty="2"),
            db,
            actor_id=buyer_id,
        )
    )
    second = json.loads(
        await run_tool(
            "create_purchase_return",
            _return_args(order["id"], item_id, qty="1"),
            db,
            actor_id=buyer_id,
        )
    )
    assert (first["total_amount"], second["total_amount"]) == (240.0, 120.0)

    await run_tool("audit_purchase_return", {"return_id": second["id"]}, db, actor_id=buyer_id)
    assert await _stock_qty(db, warehouse_id, sku_id) == Decimal("6")

    # 审核时超额：第一张要退 12，但剩余只有 6 → 拒绝并回滚（状态不变、库存不变）
    with pytest.raises(BizError) as audit_exc:
        await run_tool(
            "audit_purchase_return", {"return_id": first["id"]}, db, actor_id=buyer_id
        )
    assert "退货数量超过可退数量" in audit_exc.value.detail
    assert "可退 6" in audit_exc.value.detail
    await db.rollback()

    row = (
        await db.execute(
            select(PurchaseReturn)
            .where(PurchaseReturn.id == first["id"])
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert row.status == 0 and row.audited_by is None
    assert await _stock_qty(db, warehouse_id, sku_id) == Decimal("6")
    return_logs = [log for log in await _logs(db, sku_id) if log.biz_type == "采购退货"]
    assert len(return_logs) == 1

    # 创建时超额：3 箱 = 18 > 可退 6 → 拒绝且不落库
    with pytest.raises(BizError) as create_exc:
        await run_tool(
            "create_purchase_return",
            _return_args(order["id"], item_id, qty="3"),
            db,
            actor_id=buyer_id,
        )
    assert "退货数量超过可退数量" in create_exc.value.detail
    await db.rollback()
    assert len((await db.execute(select(PurchaseReturn))).scalars().all()) == 2


async def test_audited_return_rejects_update_and_delete(db: AsyncSession) -> None:
    warehouse_id, supplier_id, sku_id = await _fixtures(db)
    buyer = await make_user(db, "buyer")
    buyer_id = buyer.id
    order = await _audited_order(db, buyer_id, supplier_id, sku_id)
    item_id = order["items"][0]["id"]
    ret = json.loads(
        await run_tool(
            "create_purchase_return",
            _return_args(order["id"], item_id, qty="1"),
            db,
            actor_id=buyer_id,
        )
    )
    await run_tool("audit_purchase_return", {"return_id": ret["id"]}, db, actor_id=buyer_id)

    with pytest.raises(BizError) as edit_exc:
        await run_tool(
            "update_purchase_return",
            {**_return_args(order["id"], item_id, qty="0.5"), "return_id": ret["id"]},
            db,
        )
    assert edit_exc.value.detail == "单据已审核，不可修改"
    await db.rollback()

    with pytest.raises(BizError) as delete_exc:
        await run_tool("delete_purchase_return", {"return_id": ret["id"]}, db)
    assert delete_exc.value.detail == "单据已审核，不可删除"
    await db.rollback()

    assert await _stock_qty(db, warehouse_id, sku_id) == Decimal("6")


# --------------------------------------------------------------- list / get


async def test_list_and_get_purchase_order_payloads(db: AsyncSession) -> None:
    _warehouse_id, supplier_id, sku_id = await _fixtures(db)
    buyer = await make_user(db, "buyer")
    buyer_id = buyer.id
    for qty in ("1", "2"):
        await run_tool(
            "create_purchase_order",
            _order_args(supplier_id, sku_id, qty=qty),
            db,
            actor_id=buyer_id,
        )

    listed = json.loads(
        await run_tool(
            "list_purchase_orders",
            {"keyword": "杭州", "status": 0, "page": 1, "page_size": 1},
            db,
        )
    )
    assert listed["total"] == 2 and listed["page"] == 1 and listed["page_size"] == 1
    assert len(listed["rows"]) == 1
    assert set(listed["rows"][0]) == {
        "id",
        "order_no",
        "supplier_id",
        "supplier_name",
        "order_date",
        "status",
        "status_text",
        "total_amount",
    }
    assert listed["rows"][0]["status_text"] == "草稿"

    detail = json.loads(
        await run_tool("get_purchase_order", {"order_id": listed["rows"][0]["id"]}, db)
    )
    assert detail["supplier_name"] == "杭州宠物"
    assert detail["item_count"] == 1
    assert set(detail["items"][0]) == {
        "id",
        "sku_id",
        "sku_name",
        "spec",
        "qty",
        "unit",
        "ratio",
        "base_qty",
        "unit_price",
        "amount",
        "returned_base_qty",
    }

    filtered = json.loads(
        await run_tool(
            "list_purchase_orders",
            {
                "status": 1,
                "supplier_id": supplier_id,
                "start_date": BIZ_DATE.isoformat(),
                "end_date": BIZ_DATE.isoformat(),
            },
            db,
        )
    )
    assert filtered["total"] == 0

    with pytest.raises(BizError) as excinfo:
        await run_tool("get_purchase_order", {"order_id": 404}, db)
    assert excinfo.value.detail == "采购单不存在"


async def test_list_and_get_purchase_return_payloads(db: AsyncSession) -> None:
    _warehouse_id, supplier_id, sku_id = await _fixtures(db)
    buyer = await make_user(db, "buyer")
    buyer_id = buyer.id
    order = await _audited_order(db, buyer_id, supplier_id, sku_id)
    ret = json.loads(
        await run_tool(
            "create_purchase_return",
            _return_args(order["id"], order["items"][0]["id"], qty="1"),
            db,
            actor_id=buyer_id,
        )
    )

    listed = json.loads(await run_tool("list_purchase_returns", {"keyword": "杭州"}, db))
    assert listed["total"] == 1
    assert set(listed["rows"][0]) == {
        "id",
        "return_no",
        "purchase_order_id",
        "purchase_order_no",
        "supplier_id",
        "supplier_name",
        "return_date",
        "status",
        "status_text",
        "total_amount",
    }
    assert listed["rows"][0]["return_no"] == ret["return_no"]

    detail = json.loads(
        await run_tool("get_purchase_return", {"return_id": ret["id"]}, db)
    )
    assert detail["purchase_order_no"] == order["order_no"]
    assert detail["item_count"] == 1
    assert detail["items"][0]["purchase_order_item_id"] == order["items"][0]["id"]


# ------------------------------------------------------------- actor spoofing


async def test_model_cannot_spoof_operator_fields(db: AsyncSession) -> None:
    _warehouse_id, supplier_id, sku_id = await _fixtures(db)
    buyer = await make_user(db, "buyer")
    buyer_id = buyer.id
    args = _order_args(supplier_id, sku_id)

    for bad in ({"created_by": 99}, {"audited_by": 99}, {"actor_id": 99}, {"user_id": 99}):
        with pytest.raises(BizError) as excinfo:
            await run_tool(
                "create_purchase_order", {**args, **bad}, db, actor_id=buyer_id
            )
        assert "参数不合法" in excinfo.value.detail

    created = json.loads(
        await run_tool("create_purchase_order", args, db, actor_id=buyer_id)
    )
    assert created["created_by"] == buyer_id

    for bad in ({"created_by": 99}, {"audited_by": 99}, {"actor_id": 99}, {"user_id": 99}):
        with pytest.raises(BizError) as excinfo:
            await run_tool(
                "audit_purchase_order",
                {"order_id": created["id"], **bad},
                db,
                actor_id=buyer_id,
            )
        assert "参数不合法" in excinfo.value.detail

    await db.rollback()
    order = (
        await db.execute(
            select(PurchaseOrder)
            .where(PurchaseOrder.id == created["id"])
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert order.status == 0 and order.audited_by is None and order.created_by == buyer_id


# --------------------------------------------------------------- summarizers


async def test_create_order_summary_names_supplier_date_lines_and_total(
    db: AsyncSession,
) -> None:
    _warehouse_id, supplier_id, sku_id = await _fixtures(db)
    summary = await get_meta("create_purchase_order").summarizer(
        _order_args(supplier_id, sku_id), TestSession
    )
    assert summary.startswith("新增采购单")
    assert "杭州宠物" in summary
    assert "2026-12-11" in summary
    assert "共 1 行明细" in summary
    assert "总金额约 240.00（以服务端为准）" in summary
    # 采购摘要与销售一致：按明细求和只是预览，不能显示成权威金额
    assert "约" in summary and "以服务端为准" in summary
    assert "航空笼（60×45×50cm 灰色） 2×120.00" in summary


async def test_update_order_summary_names_original_number(db: AsyncSession) -> None:
    _warehouse_id, supplier_id, sku_id = await _fixtures(db)
    buyer = await make_user(db, "buyer")
    buyer_id = buyer.id
    created = json.loads(
        await run_tool(
            "create_purchase_order",
            _order_args(supplier_id, sku_id),
            db,
            actor_id=buyer_id,
        )
    )
    summary = await get_meta("update_purchase_order").summarizer(
        {**_order_args(supplier_id, sku_id, qty="3"), "order_id": created["id"]},
        TestSession,
    )
    assert summary.startswith("修改采购单")
    assert f"原单号：{created['order_no']}" in summary
    assert "杭州宠物" in summary
    assert "总金额约 360.00（以服务端为准）" in summary


async def test_audit_and_delete_summaries_state_the_effect(db: AsyncSession) -> None:
    _warehouse_id, supplier_id, sku_id = await _fixtures(db)
    buyer = await make_user(db, "buyer")
    buyer_id = buyer.id
    created = json.loads(
        await run_tool(
            "create_purchase_order",
            _order_args(supplier_id, sku_id),
            db,
            actor_id=buyer_id,
        )
    )

    audit_summary = await get_meta("audit_purchase_order").summarizer(
        {"order_id": created["id"]}, TestSession
    )
    assert created["order_no"] in audit_summary
    assert "杭州宠物" in audit_summary
    assert "总金额 240.00" in audit_summary
    assert "审核后增加库存" in audit_summary

    delete_summary = await get_meta("delete_purchase_order").summarizer(
        {"order_id": created["id"]}, TestSession
    )
    assert created["order_no"] in delete_summary
    assert "杭州宠物" in delete_summary
    assert "240.00" in delete_summary
    assert "仅草稿可删除" in delete_summary


async def test_return_summaries_name_original_order_and_stock_effect(
    db: AsyncSession,
) -> None:
    _warehouse_id, supplier_id, sku_id = await _fixtures(db)
    buyer = await make_user(db, "buyer")
    buyer_id = buyer.id
    order = await _audited_order(db, buyer_id, supplier_id, sku_id)
    item_id = order["items"][0]["id"]
    args = _return_args(order["id"], item_id, qty="1")

    create_summary = await get_meta("create_purchase_return").summarizer(
        args, TestSession
    )
    assert create_summary.startswith("新增采购退货单")
    assert order["order_no"] in create_summary
    assert "杭州宠物" in create_summary
    assert "航空笼（60×45×50cm 灰色） 1×120.00" in create_summary
    assert "总金额约 120.00（以服务端为准）" in create_summary

    ret = json.loads(
        await run_tool("create_purchase_return", args, db, actor_id=buyer_id)
    )
    update_summary = await get_meta("update_purchase_return").summarizer(
        {**args, "return_id": ret["id"]}, TestSession
    )
    assert f"原单号：{ret['return_no']}" in update_summary
    assert order["order_no"] in update_summary

    audit_summary = await get_meta("audit_purchase_return").summarizer(
        {"return_id": ret["id"]}, TestSession
    )
    assert ret["return_no"] in audit_summary
    assert order["order_no"] in audit_summary
    assert "杭州宠物" in audit_summary
    assert "总金额 120.00" in audit_summary
    assert "审核后扣减库存" in audit_summary

    delete_summary = await get_meta("delete_purchase_return").summarizer(
        {"return_id": ret["id"]}, TestSession
    )
    assert ret["return_no"] in delete_summary
    assert "仅草稿可删除" in delete_summary


async def test_update_order_summary_shows_pending_supplier_change(
    db: AsyncSession,
) -> None:
    _warehouse_id, supplier_id, sku_id = await _fixtures(db)
    other = await make_supplier(db, "上海宠物")
    other_id = other.id
    buyer = await make_user(db, "buyer")
    buyer_id = buyer.id
    created = json.loads(
        await run_tool(
            "create_purchase_order",
            _order_args(supplier_id, sku_id),
            db,
            actor_id=buyer_id,
        )
    )

    args = {**_order_args(other_id, sku_id), "order_id": created["id"]}
    summary = await get_meta("update_purchase_order").summarizer(args, TestSession)
    assert f"原单号：{created['order_no']}" in summary
    # 卡片必须展示即将写入的供应商 B，并注明被替换的 A
    assert "供应商：上海宠物（原 杭州宠物）" in summary
    assert "总金额约 240.00（以服务端为准）" in summary

    same = await get_meta("update_purchase_order").summarizer(
        {**_order_args(supplier_id, sku_id), "order_id": created["id"]}, TestSession
    )
    assert "供应商：杭州宠物，" in same
    assert "（原 " not in same

    updated = json.loads(
        await run_tool("update_purchase_order", args, db)
    )
    assert updated["supplier_id"] == other_id
    assert updated["supplier_name"] == "上海宠物"


async def test_update_return_summary_shows_pending_original_order_change(
    db: AsyncSession,
) -> None:
    _warehouse_id, supplier_id, sku_id = await _fixtures(db)
    buyer = await make_user(db, "buyer")
    buyer_id = buyer.id
    first = await _audited_order(db, buyer_id, supplier_id, sku_id)
    second = await _audited_order(db, buyer_id, supplier_id, sku_id)
    first_item_id = first["items"][0]["id"]
    second_item_id = second["items"][0]["id"]
    ret = json.loads(
        await run_tool(
            "create_purchase_return",
            _return_args(first["id"], first_item_id, qty="1"),
            db,
            actor_id=buyer_id,
        )
    )

    args = {
        "return_id": ret["id"],
        "purchase_order_id": second["id"],
        "return_date": "2026-12-12",
        "items": [{"purchase_order_item_id": second_item_id, "qty": "1"}],
    }
    summary = await get_meta("update_purchase_return").summarizer(args, TestSession)
    assert f"原单号：{ret['return_no']}" in summary
    # 原采购单可被改写：展示新单号并注明旧单号
    assert f"原采购单：{second['order_no']}（原 {first['order_no']}）" in summary
    assert "供应商：杭州宠物" in summary

    same = await get_meta("update_purchase_return").summarizer(
        {
            **args,
            "purchase_order_id": first["id"],
            "items": [{"purchase_order_item_id": first_item_id, "qty": "1"}],
        },
        TestSession,
    )
    assert f"原采购单：{first['order_no']}，" in same
    assert "（原 " not in same


async def test_update_summaries_degrade_without_db_or_missing_args(
    db: AsyncSession,
) -> None:
    _warehouse_id, supplier_id, sku_id = await _fixtures(db)
    buyer = await make_user(db, "buyer")
    buyer_id = buyer.id
    order = await _audited_order(db, buyer_id, supplier_id, sku_id)
    ret = json.loads(
        await run_tool(
            "create_purchase_return",
            _return_args(order["id"], order["items"][0]["id"], qty="1"),
            db,
            actor_id=buyer_id,
        )
    )

    # args 缺 supplier_id / purchase_order_id：退回库内旧值，不抛错
    partial_order = await get_meta("update_purchase_order").summarizer(
        {"order_id": order["id"], "order_date": BIZ_DATE.isoformat(), "items": []},
        TestSession,
    )
    assert f"原单号：{order['order_no']}" in partial_order
    assert "供应商：杭州宠物" in partial_order

    partial_return = await get_meta("update_purchase_return").summarizer(
        {"return_id": ret["id"], "return_date": "2026-12-12", "items": []},
        TestSession,
    )
    assert f"原单号：{ret['return_no']}" in partial_return
    assert f"原采购单：{order['order_no']}" in partial_return
    assert "供应商：杭州宠物" in partial_return

    # 读库失败但 args 完整：仍返回非空降级文案，不抛错
    broken_order = await get_meta("update_purchase_order").summarizer(
        {**_order_args(supplier_id, sku_id), "order_id": 7}, _BrokenSessionFactory()
    )
    assert isinstance(broken_order, str) and broken_order.startswith("修改采购单")

    broken_return = await get_meta("update_purchase_return").summarizer(
        {**_return_args(7, 7), "return_id": 7}, _BrokenSessionFactory()
    )
    assert isinstance(broken_return, str) and broken_return.startswith("修改采购退货单")


async def test_summaries_degrade_when_lookups_fail() -> None:
    cases = [
        ("create_purchase_order", _order_args(1, 1)),
        ("update_purchase_order", {**_order_args(1, 1), "order_id": 7}),
        ("delete_purchase_order", {"order_id": 7}),
        ("audit_purchase_order", {"order_id": 7}),
        ("create_purchase_return", _return_args(7, 7)),
        ("update_purchase_return", {**_return_args(7, 7), "return_id": 7}),
        ("delete_purchase_return", {"return_id": 7}),
        ("audit_purchase_return", {"return_id": 7}),
    ]
    for name, args in cases:
        summary = await get_meta(name).summarizer(args, _BrokenSessionFactory())
        assert isinstance(summary, str) and summary.strip(), name


async def test_summaries_tolerate_malformed_args() -> None:
    malformed = {
        "supplier_id": 1,
        "order_date": "2026-12-11",
        "items": "oops",
    }
    create_summary = await get_meta("create_purchase_order").summarizer(
        malformed, _BrokenSessionFactory()
    )
    assert isinstance(create_summary, str)
    assert "共 0 行明细" in create_summary

    return_summary = await get_meta("create_purchase_return").summarizer(
        {"purchase_order_id": 1, "return_date": "2026-12-12", "items": "oops"},
        _BrokenSessionFactory(),
    )
    assert isinstance(return_summary, str)
    assert "共 0 行明细" in return_summary
