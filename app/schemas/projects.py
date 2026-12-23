"""Project contracts, and the generated question proposals."""

from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.schemas.common import PageParams

MAX_TECH = 30
ProjectName = Annotated[str, Field(min_length=1, max_length=200)]
Description = Annotated[str, Field(min_length=1, max_length=5000)]
Role = Annotated[str, Field(min_length=1, max_length=200)]
Period = Annotated[str, Field(min_length=1, max_length=100)]
Technology = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
TechStack = Annotated[list[Technology], Field(max_length=MAX_TECH)]
# http(s) only: a client renders this as a link.
ProjectUrl = Annotated[str, Field(max_length=2000, pattern=r"^https?://")]


class ProjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: ProjectName
    description: Description | None = None
    role: Role | None = None
    period: Period | None = None
    tech_stack: TechStack = Field(default_factory=list)
    url: ProjectUrl | None = None


class ProjectUpdate(BaseModel):
    """Partial."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: ProjectName | None = None
    description: Description | None = None
    role: Role | None = None
    period: Period | None = None
    tech_stack: TechStack | None = None
    url: ProjectUrl | None = None

    @model_validator(mode="after")
    def _required_fields_not_null(self) -> Self:
        for field in ("name", "tech_stack"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class ProjectSearchParams(PageParams):
    q: Annotated[str, Field(max_length=200)] | None = None


class ProjectResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    description: str | None
    role: str | None
    period: str | None
    tech_stack: list[str]
    url: str | None
    created_at: datetime
    updated_at: datetime


QuestionKind = Literal["architecture", "decision", "technical", "challenge", "behavioral"]


class ProposedQuestion(BaseModel):
    """A proposal; `question` fits `POST /questions` unchanged."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    question: Annotated[str, Field(min_length=1, max_length=300)]
    kind: QuestionKind
    technology: str | None
    hint: Annotated[str, Field(min_length=1, max_length=500)]


class QuestionProposalsResponse(BaseModel):
    questions: list[ProposedQuestion]
