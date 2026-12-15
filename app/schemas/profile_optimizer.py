"""Profile optimizer contracts."""

from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field

from app.models.profile_optimizer import RecommendationStatus, Section
from app.schemas.common import PageParams


class RecommendationSearchParams(PageParams):
    status: RecommendationStatus | None = None
    section: Section | None = None


class EditInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    # Headlines are further limited to 250 characters by the service.
    suggested_content: Annotated[str, Field(min_length=1, max_length=2000)]


class DecisionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    decision: str
    edited_content: str | None
    decided_at: datetime
    decided_by: str


class UpdateQueueSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    status: str
    queued_at: datetime | None
    created_at: datetime


class RecommendationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    section: str
    original_content: str | None
    suggested_content: str
    reason: str
    supporting_evidence: list[dict[str, Any]]
    confidence: int
    status: str
    prompt_version: str
    entity_type: str | None
    entity_id: str | None
    proposed_changes: dict[str, Any] | None
    created_at: datetime
    updated_at: datetime
    expires_at: datetime


class RecommendationDetail(RecommendationResponse):
    decisions: list[DecisionResponse]
    update: UpdateQueueSummary | None  # the Naukri update an approval queued


class EvaluationResponse(BaseModel):
    created: list[RecommendationResponse]
    superseded: int
    unchanged: int
    # Empty career-profile fields: flagged here, filled in through PUT /career-profile.
    missing_profile_fields: list[str]
