from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class PendingActionOut(BaseModel):
    tool_name: str
    args: dict
    summary: str
    required_perm: str | None = None


class SessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str | None
    status: int
    created_at: datetime


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    role: str
    content: str
    tool_call_id: str | None
    tool_name: str | None
    pending_action: PendingActionOut | None
    sort: int
    created_at: datetime


class SendMessageIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str = Field(min_length=1, max_length=4000)


class ResumeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "reject"]
    edits: dict | None = None


class ChatTurnOut(BaseModel):
    messages: list[MessageOut]
    pending_action: PendingActionOut | None
