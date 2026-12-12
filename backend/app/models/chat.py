from sqlalchemy import (
    BigInteger,
    ForeignKey,
    Index,
    Integer,
    JSON,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.mysql import LONGBLOB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base
from app.models.base import TimestampMixin


class ChatSession(TimestampMixin, Base):
    __tablename__ = "chat_session"
    __table_args__ = (
        Index("ix_chat_session_user", "user_id"),
    )

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("sys_user.id", ondelete="CASCADE")
    )
    title: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[int] = mapped_column(SmallInteger, default=1, server_default="1")

    messages: Mapped[list["ChatMessage"]] = relationship(
        back_populates="session", cascade="all, delete-orphan", passive_deletes=True
    )


class ChatMessage(TimestampMixin, Base):
    __tablename__ = "chat_message"
    __table_args__ = (
        Index("ix_chat_message_session_sort", "session_id", "sort"),
    )

    session_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("chat_session.id", ondelete="CASCADE")
    )
    role: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text)
    tool_call_id: Mapped[str | None] = mapped_column(String(64))
    tool_name: Mapped[str | None] = mapped_column(String(64))
    pending_action: Mapped[dict | None] = mapped_column(JSON)
    sort: Mapped[int] = mapped_column(Integer)

    session: Mapped[ChatSession] = relationship(back_populates="messages")


class ChatCheckpoint(TimestampMixin, Base):
    """LangGraph 图执行快照（含 interrupt 中断点），thread_id = session_id。"""

    __tablename__ = "chat_checkpoint"
    __table_args__ = (
        UniqueConstraint("thread_id", "checkpoint_id", name="uq_chat_checkpoint_thread_ckpt"),
        Index("ix_chat_checkpoint_thread", "thread_id"),
    )

    thread_id: Mapped[str] = mapped_column(String(64))
    checkpoint_id: Mapped[str] = mapped_column(String(64))
    parent_checkpoint_id: Mapped[str | None] = mapped_column(String(64))
    checkpoint: Mapped[bytes] = mapped_column(LONGBLOB)
    # 列名 metadata 与 Declarative 的保留属性同名，用不同属性名映射避免 SAWarning。
    meta: Mapped[dict | None] = mapped_column("metadata", JSON)


class ChatCheckpointWrites(TimestampMixin, Base):
    """LangGraph checkpoint writes（按 checkpoint_id 取回写）。"""

    __tablename__ = "chat_checkpoint_writes"
    __table_args__ = (
        UniqueConstraint(
            "thread_id", "checkpoint_id", "task_id", "idx", name="uq_chat_ckpt_writes"
        ),
        Index("ix_chat_ckpt_writes_ckpt", "checkpoint_id"),
    )

    thread_id: Mapped[str] = mapped_column(String(64))
    checkpoint_id: Mapped[str] = mapped_column(String(64))
    task_id: Mapped[str] = mapped_column(String(64))
    idx: Mapped[int] = mapped_column(Integer)
    channel: Mapped[str] = mapped_column(String(64))
    type: Mapped[str] = mapped_column(String(64))
    value: Mapped[bytes] = mapped_column(LONGBLOB)
