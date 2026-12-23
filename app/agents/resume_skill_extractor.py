"""The resume skill extraction agent: proposes skills, never saves or verifies them.

The LLM sees the sanitized resume text and must stay within it: every skill name and every
evidence excerpt it returns has to occur in that text, so it cannot invent a skill or a quote.
A reply that breaks a rule is invalid, and llm_service retries or falls back.
"""

from collections.abc import Mapping
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, model_validator
from sqlalchemy.orm import Session

from app.integrations.llm.base import LLMProvider
from app.integrations.llm.prompts import load_prompt
from app.models.skill import Proficiency
from app.schemas.resume import MAX_EXCERPT_CHARS, ExtractedSkill
from app.schemas.skills import Category
from app.services import llm_service
from app.services.llm_service import StructuredResult
from app.utils.sanitization import sanitize_text

RESUME_SKILLS_PROMPT = ("resume_skills", "v1")
MAX_SKILLS = 80


# Markdown escapes and emphasis from a Word/PDF conversion (Multi\-tenant, __Python__).
# The model reads them as formatting and quotes the plain text, so both sides drop them.
_MARKDOWN_MARKS = str.maketrans("", "", "\\*_")
# Models retype dashes and curly quotes from a Word conversion as other characters.
_TYPOGRAPHY = str.maketrans(
    dict.fromkeys("\u2010\u2011\u2012\u2013\u2014\u2212", "-")
    | dict.fromkeys("\u2018\u2019", "'")
    | dict.fromkeys("\u201c\u201d", '"')
)


def normalise(text: str) -> str:
    """Form used to compare claims with the resume: ignores space, case, markdown, typography."""
    plain = text.translate(_MARKDOWN_MARKS).translate(_TYPOGRAPHY)
    return " ".join(plain.split()).casefold()


class ProposedSkill(ExtractedSkill):
    """The LLM-facing shape: strict structured outputs (Groq gpt-oss) reject a schema whose
    properties are not all required, so the optional fields are required-but-nullable here."""

    category: Category | None
    proficiency: Proficiency | None
    evidence_excerpt: Annotated[str, Field(min_length=1, max_length=MAX_EXCERPT_CHARS)] | None


class ResumeSkillsOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skills: list[ProposedSkill] = Field(max_length=MAX_SKILLS)

    @model_validator(mode="after")
    def only_supported_claims(self, info: ValidationInfo) -> "ResumeSkillsOutput":
        text = (info.context or {}).get("resume_text", "")
        for skill in self.skills:
            if normalise(skill.name) not in text:
                raise ValueError(f"skill not in the resume: {skill.name!r}")
            if skill.evidence_excerpt and normalise(skill.evidence_excerpt) not in text:
                raise ValueError(f"excerpt not in the resume for skill {skill.name!r}")
        return self


def extract(
    session: Session, providers: Mapping[str, LLMProvider], resume_text: str
) -> StructuredResult[ResumeSkillsOutput]:
    # Claims are checked against what the provider sees: the sanitized text.
    context = {"resume_text": normalise(sanitize_text(resume_text))}
    return llm_service.generate_structured(
        session,
        providers,
        load_prompt(*RESUME_SKILLS_PROMPT),
        {"resume": resume_text},
        ResumeSkillsOutput,
        validation_context=context,
    )
