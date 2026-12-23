"""Resume skill and project proposals: truncate, ask an agent, audit counts. Nothing is stored."""

import re
from collections.abc import Mapping
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.agents import resume_project_extractor, resume_skill_extractor
from app.integrations.llm.base import LLMProvider
from app.schemas.projects import ProjectCreate
from app.schemas.resume import ExtractedSkill
from app.services import audit_service

# About 6k tokens: keeps one request inside free-tier limits. A resume is rarely longer.
MAX_ANALYSED_CHARS = 24_000


# Word/PDF converters inline icons and logos as base64 data URIs. They carry no skills but
# fill the character budget (and the provider's token limit), cutting off the real text.
_EMBEDDED_IMAGE = re.compile(r"!\[[^\]]*\]\(data:[^)]*\)")


@dataclass(frozen=True)
class Extraction:
    skills: list[ExtractedSkill]
    truncated: bool


@dataclass(frozen=True)
class ProjectExtraction:
    projects: list[ProjectCreate]
    truncated: bool


def _analysed_text(markdown: str) -> tuple[str, bool]:
    markdown = _EMBEDDED_IMAGE.sub("", markdown)
    return markdown[:MAX_ANALYSED_CHARS], len(markdown) > MAX_ANALYSED_CHARS


def extract_projects(
    session: Session, providers: Mapping[str, LLMProvider], markdown: str
) -> ProjectExtraction:
    text, truncated = _analysed_text(markdown)
    result = resume_project_extractor.extract(session, providers, text)
    projects = [
        ProjectCreate(
            name=project.name,
            role=project.role,
            period=project.period,
            tech_stack=project.tech_stack,
            description="\n".join(project.highlights) or None,
        )
        for project in result.value.projects
    ]
    _record(session, "projects", "project_count", len(projects), truncated, result.provider)
    return ProjectExtraction(projects, truncated)


def extract_skills(
    session: Session, providers: Mapping[str, LLMProvider], markdown: str
) -> Extraction:
    text, truncated = _analysed_text(markdown)
    result = resume_skill_extractor.extract(session, providers, text)
    skills = result.value.skills
    _record(session, "skills", "skill_count", len(skills), truncated, result.provider)
    return Extraction(skills, truncated)


def _record(
    session: Session, what: str, count_key: str, count: int, truncated: bool, provider: str
) -> None:
    # Counts only: the resume text and what it names stay out of the audit log.
    audit_service.record_event(
        session,
        f"resume.{what}_extracted",
        f"{what.capitalize()} proposed from a resume.",
        metadata={count_key: count, "truncated": truncated, "provider": provider},
    )
    session.commit()
