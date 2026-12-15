"""Interview contracts."""

from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from app.models.interview import MAX_ROUND, InterviewType
from app.schemas.career_profile import MAX_LIST_ITEMS, normalise_list
from app.schemas.common import PageParams
from app.schemas.jobs import CompanySummary, UtcDatetime

Round = Annotated[int, Field(ge=1, le=MAX_ROUND)]
Feedback = Annotated[str, Field(max_length=5000)]
# Each point is a short sentence ("explain trade-offs before coding"), longer than a profile tag.
NoteList = Annotated[
    list[Annotated[str, Field(max_length=200)]],
    Field(max_length=MAX_LIST_ITEMS),
    AfterValidator(normalise_list),
]


class InterviewCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    application_id: str
    round: Round
    interview_type: InterviewType
    scheduled_at: UtcDatetime | None = None
    feedback: Feedback | None = None
    strengths: NoteList = []
    weaknesses: NoteList = []
    next_actions: NoteList = []


class InterviewUpdate(BaseModel):
    """Partial update: only the fields sent change. The application is fixed."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    round: Round | None = None
    interview_type: InterviewType | None = None
    scheduled_at: UtcDatetime | None = None  # null unschedules
    feedback: Feedback | None = None
    strengths: NoteList | None = None
    weaknesses: NoteList | None = None
    next_actions: NoteList | None = None

    @model_validator(mode="after")
    def _required_fields_not_null(self) -> Self:
        # Absent means "leave as is"; an explicit null on a required field is a mistake.
        required = ("round", "interview_type", "strengths", "weaknesses", "next_actions")
        for field in required:
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


InterviewSort = Literal[
    "scheduled_at", "-scheduled_at", "round", "-round", "updated_at", "-updated_at"
]


class InterviewSearchParams(PageParams):
    application_id: Annotated[str, Field(max_length=36)] | None = None
    interview_type: InterviewType | None = None
    upcoming: bool = False
    sort: InterviewSort = "scheduled_at"


class ApplicationReference(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    role: str
    status: str
    company: CompanySummary


class InterviewResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    application: ApplicationReference
    round: int
    interview_type: str
    scheduled_at: datetime | None
    feedback: str | None
    strengths: list[str]
    weaknesses: list[str]
    next_actions: list[str]
    created_at: datetime
    updated_at: datetime


class FocusAreaResponse(BaseModel):
    topic: str
    reason: str
    skill: str | None  # one of your skills or the job's matched/missing skills


class PracticeQuestionResponse(BaseModel):
    question: str
    kind: str  # technical, behavioral, situational, company, other
    tips: str


class PreparationResponse(BaseModel):
    id: str
    interview_id: str
    focus_areas: list[FocusAreaResponse]
    questions: list[PracticeQuestionResponse]
    questions_to_ask: list[str]
    agent_run_id: str | None
    created_at: datetime
