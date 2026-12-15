"""The learning roadmap agent: orders the user's skill gaps and suggests an activity for each.

The gaps are computed deterministically (job_matching_service.skill_gaps); the LLM may only
plan around them. A roadmap item for a skill that is not one of the gaps sent is an
unsupported claim and makes the reply invalid (llm_service retries or falls back).
"""

import json
from collections.abc import Mapping
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator
from sqlalchemy.orm import Session

from app.integrations.llm.base import LLMProvider
from app.integrations.llm.prompts import load_prompt
from app.services import llm_service
from app.services.job_matching_service import SkillGap
from app.services.llm_service import StructuredResult
from app.utils.skill_vocabulary import canonical_key

ROADMAP_PROMPT = ("learning_roadmap", "v1")
MAX_ITEMS = 8


def _clean(value: str) -> str:
    return " ".join(value.split())


class RoadmapItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skill: str
    activity: Annotated[str, Field(min_length=1, max_length=200)]  # a learning activity title
    reason: Annotated[str, Field(min_length=1, max_length=300)]
    estimated_hours: Annotated[int, Field(ge=1, le=200)]

    @field_validator("activity", "reason", mode="before")
    @classmethod
    def single_spaced(cls, value: Any) -> Any:
        return _clean(value) if isinstance(value, str) else value

    @field_validator("skill")
    @classmethod
    def one_of_the_gaps(cls, value: str, info: ValidationInfo) -> str:
        """Stored with the gap's own spelling, so it matches the skill the jobs ask for."""
        gaps = {canonical_key(gap): gap for gap in (info.context or {}).get("gaps", [])}
        key = canonical_key(value)
        if key not in gaps:
            raise ValueError(f"{value!r} is not one of the skill gaps")
        return gaps[key]


class RoadmapOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: Annotated[list[RoadmapItem], Field(min_length=1, max_length=MAX_ITEMS)]

    @field_validator("items")
    @classmethod
    def no_repeats(cls, items: list[RoadmapItem]) -> list[RoadmapItem]:
        pairs = [(item.skill, item.activity.casefold()) for item in items]
        if len(pairs) != len(set(pairs)):
            raise ValueError("an activity is repeated")
        return items


def plan(
    session: Session,
    providers: Mapping[str, LLMProvider],
    gaps: list[SkillGap],
    goals: dict[str, Any],
) -> StructuredResult[RoadmapOutput]:
    facts = {
        "skill_gaps": [{"skill": gap.skill, "open_jobs_asking": gap.jobs} for gap in gaps],
        **goals,
    }
    return llm_service.generate_structured(
        session,
        providers,
        load_prompt(*ROADMAP_PROMPT),
        {"facts": json.dumps(facts, ensure_ascii=False)},
        RoadmapOutput,
        validation_context={"gaps": [gap.skill for gap in gaps]},
    )
