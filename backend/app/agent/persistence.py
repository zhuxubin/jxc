"""Chat session / message persistence (Task 5).

Wraps the ``ChatSession`` / ``ChatMessage`` ORM with the ownership checks and
history-rebuild helpers the HTTP layer needs. Tool messages are intentionally
omitted when rebuilding history (simplified storage, design §6) — only
``user`` / ``assistant`` rows are rehydrated into LangChain messages.
"""

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BizError
from app.models import ChatMessage, ChatSession


async def create_session(
    db: AsyncSession, user_id: int, title: str | None = None
) -> ChatSession:
    session = ChatSession(user_id=user_id, title=title, status=1)
    db.add(session)
    await db.commit()
    await db.refresh(session, ["id", "created_at"])
    return session


async def list_sessions(db: AsyncSession, user_id: int) -> list[ChatSession]:
    res = await db.execute(
        select(ChatSession)
        .where(ChatSession.user_id == user_id, ChatSession.status == 1)
        .order_by(ChatSession.id.desc())
    )
    return list(res.scalars().all())


async def get_owned_session(
    db: AsyncSession, sid: int, user_id: int
) -> ChatSession:
    """Return the session if it exists and belongs to ``user_id``.

    Raises ``BizError("会话不存在", 404)`` when missing and
    ``BizError("无权访问该会话", 403)`` when owned by another user.
    """
    session = await db.get(ChatSession, sid)
    if session is None:
        raise BizError("会话不存在", 404)
    if session.user_id != user_id:
        raise BizError("无权访问该会话", 403)
    return session


async def save_message(
    db: AsyncSession,
    session_id: int,
    role: str,
    content: str,
    *,
    pending_action: dict | None = None,
    sort: int | None = None,
) -> ChatMessage:
    """Insert one message row. Flushes (does not commit); caller commits.

    ``sort`` defaults to ``max(sort) + 1`` for the session so it stays
    monotonic even when called in a batch.
    """
    if sort is None:
        max_sort = (
            await db.execute(
                select(func.coalesce(func.max(ChatMessage.sort), -1)).where(
                    ChatMessage.session_id == session_id
                )
            )
        ).scalar_one()
        sort = max_sort + 1
    msg = ChatMessage(
        session_id=session_id,
        role=role,
        content=content,
        pending_action=pending_action,
        sort=sort,
    )
    db.add(msg)
    await db.flush()
    return msg


async def clear_pending_actions(db: AsyncSession, session_id: int) -> None:
    """Null out ``pending_action`` on every assistant row of a session.

    After a resume resolves an interrupt, any stale confirm cards left on
    previously interrupted assistant rows must be cleared (design §6) —
    otherwise a subsequent ``GET /messages`` refresh re-renders them. The
    caller is responsible for committing (typically folded into the same
    transaction that persists the new turn's rows).
    """
    await db.execute(
        update(ChatMessage)
        .where(
            ChatMessage.session_id == session_id,
            ChatMessage.role == "assistant",
        )
        .values(pending_action=None)
    )


async def load_message_rows(db: AsyncSession, session_id: int) -> list[ChatMessage]:
    """Return all message rows for a session, ordered by ``sort`` (asc)."""
    res = await db.execute(
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.sort.asc())
    )
    return list(res.scalars().all())


async def load_messages(db: AsyncSession, session_id: int) -> list[BaseMessage]:
    """Rebuild LangChain ``messages`` from persisted history.

    ``user`` rows → :class:`HumanMessage`, ``assistant`` rows →
    :class:`AIMessage`. ``tool`` rows are omitted (design §6 simplified
    storage). The assistant ``pending_action`` is intentionally *not* folded
    back into the message objects — it only drives the frontend confirm card.
    """
    out: list[BaseMessage] = []
    for row in await load_message_rows(db, session_id):
        if row.role == "user":
            out.append(HumanMessage(content=row.content))
        elif row.role == "assistant":
            out.append(AIMessage(content=row.content))
    return out
