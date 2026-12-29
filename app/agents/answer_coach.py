"""The answer feedback agent: what a practice answer missed, how to say it better, one "why".

It never scores. When the question is about a project, every number in the feedback must come
from the facts, so it cannot invent results for the user's own work.
"""

import json
import re
from collections.abc import Mapping
from typing import Annotated, Any

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationInfo,
    model_validator,
)
from sqlalchemy.orm import Session

from app.integrations.llm.base import LLMProvider
from app.integrations.llm.prompts import load_prompt
from app.services import llm_service
from app.services.llm_service import StructuredResult
from app.utils.sanitization import sanitize_text

FEEDBACK_PROMPT = ("answer_feedback", "v2")
_NUMBER = re.compile(r"\d+(?:\.\d+)?")


def _text(max_length: int) -> StringConstraints:
    return StringConstraints(strip_whitespace=True, min_length=1, max_length=max_length)


class AnswerFeedback(BaseModel):
    model_config = ConfigDict(extra="forbid")

    missed_points: Annotated[list[Annotated[str, _text(300)]], Field(max_length=5)]
    explanation_feedback: Annotated[str, _text(1000)]
    follow_up: Annotated[str, _text(300)]

    @model_validator(mode="after")
    def no_invented_numbers(self, info: ValidationInfo) -> "AnswerFeedback":
        allowed = (info.context or {}).get("numbers")
        if allowed is None:  # not about the user's project: general facts may use numbers
            return self
        text = " ".join([*self.missed_points, self.explanation_feedback, self.follow_up])
        unknown = set(_NUMBER.findall(text)) - set(allowed)
        if unknown:
            raise ValueError(f"numbers not in the facts: {sorted(unknown)}")
        return self


def review(
    session: Session, providers: Mapping[str, LLMProvider], facts: dict[str, Any]
) -> StructuredResult[AnswerFeedback]:
    payload = json.dumps(facts, ensure_ascii=False)
    # As the provider sees them: the facts are sanitized on the way out.
    numbers = _NUMBER.findall(sanitize_text(payload)) if facts["project"] else None
    return llm_service.generate_structured(
        session,
        providers,
        load_prompt(*FEEDBACK_PROMPT),
        {"facts": payload},
        AnswerFeedback,
        validation_context={"numbers": numbers},
    )
