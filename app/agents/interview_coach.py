"""The interview preparation agent: focus areas, likely questions and questions to ask.

It sees the interview's type and round, the role, company, the user's skill names and target
roles, and the linked job (title, capped description, matched/missing skills). Never the
user's interview notes. A focus area may name a skill only if it is one the facts list (the
user's skills or the job's matched/missing skills); anything else is an unsupported claim and
makes the reply invalid (llm_service retries or falls back).
"""

import json
from collections.abc import Mapping
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationInfo,
    field_validator,
)
from sqlalchemy.orm import Session

from app.integrations.llm.base import LLMProvider
from app.integrations.llm.prompts import load_prompt
from app.services import llm_service
from app.services.llm_service import StructuredResult
from app.utils.skill_vocabulary import canonical_key

PREPARATION_PROMPT = ("interview_preparation", "v1")


def _text(max_length: int) -> StringConstraints:
    return StringConstraints(strip_whitespace=True, min_length=1, max_length=max_length)


Topic = Annotated[str, _text(100)]
Reason = Annotated[str, _text(300)]
QuestionText = Annotated[str, _text(300)]
Tips = Annotated[str, _text(500)]
AskText = Annotated[str, _text(200)]


class FocusArea(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic: Topic
    reason: Reason
    skill: str | None = None

    @field_validator("skill")
    @classmethod
    def a_known_skill(cls, value: str | None, info: ValidationInfo) -> str | None:
        """Stored in the facts' spelling."""
        if value is None:
            return None
        known = {canonical_key(s): s for s in (info.context or {}).get("skills", [])}
        if canonical_key(value) not in known:
            raise ValueError(f"{value!r} is not one of the skills in the facts")
        return known[canonical_key(value)]


class PracticeQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: QuestionText
    kind: Literal["technical", "behavioral", "situational", "company", "other"]
    tips: Tips


class PreparationOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    focus_areas: Annotated[list[FocusArea], Field(min_length=1, max_length=6)]
    questions: Annotated[list[PracticeQuestion], Field(min_length=3, max_length=10)]
    questions_to_ask: Annotated[list[AskText], Field(max_length=5)]

    @field_validator("questions")
    @classmethod
    def no_repeats(cls, questions: list[PracticeQuestion]) -> list[PracticeQuestion]:
        keys = [" ".join(q.question.casefold().split()) for q in questions]
        if len(keys) != len(set(keys)):
            raise ValueError("a question is repeated")
        return questions


def prepare(
    session: Session, providers: Mapping[str, LLMProvider], facts: dict[str, Any]
) -> StructuredResult[PreparationOutput]:
    job = facts.get("job") or {}
    skills = [
        *(skill["name"] for skill in facts["your_skills"]),
        *job.get("matched_skills", []),
        *job.get("missing_skills", []),
    ]
    return llm_service.generate_structured(
        session,
        providers,
        load_prompt(*PREPARATION_PROMPT),
        {"facts": json.dumps(facts, ensure_ascii=False)},
        PreparationOutput,
        validation_context={"skills": skills},
    )
