"""The project question agent: likely interview questions about one of the user's projects.

A question may be tagged only with a technology in the project's stack; any other tag is an
unsupported claim and makes the reply invalid (llm_service retries or falls back).
"""

import json
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, model_validator
from sqlalchemy.orm import Session

from app.integrations.llm.base import LLMProvider
from app.integrations.llm.prompts import load_prompt
from app.schemas.projects import ProposedQuestion
from app.services import llm_service
from app.services.llm_service import StructuredResult
from app.utils.skill_vocabulary import canonical_key

QUESTIONS_PROMPT = ("project_questions", "v1")


class ProjectQuestionsOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    questions: list[ProposedQuestion] = Field(min_length=3, max_length=10)

    @model_validator(mode="after")
    def only_listed_technologies(self, info: ValidationInfo) -> "ProjectQuestionsOutput":
        known = {canonical_key(t): t for t in (info.context or {}).get("tech_stack", [])}
        for question in self.questions:
            if question.technology is None:
                continue
            key = canonical_key(question.technology)
            if key not in known:
                raise ValueError(f"{question.technology!r} is not in the tech stack")
            question.technology = known[key]  # the project's spelling
        if len({q.question.casefold() for q in self.questions}) != len(self.questions):
            raise ValueError("a question is repeated")
        return self


def propose(
    session: Session, providers: Mapping[str, LLMProvider], facts: dict[str, Any]
) -> StructuredResult[ProjectQuestionsOutput]:
    return llm_service.generate_structured(
        session,
        providers,
        load_prompt(*QUESTIONS_PROMPT),
        {"facts": json.dumps(facts, ensure_ascii=False)},
        ProjectQuestionsOutput,
        validation_context={"tech_stack": facts["tech_stack"]},
    )
