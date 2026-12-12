"""MySQL-backed LangGraph checkpointer.

Persists a graph's checkpoints (including ``interrupt()`` state) to MySQL so an
interrupted run can be resumed by a *fresh* ``ainvoke`` call with the same
``thread_id`` — e.g. the frontend shows a confirm card, then a new HTTP request
clicks confirm.

Each public operation opens its own ``SessionLocal`` session and commits in its
own transaction, matching the codebase pattern where services manage their own
transactions.

Implemented against the installed ``langgraph`` ``BaseCheckpointSaver`` (see the
task report for the exact version / method set). Only the async entry points are
backed by MySQL; the sync entry points are left to raise ``NotImplementedError``
because this graph runs async.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from typing import Any

import ormsgpack
from langchain_core.runnables import RunnableConfig
from sqlalchemy import select
from sqlalchemy.dialects.mysql import insert as mysql_insert

from langgraph.checkpoint.base import (
    WRITES_IDX_MAP,
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
    get_checkpoint_id,
    get_serializable_checkpoint_metadata,
)

from app.core.db import SessionLocal
from app.models.chat import ChatCheckpoint, ChatCheckpointWrites


class AsyncMySqlCheckpointSaver(BaseCheckpointSaver[str]):
    """Persist LangGraph checkpoints to MySQL via ``ChatCheckpoint`` /
    ``ChatCheckpointWrites``.

    Storage layout (see ``app.models.chat``):
      * ``ChatCheckpoint.checkpoint`` is a single LONGBLOB holding the whole
        serialized checkpoint dict (``channel_values`` included).
      * ``ChatCheckpoint.meta`` is the JSON ``metadata`` column (mapped to the
        ORM attribute ``meta`` because ``metadata`` collides with a SQLAlchemy
        reserved name).
      * ``ChatCheckpointWrites`` stores each pending write with its serde type
        tag in ``type`` and the raw blob in ``value``.
    """

    # ------------------------------------------------------------------ serde

    def _dumps_blob(self, obj: Any) -> bytes:
        """Serialize an object to a single bytes blob for a LONGBLOB column.

        The bundled serde speaks ``dumps_typed`` → ``(type_tag, bytes)``; the
        checkpoint column has no separate type column, so we wrap the pair with
        msgpack.
        """
        type_tag, blob = self.serde.dumps_typed(obj)
        return ormsgpack.packb([type_tag, blob])

    def _loads_blob(self, data: bytes) -> Any:
        type_tag, blob = ormsgpack.unpackb(data)
        return self.serde.loads_typed((type_tag, blob))

    # ------------------------------------------------------------- put / write

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        configurable = config["configurable"]
        thread_id = configurable["thread_id"]
        checkpoint_ns = configurable.get("checkpoint_ns", "")
        parent_checkpoint_id = configurable.get("checkpoint_id")

        row = ChatCheckpoint(
            thread_id=thread_id,
            checkpoint_id=checkpoint["id"],
            parent_checkpoint_id=parent_checkpoint_id,
            checkpoint=self._dumps_blob(checkpoint),
            meta=get_serializable_checkpoint_metadata(config, metadata),
        )
        async with SessionLocal() as session:
            async with session.begin():
                stmt = mysql_insert(ChatCheckpoint).values(
                    thread_id=row.thread_id,
                    checkpoint_id=row.checkpoint_id,
                    parent_checkpoint_id=row.parent_checkpoint_id,
                    checkpoint=row.checkpoint,
                    meta=row.meta,
                )
                # Left keys use the ORM-mapped columns; ``stmt.inserted`` is
                # keyed by the raw DB column name (``metadata``, not ``meta``).
                stmt = stmt.on_duplicate_key_update(
                    {
                        ChatCheckpoint.parent_checkpoint_id: stmt.inserted.parent_checkpoint_id,
                        ChatCheckpoint.checkpoint: stmt.inserted.checkpoint,
                        ChatCheckpoint.meta: stmt.inserted.metadata,
                    }
                )
                await session.execute(stmt)

        return {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": checkpoint_ns,
                "checkpoint_id": checkpoint["id"],
            }
        }

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        configurable = config["configurable"]
        thread_id = configurable["thread_id"]
        checkpoint_id = configurable["checkpoint_id"]

        rows: list[ChatCheckpointWrites] = []
        for idx, (channel, value) in enumerate(writes):
            type_tag, blob = self.serde.dumps_typed(value)
            rows.append(
                ChatCheckpointWrites(
                    thread_id=thread_id,
                    checkpoint_id=checkpoint_id,
                    task_id=task_id,
                    idx=WRITES_IDX_MAP.get(channel, idx),
                    channel=channel,
                    type=type_tag,
                    value=blob,
                )
            )
        if not rows:
            return

        async with SessionLocal() as session:
            async with session.begin():
                for row in rows:
                    stmt = mysql_insert(ChatCheckpointWrites).values(
                        thread_id=row.thread_id,
                        checkpoint_id=row.checkpoint_id,
                        task_id=row.task_id,
                        idx=row.idx,
                        channel=row.channel,
                        type=row.type,
                        value=row.value,
                    )
                    stmt = stmt.on_duplicate_key_update(
                        channel=stmt.inserted.channel,
                        type=stmt.inserted.type,
                        value=stmt.inserted.value,
                    )
                    await session.execute(stmt)

    # ------------------------------------------------------------- get / list

    async def _fetch_writes(
        self, session, thread_id: str, checkpoint_id: str
    ) -> list[tuple[str, str, Any]]:
        result = await session.execute(
            select(ChatCheckpointWrites)
            .where(
                ChatCheckpointWrites.thread_id == thread_id,
                ChatCheckpointWrites.checkpoint_id == checkpoint_id,
            )
            .order_by(
                ChatCheckpointWrites.task_id.asc(),
                ChatCheckpointWrites.idx.asc(),
            )
        )
        pending: list[tuple[str, str, Any]] = []
        for w in result.scalars().all():
            pending.append(
                (w.task_id, w.channel, self.serde.loads_typed((w.type, w.value)))
            )
        return pending

    def _build_tuple(
        self,
        row: ChatCheckpoint,
        thread_id: str,
        checkpoint_ns: str,
        pending_writes: list[tuple[str, str, Any]],
    ) -> CheckpointTuple:
        config = {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": checkpoint_ns,
                "checkpoint_id": row.checkpoint_id,
            }
        }
        parent_config = None
        if row.parent_checkpoint_id:
            parent_config = {
                "configurable": {
                    "thread_id": thread_id,
                    "checkpoint_ns": checkpoint_ns,
                    "checkpoint_id": row.parent_checkpoint_id,
                }
            }
        return CheckpointTuple(
            config=config,
            checkpoint=self._loads_blob(row.checkpoint),
            metadata=row.meta or {},
            parent_config=parent_config,
            pending_writes=pending_writes,
        )

    async def aget_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        configurable = config["configurable"]
        thread_id = configurable["thread_id"]
        checkpoint_ns = configurable.get("checkpoint_ns", "")
        checkpoint_id = get_checkpoint_id(config)

        async with SessionLocal() as session:
            if checkpoint_id:
                row = (
                    await session.execute(
                        select(ChatCheckpoint).where(
                            ChatCheckpoint.thread_id == thread_id,
                            ChatCheckpoint.checkpoint_id == checkpoint_id,
                        )
                    )
                ).scalar_one_or_none()
            else:
                # checkpoint ids are uuid6 → monotonically sortable strings.
                row = (
                    await session.execute(
                        select(ChatCheckpoint)
                        .where(ChatCheckpoint.thread_id == thread_id)
                        .order_by(ChatCheckpoint.checkpoint_id.desc())
                        .limit(1)
                    )
                ).scalar_one_or_none()

            if row is None:
                return None

            pending_writes = await self._fetch_writes(
                session, thread_id, row.checkpoint_id
            )

        return self._build_tuple(row, thread_id, checkpoint_ns, pending_writes)

    async def alist(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[CheckpointTuple]:
        thread_id = config["configurable"]["thread_id"] if config else None
        checkpoint_ns = (
            config["configurable"].get("checkpoint_ns", "") if config else ""
        )
        config_checkpoint_id = get_checkpoint_id(config) if config else None
        before_checkpoint_id = get_checkpoint_id(before) if before else None

        async with SessionLocal() as session:
            stmt = select(ChatCheckpoint)
            if thread_id:
                stmt = stmt.where(ChatCheckpoint.thread_id == thread_id)
            if config_checkpoint_id:
                stmt = stmt.where(
                    ChatCheckpoint.checkpoint_id == config_checkpoint_id
                )
            if before_checkpoint_id:
                stmt = stmt.where(
                    ChatCheckpoint.checkpoint_id < before_checkpoint_id
                )
            stmt = stmt.order_by(ChatCheckpoint.checkpoint_id.desc())

            result = await session.execute(stmt)
            rows = list(result.scalars().all())

            remaining = limit
            for row in rows:
                meta = row.meta or {}
                if filter and not all(
                    meta.get(key) == value for key, value in filter.items()
                ):
                    continue
                if remaining is not None:
                    if remaining <= 0:
                        break
                    remaining -= 1
                pending_writes = await self._fetch_writes(
                    session, row.thread_id, row.checkpoint_id
                )
                yield self._build_tuple(
                    row, row.thread_id, checkpoint_ns, pending_writes
                )

    async def adelete_thread(self, thread_id: str) -> None:
        async with SessionLocal() as session:
            async with session.begin():
                await session.execute(
                    ChatCheckpointWrites.__table__.delete().where(
                        ChatCheckpointWrites.thread_id == thread_id
                    )
                )
                await session.execute(
                    ChatCheckpoint.__table__.delete().where(
                        ChatCheckpoint.thread_id == thread_id
                    )
                )


_singleton: AsyncMySqlCheckpointSaver | None = None


def get_checkpointer() -> AsyncMySqlCheckpointSaver:
    """Return the process-wide :class:`AsyncMySqlCheckpointSaver` singleton."""
    global _singleton
    if _singleton is None:
        _singleton = AsyncMySqlCheckpointSaver()
    return _singleton
