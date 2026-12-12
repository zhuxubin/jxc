"""Tool registry shared by the chatbot agent.

A *tool* is an async function ``fn(db, **kwargs) -> str`` plus metadata used for
two distinct purposes:

1. **LLM tool calling** — :func:`get_langchain_tools` builds a
   :class:`~langchain_core.tools.StructuredTool` (name / description /
   ``args_schema``) so the model can decide *which* tool to call and with what
   arguments. These objects describe the tool but do **not** execute it.
2. **Execution** — :func:`run_tool` looks up the registered function by name,
   injects the current ``db`` session as the first positional argument, and
   unpacks the LLM-supplied ``args`` dict as keyword arguments.

Every tool carries a :class:`ToolMeta` with ``required_perm`` (the RBAC permission
string the caller must hold) and ``kind`` (``"read"`` / ``"write"``). Task 4's
graph enforces RBAC by checking ``get_meta(name).required_perm`` before invoking
:func:`run_tool`, so the permission strings registered here are the single source
of truth.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Awaitable, Literal

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BizError

# Fields the model / caller must never supply: the acting user is injected by
# the graph from the authenticated context (design §4.1), never from args.
_RESERVED_ACTOR_FIELDS = frozenset({"actor_id", "created_by", "audited_by"})


class ToolMeta(BaseModel):
    """Metadata for a registered agent tool."""

    model_config = ConfigDict(extra="forbid", arbitrary_types_allowed=True)

    name: str
    description: str
    required_perm: str | None
    kind: Literal["read", "write"]
    needs_actor: bool = False
    any_of_perms: list[str] | None = None
    summarizer: Callable[..., Awaitable[str | None]] | None = None


# name -> (function, meta, args_schema)
_TOOLS: dict[str, tuple[Callable, ToolMeta, type[BaseModel]]] = {}


def tool_def(
    name: str,
    description: str,
    *,
    required_perm: str | None = None,
    kind: Literal["read", "write"] = "read",
    args_schema: type[BaseModel],
    needs_actor: bool = False,
    any_of_perms: list[str] | None = None,
    summarizer: Callable[..., Awaitable[str | None]] | None = None,
) -> Callable:
    """Register a function as an agent tool.

    The decorated function must be async and accept ``db`` as its first
    positional argument, followed by keyword arguments matching
    ``args_schema``. When ``needs_actor`` is true the graph additionally passes
    ``actor_id`` (the authenticated user id) as a keyword argument — it must
    never appear in ``args_schema`` or come from the model's ``args``.
    ``any_of_perms`` grants access if the caller holds *any* of the listed
    permissions (mutually exclusive with ``required_perm``). ``summarizer`` is
    an optional async hook ``(args, session_factory) -> str | None`` used to
    render the confirm-card summary; failures fall back to the generic summary.
    """

    def deco(fn: Callable) -> Callable:
        _TOOLS[name] = (
            fn,
            ToolMeta(
                name=name,
                description=description,
                required_perm=required_perm,
                kind=kind,
                needs_actor=needs_actor,
                any_of_perms=any_of_perms,
                summarizer=summarizer,
            ),
            args_schema,
        )
        return fn

    return deco


def get_meta(name: str) -> ToolMeta:
    """Return the :class:`ToolMeta` for a registered tool (KeyError if unknown)."""
    return _TOOLS[name][1]


def get_langchain_tools() -> list[BaseTool]:
    """Build ``StructuredTool`` objects (schema + description only) for ``bind_tools``.

    Execution is intentionally *not* wired to these objects — the agent graph
    dispatches tool calls through :func:`run_tool`, which has access to the
    request-scoped ``db`` session.
    """
    tools: list[BaseTool] = []
    for name, (_fn, meta, schema) in _TOOLS.items():
        tools.append(
            StructuredTool(
                name=name,
                description=meta.description,
                args_schema=schema,
                coroutine=_noop_coroutine,
            )
        )
    return tools


async def _noop_coroutine(**_kwargs: object) -> str:
    """Placeholder coroutine so ``StructuredTool`` validates without executing.

    The real execution path is :func:`run_tool`, which owns the ``db`` session.
    """
    return ""


def _first_error_message(exc: ValidationError) -> str:
    """Render the first pydantic error as ``field: message`` (compact, user-facing)."""
    errors = exc.errors()
    if not errors:
        return "字段校验失败"
    first = errors[0]
    loc = ".".join(str(part) for part in first.get("loc", ())) or "参数"
    return f"{loc}: {first.get('msg', '')}"


async def run_tool(
    name: str, args: dict, db: AsyncSession, *, actor_id: int | None = None
) -> str:
    """Execute a registered tool, injecting ``db`` and unpacking ``args``.

    ``args`` holds only the LLM-supplied keyword arguments; ``db`` is injected
    positionally as the function's first argument and must never come from
    ``args``.

    The LLM-supplied ``args`` are validated against the tool's ``args_schema``
    *before* execution: a model that omits a required field or passes the wrong
    type must get a ``BizError`` (which the graph turns into a ``ToolMessage``)
    so the user can correct it (Spec §7.2) — never an escaping
    ``ValidationError`` / ``TypeError`` that becomes a 500.

    ``actor_id`` is forwarded as an independent keyword argument only when the
    tool's meta declares ``needs_actor`` (design §4.1). It can never come from
    ``args``: the reserved actor fields are rejected outright so a model (or a
    buggy schema) cannot spoof the acting user.
    """
    fn, meta, schema = _TOOLS[name]
    if not isinstance(args, dict):
        raise BizError("参数不合法：参数必须是对象")
    try:
        validated = schema.model_validate(args)
    except ValidationError as exc:
        raise BizError(f"参数不合法：{_first_error_message(exc)}") from exc
    kwargs = validated.model_dump()
    if _RESERVED_ACTOR_FIELDS & kwargs.keys():
        raise BizError(
            "参数不合法：不允许指定操作人字段（actor_id/created_by/audited_by）"
        )
    if getattr(meta, "needs_actor", False):
        kwargs["actor_id"] = actor_id
    try:
        result = await fn(db, **kwargs)
    except TypeError as exc:
        raise BizError(f"参数不合法：{exc}") from exc
    if isinstance(result, str):
        return result
    return str(result)
