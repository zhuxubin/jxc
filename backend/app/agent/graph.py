"""The chatbot agent graph (Task 4): tool selection → human confirmation →
RBAC → execution → BizError loop-back → loop guard.

Graph shape::

    START → agent ──route_after_agent──┬─ (no tool_calls / cap) ─→ END
                                       └─ (tool_calls) ─→ action_gate
    action_gate ──route_after_gate──┬─ read tool executed ──→ agent (loop)
                                    ├─ write, has perm ─────→ execute_action
                                    └─ read/write, no perm ─→ END
    execute_action → agent (loop, for natural-language summary)

Write tools interrupt before executing: ``action_gate`` writes the
``PendingAction`` into state and routes to ``execute_action``, which calls
``interrupt()``. On first execution the interrupt pauses the run (the
``PendingAction`` is already persisted in the checkpoint from ``action_gate``);
on resume ``interrupt()`` returns the human decision and the tool runs.

Every gated tool call is answered with a ``ToolMessage`` on both branches —
approve (tool result or ``BizError`` text) and reject ("用户已取消该操作") — so
the message list sent to the model is always a valid tool-call sequence.

Construction is lazy: nothing at module import builds a ``ChatOpenAI``. The
production graph is compiled on first use inside :func:`invoke_new_message` /
:func:`invoke_resume`. Tests inject ``llm`` / ``tools`` / ``authorize`` /
``session_factory`` so they never hit the network or MySQL.
"""

from __future__ import annotations

import contextvars
import logging
from collections.abc import AsyncIterator, Callable
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.config import get_config
from langgraph.graph import END, StateGraph
from langgraph.pregel import Pregel
from langgraph.types import Command, interrupt
from sqlalchemy import select

from app.agent.checkpointer import get_checkpointer
from app.agent.llm import get_llm
from app.agent.state import AgentState, ChatTurnResult, PendingAction
from app.agent.tools import get_langchain_tools, get_meta, run_tool
from app.agent.tracing import agent_config
from app.core.db import SessionLocal
from app.core.errors import BizError
from app.models import Menu, Role, User
from app.services.permission import get_user_perms

logger = logging.getLogger(__name__)

MAX_TOOL_ITERATIONS = 8

# One AIMessage carrying several tool_calls cannot be half-answered: OpenAI's
# API rejects any assistant message whose tool_calls are not all followed by
# matching tool messages. Read-only batches are executed in order; a batch that
# contains any write tool is refused (nothing executed) and every id answered,
# so the model re-asks the writes one at a time and each gets its own confirm.
PARALLEL_TOOL_CALLS_MSG = "一次只能处理一个操作，请分别提出请求"

# Type aliases for injectable dependencies.
_GetMeta = Callable[[str], Any]
_RunTool = Callable[..., Any]
_Authorize = Callable[[int, str | None], Any]  # (user_id, required_perm) -> bool

_SHANGHAI = ZoneInfo("Asia/Shanghai")

# True only while a graph run is being consumed through ``astream_*``. The
# ``agent`` node then streams model tokens instead of a single ``ainvoke``;
# every other caller (tests, plain invoke) keeps the old behaviour.
_STREAMING: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "agent_streaming", default=False
)


def _emit(event: dict) -> None:
    """Push a progress/token event to the LangGraph custom stream (SSE).

    Outside a streaming run ``get_stream_writer`` has no writer; the failure is
    swallowed so plain ``ainvoke`` paths and tests are unaffected.
    """
    try:
        from langgraph.config import get_stream_writer

        get_stream_writer()(event)
    except Exception:  # noqa: BLE001 — progress is best-effort only
        pass


def _tool_label(meta: Any, name: str) -> str:
    """Short human label for progress lines (tool descriptions are long)."""
    text = (getattr(meta, "description", "") or name).strip()
    return text if len(text) <= 40 else text[:40] + "…"


def _progress(text: str) -> None:
    _emit({"type": "progress", "text": text})


async def _stream_llm_response(llm_: Any, messages: list) -> AIMessage:
    """Stream one model call, emitting token events, and merge the chunks."""
    chunks: list = []
    async for chunk in llm_.astream(messages):
        chunks.append(chunk)
        text = getattr(chunk, "content", "")
        if isinstance(text, str) and text:
            _emit({"type": "token", "text": text})
    if not chunks:
        return await llm_.ainvoke(messages)
    merged = chunks[0]
    for chunk in chunks[1:]:
        merged = merged + chunk
    return AIMessage(
        content=merged.content,
        tool_calls=merged.tool_calls,
        invalid_tool_calls=getattr(merged, "invalid_tool_calls", []),
        additional_kwargs=getattr(merged, "additional_kwargs", {}) or {},
        response_metadata=getattr(merged, "response_metadata", {}) or {},
    )


