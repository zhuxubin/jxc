"""Cross-domain regression for the chatbot agent (Task 5).

One real chain through the graph, across four tool domains:

    get_supplier_options → create_supplier            (base data, write)
                         → create_product (+SKU)      (base data, write)
                         → search_skus                (base data, read)
                         → create_purchase_order      (purchase, write)
                         → audit_purchase_order       (purchase, write → stock)
                         → list_stock                 (stock, read)

Every write pauses on its **own** interrupt and only touches the DB after an
explicit approve; the operator recorded in ``created_by`` / ``audited_by`` is the
logged-in user (never model-supplied), and approving the purchase audit is what
increases stock. A rejected write is never executed and the chain does not
continue by itself.

The 65-tool metadata contract is pinned separately in
``test_agent_registry_contract.py``; this file only re-anchors the total so a
tool accidentally added/removed while touching this chain fails here too.
"""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.graph import build_graph
from app.agent.state import PendingAction
from app.agent.tools import get_meta, run_tool
from app.agent.tools.base import _TOOLS
from app.models import Product, PurchaseOrder, Stock, StockLog, Supplier
from tests.conftest import TestSession
from tests.factories import (
    make_category,
    make_product,
    make_sku,
    make_supplier,
    make_user,
    make_warehouse,
)

BIZ_DATE = "2026-12-11"
SUPPLIER_NAME = "杭州宠物"
PRODUCT_NAME = "航空笼"


# --------------------------------------------------------------------- fakes


class _FlowLLM:
    """Scripted model that also captures each tool's JSON result.

    A step is ``step(results) -> AIMessage``; ``results`` maps a tool name to the
    payload of its last ``ToolMessage``, so a later step can reference ids the
    earlier steps created — the same way a real model rebuilds context from tool
    output. ``calls`` counts model invocations so a test can prove the graph did
    not silently take extra steps.
    """

    def __init__(self, steps: list[Any]) -> None:
        self.steps = list(steps)
        self.i = 0
        self.calls = 0
        self.results: dict[str, Any] = {}

    def bind_tools(self, tools):  # noqa: ANN001 — signature parity with ChatOpenAI
        return self

    async def ainvoke(self, messages, config=None):  # noqa: ANN001
        names = {
            call["id"]: call["name"]
            for msg in messages
            if isinstance(msg, AIMessage)
            for call in msg.tool_calls
        }
        for msg in messages:
            if not isinstance(msg, ToolMessage) or msg.tool_call_id not in names:
                continue
            try:
                self.results[names[msg.tool_call_id]] = json.loads(msg.content)
            except (TypeError, ValueError):
                pass  # plain-text answers (cancel / permission / error)
        step = self.steps[self.i]
        self.i += 1
        self.calls += 1
        return step(self.results)


def _tool_call(name: str, args: dict, cid: str) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": args, "id": cid, "type": "tool_call"}],
    )


async def _allow_all(user_id: int, required_perm: str | None) -> bool:
    return True


def _graph(llm: _FlowLLM):
    return build_graph(
        checkpointer=InMemorySaver(),
        llm=llm,
        tools=(get_meta, run_tool),
        authorize=_allow_all,
        session_factory=TestSession,
    )


def _state(text: str) -> dict:
    return {
        "messages": [HumanMessage(content=text)],
        "pending_action": None,
        "iterations": 0,
    }


async def _rows(model: type[Any]) -> list[Any]:
    """Read committed rows through a fresh session (no stale identity map)."""
    async with TestSession() as session:
        return list((await session.execute(select(model))).scalars().all())


async def _drive(
    g: Any,
    cfg: dict,
    state: dict,
    expected: list[str],
    gate,
) -> tuple[dict, list[str]]:
    """Run one turn, approving every interrupt, asserting DB state at each gate.

    ``gate(name)`` runs **before** the resume, i.e. while the write is still
    pending and must not yet be in the DB.
    """
    res = await g.ainvoke(state, cfg)
    remaining = list(expected)
    seen: list[str] = []
    while "__interrupt__" in res:
        pending = PendingAction(**res["pending_action"])
        assert remaining and pending.tool_name == remaining[0], pending.tool_name
        assert pending.summary.strip()
        await gate(pending.tool_name)
        remaining.pop(0)
        seen.append(pending.tool_name)
        res = await g.ainvoke(Command(resume={"decision": "approve"}), cfg)
    assert remaining == [], f"以下写操作没有独立中断: {remaining}"
    return res, seen


# ------------------------------------------------------------------ the chain


