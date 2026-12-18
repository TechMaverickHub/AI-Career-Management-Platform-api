"""Resume skill proposals: truncate, ask the agent, audit counts. Nothing is stored."""

from collections.abc import Mapping
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.agents import resume_skill_extractor
from app.integrations.llm.base import LLMProvider
from app.schemas.resume import ExtractedSkill
from app.services import audit_service

# About 6k tokens: keeps one request inside free-tier limits. A resume is rarely longer.
MAX_ANALYSED_CHARS = 24_000


@dataclass(frozen=True)
class Extraction:
    skills: list[ExtractedSkill]
    truncated: bool


def extract_skills(
    session: Session, providers: Mapping[str, LLMProvider], markdown: str
) -> Extraction:
    truncated = len(markdown) > MAX_ANALYSED_CHARS
    result = resume_skill_extractor.extract(session, providers, markdown[:MAX_ANALYSED_CHARS])
    # Counts only: the resume text and the skills it names stay out of the audit log.
    audit_service.record_event(
        session,
        "resume.skills_extracted",
        "Skills proposed from a resume.",
        metadata={
            "skill_count": len(result.value.skills),
            "truncated": truncated,
            "provider": result.provider,
        },
    )
    session.commit()
    return Extraction(result.value.skills, truncated)