def _business_date() -> str:
    """Current business date in Asia/Shanghai as ``YYYY-MM-DD``.

    Isolated as its own function so tests can monkeypatch it instead of relying
    on the system clock (design §5.1).
    """
    return datetime.now(_SHANGHAI).strftime("%Y-%m-%d")


def _date_context_system_message() -> SystemMessage:
    """Per-turn context: the Shanghai business date and the date format rule.

    Injected at the very front of the message list on a new message only
    (design §5.1). It is a ``SystemMessage``, so the persistence layer — which
    only saves ``user`` / ``assistant`` rows — never persists it, and resume
    reuses the copy already stored in the checkpoint.
    """
    return SystemMessage(
        content=(
            f"当前业务日期（Asia/Shanghai）：{_business_date()}。"
            "涉及单据日期时请使用 YYYY-MM-DD 格式；"
            "用户给出明确日期时以明确日期为准，不要猜测。"
        )
    )


def _perm_label(meta: Any) -> str:
    """Human-readable permission label for the no-permission denial message."""
    any_of = getattr(meta, "any_of_perms", None)
    if any_of:
        return " 或 ".join(any_of)
    return getattr(meta, "required_perm", None) or ""


async def _is_authorized(meta: Any, user_id: int, authorize: _Authorize) -> bool:
    """RBAC check honoring ``any_of_perms`` (any passes) else ``required_perm``.

    ``authorize`` keeps its ``(user_id, required_perm)`` signature so existing
    test injections keep working; this helper just fans out the candidates.
    """
    any_of = getattr(meta, "any_of_perms", None)
    if any_of:
        for perm in any_of:
            if await authorize(user_id, perm):
                return True
        return False
    return await authorize(user_id, getattr(meta, "required_perm", None))


def _tool_call_id(messages: list[BaseMessage]) -> str:
    """Return the id of the most recent AI tool_call (empty string if none)."""
    for msg in reversed(messages):
        if isinstance(msg, AIMessage) and msg.tool_calls:
            return msg.tool_calls[0].get("id", "")
    return ""


async def _describe_assign(args: dict, session_factory: Callable[[], Any]) -> str | None:
    """Resolve ``assign_role_permissions`` args into ``角色名 + 菜单名`` prose.

    Returns ``None`` when the ids cannot be resolved (unknown role / no menus
    found) so the caller falls back to the generic summary — the gate must
    never fail because of a lookup problem.
    """
    role_id = args.get("role_id")
    raw_ids = args.get("menu_ids")
    if not isinstance(role_id, int) or not isinstance(raw_ids, list):
        return None
    menu_ids = [mid for mid in raw_ids if isinstance(mid, int)]

    async with session_factory() as db:
        role_name = (
            await db.execute(select(Role.name).where(Role.id == role_id))
        ).scalar_one_or_none()
        if role_name is None:
            return None
        if not menu_ids:
            return f"为角色「{role_name}」清空全部权限"
        rows = await db.execute(
            select(Menu.name)
            .where(Menu.id.in_(menu_ids))
            .order_by(Menu.sort, Menu.id)
        )
        names = list(rows.scalars())
    if not names:
        return None
    shown = "、".join(names[:10])
    rest = f" 等 {len(names)} 项" if len(names) > 10 else ""
    return f"为角色「{role_name}」分配权限：{shown}{rest}"


