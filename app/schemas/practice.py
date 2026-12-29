"""Answer practice contracts."""

from datetime import date, datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from app.agents.answer_coach import AnswerFeedback
from app.schemas.questions import AnswerText


class AttemptCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    answer: AnswerText
    follow_up_to: str | None = None  # the attempt whose follow-up this answers


class AttemptRating(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rating: Annotated[int, Field(ge=1, le=5)]


class AttemptResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    question_id: str
    parent_id: str | None
    answer: str
    feedback: AnswerFeedback | None
    rating: int | None
    created_at: datetime


class AttemptCreated(AttemptResponse):
    feedback_error: str | None = None  # why feedback is null


class ProgressParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_id: Annotated[str, Field(max_length=36)] | None = None
    skill_id: Annotated[str, Field(max_length=36)] | None = None
    project_id: Annotated[str, Field(max_length=36)] | None = None
    weeks: Annotated[int, Field(ge=1, le=52)] = 8


class WeekProgress(BaseModel):
    week_start: date  # Monday, UTC
    attempts: int
    average_rating: float | None  # over rated attempts
