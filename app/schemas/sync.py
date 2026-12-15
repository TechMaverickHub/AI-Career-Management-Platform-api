"""GitHub sync contracts (task 018)."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict


class SyncStatusResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    configured: bool
    repo: str | None
    branch: str | None
    last_push_at: datetime | None
    last_pull_at: datetime | None
    events: dict[str, int]  # count per sync_status


class PushResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    pushed: int
    unchanged: int
    conflicts: int
    failed: int


class PullResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    applied: int
    skipped: int
    failed: int


class SyncEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    entity_type: str
    entity_id: str
    operation: str
    idempotency_key: str
    sync_status: str
    conflict_data: dict[str, Any] | None
    created_at: datetime
    synchronized_at: datetime | None


class ResolveConflictInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str
    resolution: Literal["keep_local", "keep_remote"]
