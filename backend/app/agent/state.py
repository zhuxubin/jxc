"""State shapes for the chatbot agent graph (Task 4).

``AgentState`` is the LangGraph ``StateGraph`` state. ``messages`` accumulates
via ``operator.add``; ``pending_action`` and ``iterations`` are last-value
channels.

``pending_action`` is stored as a plain ``dict`` (the ``model_dump()`` of a
:class:`PendingAction`) rather than the Pydantic model instance. The default
checkpointer serde emits a deprecation warning when round-tripping *unregistered*
Pydantic types, which would fail under ``-W error``; a plain dict serializes
cleanly. :class:`ChatTurnResult` reconstructs the :class:`PendingAction` instance
for API consumers (Task 5).
"""

from __future__ import annotations

import operator
from typing import Annotated

from langchain_core.messages import BaseMessage
from pydantic import BaseModel
from typing_extensions import TypedDict


class PendingAction(BaseModel):
    """A write action awaiting human confirmation before execution.

    Attributes:
        tool_name: Registered tool to execute on approval.
        args: Keyword arguments for the tool (may be overridden by ``edits``).
        summary: Human-readable description rendered on the confirm card.
        required_perm: RBAC permission the caller was checked against
            (``None`` means no permission was required).
        tool_call_id: Id of the gated ``AIMessage.tool_calls`` entry. Every tool
            call id MUST be answered by a ``ToolMessage`` before the next LLM
            call, otherwise OpenAI-compatible APIs reject the request
            ("assistant message with 'tool_calls' must be followed by tool
            messages"). Not exposed by the API schema (``PendingActionOut``).
    """

    tool_name: str
    args: dict
    summary: str
    required_perm: str | None = None
    tool_call_id: str | None = None


class AgentState(TypedDict):
    """Graph state. ``pending_action`` is carried as a dict at runtime."""

    messages: Annotated[list[BaseMessage], operator.add]
    pending_action: dict | None
    iterations: int


class ChatTurnResult(BaseModel):
    """Result of one graph turn (new message or resume), returned to Task 5."""

    messages: list
    pending_action: PendingAction | None = None