async def _summarize(
    meta: Any, args: dict, session_factory: Callable[[], Any] | None = None
) -> str:
    """Human-readable summary of a pending write action for the confirm card.

    The card exists so a human can verify *what* is about to change, so the
    summary names the affected role / permissions instead of dumping raw JSON
    ids (acceptance criterion 2). Unknown tools keep the generic form.
    """
    name = getattr(meta, "name", "?")
    try:
        # Tool-supplied summarizer hook takes priority (design §4.3). It runs
        # with a read-only session factory; any failure is swallowed so the
        # gate can never crash or skip the confirm card.
        summarizer = getattr(meta, "summarizer", None)
        if summarizer is not None and session_factory is not None:
            try:
                rendered = await summarizer(args, session_factory)
            except Exception:  # noqa: BLE001 — a preview must never break the gate
                logger.exception("生成确认卡片摘要失败 tool=%s", name)
                rendered = None
            # Only a non-empty ``str`` may become the card text: anything else
            # (None, "", 123, a dict, ...) would fail ``PendingAction.summary``
            # validation and crash the gate.
            if isinstance(rendered, str) and rendered.strip():
                return rendered
        if name == "create_role":
            role_name, code = args.get("name"), args.get("code")
            if isinstance(role_name, str) and role_name and isinstance(code, str) and code:
                return f"创建角色「{role_name}」（编码：{code}）"
        elif name == "assign_role_permissions" and session_factory is not None:
            described = await _describe_assign(args, session_factory)
            if described:
                return described
        desc = getattr(meta, "description", "") or name
        arg_str = ", ".join(f"{k}={v!r}" for k, v in args.items()) or "(无参数)"
        return f"{desc}（{name}）：{arg_str}"
    except Exception:  # noqa: BLE001 — the confirm card must always render
        logger.exception("生成确认卡片摘要失败 tool=%s", name)
        return f"待确认操作：{name}"


async def _default_authorize(user_id: int, required_perm: str | None) -> bool:
    """Real RBAC check: open a session, load the user, compare perms."""
    async with SessionLocal() as db:
        user = (
            await db.execute(select(User).where(User.id == user_id))
        ).scalar_one_or_none()
        if user is None:
            return False
        if user.is_superuser:
            return True
        if required_perm is None:
            return True
        perms = await get_user_perms(db, user)
        return required_perm in perms