async def test_cross_domain_flow_gates_each_write_then_stock_increases(
    db: AsyncSession,
) -> None:
    category = await make_category(db)
    await make_warehouse(db)  # 默认仓库：审核采购单时入账到这里
    await make_supplier(db, "上海宠物")  # 已存在，options 解析用
    buyer = await make_user(db, "buyer")
    buyer_id = buyer.id

    llm = _FlowLLM(
        [
            # 第一轮：解析供应商 → 建供应商 → 建带 SKU 的商品 → 解析 SKU
            lambda _r: _tool_call("get_supplier_options", {}, "c1"),
            lambda _r: _tool_call(
                "create_supplier",
                {"name": SUPPLIER_NAME, "contact": "王经理", "phone": "13800000000"},
                "c2",
            ),
            lambda _r: _tool_call(
                "create_product",
                {
                    "code": "P900",
                    "name": PRODUCT_NAME,
                    "category_id": category.id,
                    "skus": [
                        {
                            "code": "S900",
                            "spec": "60×45×50cm 灰色",
                            "purchase_unit": "箱",
                            "purchase_ratio": "6",
                            "purchase_price": "120",
                            "retail_price": "200",
                        }
                    ],
                },
                "c3",
            ),
            lambda _r: _tool_call("search_skus", {"keyword": PRODUCT_NAME}, "c4"),
            lambda _r: AIMessage(content="供应商与商品已就绪"),
            # 第二轮：开采购单 → 审核（入库） → 查库存
            lambda r: _tool_call(
                "create_purchase_order",
                {
                    "supplier_id": r["create_supplier"]["id"],
                    "order_date": BIZ_DATE,
                    "items": [
                        {
                            "sku_id": r["search_skus"]["rows"][0]["id"],
                            "qty": "2",
                            "unit_price": "120",
                        }
                    ],
                },
                "c5",
            ),
            lambda r: _tool_call(
                "audit_purchase_order",
                {"order_id": r["create_purchase_order"]["id"]},
                "c6",
            ),
            lambda _r: _tool_call("list_stock", {"keyword": PRODUCT_NAME}, "c7"),
            lambda _r: AIMessage(content="流程完成：采购入库已完成"),
        ]
    )
    g = _graph(llm)
    cfg = {"configurable": {"thread_id": "t-cross-domain", "user_id": buyer_id}}

    async def _gate(name: str) -> None:
        suppliers = [row.name for row in await _rows(Supplier)]
        products = await _rows(Product)
        orders = await _rows(PurchaseOrder)
        logs = await _rows(StockLog)
        stock = await _rows(Stock)
        if name == "create_supplier":
            # 读工具（options）已跑完，写操作被拦在中断处：库里只有预置供应商
            assert suppliers == ["上海宠物"]
        elif name == "create_product":
            assert suppliers == ["上海宠物", SUPPLIER_NAME]
            assert products == []
        elif name == "create_purchase_order":
            assert orders == [] and logs == [] and stock == []
        elif name == "audit_purchase_order":
            assert [order.status for order in orders] == [0]
            assert orders[0].audited_by is None and orders[0].audited_at is None
            assert logs == [] and stock == []
        else:  # pragma: no cover — a new interrupt on a read would surface here
            raise AssertionError(f"意外中断: {name}")

    res1, seen1 = await _drive(
        g,
        cfg,
        _state("从杭州宠物采购 2 箱航空笼，先把供应商和商品建好"),
        ["create_supplier", "create_product"],
        _gate,
    )
    assert res1["pending_action"] is None
    assert res1["messages"][-1].content == "供应商与商品已就绪"

    # 解析结果：预置供应商出现在 options 里；新建供应商/商品落库且被 search_skus 解析到
    options = llm.results["get_supplier_options"]
    assert [row["name"] for row in options["rows"]] == ["上海宠物"]
    created_supplier = llm.results["create_supplier"]
    assert created_supplier["name"] == SUPPLIER_NAME and created_supplier["status"] == 1
    created_product = llm.results["create_product"]
    assert created_product["name"] == PRODUCT_NAME and created_product["sku_count"] == 1
    sku_rows = llm.results["search_skus"]["rows"]
    assert len(sku_rows) == 1
    assert sku_rows[0]["id"] == created_product["skus"][0]["id"]
    assert sku_rows[0]["product_name"] == PRODUCT_NAME
    assert (sku_rows[0]["purchase_unit"], sku_rows[0]["purchase_ratio"]) == ("箱", 6.0)

    res2, seen2 = await _drive(
        g,
        cfg,
        _state("就按 2 箱、每箱 120 元开采购单，然后审核入库"),
        ["create_purchase_order", "audit_purchase_order"],
        _gate,
    )
    assert res2["pending_action"] is None
    assert res2["messages"][-1].content == "流程完成：采购入库已完成"

    # 四次写操作各自独立中断，顺序即业务顺序
    assert seen1 + seen2 == [
        "create_supplier",
        "create_product",
        "create_purchase_order",
        "audit_purchase_order",
    ]

    order = llm.results["create_purchase_order"]
    audited = llm.results["audit_purchase_order"]
    assert order["id"] == audited["id"] and audited["status"] == 1
    # 操作人来自登录态，模型无法伪造
    assert order["created_by"] == buyer_id
    assert audited["audited_by"] == buyer_id
    assert audited["supplier_name"] == SUPPLIER_NAME
    assert "增加库存" in audited["stock_effect"]

    # 审核后库存增加：2 箱 × 6 = 12 个
    stock_rows = llm.results["list_stock"]["rows"]
    assert len(stock_rows) == 1
    assert stock_rows[0]["sku_id"] == sku_rows[0]["id"]
    assert (stock_rows[0]["product_name"], stock_rows[0]["sku_code"]) == (
        PRODUCT_NAME,
        "S900",
    )
    assert stock_rows[0]["qty"] == 12.0
    assert stock_rows[0]["unit"] == "个"

    db_orders = await _rows(PurchaseOrder)
    assert [row.status for row in db_orders] == [1]
    assert (db_orders[0].created_by, db_orders[0].audited_by) == (buyer_id, buyer_id)
    db_stock = await _rows(Stock)
    assert [(row.sku_id, row.qty) for row in db_stock] == [
        (sku_rows[0]["id"], Decimal("12"))
    ]
    db_logs = await _rows(StockLog)
    assert len(db_logs) == 1
    assert (db_logs[0].biz_type, db_logs[0].biz_no) == ("采购入库", order["order_no"])
    assert db_logs[0].change_qty == Decimal("12") and db_logs[0].created_by == buyer_id


