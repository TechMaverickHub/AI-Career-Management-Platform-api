"""The resume project extraction agent: proposes projects, never saves them.

Like the skill extractor, it only passes on what occurs in the sanitized resume text. Unlike
it, one unsupported claim does not reject the reply: a reply holds dozens of claims, and a
converted two-column resume breaks sentences apart. The claim is dropped instead: a whole
project if its name is unsupported, otherwise the role, period, technology or highlight line.
"""

from collections.abc import Mapping
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, model_validator
from sqlalchemy.orm import Session

from app.agents.resume_skill_extractor import normalise
from app.integrations.llm.base import LLMProvider
from app.integrations.llm.prompts import load_prompt
from app.schemas.projects import Period, ProjectName, Role, TechStack
from app.services import llm_service
from app.services.llm_service import StructuredResult
from app.utils.sanitization import sanitize_text

RESUME_PROJECTS_PROMPT = ("resume_projects", "v1")
# 10 lines of 450 characters stay within a project description.
Highlight = Annotated[str, Field(min_length=1, max_length=450)]


class ResumeProject(BaseModel):
    # Every property required (nullable where optional): Groq's strict output demands it.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: ProjectName
    role: Role | None
    period: Period | None
    tech_stack: TechStack
    highlights: list[Highlight] = Field(max_length=10)

    def keep_supported(self, text: str) -> None:
        def supported(claim: str) -> bool:
            return normalise(claim) in text

        self.role = self.role if self.role and supported(self.role) else None
        self.period = self.period if self.period and supported(self.period) else None
        self.tech_stack = [item for item in self.tech_stack if supported(item)]
        self.highlights = [line for line in self.highlights if supported(line)]


class ResumeProjectsOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    projects: list[ResumeProject] = Field(max_length=20)

    @model_validator(mode="after")
    def drop_unsupported_claims(self, info: ValidationInfo) -> "ResumeProjectsOutput":
        text = (info.context or {}).get("resume_text", "")
        self.projects = [p for p in self.projects if normalise(p.name) in text]
        for project in self.projects:
            project.keep_supported(text)
        return self


def extract(
    session: Session, providers: Mapping[str, LLMProvider], resume_text: str
) -> StructuredResult[ResumeProjectsOutput]:
    context = {"resume_text": normalise(sanitize_text(resume_text))}
    return llm_service.generate_structured(
        session,
        providers,
        load_prompt(*RESUME_PROJECTS_PROMPT),
        {"resume": resume_text},
        ResumeProjectsOutput,
        validation_context=context,
    )
