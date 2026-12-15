"""Assistant contracts: chat, conversations and agent runs."""

from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field

MAX_MESSAGE_LENGTH = 4000


class ChatInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    message: Annotated[str, Field(min_length=1, max_length=MAX_MESSAGE_LENGTH)]
    conversation_id: str | None = None  # omit to start a new conversation


class MessageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    role: str
    content: str
    agent_run_id: str | None
    created_at: datetime


class ChatResponse(BaseModel):
    conversation_id: str
    run_id: str
    intent: str
    sources: list[str]  # context sections the answer used
    message: MessageResponse


class ConversationSummary(BaseModel):
    id: str
    title: str
    message_count: int
    created_at: datetime
    updated_at: datetime


class ConversationDetail(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    created_at: datetime
    updated_at: datetime
    messages: list[MessageResponse]


class AuditLogResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    event_type: str
    sanitized_input_reference: str | None
    sanitized_output_reference: str | None
    sources: list[str]
    validation_result: dict[str, Any] | None
    metadata: dict[str, Any] = Field(validation_alias="event_metadata")
    timestamp: datetime


class RunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    conversation_id: str | None
    agent_name: str
    workflow_name: str
    provider: str | None
    model: str | None
    prompt_version: str | None
    status: str
    intent: str | None
    confidence: int | None
    started_at: datetime
    completed_at: datetime | None
    error_summary: str | None
    audit_logs: list[AuditLogResponse]
