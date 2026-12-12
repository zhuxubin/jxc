"""Chatbot agent HTTP API (Task 5).

Router prefix ``/api/chat``; every endpoint requires a logged-in user. Message
history is the source of truth for multi-turn context: before each new message
we rebuild it from ``chat_message`` and clear the LangGraph checkpoint for the
thread (the checkpointer merges input with retained state, so reusing a stale
checkpoint while also feeding full history would duplicate messages — see
``task-5-report.md``). The checkpoint is only retained across an
interrupt→resume pair, so ``/resume`` does *not* clear it.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from langchain_core.messages import AIMessage
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.checkpointer import get_checkpointer
from app.agent.graph import (
    astream_new_message,
    astream_resume,
    invoke_new_message,
    invoke_resume,
)
from app.agent.persistence import (
    clear_pending_actions,
    create_session,
    get_owned_session,
    list_sessions,
    load_message_rows,
    load_messages,
    save_message,
)
from app.agent.state import ChatTurnResult
from app.core.config import get_settings
from app.core.db import SessionLocal, get_db
from app.core.deps import get_current_user
from app.core.errors import BizError
from app.models import User
from app.schemas.chat import (
    ChatTurnOut,
    MessageOut,
    PendingActionOut,
    ResumeIn,
    SendMessageIn,
    SessionOut,
)

router = APIRouter()

logger = logging.getLogger(__name__)

ARK_UNCONFIGURED_MSG = "智能助手未配置，请联系管理员在 .env 设置 ARK_API_KEY"
AGENT_UNAVAILABLE_MSG = "智能助手暂时不可用，请稍后重试"


def _ensure_ark_configured() -> None:
    """Raise 503 before touching the graph when ARK_API_KEY is empty.

    Building the graph constructs ``ChatOpenAI``, which raises at construction
    time when the key is empty — so this check must run *before* any invoke.
    """
    if not get_settings().ARK_API_KEY:
        raise BizError(ARK_UNCONFIGURED_MSG, 503)


def _message_text(content: Any) -> str:
    """Coerce an AIMessage payload (str or list of content blocks) to text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text", "")))
            elif isinstance(block, str):
                parts.append(block)
        return "".join(parts)
    return str(content) if content is not None else ""


async def _persist_new_assistant_messages(
    db: AsyncSession, sid: int, result: ChatTurnResult
) -> list:
    """Persist assistant messages produced by this turn that aren't in the DB yet.

    The graph only appends, and tool messages are never persisted, so the
    persisted assistant rows are always a prefix of ``result``'s AIMessages.
    The turn's ``pending_action`` (if any) is attached to the last newly
    persisted assistant message — that is the message the frontend renders the
    confirm card from.
    """
    existing = await load_message_rows(db, sid)
    existing_ai_count = sum(1 for r in existing if r.role == "assistant")
    new_ai = [
        m for m in result.messages if isinstance(m, AIMessage)
    ][existing_ai_count:]

    persisted = []
    last_idx = len(new_ai) - 1
    for i, msg in enumerate(new_ai):
        pending = None
        if result.pending_action is not None and i == last_idx:
            pending = result.pending_action.model_dump()
        row = await save_message(
            db, sid, "assistant", _message_text(msg.content), pending_action=pending
        )
        persisted.append(row)
    if persisted:
        await db.commit()
        # created_at / id are server-side defaults; refresh before serialization
        # to avoid an async lazy-load (MissingGreenlet) inside model_validate.
        for row in persisted:
            await db.refresh(row, ["id", "created_at"])
    return persisted


def _to_turn_out(persisted_rows: list, result: ChatTurnResult) -> ChatTurnOut:
    return ChatTurnOut(
        messages=[MessageOut.model_validate(r) for r in persisted_rows],
        pending_action=(
            PendingActionOut.model_validate(result.pending_action.model_dump())
            if result.pending_action is not None
            else None
        ),
    )


