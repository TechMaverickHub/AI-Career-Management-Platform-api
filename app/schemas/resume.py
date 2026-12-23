"""Resume extraction contracts. The proposals are never stored by the API."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from app.models.skill import Proficiency
from app.schemas.projects import ProjectCreate
from app.schemas.skills import Category, SkillName

MAX_RESUME_CHARS = 100_000
MAX_EXCERPT_CHARS = 300


class ResumeExtractionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Display only: never read from disk or stored.
    filename: Annotated[str, Field(max_length=255)] | None = None
    markdown: Annotated[str, Field(min_length=1, max_length=MAX_RESUME_CHARS)]


class ExtractedSkill(BaseModel):
    """A proposal. `name`, `category` and `proficiency` fit `POST /skills` unchanged."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: SkillName
    category: Category | None = None
    proficiency: Proficiency | None = None
    evidence_excerpt: Annotated[str, Field(min_length=1, max_length=MAX_EXCERPT_CHARS)] | None = (
        None
    )


class ResumeExtractionResponse(BaseModel):
    skills: list[ExtractedSkill]
    truncated: bool


class ResumeProjectsResponse(BaseModel):
    """Each project fits `POST /projects` unchanged."""

    projects: list[ProjectCreate]
    truncated: bool
