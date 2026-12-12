"""Tests for the LangGraph agent (Task 4).

All tests inject fake LLM / fake tools / fake authorize so they never touch the
network or a real LLM, and (except where noted) never need MySQL. The graph's
own interrupt/resume logic is exercised with an in-memory checkpointer; the
real MySQL checkpointer is covered by ``tests/test_checkpointer.py``.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

import pytest
from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_openai.chat_models.base import _convert_message_to_dict
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from pydantic import BaseModel, ConfigDict

from app.agent.graph import (
    MAX_TOOL_ITERATIONS,
    _summarize,
    build_graph,
    invoke_new_message,
    invoke_resume,
)
from app.agent.state import PendingAction
from app.agent.tools.base import _TOOLS, ToolMeta, get_meta, run_tool
from app.core.errors import BizError
from app.models import Menu, Role
from tests.conftest import TestSession


# --------------------------------------------------------------------------- #
# Fakes
# --------------------------------------------------------------------------- #


class FakeLLM:
    """Returns scripted AIMessages; optionally carries tool_calls."""

    def __init__(self, script: list[AIMessage]) -> None:
        self.script = list(script)
        self.i = 0
        self.received: list[list] = []

    def bind_tools(self, tools):  # noqa: ANN001 — signature parity with ChatOpenAI
        return self

    async def ainvoke(self, messages, config=None):  # noqa: ANN001
        self.received.append(list(messages))
        msg = self.script[self.i]
        self.i += 1
        return msg


@asynccontextmanager
async def _noop_session():
    """Yield a dummy session so fake tools / fake authorize skip MySQL."""
    yield None


class FakeTools:
    """In-memory tool registry: records side effects, can raise on demand."""

    def __init__(self) -> None:
        self.metas: dict[str, ToolMeta] = {}
        self.calls: list[tuple[str, dict]] = []
        self.actors: list[Any] = []

    def register(
        self,
        name: str,
        *,
        kind: str = "write",
        required_perm: str | None = None,
        needs_actor: bool = False,
        any_of_perms: list[str] | None = None,
        summarizer: Any = None,
    ) -> None:
        self.metas[name] = ToolMeta(
            name=name,
            description=name,
            required_perm=required_perm,
            kind=kind,  # type: ignore[arg-type]
            needs_actor=needs_actor,
            any_of_perms=any_of_perms,
            summarizer=summarizer,
        )

    def get_meta(self, name: str) -> ToolMeta:
        return self.metas[name]

    async def run_tool(
        self, name: str, args: dict, db: Any, *, actor_id: Any = None
    ) -> str:
        self.calls.append((name, dict(args)))
        self.actors.append(actor_id)
        return f"已执行 {name}"

    def pair(self) -> tuple:
        return (self.get_meta, self.run_tool)


def _tool_call(name: str, args: dict, cid: str = "tc-1") -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": args, "id": cid, "type": "tool_call"}],
    )


def _assert_valid_tool_sequence(messages: list) -> None:
    """Assert the OpenAI tool-call contract on a full message list.

    An ``AIMessage`` carrying ``tool_calls`` MUST be followed by one
    ``ToolMessage`` per call id — otherwise an OpenAI-compatible API rejects
    the request with "assistant message with 'tool_calls' must be followed by
    tool messages" (the exact 400 the reject branch used to trigger). Every
    message is also round-tripped through langchain-openai's real serializer
    so a payload the SDK cannot express fails the test.
    """
    for msg in messages:
        _convert_message_to_dict(msg)
    for idx, msg in enumerate(messages):
        if not (isinstance(msg, AIMessage) and msg.tool_calls):
            continue
        expected = {call["id"] for call in msg.tool_calls}
        answered: set[str] = set()
        for follower in messages[idx + 1:]:
            if not isinstance(follower, ToolMessage):
                break
            answered.add(follower.tool_call_id)
        assert expected <= answered, f"未被应答的 tool_call: {expected - answered}"


async def _allow_all(user_id: int, required_perm: str | None) -> bool:
    return True


def _make_graph(
    llm: FakeLLM,
    tools: FakeTools,
    *,
    authorize=None,
    checkpointer=None,
):
    if authorize is None:
        authorize = _allow_all
    return build_graph(
        checkpointer=checkpointer or InMemorySaver(),
        llm=llm,
        tools=tools.pair(),
        authorize=authorize,
        session_factory=_noop_session,
    )


# --------------------------------------------------------------------------- #
# 1. No tool_call → ends, final message preserved
# --------------------------------------------------------------------------- #


async def test_no_tool_call_ends():
    llm = FakeLLM([AIMessage(content="你好")])
    tools = FakeTools()
    g = _make_graph(llm, tools)

    res = await g.ainvoke(
        {"messages": [HumanMessage(content="hi")], "pending_action": None, "iterations": 0},
        {"configurable": {"thread_id": "t-noop", "user_id": 1}},
    )

    assert isinstance(res, dict)
    assert res["messages"][-1].content == "你好"
    assert res.get("pending_action") is None
    assert "__interrupt__" not in res


# --------------------------------------------------------------------------- #
# 2. Write tool: interrupt → approve executes, reject does not
# --------------------------------------------------------------------------- #


async def test_write_tool_approve_executes_side_effect():
    tools = FakeTools()
    tools.register("create_x", kind="write", required_perm="x:add")
    # 1st agent call → tool_call; after approve executes → agent says done.
    llm = FakeLLM([_tool_call("create_x", {"name": "a"}), AIMessage(content="已完成")])
    g = _make_graph(llm, tools)
    cfg = {"configurable": {"thread_id": "t-approve", "user_id": 1}}

    res = await g.ainvoke(
        {"messages": [HumanMessage(content="go")], "pending_action": None, "iterations": 0},
        cfg,
    )

    # First invoke: paused for confirmation, side effect NOT executed yet.
    assert "__interrupt__" in res
    pa = PendingAction(**res["pending_action"])
    assert pa.tool_name == "create_x"
    assert pa.required_perm == "x:add"
    assert tools.calls == []

    res2 = await g.ainvoke(Command(resume={"decision": "approve"}), cfg)
    assert tools.calls == [("create_x", {"name": "a"})]
    assert res2["pending_action"] is None
    assert res2["messages"][-1].content == "已完成"


async def test_write_tool_reject_does_not_execute_side_effect():
    tools = FakeTools()
    tools.register("create_y", kind="write", required_perm="y:add")
    llm = FakeLLM(
        [_tool_call("create_y", {"name": "b"}), AIMessage(content="好的")]
    )
    g = _make_graph(llm, tools)
    cfg = {"configurable": {"thread_id": "t-reject", "user_id": 1}}

    res = await g.ainvoke(
        {"messages": [HumanMessage(content="go")], "pending_action": None, "iterations": 0},
        cfg,
    )
    assert "__interrupt__" in res
    assert tools.calls == []

    res2 = await g.ainvoke(Command(resume={"decision": "reject"}), cfg)
    assert tools.calls == []
    assert res2["pending_action"] is None
    contents = [m.content for m in res2["messages"]]
    assert any("已取消" in c for c in contents)


async def test_write_tool_unknown_decision_does_not_execute():
    """Fail-safe: a decision other than 'approve' must NOT execute the write."""
    tools = FakeTools()
    tools.register("create_x", kind="write", required_perm="x:add")
    llm = FakeLLM([_tool_call("create_x", {"name": "a"}), AIMessage(content="好的")])
    g = _make_graph(llm, tools)
    cfg = {"configurable": {"thread_id": "t-unknown", "user_id": 1}}

    res = await g.ainvoke(
        {"messages": [HumanMessage(content="go")], "pending_action": None, "iterations": 0},
        cfg,
    )
    assert "__interrupt__" in res
    assert tools.calls == []

    res2 = await g.ainvoke(Command(resume={"decision": "maybe"}), cfg)
    assert tools.calls == []
    assert res2["pending_action"] is None
    contents = [m.content for m in res2["messages"]]
    assert any("已取消" in c for c in contents)


async def test_write_tool_none_decision_does_not_execute():
    """Fail-safe: a None decision (unexpected payload) must NOT execute."""
    tools = FakeTools()
    tools.register("create_y", kind="write", required_perm="y:add")
    llm = FakeLLM([_tool_call("create_y", {"name": "b"}), AIMessage(content="好的")])
    g = _make_graph(llm, tools)
    cfg = {"configurable": {"thread_id": "t-none", "user_id": 1}}

    await g.ainvoke(
        {"messages": [HumanMessage(content="go")], "pending_action": None, "iterations": 0},
        cfg,
    )
    assert tools.calls == []

    res2 = await g.ainvoke(Command(resume={"decision": None}), cfg)
    assert tools.calls == []
    assert res2["pending_action"] is None
    contents = [m.content for m in res2["messages"]]
    assert any("已取消" in c for c in contents)


async def test_write_tool_approve_with_edits_overrides_args():
    tools = FakeTools()
    tools.register("create_z", kind="write", required_perm="z:add")
    llm = FakeLLM([_tool_call("create_z", {"name": "orig"}), AIMessage(content="done")])
    g = _make_graph(llm, tools)
    cfg = {"configurable": {"thread_id": "t-edits", "user_id": 1}}

    await g.ainvoke(
        {"messages": [HumanMessage(content="go")], "pending_action": None, "iterations": 0},
        cfg,
    )
    await g.ainvoke(
        Command(resume={"decision": "approve", "edits": {"name": "edited"}}), cfg
    )
    assert tools.calls == [("create_z", {"name": "edited"})]


# --------------------------------------------------------------------------- #
# 3. No permission → no interrupt, no execution, no-perm text present
# --------------------------------------------------------------------------- #


async def test_no_permission_no_interrupt():
    tools = FakeTools()
    tools.register("create_x", kind="write", required_perm="x:add")
    llm = FakeLLM([_tool_call("create_x", {"name": "a"})])

    async def _deny(user_id: int, required_perm: str | None) -> bool:
        return False

    g = _make_graph(llm, tools, authorize=_deny)
    cfg = {"configurable": {"thread_id": "t-noperm", "user_id": 1}}

    res = await g.ainvoke(
        {"messages": [HumanMessage(content="go")], "pending_action": None, "iterations": 0},
        cfg,
    )

    assert "__interrupt__" not in res
    assert res["pending_action"] is None
    assert tools.calls == []
    contents = [m.content for m in res["messages"]]
    assert any("x:add" in c and "权限" in c for c in contents)


async def test_read_tool_no_permission_not_executed():
    """Read tools are RBAC-checked (Spec §7.3): deny → tool NOT run, no
    interrupt, pending cleared, message carries the permission code."""
    tools = FakeTools()
    tools.register("list_menus", kind="read", required_perm="system:menu:list")
    llm = FakeLLM([_tool_call("list_menus", {})])

    async def _deny(user_id: int, required_perm: str | None) -> bool:
        return False

    g = _make_graph(llm, tools, authorize=_deny)
    cfg = {"configurable": {"thread_id": "t-read-noperm", "user_id": 1}}

    res = await g.ainvoke(
        {"messages": [HumanMessage(content="go")], "pending_action": None, "iterations": 0},
        cfg,
    )

    assert "__interrupt__" not in res
    assert res["pending_action"] is None
    assert tools.calls == []
    contents = [m.content for m in res["messages"]]
    assert any("system:menu:list" in c and "权限" in c for c in contents)


# --------------------------------------------------------------------------- #
# 4. BizError from tool → caught, loops back, no 500
# --------------------------------------------------------------------------- #


async def test_bizerror_caught_and_loops_back():
    tools = FakeTools()
    tools.register("create_x", kind="write", required_perm="x:add")

    async def _run_tool(name: str, args: dict, db: Any, *, actor_id: Any = None) -> str:
        tools.calls.append((name, dict(args)))
        raise BizError("角色编码已存在")

    llm = FakeLLM([_tool_call("create_x", {"name": "a"}), AIMessage(content="出错了，换个编码")])
    # Build a graph whose run_tool raises BizError; the rest uses fakes.
    g2 = build_graph(
        checkpointer=InMemorySaver(),
        llm=llm,
        tools=(tools.get_meta, _run_tool),
        authorize=lambda uid, perm: _async_true(),
        session_factory=_noop_session,
    )
    cfg = {"configurable": {"thread_id": "t-bizerr", "user_id": 1}}

    await g2.ainvoke(
        {"messages": [HumanMessage(content="go")], "pending_action": None, "iterations": 0},
        cfg,
    )
    # Resume approve → tool raises BizError → execute_action catches → loops to agent.
    res2 = await g2.ainvoke(Command(resume={"decision": "approve"}), cfg)

    assert res2["messages"][-1].content == "出错了，换个编码"
    contents = [m.content for m in res2["messages"]]
    assert any("角色编码已存在" in c for c in contents)


async def _async_true() -> bool:
    return True


# --------------------------------------------------------------------------- #
# 5. LLM loops on a read tool → terminates at MAX_TOOL_ITERATIONS
# --------------------------------------------------------------------------- #


async def test_max_iterations_terminates():
    tools = FakeTools()
    tools.register("list_x", kind="read", required_perm=None)
    # LLM keeps asking for the read tool; read tools don't interrupt.
    llm = FakeLLM([_tool_call("list_x", {}, cid=f"tc-{i}") for i in range(MAX_TOOL_ITERATIONS + 5)])
    g = _make_graph(llm, tools)
    cfg = {"configurable": {"thread_id": "t-max", "user_id": 1}}

    res = await g.ainvoke(
        {"messages": [HumanMessage(content="go")], "pending_action": None, "iterations": 0},
        cfg,
    )

    # Terminated without raising / hanging.
    assert "__interrupt__" not in res
    assert res["pending_action"] is None
    contents = [m.content for m in res["messages"]]
    assert any("超限" in c for c in contents)
    # The read tool ran at most MAX times (cap stops execution).
    assert len(tools.calls) <= MAX_TOOL_ITERATIONS


# --------------------------------------------------------------------------- #
# Integration: real MySQL checkpointer + real RBAC lookup with a real superuser
# --------------------------------------------------------------------------- #


async def test_real_checkpointer_interrupt_with_superuser(db):
    """End-to-end with the production checkpointer and authorize (real DB).

    A real superuser is created via the ``db`` fixture; the graph uses the real
    MySQL checkpointer and the real ``_default_authorize`` (which opens its own
    ``SessionLocal``). Only the LLM and the tool execution are faked, so this
    validates that dict ``pending_action`` round-trips through MySQL and that
    the real user lookup authorizes a superuser.
    """
    from app.agent.checkpointer import get_checkpointer
    from tests.factories import make_user

    su = await make_user(db, "su-graph", superuser=True)

    tools = FakeTools()
    tools.register("create_x", kind="write", required_perm="x:add")
    llm = FakeLLM([_tool_call("create_x", {"name": "a"}), AIMessage(content="已完成")])

    # Real checkpointer + real authorize + real session factory; fake llm/tools.
    g = build_graph(checkpointer=get_checkpointer(), llm=llm, tools=tools.pair())
    cfg = {"configurable": {"thread_id": "t-real-su", "user_id": su.id}}

    res = await g.ainvoke(
        {"messages": [HumanMessage(content="go")], "pending_action": None, "iterations": 0},
        cfg,
    )
    assert "__interrupt__" in res
    assert PendingAction(**res["pending_action"]).tool_name == "create_x"
    assert tools.calls == []

    res2 = await g.ainvoke(Command(resume={"decision": "approve"}), cfg)
    assert tools.calls == [("create_x", {"name": "a"})]
    assert res2["messages"][-1].content == "已完成"


# --------------------------------------------------------------------------- #
# Lazy construction: importing the module must not build a ChatOpenAI.
# (Collection already imports the module; if it constructed the LLM with an
# empty ARK_API_KEY the SDK would raise and this module would fail to collect.)
# --------------------------------------------------------------------------- #


def test_module_import_does_not_construct_llm():
    import app.agent.graph as graph_mod  # noqa: F401

    assert hasattr(graph_mod, "build_graph")
    assert hasattr(graph_mod, "invoke_new_message")
    assert hasattr(graph_mod, "invoke_resume")


# --------------------------------------------------------------------------- #
# Final-review regressions: tool-call sequence validity, arg validation,
# semantic summaries.
# --------------------------------------------------------------------------- #


async def test_reject_answers_tool_call_with_tool_message():
    """C-1: reject must answer the gated tool_call with a ToolMessage.

    The old implementation returned ``AIMessage("已取消该操作")``, leaving the
    tool_call unanswered; the subsequent agent call then sent
    ``[Human, AI(tool_calls), AI(text)]`` to the model, which real
    OpenAI-compatible APIs reject with a 400.
    """
    tools = FakeTools()
    tools.register("create_y", kind="write", required_perm="y:add")
    llm = FakeLLM(
        [
            _tool_call("create_y", {"name": "b"}, cid="call_reject"),
            AIMessage(content="好的，已取消"),
        ]
    )
    g = _make_graph(llm, tools)
    cfg = {"configurable": {"thread_id": "t-reject-seq", "user_id": 1}}

    res = await g.ainvoke(
        {"messages": [HumanMessage(content="go")], "pending_action": None, "iterations": 0},
        cfg,
    )
    assert "__interrupt__" in res
    assert PendingAction(**res["pending_action"]).tool_call_id == "call_reject"

    res2 = await g.ainvoke(Command(resume={"decision": "reject"}), cfg)

    assert tools.calls == []
    messages = res2["messages"]
    tool_msgs = [m for m in messages if isinstance(m, ToolMessage)]
    assert [m.tool_call_id for m in tool_msgs] == ["call_reject"]
    assert "取消" in tool_msgs[0].content
    # The pending tool call is the AI message right before the answer, and the
    # agent still produced the natural-language reply afterwards.
    assert messages[-1].content == "好的，已取消"
    assert not isinstance(messages[-1], ToolMessage)
    _assert_valid_tool_sequence(messages)


async def test_parallel_read_tool_calls_execute_sequentially():
    """C-2: several read tool_calls in one AIMessage run in order, each answered."""
    tools = FakeTools()
    tools.register("list_roles", kind="read", required_perm=None)
    tools.register("list_menus", kind="read", required_perm=None)
    parallel = AIMessage(
        content="",
        tool_calls=[
            {"name": "list_roles", "args": {}, "id": "p1", "type": "tool_call"},
            {"name": "list_menus", "args": {"page": 2}, "id": "p2", "type": "tool_call"},
        ],
    )
    llm = FakeLLM([parallel, AIMessage(content="角色和菜单都查到了")])
    g = _make_graph(llm, tools)
    cfg = {"configurable": {"thread_id": "t-parallel-read", "user_id": 1}}

    res = await g.ainvoke(
        {"messages": [HumanMessage(content="查角色和菜单")], "pending_action": None, "iterations": 0},
        cfg,
    )

    assert "__interrupt__" not in res
    assert res["pending_action"] is None
    assert tools.calls == [("list_roles", {}), ("list_menus", {"page": 2})]
    tool_msgs = [m for m in res["messages"] if isinstance(m, ToolMessage)]
    assert [m.tool_call_id for m in tool_msgs] == ["p1", "p2"]
    assert tool_msgs[0].content == "已执行 list_roles"
    assert tool_msgs[1].content == "已执行 list_menus"
    assert res["messages"][-1].content == "角色和菜单都查到了"
    _assert_valid_tool_sequence(res["messages"])


async def test_parallel_batch_with_write_is_refused():
    """C-2: 批量里含写工具 → 整批拒绝执行，写操作仍需逐个提出并确认。"""
    tools = FakeTools()
    tools.register("list_roles", kind="read", required_perm=None)
    tools.register("create_role", kind="write", required_perm=None)
    batch = AIMessage(
        content="",
        tool_calls=[
            {"name": "list_roles", "args": {}, "id": "w1", "type": "tool_call"},
            {
                "name": "create_role",
                "args": {"name": "x", "code": "x"},
                "id": "w2",
                "type": "tool_call",
            },
        ],
    )
    llm = FakeLLM([batch, AIMessage(content="请一次说一个操作")])
    g = _make_graph(llm, tools)
    cfg = {"configurable": {"thread_id": "t-parallel-write", "user_id": 1}}

    res = await g.ainvoke(
        {"messages": [HumanMessage(content="查角色并建一个角色")], "pending_action": None, "iterations": 0},
        cfg,
    )

    assert "__interrupt__" not in res
    assert res["pending_action"] is None
    assert tools.calls == []  # nothing executed, not even the read
    tool_msgs = [m for m in res["messages"] if isinstance(m, ToolMessage)]
    assert [m.tool_call_id for m in tool_msgs] == ["w1", "w2"]
    assert all("一次只能处理一个操作" in m.content for m in tool_msgs)
    assert res["messages"][-1].content == "请一次说一个操作"
    _assert_valid_tool_sequence(res["messages"])


async def test_parallel_read_batch_denied_when_any_perm_missing():
    """C-2: 任一只读工具缺权限 → 整批不执行，返回权限提示并结束。"""
    tools = FakeTools()
    tools.register("list_roles", kind="read", required_perm="system:role:list")
    tools.register("list_menus", kind="read", required_perm="system:menu:list")
    parallel = AIMessage(
        content="",
        tool_calls=[
            {"name": "list_roles", "args": {}, "id": "d1", "type": "tool_call"},
            {"name": "list_menus", "args": {}, "id": "d2", "type": "tool_call"},
        ],
    )
    llm = FakeLLM([parallel])

    async def authorize(user_id: int, perm: str | None) -> bool:
        return perm != "system:menu:list"

    g = _make_graph(llm, tools, authorize=authorize)
    cfg = {"configurable": {"thread_id": "t-parallel-denied", "user_id": 1}}

    res = await g.ainvoke(
        {"messages": [HumanMessage(content="查角色和菜单")], "pending_action": None, "iterations": 0},
        cfg,
    )

    assert tools.calls == []
    assert res["messages"][-1].content == "你没有『system:menu:list』权限，无法执行该操作"


async def test_invalid_tool_args_become_tool_message_not_500(monkeypatch):
    """I-1: schema-invalid args → BizError → ToolMessage, tool never called."""
    calls: list[dict] = []

    class _Schema(BaseModel):
        model_config = ConfigDict(extra="forbid")

        code: str

    async def _fn(db: Any, **kwargs: Any) -> str:  # noqa: ANN001
        calls.append(kwargs)
        return "已创建"

    tools = FakeTools()
    tools.register("create_bad", kind="write", required_perm="x:add")
    # Register a real tool (real args_schema) so run_tool's validation runs.
    monkeypatch.setitem(
        _TOOLS, "create_bad", (_fn, tools.get_meta("create_bad"), _Schema)
    )

    # Missing required ``code``.
    llm = FakeLLM(
        [
            _tool_call("create_bad", {}, cid="tc-bad"),
            AIMessage(content="请提供角色编码"),
        ]
    )
    g = build_graph(
        checkpointer=InMemorySaver(),
        llm=llm,
        tools=(get_meta, run_tool),
        authorize=_allow_all,
        session_factory=_noop_session,
    )
    cfg = {"configurable": {"thread_id": "t-bad-args", "user_id": 1}}

    await g.ainvoke(
        {"messages": [HumanMessage(content="go")], "pending_action": None, "iterations": 0},
        cfg,
    )
    # No exception escapes (the old behaviour was an uncaught TypeError → 500).
    res2 = await g.ainvoke(Command(resume={"decision": "approve"}), cfg)

    assert calls == []  # service/tool body never ran
    tool_msgs = [m for m in res2["messages"] if isinstance(m, ToolMessage)]
    assert [m.tool_call_id for m in tool_msgs] == ["tc-bad"]
    assert "参数不合法" in tool_msgs[0].content
    assert "code" in tool_msgs[0].content
    assert res2["messages"][-1].content == "请提供角色编码"
    _assert_valid_tool_sequence(res2["messages"])


async def test_invalid_read_tool_args_loop_back_not_500(monkeypatch):
    """I-1: read tools get the same treatment — error goes back to the agent."""
    reads: list[dict] = []

    class _Schema(BaseModel):
        model_config = ConfigDict(extra="forbid")

        name: str

    async def _fn(db: Any, **kwargs: Any) -> str:  # noqa: ANN001
        reads.append(kwargs)
        return "ok"

    tools = FakeTools()
    tools.register("list_bad", kind="read", required_perm=None)
    monkeypatch.setitem(_TOOLS, "list_bad", (_fn, tools.get_meta("list_bad"), _Schema))

    # Unknown extra arg → ValidationError → BizError → ToolMessage.
    llm = FakeLLM(
        [
            _tool_call("list_bad", {"bogus": 1}, cid="tc-read-bad"),
            AIMessage(content="参数有误，请重试"),
        ]
    )
    g = build_graph(
        checkpointer=InMemorySaver(),
        llm=llm,
        tools=(get_meta, run_tool),
        authorize=_allow_all,
        session_factory=_noop_session,
    )
    cfg = {"configurable": {"thread_id": "t-read-bad", "user_id": 1}}

    res = await g.ainvoke(
        {"messages": [HumanMessage(content="go")], "pending_action": None, "iterations": 0},
        cfg,
    )

    assert reads == []
    tool_msgs = [m for m in res["messages"] if isinstance(m, ToolMessage)]
    assert [m.tool_call_id for m in tool_msgs] == ["tc-read-bad"]
    assert "参数不合法" in tool_msgs[0].content
    assert res["messages"][-1].content == "参数有误，请重试"
    _assert_valid_tool_sequence(res["messages"])


async def test_summarize_create_role_is_semantic():
    meta = ToolMeta(
        name="create_role",
        description="创建一个角色",
        required_perm="system:role:add",
        kind="write",
    )
    summary = await _summarize(meta, {"name": "仓管", "code": "whg"}, None)
    assert summary == "创建角色「仓管」（编码：whg）"

    other = ToolMeta(
        name="other_tool", description="做点别的", required_perm=None, kind="write"
    )
    assert "other_tool" in await _summarize(other, {"a": 1}, None)


async def test_gate_summary_resolves_role_and_menu_names(db):
    """I-2: the confirm card must name the role and permissions, not raw ids."""
    role = Role(name="仓管", code="whg", sort=0, status=1, menus=[])
    menu_view = Menu(type="B", name="库存查看", perm="stock:list", sort=1, status=1)
    menu_check = Menu(type="B", name="库存盘点", perm="stock:check", sort=2, status=1)
    db.add_all([role, menu_view, menu_check])
    await db.commit()

    tools = FakeTools()
    tools.register(
        "assign_role_permissions",
        kind="write",
        required_perm="system:role:assign-perm",
    )
    llm = FakeLLM(
        [
            _tool_call(
                "assign_role_permissions",
                {"role_id": role.id, "menu_ids": [menu_view.id, menu_check.id]},
                cid="tc-assign",
            ),
            AIMessage(content="请确认"),
        ]
    )
    g = build_graph(
        checkpointer=InMemorySaver(),
        llm=llm,
        tools=tools.pair(),
        authorize=_allow_all,
        session_factory=TestSession,
    )
    cfg = {"configurable": {"thread_id": "t-summary", "user_id": 1}}

    res = await g.ainvoke(
        {"messages": [HumanMessage(content="给仓管分配库存权限")], "pending_action": None, "iterations": 0},
        cfg,
    )

    assert "__interrupt__" in res
    summary = PendingAction(**res["pending_action"]).summary
    assert "仓管" in summary
    assert "库存查看" in summary
    assert "库存盘点" in summary
    # Raw arg dump is exactly what the card must not show.
    assert "menu_ids" not in summary
    assert "role_id" not in summary


# --------------------------------------------------------------------------- #
# Task 1 protocol: actor injection, any-of perms, summarizer hook,
# business-date SystemMessage.
# --------------------------------------------------------------------------- #


async def test_run_tool_injects_actor_only_when_needed(monkeypatch):
    """run_tool injects actor_id only when meta.needs_actor, never from args."""
    received: dict[str, Any] = {}

    class _Schema(BaseModel):
        model_config = ConfigDict(extra="forbid")

        name: str

    async def _fn(db: Any, *, name: str, actor_id: Any = None) -> str:
        received["name"] = name
        received["actor_id"] = actor_id
        return "ok"

    meta_actor = ToolMeta(
        name="create_actor",
        description="d",
        required_perm=None,
        kind="write",
        needs_actor=True,
    )
    monkeypatch.setitem(_TOOLS, "create_actor", (_fn, meta_actor, _Schema))

    # needs_actor=True → actor_id reaches fn as an independent kwarg.
    await run_tool("create_actor", {"name": "x"}, None, actor_id=7)
    assert received == {"name": "x", "actor_id": 7}

    # needs_actor=False → actor_id is NOT forwarded (fn keeps its default).
    received.clear()
    meta_no = ToolMeta(
        name="read_x", description="d", required_perm=None, kind="read"
    )
    monkeypatch.setitem(_TOOLS, "read_x", (_fn, meta_no, _Schema))
    await run_tool("read_x", {"name": "x"}, None, actor_id=7)
    assert received == {"name": "x", "actor_id": None}

    # Reserved actor fields must never come from args (rejected, not injected).
    for bad in ({"actor_id": 99}, {"created_by": 1}, {"audited_by": 1}):
        with pytest.raises(BizError):
            await run_tool(
                "create_actor", {"name": "x", **bad}, None, actor_id=7
            )
    assert received == {"name": "x", "actor_id": None}  # no leaked injection


async def test_graph_forwards_actor_id_to_run_tool():
    """Graph passes user_id as actor_id in both read and write branches."""
    # read branch
    tools = FakeTools()
    tools.register("list_x", kind="read", required_perm=None, needs_actor=True)
    llm = FakeLLM([_tool_call("list_x", {}), AIMessage(content="done")])
    g = _make_graph(llm, tools)
    cfg = {"configurable": {"thread_id": "t-actor-read", "user_id": 77}}
    await g.ainvoke(
        {"messages": [HumanMessage(content="go")], "pending_action": None, "iterations": 0},
        cfg,
    )
    assert tools.actors == [77]

    # write branch (executes only after approve)
    tools2 = FakeTools()
    tools2.register("create_x", kind="write", required_perm="x:add", needs_actor=True)
    llm2 = FakeLLM([_tool_call("create_x", {"name": "a"}), AIMessage(content="done")])
    g2 = _make_graph(llm2, tools2)
    cfg2 = {"configurable": {"thread_id": "t-actor-write", "user_id": 88}}
    await g2.ainvoke(
        {"messages": [HumanMessage(content="go")], "pending_action": None, "iterations": 0},
        cfg2,
    )
    await g2.ainvoke(Command(resume={"decision": "approve"}), cfg2)
    assert tools2.actors == [88]


async def test_any_of_perm_accepts_either_and_denies_none():
    """meta.any_of_perms: either perm passes; neither denies; authorize keeps
    its (user_id, perm) signature and is called once per candidate."""

    def _make(allowed: set[str]):
        seen: list[str | None] = []

        async def auth(uid: int, perm: str | None) -> bool:
            seen.append(perm)
            return perm in allowed

        tools = FakeTools()
        tools.register(
            "list_returnable", kind="read", any_of_perms=["a:list", "b:add"]
        )
        # Read tools loop back to the agent after executing, so script a
        # terminating reply for the allowed cases (denied cases end earlier).
        llm = FakeLLM([_tool_call("list_returnable", {}), AIMessage(content="done")])
        g = _make_graph(llm, tools, authorize=auth)
        return g, tools, seen

    def _state() -> dict:
        return {
            "messages": [HumanMessage(content="go")],
            "pending_action": None,
            "iterations": 0,
        }

    cfg = {"configurable": {"thread_id": "t-anyof", "user_id": 1}}

    g, tools, seen = _make({"a:list"})
    await g.ainvoke(_state(), cfg)
    assert tools.calls, "持有 a:list 应放行"
    assert "a:list" in seen

    g, tools, seen = _make({"b:add"})
    await g.ainvoke(_state(), cfg)
    assert tools.calls, "持有 b:add 应放行"
    assert "b:add" in seen

    g, tools, seen = _make(set())
    res = await g.ainvoke(_state(), cfg)
    assert tools.calls == []
    assert set(seen) == {"a:list", "b:add"}
    contents = [m.content for m in res["messages"]]
    assert any("权限" in c for c in contents)


async def test_summarizer_failure_keeps_gate_generic_summary():
    """A raising summarizer must not break the gate: the hook is actually
    invoked (spy), and the pending summary falls back to the generic
    description+args text with no exception escaping."""
    tools = FakeTools()
    called: list[dict] = []

    async def _boom(args: dict, session_factory: Any) -> str:
        called.append(dict(args))
        raise RuntimeError("summarizer down")

    tools.register("create_x", kind="write", required_perm="x:add", summarizer=_boom)
    llm = FakeLLM([_tool_call("create_x", {"name": "a"})])
    g = _make_graph(llm, tools)
    cfg = {"configurable": {"thread_id": "t-sum-boom", "user_id": 1}}

    res = await g.ainvoke(
        {"messages": [HumanMessage(content="go")], "pending_action": None, "iterations": 0},
        cfg,
    )

    assert "__interrupt__" in res
    # The hook must actually have run (and raised) — otherwise this test would
    # also pass with the summarizer branch deleted.
    assert called == [{"name": "a"}]
    summary = PendingAction(**res["pending_action"]).summary
    # Generic fallback carries the tool name and the raw args dump.
    assert "create_x" in summary
    assert "name='a'" in summary
    assert tools.calls == []  # still gated, not executed before approval


async def test_summarizer_non_str_result_falls_back_and_does_not_crash():
    """A summarizer returning a non-string (e.g. 123) must not reach
    PendingAction.summary (a ``str`` field): the gate would raise a
    ValidationError. The hook is invoked, its junk output is discarded and the
    generic summary is used."""
    tools = FakeTools()
    called: list[dict] = []

    async def _number(args: dict, session_factory: Any) -> Any:
        called.append(dict(args))
        return 123

    tools.register("create_x", kind="write", required_perm="x:add", summarizer=_number)
    llm = FakeLLM([_tool_call("create_x", {"name": "a"})])
    g = _make_graph(llm, tools)
    cfg = {"configurable": {"thread_id": "t-sum-number", "user_id": 1}}

    res = await g.ainvoke(
        {"messages": [HumanMessage(content="go")], "pending_action": None, "iterations": 0},
        cfg,
    )

    assert called == [{"name": "a"}]
    assert "__interrupt__" in res, "非 str 摘要不应让 gate 崩溃"
    summary = PendingAction(**res["pending_action"]).summary
    assert isinstance(summary, str)
    assert "create_x" in summary
    assert "name='a'" in summary
    assert tools.calls == []


async def test_new_message_injects_shanghai_business_date(monkeypatch):
    """invoke_new_message prepends a SystemMessage with the Asia/Shanghai
    business date.

    The clock is frozen at ``graph.datetime`` (the only now-source graph.py
    uses) with two instants that straddle midnight between UTC and Shanghai, so
    a UTC (``utcnow``) or naive local (``datetime.now()``) implementation picks
    the wrong day and fails.
    """
    from datetime import datetime, timezone

    from app.agent import graph as graph_mod

    received: list[list] = []

    class _RecLLM:
        def bind_tools(self, tools):  # noqa: ANN001
            return self

        async def ainvoke(self, messages, config=None):  # noqa: ANN001
            received.append(list(messages))
            return AIMessage(content="你好")

    g = build_graph(
        checkpointer=InMemorySaver(),
        llm=_RecLLM(),
        tools=FakeTools().pair(),
        authorize=_allow_all,
        session_factory=_noop_session,
    )
    monkeypatch.setattr(graph_mod, "_get_default_graph", lambda: g)

    class _FrozenDatetime:
        """Stand-in for the ``datetime`` class, pinning "now" to one instant.

        ``now(tz)`` honours the requested zone; ``now()`` / ``utcnow()`` return
        naive UTC — i.e. what a tz-less implementation would wrongly use.
        """

        instant: datetime

        @classmethod
        def now(cls, tz: Any = None) -> datetime:
            if tz is None:
                return cls.instant.astimezone(timezone.utc).replace(tzinfo=None)
            return cls.instant.astimezone(tz)

        @classmethod
        def utcnow(cls) -> datetime:
            return cls.instant.astimezone(timezone.utc).replace(tzinfo=None)

    monkeypatch.setattr(graph_mod, "datetime", _FrozenDatetime)

    cases = [
        # 2026-12-12 16:30 UTC == 2026-12-13 00:30 Shanghai (UTC says 12-12).
        (datetime(2026, 12, 12, 16, 30, tzinfo=timezone.utc), "2026-12-13", "2026-12-12"),
        # 2026-12-11 20:00 UTC == 2026-12-12 04:00 Shanghai (UTC says 12-11).
        (datetime(2026, 12, 11, 20, 0, tzinfo=timezone.utc), "2026-12-12", "2026-12-11"),
    ]
    for idx, (instant, expected, utc_date) in enumerate(cases):
        _FrozenDatetime.instant = instant
        received.clear()
        res = await invoke_new_message(f"t-date-{idx}", 42, "今天开单")

        assert received, "LLM 未被调用"
        first = received[0][0]
        assert isinstance(first, SystemMessage)
        assert expected in first.content, f"{instant} 的业务日期应为 {expected}"
        assert utc_date not in first.content, "业务日期不能按 UTC 计算"
        assert "YYYY-MM-DD" in first.content
        # User message immediately follows the date context.
        assert isinstance(received[0][1], HumanMessage)
        assert received[0][1].content == "今天开单"
        # The date context is not a user/assistant message → persistence (which
        # only saves user/assistant rows) will not persist it.
        assert not any(isinstance(m, SystemMessage) for m in res.messages[1:])


async def test_resume_does_not_reinject_system_message(monkeypatch):
    """invoke_resume must not prepend a second SystemMessage; the date context
    from the original turn stays in the checkpoint, exactly once."""
    from app.agent import graph as graph_mod

    tools = FakeTools()
    tools.register("create_x", kind="write", required_perm="x:add")
    llm = FakeLLM([_tool_call("create_x", {"name": "a"}), AIMessage(content="done")])
    g = build_graph(
        checkpointer=InMemorySaver(),
        llm=llm,
        tools=tools.pair(),
        authorize=_allow_all,
        session_factory=_noop_session,
    )
    monkeypatch.setattr(graph_mod, "_get_default_graph", lambda: g)
    monkeypatch.setattr(graph_mod, "_business_date", lambda: "2026-12-12")

    sid = "t-resume-sys"
    await invoke_new_message(sid, 1, "go")  # interrupts
    await invoke_resume(sid, 1, "approve")  # runs tool → loops to agent

    # The second agent call (post-resume) still has exactly one SystemMessage
    # at the front — resume did not inject another.
    second = llm.received[-1]
    assert sum(1 for m in second if isinstance(m, SystemMessage)) == 1
    assert isinstance(second[0], SystemMessage)


# --------------------------------------------------------------------------- #
# SSE streaming (astream_*): progress, token deltas, final done payload
# --------------------------------------------------------------------------- #


class StreamingFakeLLM:
    """Scripted chunk sequences, one list per model call."""

    def __init__(self, script: list[list[AIMessageChunk]]) -> None:
        self.script = script
        self.i = 0
        self.received: list[list] = []

    def bind_tools(self, tools):  # noqa: ANN001
        return self

    async def ainvoke(self, messages, config=None):  # noqa: ANN001
        self.received.append(list(messages))
        chunks = self.script[self.i]
        self.i += 1
        return AIMessage(content="".join(str(c.content) for c in chunks))

    async def astream(self, messages, config=None):  # noqa: ANN001
        self.received.append(list(messages))
        chunks = self.script[self.i]
        self.i += 1
        for chunk in chunks:
            yield chunk


async def test_astream_new_message_emits_progress_tokens_and_done():
    from app.agent.graph import astream_new_message

    llm = StreamingFakeLLM(
        [[AIMessageChunk(content="你好"), AIMessageChunk(content="，我是助手")]]
    )
    g = _make_graph(llm, FakeTools())  # type: ignore[arg-type]

    events = [e async for e in astream_new_message("t-stream", 1, "hi", graph=g)]

    types = [e["type"] for e in events]
    assert types[0] == "progress"
    assert types[-1] == "done"
    tokens = "".join(e["text"] for e in events if e["type"] == "token")
    assert tokens == "你好，我是助手"
    turn = events[-1]["turn"]
    assert turn.messages[-1].content == "你好，我是助手"
    assert turn.pending_action is None


async def test_astream_reports_read_tool_progress():
    from app.agent.graph import astream_new_message

    llm = StreamingFakeLLM(
        [
            [
                AIMessageChunk(
                    content="",
                    tool_call_chunks=[
                        {"name": "list_roles", "args": "{}", "id": "tc-1", "index": 0}
                    ],
                )
            ],
            [AIMessageChunk(content="查询完成")],
        ]
    )
    tools = FakeTools()
    tools.register("list_roles", kind="read")
    g = _make_graph(llm, tools)  # type: ignore[arg-type]

    events = [e async for e in astream_new_message("t-stream-tool", 1, "查角色", graph=g)]

    progress = [e["text"] for e in events if e["type"] == "progress"]
    assert any("正在查询" in text for text in progress)
    assert any("已获取数据" in text for text in progress)
    assert [name for name, _ in tools.calls] == ["list_roles"]
    turn = events[-1]["turn"]
    assert isinstance(turn.messages[-1], AIMessage)
    assert turn.messages[-1].content == "查询完成"


if __name__ == "__main__":
    pytest.main([__file__, "-q"])