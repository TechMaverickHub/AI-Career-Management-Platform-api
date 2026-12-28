"""Dashboard contracts. Later modules add sections to DashboardOverview."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ProfileOverview(BaseModel):
    completeness_percent: int
    missing_fields: list[str]
    latest_snapshot_version: int | None
    updated_at: datetime | None


class ActivityOverview(BaseModel):
    events_last_7_days: int
    last_login_at: datetime | None


class JobsOverview(BaseModel):
    total: int
    by_status: dict[str, int]


class ApplicationsOverview(BaseModel):
    total: int
    by_status: dict[str, int]
    # Open applications whose next_follow_up is today or earlier.
    follow_ups_due: int


class SkillsOverview(BaseModel):
    total: int
    verified: int


class LearningOverview(BaseModel):
    by_status: dict[str, int]
    hours_total: float


class InterviewsOverview(BaseModel):
    total: int
    # Scheduled now or later; unscheduled interviews are not upcoming.
    upcoming: int
    next_scheduled_at: datetime | None


class NotificationsOverview(BaseModel):
    unread: int


class DashboardOverview(BaseModel):
    profile: ProfileOverview
    activity: ActivityOverview
    jobs: JobsOverview
    applications: ApplicationsOverview
    skills: SkillsOverview
    learning: LearningOverview
    interviews: InterviewsOverview
    notifications: NotificationsOverview


class AuditEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    event_type: str
    entity_type: str | None
    entity_id: str | None
    summary: str
    metadata: dict[str, Any] = Field(validation_alias="event_metadata")
    created_at: datetime


class MigrationStatus(BaseModel):
    current: str | None
    head: str | None
    up_to_date: bool


class DashboardHealth(BaseModel):
    status: Literal["ok", "degraded"]
    database: Literal["ok"]
    migrations: MigrationStatus
    version: str
    # Whether each LLM provider is configured (no network call; see GET /settings/providers).
    providers: dict[str, Literal["configured", "not_configured"]]


class LLMCallSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    created_at: datetime
    provider: str
    model: str
    prompt_id: str
    prompt_version: str
    attempt: int
    outcome: str
    latency_ms: int
    http_status: int | None


class LLMCallDetail(LLMCallSummary):
    schema_name: str
    system_text: str
    user_text: str
    response_body: str | None
    error_detail: str | None


class LLMCallsCleared(BaseModel):
    deleted: int