def build_graph(
    checkpointer: BaseCheckpointSaver | None = None,
    llm: Any = None,
    tools: tuple[_GetMeta, _RunTool] | None = None,
    authorize: _Authorize | None = None,
    session_factory: Callable[[], Any] | None = None,
) -> Pregel:
    """Compile the agent graph.

    All dependencies default to the real implementations but can be injected
    for tests. ``llm`` defaults to
    ``get_llm().bind_tools(get_langchain_tools(), parallel_tool_calls=False)``
    and is only constructed when ``llm`` is ``None`` (i.e. lazily, at call time,
    never at import).
    """
    if llm is None:
        # ``parallel_tool_calls=False`` keeps the model from emitting several
        # tool calls in one AIMessage (which would need every id answered).
        # The graph still guards against it defensively (see action_gate).
        llm = get_llm().bind_tools(
            get_langchain_tools(), parallel_tool_calls=False
        )
    if checkpointer is None:
        checkpointer = get_checkpointer()
    if tools is None:
        get_meta_fn, run_tool_fn = get_meta, run_tool
    else:
        get_meta_fn, run_tool_fn = tools
    if authorize is None:
        authorize = _default_authorize
    if session_factory is None:
        session_factory = SessionLocal

    # ------------------------------------------------------------------ nodes
    async def agent_node(state: AgentState) -> dict:
        iterations = state["iterations"]
        if iterations >= MAX_TOOL_ITERATIONS:
            return {
                "messages": [AIMessage(content="操作步数超限，已停止。")],
                "iterations": iterations,
            }
        if iterations == 0:
            _progress("正在理解你的需求…")
        elif _STREAMING.get():
            _progress("正在整理结果…")
        if _STREAMING.get():
            response = await _stream_llm_response(llm, state["messages"])
        else:
            response = await llm.ainvoke(state["messages"])
        if _STREAMING.get() and isinstance(response, AIMessage) and response.tool_calls:
            calls = response.tool_calls
            metas = [get_meta_fn(call["name"]) for call in calls]
            if len(calls) > 1 and all(
                getattr(meta, "kind", None) == "read" for meta in metas
            ):
                _progress(f"正在查询 {len(calls)} 项数据…")
            else:
                call, meta = calls[0], metas[0]
                label = _tool_label(meta, call["name"])
                if getattr(meta, "kind", None) == "read":
                    _progress(f"正在查询：{label}")
                else:
                    _progress(f"准备执行：{label}")
        iterations += 1
        updates: dict = {"messages": [response], "iterations": iterations}
        if iterations >= MAX_TOOL_ITERATIONS:
            updates["messages"].append(AIMessage(content="操作步数超限，已停止。"))
        return updates

    def route_after_agent(state: AgentState) -> str:
        if state["iterations"] >= MAX_TOOL_ITERATIONS:
            return END
        last = state["messages"][-1]
        if isinstance(last, AIMessage) and last.tool_calls:
            return "action_gate"
        return END

    async def action_gate_node(state: AgentState) -> dict:
        last = state["messages"][-1]
        if not (isinstance(last, AIMessage) and last.tool_calls):
            return {}

        tool_calls = last.tool_calls
        metas = [get_meta_fn(call["name"]) for call in tool_calls]
        all_read = all(getattr(meta, "kind", None) == "read" for meta in metas)

        if len(tool_calls) > 1 and not all_read:
            # A batch mixing reads and writes cannot be half-executed: refuse
            # the whole batch (nothing runs) and answer every id with a
            # ToolMessage so the model re-asks one operation at a time. Each
            # write then gets its own confirm card.
            return {
                "messages": [
                    ToolMessage(
                        content=PARALLEL_TOOL_CALLS_MSG,
                        tool_call_id=call.get("id") or "",
                    )
                    for call in tool_calls
                ]
            }

        user_id = get_config()["configurable"]["user_id"]

        if all_read:
            # Read-only tools may run as one batch, in call order: the model
            # often emits several queries at once and none of them needs human
            # confirmation. Read tools are RBAC-checked too (Spec §7.3): a read
            # without the required perm is denied exactly like a write.
            # required_perm=None means no perm is required (authorize returns
            # True for None); any_of_perms passes if any candidate is held.
            for meta in metas:
                if not await _is_authorized(meta, user_id, authorize):
                    return {
                        "messages": [
                            AIMessage(
                                content=f"你没有『{_perm_label(meta)}』权限，无法执行该操作"
                            )
                        ],
                        "pending_action": None,
                    }
            messages: list[ToolMessage] = []
            for tool_call in tool_calls:
                name = tool_call["name"]
                args = tool_call.get("args") or {}
                async with session_factory() as db:  # type: ignore[union-attr]
                    try:
                        result = await run_tool_fn(name, args, db, actor_id=user_id)
                    except BizError as exc:
                        # Same rule as writes (Spec §7.2): a tool error goes back
                        # to the model as a ToolMessage so it can correct the args.
                        result = f"错误：{exc.detail}"
                messages.append(
                    ToolMessage(content=str(result), tool_call_id=tool_call["id"])
                )
            _progress("已获取数据，正在整理…")
            return {"messages": messages}

        tool_call = tool_calls[0]
        name = tool_call["name"]
        args = tool_call.get("args") or {}
        meta = metas[0]

        # write tool → RBAC
        if not await _is_authorized(meta, user_id, authorize):
            return {
                "messages": [
                    AIMessage(
                        content=f"你没有『{_perm_label(meta)}』权限，无法执行该操作"
                    )
                ],
                "pending_action": None,
            }

        pending = PendingAction(
            tool_name=name,
            args=dict(args),
            summary=await _summarize(meta, args, session_factory),
            required_perm=getattr(meta, "required_perm", None),
            tool_call_id=tool_call.get("id") or "",
        )
        _progress(f"等待你确认：{_tool_label(meta, name)}")
        return {"pending_action": pending.model_dump()}

    def route_after_gate(state: AgentState) -> str:
        if state.get("pending_action"):
            return "execute_action"
        last = state["messages"][-1]
        if isinstance(last, ToolMessage):
            return "agent"
        return END

    async def execute_action_node(state: AgentState) -> dict:
        pending = state["pending_action"] or {}
        payload = interrupt(pending)
        if isinstance(payload, dict):
            decision = payload.get("decision")
            edits = payload.get("edits")
        else:
            decision = payload
            edits = None

        # The gated tool call MUST be answered with a ToolMessage in *every*
        # branch — an AIMessage(tool_calls=[...]) followed by an AIMessage is
        # rejected by OpenAI-compatible APIs ("assistant message with
        # 'tool_calls' must be followed by tool messages").
        tool_call_id = pending.get("tool_call_id") or _tool_call_id(state["messages"])

        # Fail-safe: execute ONLY on an explicit "approve". Anything else
        # (reject, None, typo, unexpected payload) is treated as cancel so a
        # malformed resume can never execute a write with empty/original args.
        if decision != "approve":
            return {
                "pending_action": None,
                "messages": [
                    ToolMessage(
                        content="用户已取消该操作", tool_call_id=tool_call_id
                    )
                ],
            }

        # approve: merge edits over original args, then run. The actor is the
        # authenticated user of THIS resume call — never taken from args/edits
        # (design §4.1), so a resumed edit cannot spoof the operator.
        name = pending.get("tool_name", "")
        args = {**pending.get("args", {}), **(edits or {})}
        user_id = get_config()["configurable"]["user_id"]
        label = _tool_label(get_meta_fn(name), name)
        _progress(f"正在执行：{label}")
        try:
            async with session_factory() as db:  # type: ignore[union-attr]
                result = await run_tool_fn(name, args, db, actor_id=user_id)
        except BizError as exc:
            result = f"错误：{exc.detail}"
        _progress(f"已完成：{label}，正在整理结果…")
        return {
            "pending_action": None,
            "messages": [ToolMessage(content=str(result), tool_call_id=tool_call_id)],
        }

    # ------------------------------------------------------------------ build
    graph = StateGraph(AgentState)
    graph.add_node("agent", agent_node)
    graph.add_node("action_gate", action_gate_node)
    graph.add_node("execute_action", execute_action_node)
    graph.set_entry_point("agent")
    graph.add_conditional_edges("agent", route_after_agent)
    graph.add_conditional_edges("action_gate", route_after_gate)
    graph.add_edge("execute_action", "agent")
    return graph.compile(checkpointer=checkpointer)


