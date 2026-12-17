"""Learning activity contracts."""

from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from app.models.learning import LearningStatus
from app.schemas.career_profile import one_decimal_place
from app.schemas.common import PageParams
from app.schemas.jobs import UtcDatetime

Title = Annotated[str, Field(min_length=1, max_length=200)]
Hours = Annotated[float, Field(ge=0, le=10_000), AfterValidator(one_decimal_place)]
Evidence = Annotated[str, Field(max_length=2000)]


class LearningActivityCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    activity: Title
    skill_id: str | None = None
    status: LearningStatus = "planned"
    hours_spent: Hours = 0.0
    evidence: Evidence | None = None
    completed_at: UtcDatetime | None = None  # only with status "completed"; default now

    @model_validator(mode="after")
    def _completed_at_needs_completed(self) -> Self:
        if self.completed_at is not None and self.status != "completed":
            raise ValueError("completed_at is only allowed with status completed")
        return self


class LearningActivityUpdate(BaseModel):
    """Partial progress update. `hours_spent` is the new total, so retries can't double-count."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    activity: Title | None = None
    skill_id: str | None = None
    status: LearningStatus | None = None
    hours_spent: Hours | None = None
    evidence: Evidence | None = None
    completed_at: UtcDatetime | None = None

    @model_validator(mode="after")
    def _required_fields_not_null(self) -> Self:
        for field in ("activity", "status", "hours_spent", "completed_at"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


LearningSort = Literal[
    "updated_at",
    "-updated_at",
    "activity",
    "-activity",
    "hours_spent",
    "-hours_spent",
    "completed_at",
    "-completed_at",
]


class LearningSearchParams(PageParams):
    status: LearningStatus | None = None
    skill_id: Annotated[str, Field(max_length=36)] | None = None
    sort: LearningSort = "-updated_at"


class SkillReference(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    verification_status: str


class LearningActivityResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    activity: str
    skill: SkillReference | None
    status: str
    hours_spent: float
    evidence: str | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class RoadmapItemResponse(BaseModel):
    skill: str  # one of the roadmap's gaps
    activity: str
    reason: str
    estimated_hours: int
    adopted_activity_id: str | None  # the learning activity it became, once adopted


class SkillGapResponse(BaseModel):
    skill: str
    jobs: int  # open jobs whose current match score lists it as missing


class RoadmapResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    items: list[RoadmapItemResponse]  # in learning order; positions are 1-based
    gaps: list[SkillGapResponse]  # the deterministic basis the items were planned from
    agent_run_id: str | None
    created_at: datetime


class AdoptionResponse(BaseModel):
    roadmap: RoadmapResponse
    activity: LearningActivityResponse