# --------------------------------------------------------------- reject path


async def test_rejected_write_is_not_executed_and_chain_stops(
    db: AsyncSession,
) -> None:
    category = await make_category(db)
    await make_warehouse(db)
    supplier = await make_supplier(db, SUPPLIER_NAME)
    product = await make_product(
        db, code="P001", name=PRODUCT_NAME, category_id=category.id
    )
    sku = await make_sku(
        db,
        product,
        code="S001",
        spec="60×45×50cm 灰色",
        purchase_unit="箱",
        purchase_ratio="6",
        purchase_price="120",
    )
    buyer = await make_user(db, "buyer")
    buyer_id = buyer.id

    llm = _FlowLLM(
        [
            # 读工具照常执行（不需要确认）
            lambda _r: _tool_call("search_skus", {"keyword": PRODUCT_NAME}, "c1"),
            lambda r: _tool_call(
                "create_purchase_order",
                {
                    "supplier_id": supplier.id,
                    "order_date": BIZ_DATE,
                    "items": [
                        {
                            "sku_id": r["search_skus"]["rows"][0]["id"],
                            "qty": "2",
                            "unit_price": "120",
                        }
                    ],
                },
                "c2",
            ),
            lambda _r: AIMessage(content="已取消开单，未改动任何数据"),
        ]
    )
    g = _graph(llm)
    cfg = {"configurable": {"thread_id": "t-cross-reject", "user_id": buyer_id}}

    res = await g.ainvoke(_state("开一张采购单"), cfg)

    assert "__interrupt__" in res
    pending = PendingAction(**res["pending_action"])
    assert pending.tool_name == "create_purchase_order"
    assert pending.required_perm == "purchase:order:add"
    assert SUPPLIER_NAME in pending.summary
    assert await _rows(PurchaseOrder) == []

    res2 = await g.ainvoke(Command(resume={"decision": "reject"}), cfg)

    assert res2["pending_action"] is None
    answers = [m for m in res2["messages"] if isinstance(m, ToolMessage)]
    # 读工具（c1）照常返回结果，被拒的写操作（c2）得到取消答复
    assert [m.tool_call_id for m in answers] == ["c1", "c2"]
    assert "取消" in answers[-1].content
    assert res2["messages"][-1].content == "已取消开单，未改动任何数据"
    # 图没有偷偷补跑被拒的写操作（也没接着跑审核）
    assert llm.calls == 3

    # 被拒后库里没有任何单据/库存变化
    assert await _rows(PurchaseOrder) == []
    assert await _rows(StockLog) == []
    assert await _rows(Stock) == []

    # 用库存工具复核：规格存在但现存量为 0
    async with TestSession() as session:
        payload = json.loads(
            await run_tool("list_stock", {"keyword": PRODUCT_NAME}, session)
        )
    assert payload["total"] == 1
    assert payload["rows"][0]["sku_id"] == sku.id
    assert payload["rows"][0]["qty"] == 0.0


def test_registry_still_holds_65_tools() -> None:
    """Cheap re-anchor; the exact per-tool contract lives in the registry test."""
    assert len(_TOOLS) == 65