# --------------------------------------------------------------------------- #
# Lazy production graph + invoke wrappers (consumed by Task 5's HTTP layer)
# --------------------------------------------------------------------------- #

_graph: Pregel | None = None


def _get_default_graph() -> Pregel:
    """Compile (once) the graph backed by the real MySQL checkpointer + LLM."""
    global _graph
    if _graph is None:
        _graph = build_graph()
    return _graph


def _to_turn_result(res: Any) -> ChatTurnResult:
    pending = res.get("pending_action") if isinstance(res, dict) else None
    return ChatTurnResult(
        messages=res["messages"],
        pending_action=PendingAction(**pending) if pending else None,
    )


async def invoke_new_message(
    sid: str, uid: int, content: str, history: list | None = None
) -> ChatTurnResult:
    """Run the graph with a new user message on thread ``sid``.

    A SystemMessage carrying the current Asia/Shanghai business date is
    prepended to the message list (design §5.1). It is not persisted (the
    persistence layer only saves user/assistant rows) and is not re-injected on
    resume — the copy from the original turn is already in the checkpoint.
    """
    state: AgentState = {
        "messages": [_date_context_system_message()]
        + list(history or [])
        + [HumanMessage(content=content)],
        "pending_action": None,
        "iterations": 0,
    }
    config = agent_config(sid, uid)
    res = await _get_default_graph().ainvoke(state, config)
    return _to_turn_result(res)


async def invoke_resume(
    sid: str, uid: int, decision: str, edits: dict | None = None
) -> ChatTurnResult:
    """Resume a paused graph on thread ``sid`` with a human decision."""
    config = agent_config(sid, uid)
    res = await _get_default_graph().ainvoke(
        Command(resume={"decision": decision, "edits": edits}), config
    )
    return _to_turn_result(res)


async def _astream_turn(
    graph: Pregel, graph_input: Any, config: RunnableConfig
) -> AsyncIterator[dict]:
    """Drive one graph turn, yielding ``progress``/``token``/``done`` events.

    ``stream_mode=["custom", "values"]`` combines the node-emitted progress
    events with full state snapshots; the last snapshot becomes the ``done``
    payload (same shape as ``invoke_*`` consumers already handle).
    """
    token = _STREAMING.set(True)
    final: Any = None
    try:
        async for mode, chunk in graph.astream(
            graph_input, config, stream_mode=["custom", "values"]
        ):
            if mode == "custom":
                if isinstance(chunk, dict):
                    yield chunk
            else:
                final = chunk
        yield {"type": "done", "turn": _to_turn_result(final)}
    except BizError:
        raise
    finally:
        _STREAMING.reset(token)


async def astream_new_message(
    sid: str,
    uid: int,
    content: str,
    history: list | None = None,
    graph: Pregel | None = None,
) -> AsyncIterator[dict]:
    """Streaming twin of :func:`invoke_new_message` (same state, same config)."""
    state: AgentState = {
        "messages": [_date_context_system_message()]
        + list(history or [])
        + [HumanMessage(content=content)],
        "pending_action": None,
        "iterations": 0,
    }
    config = agent_config(sid, uid)
    async for event in _astream_turn(graph or _get_default_graph(), state, config):
        yield event


async def astream_resume(
    sid: str,
    uid: int,
    decision: str,
    edits: dict | None = None,
    graph: Pregel | None = None,
) -> AsyncIterator[dict]:
    """Streaming twin of :func:`invoke_resume` (checkpoint/interrupt retained)."""
    config = agent_config(sid, uid)
    command = Command(resume={"decision": decision, "edits": edits})
    async for event in _astream_turn(graph or _get_default_graph(), command, config):
        yield event
