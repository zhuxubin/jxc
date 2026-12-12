"""Langfuse tracing for the chatbot agent.

Tracing is opt-in: it activates only when both ``LANGFUSE_PUBLIC_KEY`` and
``LANGFUSE_SECRET_KEY`` are configured (and ``LANGFUSE_TRACING_ENABLED`` is
true). Without keys the agent behaves exactly as before — no client, no
callbacks, no network traffic.

The Langfuse client is built from :class:`app.core.config.Settings` instead of
the SDK's own environment lookup because local development loads ``.env``
through pydantic-settings, which does not export those values to
``os.environ``.
"""

from __future__ import annotations

import logging
from functools import lru_cache
from typing import Any

from langchain_core.runnables import RunnableConfig

from app.core.config import get_settings

logger = logging.getLogger(__name__)

TRACE_NAME = "jxc-agent"
TRACE_TAGS = ["jxc-agent"]


@lru_cache
def _get_client() -> Any | None:
    """Process-wide Langfuse client, or ``None`` when tracing is not configured."""
    settings = get_settings()
    if not (
        settings.LANGFUSE_TRACING_ENABLED
        and settings.LANGFUSE_PUBLIC_KEY
        and settings.LANGFUSE_SECRET_KEY
    ):
        return None

    try:
        from langfuse import Langfuse

        return Langfuse(
            public_key=settings.LANGFUSE_PUBLIC_KEY,
            secret_key=settings.LANGFUSE_SECRET_KEY,
            base_url=settings.LANGFUSE_BASE_URL,
        )
    except Exception:  # noqa: BLE001 — tracing must never block the agent
        logger.exception("初始化 Langfuse 客户端失败，智能助手追踪已关闭")
        return None


def _callbacks() -> list[Any]:
    """Fresh callback handler for one turn (one Langfuse trace per run)."""
    if _get_client() is None:
        return []
    try:
        from langfuse.langchain import CallbackHandler

        return [CallbackHandler()]
    except Exception:  # noqa: BLE001 — tracing must never block the agent
        logger.exception("创建 Langfuse CallbackHandler 失败，本轮不追踪")
        return []


def agent_config(sid: str, uid: int) -> RunnableConfig:
    """``RunnableConfig`` for one agent turn, traced when Langfuse is enabled.

    ``session_id`` groups all turns of a chat session in the Langfuse UI,
    ``user_id`` attributes them to the logged-in operator.
    """
    config: RunnableConfig = {"configurable": {"thread_id": sid, "user_id": uid}}
    callbacks = _callbacks()
    if callbacks:
        config["callbacks"] = callbacks
        config["metadata"] = {
            "langfuse_trace_name": TRACE_NAME,
            "langfuse_session_id": sid,
            "langfuse_user_id": str(uid),
            "langfuse_tags": TRACE_TAGS,
        }
    return config


def shutdown_tracing() -> None:
    """Flush queued traces and stop Langfuse background threads."""
    client = _get_client()
    if client is None:
        return
    try:
        client.shutdown()
    except Exception:  # noqa: BLE001 — shutdown must not block process exit
        logger.exception("关闭 Langfuse 客户端失败")
