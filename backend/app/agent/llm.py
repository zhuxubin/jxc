"""LLM client factory for the chatbot agent.

The ARK config (``ARK_API_KEY`` / ``ARK_BASE_URL`` / ``ARK_MODEL``) is read from
:func:`app.core.config.get_settings`. We deliberately do **not** validate the API
key at construction time — an empty key simply fails when the model is actually
called. Task 5's HTTP layer checks the config and returns 503 before invoking the
model, so an unconfigured deployment never reaches this call.

The returned :class:`ChatOpenAI` is *not* bound to any tools; Task 4's graph
calls ``.bind_tools(get_langchain_tools())`` on it.
"""

from langchain_openai import ChatOpenAI

from app.core.config import get_settings


def get_llm() -> ChatOpenAI:
    """Build a ``ChatOpenAI`` client from the ARK settings (unbound)."""
    settings = get_settings()
    return ChatOpenAI(
        base_url=settings.ARK_BASE_URL,
        api_key=settings.ARK_API_KEY,
        model=settings.ARK_MODEL,
    )
