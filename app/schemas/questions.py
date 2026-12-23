"""Question bank contracts."""

from datetime import date, datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.question import ReviewResult
from app.schemas.common import PageParams
from app.schemas.learning import SkillReference

QuestionText = Annotated[str, Field(min_length=1, max_length=1000)]
AnswerText = Annotated[str, Field(min_length=1, max_length=10_000)]


class QuestionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    question: QuestionText
    answer: AnswerText | None = None
    skill_id: str | None = None
    interview_id: str | None = None
    project_id: str | None = None


class QuestionUpdate(BaseModel):
    """Partial. Editing the text keeps the card's place in the schedule."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    question: QuestionText | None = None
    answer: AnswerText | None = None
    skill_id: str | None = None
    interview_id: str | None = None
    project_id: str | None = None

    @model_validator(mode="after")
    def _question_not_null(self) -> Self:
        if "question" in self.model_fields_set and self.question is None:
            raise ValueError("question cannot be null")
        return self


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    result: ReviewResult


QuestionSort = Literal[
    "due_on", "-due_on", "created_at", "-created_at", "forgot_count", "-forgot_count"
]


class QuestionSearchParams(PageParams):
    due: bool | None = None  # true: due today or overdue; false: scheduled later
    skill_id: Annotated[str, Field(max_length=36)] | None = None
    interview_id: Annotated[str, Field(max_length=36)] | None = None
    project_id: Annotated[str, Field(max_length=36)] | None = None
    q: Annotated[str, Field(max_length=200)] | None = None
    sort: QuestionSort = "due_on"


class QuestionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    question: str
    answer: str | None
    skill: SkillReference | None
    interview_id: str | None
    project_id: str | None
    box: int
    due_on: date
    review_count: int
    forgot_count: int
    last_reviewed_at: datetime | None
    created_at: datetime
    updated_at: datetime