@router.post("/sessions", response_model=SessionOut)
async def create_session_route(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SessionOut:
    session = await create_session(db, user.id)
    return SessionOut.model_validate(session)


@router.get("/sessions", response_model=list[SessionOut])
async def list_sessions_route(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[SessionOut]:
    rows = await list_sessions(db, user.id)
    return [SessionOut.model_validate(r) for r in rows]


@router.get("/sessions/{sid}/messages", response_model=list[MessageOut])
async def list_messages_route(
    sid: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[MessageOut]:
    await get_owned_session(db, sid, user.id)
    rows = await load_message_rows(db, sid)
    return [MessageOut.model_validate(r) for r in rows]


@router.post("/sessions/{sid}/messages", response_model=ChatTurnOut)
async def send_message_route(
    sid: int,
    body: SendMessageIn,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ChatTurnOut:
    await get_owned_session(db, sid, user.id)
    _ensure_ark_configured()

    # History (without this turn's new message) is the context fed to the graph.
    history = await load_messages(db, sid)
    # Persist the user message first so it survives even if the graph call fails.
    await save_message(db, sid, "user", body.content)
    # A new message supersedes any confirm card: the frontend blocks sending
    # while a card is pending and the checkpoint is dropped below, so a stale
    # card could never be resumed — clear it here too (design §6).
    await clear_pending_actions(db, sid)
    await db.commit()

    # Start the graph turn from a clean checkpoint: the checkpointer merges
    # input with retained state, so a stale checkpoint + full history would
    # duplicate every prior message. (Resume must NOT clear — it needs the
    # interrupt point.)
    await get_checkpointer().adelete_thread(str(sid))

    try:
        result = await invoke_new_message(str(sid), user.id, body.content, history=history)
    except BizError:
        raise
    except Exception as exc:
        # LLM/network/graph failures must surface as a Chinese error, not an
        # English 500 (spec §8.1).
        logger.exception("invoke_new_message failed sid=%s user=%s", sid, user.id)
        raise BizError(AGENT_UNAVAILABLE_MSG, 502) from exc
    persisted = await _persist_new_assistant_messages(db, sid, result)
    return _to_turn_out(persisted, result)


@router.post("/sessions/{sid}/resume", response_model=ChatTurnOut)
async def resume_route(
    sid: int,
    body: ResumeIn,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ChatTurnOut:
    await get_owned_session(db, sid, user.id)
    _ensure_ark_configured()

    # Checkpoint is intentionally retained here — it holds the interrupt point.
    #
    # Clear stale confirm cards *unconditionally*, before persisting: a resume
    # may itself produce a NEW pending action (create → assign flow), and the
    # already-approved card on the previous assistant row must not survive next
    # to it — otherwise a GET /messages refresh renders two cards. The newly
    # persisted row (if any) carries the new card. Nothing is committed here, so
    # a failed resume rolls the clear back and the user can retry.
    await clear_pending_actions(db, sid)
    try:
        result = await invoke_resume(str(sid), user.id, body.decision, body.edits)
    except BizError:
        raise
    except Exception as exc:
        # LLM/network/graph failures must surface as a Chinese error, not an
        # English 500 (spec §8.2).
        logger.exception("invoke_resume failed sid=%s user=%s", sid, user.id)
        raise BizError(AGENT_UNAVAILABLE_MSG, 502) from exc

    persisted = await _persist_new_assistant_messages(db, sid, result)
    if not persisted:
        # Nothing else will commit this transaction, but the clear above must
        # still land (empty turn → assistant rows all pre-existing).
        await db.commit()
    return _to_turn_out(persisted, result)


# --------------------------------------------------------------------------- #
# Server-Sent Events: the same turns, with live progress and token deltas.
# The non-streaming routes above stay for compatibility and tests.
# --------------------------------------------------------------------------- #

SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


async def _persist_done_event(sid: int, turn: ChatTurnResult) -> str:
    """Persist the finished turn in a short-lived session, then frame ``done``.

    A resume may produce a NEW pending action; clearing stale cards here (before
    persisting) keeps at most one card without committing the clear before the
    turn succeeds — a failed stream leaves the old card intact and retryable.
    """
    async with SessionLocal() as db:
        await clear_pending_actions(db, sid)
        persisted = await _persist_new_assistant_messages(db, sid, turn)
        if not persisted:
            await db.commit()
    payload = _to_turn_out(persisted, turn)
    return _sse({"type": "done", "turn": payload.model_dump(mode="json")})


@router.post("/sessions/{sid}/messages/stream")
async def stream_message_route(
    sid: int,
    body: SendMessageIn,
    user: User = Depends(get_current_user),
) -> StreamingResponse:
    # Fail with a normal JSON status (404/403/503) before the stream starts.
    async with SessionLocal() as db:
        await get_owned_session(db, sid, user.id)
    _ensure_ark_configured()

    async def gen():
        try:
            async with SessionLocal() as db:
                history = await load_messages(db, sid)
                await save_message(db, sid, "user", body.content)
                await clear_pending_actions(db, sid)
                await db.commit()
            # Same checkpoint reasoning as the non-streaming route.
            await get_checkpointer().adelete_thread(str(sid))
            async for event in astream_new_message(
                str(sid), user.id, body.content, history=history
            ):
                if event.get("type") == "done":
                    yield await _persist_done_event(sid, event["turn"])
                else:
                    yield _sse(event)
        except BizError as exc:
            yield _sse({"type": "error", "detail": exc.detail})
        except Exception:
            logger.exception("stream_message failed sid=%s user=%s", sid, user.id)
            yield _sse({"type": "error", "detail": AGENT_UNAVAILABLE_MSG})

    return StreamingResponse(gen(), media_type="text/event-stream", headers=SSE_HEADERS)


@router.post("/sessions/{sid}/resume/stream")
async def stream_resume_route(
    sid: int,
    body: ResumeIn,
    user: User = Depends(get_current_user),
) -> StreamingResponse:
    async with SessionLocal() as db:
        await get_owned_session(db, sid, user.id)
    _ensure_ark_configured()

    async def gen():
        try:
            # The checkpoint holds the interrupt point — never delete it here.
            # Stale cards are cleared at done-time (see _persist_done_event), so a
            # failed resume rolls back instead of losing the card.
            async for event in astream_resume(
                str(sid), user.id, body.decision, body.edits
            ):
                if event.get("type") == "done":
                    yield await _persist_done_event(sid, event["turn"])
                else:
                    yield _sse(event)
        except BizError as exc:
            yield _sse({"type": "error", "detail": exc.detail})
        except Exception:
            logger.exception("stream_resume failed sid=%s user=%s", sid, user.id)
            yield _sse({"type": "error", "detail": AGENT_UNAVAILABLE_MSG})

    return StreamingResponse(gen(), media_type="text/event-stream", headers=SSE_HEADERS)
