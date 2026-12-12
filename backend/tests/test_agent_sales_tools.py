"""Behaviour tests for the sales / sales-return agent tools (Task 3B).

Tools are driven through :func:`app.agent.tools.run_tool` (schema validation +
injected ``db``) exactly like the graph does, plus real graph interrupt/resume
runs with the real registry to prove a write only happens after ``approve``.
Amounts, customer snapshots, stock deduction and the return cap stay inside
:mod:`app.services.sales` — these tests only prove the wrappers forward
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
    SalesOrder,
    SalesOrderItem,
    SalesReturn,
    Stock,
    StockLog,
)
from tests.conftest import TestSession
from tests.factories import (
    make_category,
    make_customer,
    make_product,
    make_sku,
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
    """主仓库 id + 客户「张三宠物店」id + 「航空笼」规格 id（库存 12）。"""
    warehouse = await make_warehouse(db)
    customer = await make_customer(db, "张三宠物店")
    category = await make_category(db)
    product = await make_product(db, code="P001", name="航空笼", category_id=category.id)
    sku = await make_sku(
        db,
        product,
        code="S001",
        spec="60×45×50cm 灰色",
        purchase_unit="箱",
        purchase_ratio="6",
        retail_price="35",
    )
    db.add(Stock(warehouse_id=warehouse.id, sku_id=sku.id, qty=Decimal("12")))
    await db.commit()
    return warehouse.id, customer.id, sku.id


def _order_args(
    customer_id: int | None, sku_id: int, *, qty: object = "2", price: object = "35", **over: object
) -> dict:
    args: dict[str, object] = {
        "customer_id": customer_id,
        "sales_date": BIZ_DATE.isoformat(),
        "pay_method": "cash",
        "items": [{"sku_id": sku_id, "qty": qty, "unit_price": price}],
    }
    args.update(over)
    return args


def _return_args(order_id: int, item_id: int, *, qty: object = "1", **over: object) -> dict:
    args: dict[str, object] = {
        "sales_order_id": order_id,
        "return_date": "2026-12-12",
        "items": [{"sales_order_item_id": item_id, "qty": qty}],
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
    db: AsyncSession, actor_id: int, customer_id: int, sku_id: int
) -> dict:
    """Create and audit a sales order through the tools, then read it back."""
    created = json.loads(
        await run_tool(
            "create_sales_order",
            _order_args(customer_id, sku_id),
            db,
            actor_id=actor_id,
        )
    )
    await run_tool("audit_sales_order", {"order_id": created["id"]}, db, actor_id=actor_id)
    return json.loads(await run_tool("get_sales_order", {"order_id": created["id"]}, db))


# ------------------------------------------------------------ create/approve


async def test_create_sales_order_waits_for_approval_then_writes_draft(
    db: AsyncSession,
) -> None:
    _warehouse_id, customer_id, sku_id = await _fixtures(db)
    seller = await make_user(db, "seller")
    seller_id = seller.id
    args = _order_args(customer_id, sku_id, discount_amount="5", paid_amount="60")
    g = _graph(
        _ScriptedLLM(
            [
                _tool_call("create_sales_order", args),
                AIMessage(content="已创建销售草稿，请确认后审核"),
            ]
        )
    )
    cfg = {"configurable": {"thread_id": "t-so-create", "user_id": seller_id}}

    res = await g.ainvoke(_state("给张三宠物店卖 2 个航空笼，每个 35，优惠 5"), cfg)
    assert "__interrupt__" in res
    pending = PendingAction(**res["pending_action"])
    assert pending.tool_name == "create_sales_order"
    assert pending.required_perm == "sales:order:add"
    # 摘要必须可核验：客户、业务日期、行数、金额、SKU 名/规格/数量/单价
    assert "客户：张三宠物店" in pending.summary
    assert "2026-12-11" in pending.summary
    assert "共 1 行明细" in pending.summary
    assert "总金额约 70.00（以服务端为准）" in pending.summary
    assert "航空笼（60×45×50cm 灰色） 2×35.00" in pending.summary
    assert "折扣 5.00" in pending.summary
    assert "实收 60.00" in pending.summary

    await db.rollback()
    assert (await db.execute(select(SalesOrder))).scalars().all() == []

    res2 = await g.ainvoke(Command(resume={"decision": "approve"}), cfg)
    assert res2["pending_action"] is None
    answers = [m for m in res2["messages"] if isinstance(m, ToolMessage)]
    payload = json.loads(answers[-1].content)
    assert payload["order_no"].startswith("XS")
    assert payload["status"] == 0 and payload["status_text"] == "草稿"
    assert payload["created_by"] == seller_id
    assert payload["customer_id"] == customer_id
    assert payload["customer_name"] == "张三宠物店"
    assert (payload["total_amount"], payload["discount_amount"]) == (70.0, 5.0)
    assert (payload["payable_amount"], payload["paid_amount"]) == (65.0, 60.0)

    await db.rollback()
    order = (await db.execute(select(SalesOrder))).scalar_one()
    assert order.id == payload["id"] and order.status == 0
    assert order.created_by == seller_id
    assert await _stock_qty(db, _warehouse_id, sku_id) == Decimal("12")
    assert await _logs(db, sku_id) == []


# ---------------------------------------------------------------- audit paths


async def test_audit_sales_order_deducts_stock_and_records_actor(
    db: AsyncSession,
) -> None:
    warehouse_id, customer_id, sku_id = await _fixtures(db)
    seller = await make_user(db, "seller")
    seller_id = seller.id
    manager = await make_user(db, "manager")
    created = json.loads(
        await run_tool(
            "create_sales_order",
            _order_args(customer_id, sku_id),
            db,
            actor_id=seller_id,
        )
    )

    audited = json.loads(
        await run_tool(
            "audit_sales_order", {"order_id": created["id"]}, db, actor_id=manager.id
        )
    )
    assert audited["order_no"] == created["order_no"]
    assert audited["status"] == 1 and audited["status_text"] == "已审核"
    assert audited["audited_by"] == manager.id
    assert audited["customer_name"] == "张三宠物店"
    assert (audited["payable_amount"], audited["paid_amount"]) == (70.0, 70.0)
    assert "扣减库存" in audited["stock_effect"]

    assert await _stock_qty(db, warehouse_id, sku_id) == Decimal("10")
    logs = await _logs(db, sku_id)
    assert len(logs) == 1
    log = logs[0]
    assert (log.biz_type, log.biz_no) == ("销售出库", created["order_no"])
    assert (log.change_qty, log.amount) == (Decimal("-2"), Decimal("70"))
    assert (log.before_qty, log.after_qty) == (Decimal("12"), Decimal("10"))
    assert log.created_by == manager.id

    order = (
        await db.execute(
            select(SalesOrder)
            .where(SalesOrder.id == created["id"])
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert order.status == 1 and order.audited_by == manager.id


async def test_audit_sales_order_insufficient_stock_rolls_back(db: AsyncSession) -> None:
    warehouse_id, customer_id, sku_id = await _fixtures(db)
    seller = await make_user(db, "seller")
    seller_id = seller.id
    created = json.loads(
        await run_tool(
            "create_sales_order",
            _order_args(customer_id, sku_id, qty="20"),
            db,
            actor_id=seller_id,
        )
    )

    with pytest.raises(BizError) as excinfo:
        await run_tool(
            "audit_sales_order", {"order_id": created["id"]}, db, actor_id=seller_id
        )
    assert "库存不足" in excinfo.value.detail
    assert "现存量 12" in excinfo.value.detail
    await db.rollback()

    order = (
        await db.execute(
            select(SalesOrder)
            .where(SalesOrder.id == created["id"])
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert order.status == 0 and order.audited_at is None and order.audited_by is None
    assert await _stock_qty(db, warehouse_id, sku_id) == Decimal("12")
    assert await _logs(db, sku_id) == []


async def test_audit_sales_order_reject_keeps_stock_unchanged(db: AsyncSession) -> None:
    warehouse_id, customer_id, sku_id = await _fixtures(db)
    seller = await make_user(db, "seller")
    seller_id = seller.id
    created = json.loads(
        await run_tool(
            "create_sales_order",
            _order_args(customer_id, sku_id),
            db,
            actor_id=seller_id,
        )
    )
    g = _graph(
        _ScriptedLLM(
            [
                _tool_call("audit_sales_order", {"order_id": created["id"]}),
                AIMessage(content="已取消审核"),
            ]
        )
    )
    cfg = {"configurable": {"thread_id": "t-so-reject", "user_id": seller_id}}

    res = await g.ainvoke(_state("审核这张销售单"), cfg)
    assert "__interrupt__" in res
    pending = PendingAction(**res["pending_action"])
    assert created["order_no"] in pending.summary
    assert "张三宠物店" in pending.summary
    assert "应收 70.00" in pending.summary
    assert "实收 70.00" in pending.summary
    assert "审核后扣减库存，不足会失败" in pending.summary

    res2 = await g.ainvoke(Command(resume={"decision": "reject"}), cfg)
    answers = [m for m in res2["messages"] if isinstance(m, ToolMessage)]
    assert [m.tool_call_id for m in answers] == ["tc-1"]
    assert "取消" in answers[0].content

    await db.rollback()
    order = (
        await db.execute(
            select(SalesOrder)
            .where(SalesOrder.id == created["id"])
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert order.status == 0 and order.audited_at is None and order.audited_by is None
    assert await _stock_qty(db, warehouse_id, sku_id) == Decimal("12")
    assert await _logs(db, sku_id) == []


async def test_audited_order_rejects_update_and_delete(db: AsyncSession) -> None:
    warehouse_id, customer_id, sku_id = await _fixtures(db)
    seller = await make_user(db, "seller")
    seller_id = seller.id
    order = await _audited_order(db, seller_id, customer_id, sku_id)

    with pytest.raises(BizError) as edit_exc:
        await run_tool(
            "update_sales_order",
            {**_order_args(customer_id, sku_id, qty="1"), "order_id": order["id"]},
            db,
        )
    assert edit_exc.value.detail == "单据已审核，不可修改"
    await db.rollback()

    with pytest.raises(BizError) as delete_exc:
        await run_tool("delete_sales_order", {"order_id": order["id"]}, db)
    assert delete_exc.value.detail == "单据已审核，不可删除"
    await db.rollback()

    detail = json.loads(
        await run_tool("get_sales_order", {"order_id": order["id"]}, db)
    )
    assert detail["total_amount"] == 70.0 and len(detail["items"]) == 1
    assert await _stock_qty(db, warehouse_id, sku_id) == Decimal("10")
    assert len(await _logs(db, sku_id)) == 1


# ---------------------------------------------------------------- returnable


async def test_returnable_accepts_either_permission_and_denies_neither(
    db: AsyncSession,
) -> None:
    _warehouse_id, customer_id, sku_id = await _fixtures(db)
    seller = await make_user(db, "seller")
    seller_id = seller.id
    order = await _audited_order(db, seller_id, customer_id, sku_id)

    async def _run(allowed: set[str], thread: str) -> tuple[list[str], list[str | None]]:
        seen: list[str | None] = []

        async def authorize(user_id: int, perm: str | None) -> bool:
            seen.append(perm)
            return perm in allowed

        g = _graph(
            _ScriptedLLM(
                [
                    _tool_call("list_sales_returnable_items", {"order_id": order["id"]}),
                    AIMessage(content="完成"),
                ]
            ),
            authorize=authorize,
        )
        cfg = {"configurable": {"thread_id": thread, "user_id": seller_id}}
        res = await g.ainvoke(_state("这张单还能退什么"), cfg)
        return [m.content for m in res["messages"]], seen

    contents, seen = await _run({"sales:order:list"}, "t-sret-list")
    payload = json.loads(next(c for c in contents if c.strip().startswith("{")))
    assert payload["total"] == 1
    row = payload["rows"][0]
    assert row["sku_name"] == "航空笼" and row["spec"] == "60×45×50cm 灰色"
    assert (row["ordered_qty"], row["returned_qty"], row["remaining_qty"]) == (
        2.0,
        0.0,
        2.0,
    )
    assert "sales:order:list" in seen

    contents, seen = await _run({"sales:return:add"}, "t-sret-add")
    assert any(c.strip().startswith("{") for c in contents)
    assert "sales:return:add" in seen

    contents, seen = await _run(set(), "t-sret-none")
    assert set(seen) == {"sales:order:list", "sales:return:add"}
    assert not any(c.strip().startswith("{") for c in contents)
    assert any("权限" in c for c in contents)


# ------------------------------------------------------------------- returns


async def test_sales_return_audit_increases_stock_and_records_actor(
    db: AsyncSession,
) -> None:
    warehouse_id, customer_id, sku_id = await _fixtures(db)
    seller = await make_user(db, "seller")
    seller_id = seller.id
    order = await _audited_order(db, seller_id, customer_id, sku_id)
    item_id = order["items"][0]["id"]

    ret = json.loads(
        await run_tool(
            "create_sales_return",
            _return_args(order["id"], item_id, qty="1"),
            db,
            actor_id=seller_id,
        )
    )
    assert ret["status"] == 0 and ret["status_text"] == "草稿"
    assert ret["created_by"] == seller_id
    assert ret["sales_order_id"] == order["id"]
    assert ret["sales_order_no"] == order["order_no"]
    assert ret["customer_name"] == "张三宠物店"
    assert ret["total_amount"] == 35.0  # 1 × 原单价 35
    assert ret["refund_amount"] == 35.0

    audited = json.loads(
        await run_tool(
            "audit_sales_return", {"return_id": ret["id"]}, db, actor_id=seller_id
        )
    )
    assert audited["status"] == 1 and audited["audited_by"] == seller_id
    assert audited["sales_order_no"] == order["order_no"]
    assert "增加库存" in audited["stock_effect"]

    assert await _stock_qty(db, warehouse_id, sku_id) == Decimal("11")  # 10 + 1
    return_logs = [log for log in await _logs(db, sku_id) if log.biz_type == "销售退货"]
    assert len(return_logs) == 1
    assert return_logs[0].biz_no == ret["return_no"]
    assert (return_logs[0].change_qty, return_logs[0].amount) == (
        Decimal("1"),
        Decimal("35"),
    )
    assert return_logs[0].created_by == seller_id

    original = (
        await db.execute(
            select(SalesOrderItem)
            .where(SalesOrderItem.id == item_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert original.returned_qty == Decimal("1")


async def test_return_quantity_cap_blocks_audit_and_create(db: AsyncSession) -> None:
    warehouse_id, customer_id, sku_id = await _fixtures(db)
    seller = await make_user(db, "seller")
    seller_id = seller.id
    order = await _audited_order(db, seller_id, customer_id, sku_id)
    item_id = order["items"][0]["id"]

    first = json.loads(
        await run_tool(
            "create_sales_return",
            _return_args(order["id"], item_id, qty="2"),
            db,
            actor_id=seller_id,
        )
    )
    second = json.loads(
        await run_tool(
            "create_sales_return",
            _return_args(order["id"], item_id, qty="1"),
            db,
            actor_id=seller_id,
        )
    )
    assert (first["total_amount"], second["total_amount"]) == (70.0, 35.0)

    await run_tool("audit_sales_return", {"return_id": second["id"]}, db, actor_id=seller_id)
    assert await _stock_qty(db, warehouse_id, sku_id) == Decimal("11")

    # 审核时超额：第一张要退 2，但剩余只有 1 → 拒绝并回滚（状态不变、库存不变）
    with pytest.raises(BizError) as audit_exc:
        await run_tool(
            "audit_sales_return", {"return_id": first["id"]}, db, actor_id=seller_id
        )
    assert "退货数量超过可退数量" in audit_exc.value.detail
    assert "可退 1" in audit_exc.value.detail
    await db.rollback()

    row = (
        await db.execute(
            select(SalesReturn)
            .where(SalesReturn.id == first["id"])
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert row.status == 0 and row.audited_by is None
    assert await _stock_qty(db, warehouse_id, sku_id) == Decimal("11")
    return_logs = [log for log in await _logs(db, sku_id) if log.biz_type == "销售退货"]
    assert len(return_logs) == 1

    # 创建时超额：已退 1，再退 2 > 可退 1 → 拒绝且不落库
    with pytest.raises(BizError) as create_exc:
        await run_tool(
            "create_sales_return",
            _return_args(order["id"], item_id, qty="2"),
            db,
            actor_id=seller_id,
        )
    assert "退货数量超过可退数量" in create_exc.value.detail
    await db.rollback()
    assert len((await db.execute(select(SalesReturn))).scalars().all()) == 2


async def test_audited_return_rejects_update_and_delete(db: AsyncSession) -> None:
    warehouse_id, customer_id, sku_id = await _fixtures(db)
    seller = await make_user(db, "seller")
    seller_id = seller.id
    order = await _audited_order(db, seller_id, customer_id, sku_id)
    item_id = order["items"][0]["id"]
    ret = json.loads(
        await run_tool(
            "create_sales_return",
            _return_args(order["id"], item_id, qty="1"),
            db,
            actor_id=seller_id,
        )
    )
    await run_tool("audit_sales_return", {"return_id": ret["id"]}, db, actor_id=seller_id)

    with pytest.raises(BizError) as edit_exc:
        await run_tool(
            "update_sales_return",
            {**_return_args(order["id"], item_id, qty="0.5"), "return_id": ret["id"]},
            db,
        )
    assert edit_exc.value.detail == "单据已审核，不可修改"
    await db.rollback()

    with pytest.raises(BizError) as delete_exc:
        await run_tool("delete_sales_return", {"return_id": ret["id"]}, db)
    assert delete_exc.value.detail == "单据已审核，不可删除"
    await db.rollback()

    assert await _stock_qty(db, warehouse_id, sku_id) == Decimal("11")


# --------------------------------------------------------------- list / get


async def test_list_and_get_sales_order_payloads(db: AsyncSession) -> None:
    _warehouse_id, customer_id, sku_id = await _fixtures(db)
    seller = await make_user(db, "seller")
    seller_id = seller.id
    for qty in ("1", "2"):
        await run_tool(
            "create_sales_order",
            _order_args(customer_id, sku_id, qty=qty),
            db,
            actor_id=seller_id,
        )

    listed = json.loads(
        await run_tool(
            "list_sales_orders",
            {"keyword": "张三", "status": 0, "page": 1, "page_size": 1},
            db,
        )
    )
    assert listed["total"] == 2 and listed["page"] == 1 and listed["page_size"] == 1
    assert len(listed["rows"]) == 1
    assert set(listed["rows"][0]) == {
        "id",
        "order_no",
        "customer_id",
        "customer_name",
        "sales_date",
        "status",
        "status_text",
        "total_amount",
        "payable_amount",
        "paid_amount",
    }
    assert listed["rows"][0]["status_text"] == "草稿"

    detail = json.loads(
        await run_tool("get_sales_order", {"order_id": listed["rows"][0]["id"]}, db)
    )
    assert detail["customer_name"] == "张三宠物店"
    assert detail["pay_method"] == "cash"
    assert detail["item_count"] == 1
    assert set(detail["items"][0]) == {
        "id",
        "sku_id",
        "sku_name",
        "spec",
        "qty",
        "unit_price",
        "amount",
        "returned_qty",
    }

    filtered = json.loads(
        await run_tool(
            "list_sales_orders",
            {
                "status": 1,
                "customer_id": customer_id,
                "start_date": BIZ_DATE.isoformat(),
                "end_date": BIZ_DATE.isoformat(),
            },
            db,
        )
    )
    assert filtered["total"] == 0

    with pytest.raises(BizError) as excinfo:
        await run_tool("get_sales_order", {"order_id": 404}, db)
    assert excinfo.value.detail == "销售单不存在"


async def test_list_and_get_sales_return_payloads(db: AsyncSession) -> None:
    _warehouse_id, customer_id, sku_id = await _fixtures(db)
    seller = await make_user(db, "seller")
    seller_id = seller.id
    order = await _audited_order(db, seller_id, customer_id, sku_id)
    ret = json.loads(
        await run_tool(
            "create_sales_return",
            _return_args(order["id"], order["items"][0]["id"], qty="1"),
            db,
            actor_id=seller_id,
        )
    )

    listed = json.loads(await run_tool("list_sales_returns", {"keyword": "张三"}, db))
    assert listed["total"] == 1
    assert set(listed["rows"][0]) == {
        "id",
        "return_no",
        "sales_order_id",
        "sales_order_no",
        "customer_id",
        "customer_name",
        "return_date",
        "status",
        "status_text",
        "total_amount",
        "refund_amount",
    }
    assert listed["rows"][0]["return_no"] == ret["return_no"]

    detail = json.loads(
        await run_tool("get_sales_return", {"return_id": ret["id"]}, db)
    )
    assert detail["sales_order_no"] == order["order_no"]
    assert detail["item_count"] == 1
    assert detail["items"][0]["sales_order_item_id"] == order["items"][0]["id"]


# ------------------------------------------------------------- actor spoofing


async def test_model_cannot_spoof_operator_fields(db: AsyncSession) -> None:
    _warehouse_id, customer_id, sku_id = await _fixtures(db)
    seller = await make_user(db, "seller")
    seller_id = seller.id
    args = _order_args(customer_id, sku_id)

    for bad in ({"created_by": 99}, {"audited_by": 99}, {"actor_id": 99}, {"user_id": 99}):
        with pytest.raises(BizError) as excinfo:
            await run_tool("create_sales_order", {**args, **bad}, db, actor_id=seller_id)
        assert "参数不合法" in excinfo.value.detail

    created = json.loads(
        await run_tool("create_sales_order", args, db, actor_id=seller_id)
    )
    assert created["created_by"] == seller_id

    for bad in ({"created_by": 99}, {"audited_by": 99}, {"actor_id": 99}, {"user_id": 99}):
        with pytest.raises(BizError) as excinfo:
            await run_tool(
                "audit_sales_order",
                {"order_id": created["id"], **bad},
                db,
                actor_id=seller_id,
            )
        assert "参数不合法" in excinfo.value.detail

    await db.rollback()
    order = (
        await db.execute(
            select(SalesOrder)
            .where(SalesOrder.id == created["id"])
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert order.status == 0 and order.audited_by is None and order.created_by == seller_id


# --------------------------------------------------------------- summarizers


async def test_create_order_summary_names_customer_date_lines_and_total(
    db: AsyncSession,
) -> None:
    _warehouse_id, customer_id, sku_id = await _fixtures(db)
    summary = await get_meta("create_sales_order").summarizer(
        _order_args(customer_id, sku_id), TestSession
    )
    assert summary.startswith("新增销售单")
    assert "客户：张三宠物店" in summary
    assert "2026-12-11" in summary
    assert "共 1 行明细" in summary
    assert "总金额约 70.00（以服务端为准）" in summary
    assert "航空笼（60×45×50cm 灰色） 2×35.00" in summary

    # 散客只给名字：卡片必须显示名字而不是空白
    walk_in = await get_meta("create_sales_order").summarizer(
        _order_args(None, sku_id, customer_name="临时散客"), TestSession
    )
    assert "客户：散客（临时散客）" in walk_in


async def test_update_order_summary_shows_pending_customer_change(
    db: AsyncSession,
) -> None:
    _warehouse_id, customer_id, sku_id = await _fixtures(db)
    other = await make_customer(db, "李四宠物店")
    other_id = other.id
    seller = await make_user(db, "seller")
    seller_id = seller.id
    created = json.loads(
        await run_tool(
            "create_sales_order",
            _order_args(customer_id, sku_id),
            db,
            actor_id=seller_id,
        )
    )

    args = {**_order_args(other_id, sku_id, qty="3"), "order_id": created["id"]}
    summary = await get_meta("update_sales_order").summarizer(args, TestSession)
    assert summary.startswith("修改销售单")
    assert f"原单号：{created['order_no']}" in summary
    # 卡片必须展示即将写入的客户 B，并注明被替换的 A
    assert "客户：李四宠物店（原 张三宠物店）" in summary
    assert "总金额约 105.00（以服务端为准）" in summary

    same = await get_meta("update_sales_order").summarizer(
        {**_order_args(customer_id, sku_id), "order_id": created["id"]}, TestSession
    )
    assert "客户：张三宠物店，" in same
    assert "（原 " not in same

    updated = json.loads(await run_tool("update_sales_order", args, db))
    assert updated["customer_id"] == other_id
    assert updated["customer_name"] == "李四宠物店"


async def test_update_return_summary_shows_pending_original_order_change(
    db: AsyncSession,
) -> None:
    _warehouse_id, customer_id, sku_id = await _fixtures(db)
    seller = await make_user(db, "seller")
    seller_id = seller.id
    first = await _audited_order(db, seller_id, customer_id, sku_id)
    second = await _audited_order(db, seller_id, customer_id, sku_id)
    first_item_id = first["items"][0]["id"]
    second_item_id = second["items"][0]["id"]
    ret = json.loads(
        await run_tool(
            "create_sales_return",
            _return_args(first["id"], first_item_id, qty="1"),
            db,
            actor_id=seller_id,
        )
    )

    args = {
        "return_id": ret["id"],
        "sales_order_id": second["id"],
        "return_date": "2026-12-12",
        "items": [{"sales_order_item_id": second_item_id, "qty": "1"}],
    }
    summary = await get_meta("update_sales_return").summarizer(args, TestSession)
    assert summary.startswith("修改销售退货单")
    assert f"原单号：{ret['return_no']}" in summary
    # 原销售单可被改写：展示新单号并注明旧单号
    assert f"原销售单：{second['order_no']}（原 {first['order_no']}）" in summary
    assert "客户：张三宠物店" in summary

    same = await get_meta("update_sales_return").summarizer(
        {
            **args,
            "sales_order_id": first["id"],
            "items": [{"sales_order_item_id": first_item_id, "qty": "1"}],
        },
        TestSession,
    )
    assert f"原销售单：{first['order_no']}，" in same
    assert "（原 " not in same


async def test_audit_and_delete_summaries_state_the_effect(db: AsyncSession) -> None:
    _warehouse_id, customer_id, sku_id = await _fixtures(db)
    seller = await make_user(db, "seller")
    seller_id = seller.id
    order = await _audited_order(db, seller_id, customer_id, sku_id)
    ret = json.loads(
        await run_tool(
            "create_sales_return",
            _return_args(order["id"], order["items"][0]["id"], qty="1"),
            db,
            actor_id=seller_id,
        )
    )

    order_delete = await get_meta("delete_sales_order").summarizer(
        {"order_id": order["id"]}, TestSession
    )
    assert order["order_no"] in order_delete
    assert "张三宠物店" in order_delete
    assert "70.00" in order_delete
    assert "仅草稿可删除" in order_delete

    return_create = await get_meta("create_sales_return").summarizer(
        _return_args(order["id"], order["items"][0]["id"], qty="1"), TestSession
    )
    assert return_create.startswith("新增销售退货单")
    assert order["order_no"] in return_create
    assert "客户：张三宠物店" in return_create
    assert "航空笼（60×45×50cm 灰色） 1×35.00" in return_create
    assert "总金额约 35.00（以服务端为准）" in return_create

    return_audit = await get_meta("audit_sales_return").summarizer(
        {"return_id": ret["id"]}, TestSession
    )
    assert ret["return_no"] in return_audit
    assert order["order_no"] in return_audit
    assert "退款 35.00" in return_audit
    assert "审核后增加库存" in return_audit

    return_delete = await get_meta("delete_sales_return").summarizer(
        {"return_id": ret["id"]}, TestSession
    )
    assert ret["return_no"] in return_delete
    assert "仅草稿可删除" in return_delete


async def test_summaries_degrade_without_db_or_missing_args(db: AsyncSession) -> None:
    _warehouse_id, customer_id, sku_id = await _fixtures(db)
    seller = await make_user(db, "seller")
    seller_id = seller.id
    order = await _audited_order(db, seller_id, customer_id, sku_id)
    ret = json.loads(
        await run_tool(
            "create_sales_return",
            _return_args(order["id"], order["items"][0]["id"], qty="1"),
            db,
            actor_id=seller_id,
        )
    )

    # args 缺 sales_date / customer_id：待写入客户为散客，原客户注明在括号里
    partial_order = await get_meta("update_sales_order").summarizer(
        {"order_id": order["id"], "items": []},
        TestSession,
    )
    assert f"原单号：{order['order_no']}" in partial_order
    assert "客户：散客（未登记）（原 张三宠物店）" in partial_order
    assert "共 0 行明细" in partial_order

    partial_return = await get_meta("update_sales_return").summarizer(
        {"return_id": ret["id"], "return_date": "2026-12-12", "items": []},
        TestSession,
    )
    assert f"原单号：{ret['return_no']}" in partial_return
    assert f"原销售单：{order['order_no']}" in partial_return
    assert "客户：张三宠物店" in partial_return

    # 读库失败：仍返回非空降级文案，不抛错
    cases = [
        ("create_sales_order", _order_args(1, 1)),
        ("update_sales_order", {**_order_args(1, 1), "order_id": 7}),
        ("delete_sales_order", {"order_id": 7}),
        ("audit_sales_order", {"order_id": 7}),
        ("create_sales_return", _return_args(7, 7)),
        ("update_sales_return", {**_return_args(7, 7), "return_id": 7}),
        ("delete_sales_return", {"return_id": 7}),
        ("audit_sales_return", {"return_id": 7}),
    ]
    for name, args in cases:
        summary = await get_meta(name).summarizer(args, _BrokenSessionFactory())
        assert isinstance(summary, str) and summary.strip(), name


async def test_summaries_tolerate_malformed_args() -> None:
    malformed = {
        "customer_id": 1,
        "sales_date": "2026-12-11",
        "pay_method": "cash",
        "items": "oops",
    }
    create_summary = await get_meta("create_sales_order").summarizer(
        malformed, _BrokenSessionFactory()
    )
    assert isinstance(create_summary, str)
    assert "共 0 行明细" in create_summary

    return_summary = await get_meta("create_sales_return").summarizer(
        {"sales_order_id": 1, "return_date": "2026-12-12", "items": "oops"},
        _BrokenSessionFactory(),
    )
    assert isinstance(return_summary, str)
    assert "共 0 行明细" in return_summary
