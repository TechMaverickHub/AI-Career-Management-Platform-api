"""The profile writer agent: an alternative headline or key-skills list, evidence only.

The same rules as the deterministic suggestions (rules-1.0) bind it:
- a headline names only verified skills, and every number in it comes from the facts;
- key skills are only the user's own skills, at most 20, no repeats.
The alternative must differ from the current suggestion. A reply that breaks a rule is
invalid; llm_service retries or falls back.
"""

import json
import re
from collections.abc import Mapping
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, model_validator
from sqlalchemy.orm import Session

from app.integrations.llm.base import LLMProvider
from app.integrations.llm.prompts import load_prompt
from app.services import llm_service
from app.services.llm_service import StructuredResult
from app.utils.profile_rules import MAX_HEADLINE_LENGTH, MAX_KEY_SKILLS
from app.utils.sanitization import sanitize_text
from app.utils.skill_vocabulary import canonical_key

ALTERNATIVE_PROMPT = ("profile_alternative", "v1")
_NUMBER = re.compile(r"\d+(?:\.\d+)?")


def _normalised(text: str) -> str:
    return " ".join(text.casefold().split())


class AlternativeOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str
    reason: Annotated[str, Field(min_length=1, max_length=500)]
    skills_used: list[str]

    @model_validator(mode="after")
    def evidence_only(self, info: ValidationInfo) -> "AlternativeOutput":
        facts = info.context or {}
        self.content = " ".join(self.content.split())
        if not self.content or _normalised(self.content) == _normalised(facts["current"]):
            raise ValueError("the alternative must be non-empty and differ from the current one")
        if facts["section"] == "headline":
            self._check_headline(facts)
        else:
            self._check_key_skills(facts)
        return self

    def _check_headline(self, facts: dict[str, Any]) -> None:
        if len(self.content) > MAX_HEADLINE_LENGTH:
            raise ValueError(f"a headline is at most {MAX_HEADLINE_LENGTH} characters")
        verified = {canonical_key(s) for s in facts["verified_skills"]}
        for skill in self.skills_used:
            if canonical_key(skill) not in verified:
                raise ValueError(f"{skill!r} is not a verified skill")
            if skill.casefold() not in self.content.casefold():
                raise ValueError(f"{skill!r} is not named in the headline")
        unknown = set(_NUMBER.findall(self.content)) - set(facts["numbers"])
        if unknown:
            raise ValueError(f"numbers not in the facts: {sorted(unknown)}")

    def _check_key_skills(self, facts: dict[str, Any]) -> None:
        owned = {canonical_key(s): s for s in facts["skills"]}
        items = [item.strip() for item in self.content.split(",") if item.strip()]
        keys = [canonical_key(item) for item in items]
        if not 1 <= len(items) <= MAX_KEY_SKILLS or len(keys) != len(set(keys)):
            raise ValueError(f"key skills are 1-{MAX_KEY_SKILLS} different skills")
        unknown = [item for item, key in zip(items, keys, strict=True) if key not in owned]
        if unknown:
            raise ValueError(f"not your skills: {unknown}")
        self.content = ", ".join(owned[key] for key in keys)  # the user's own spelling
        self.skills_used = [owned[key] for key in keys]


def write_alternative(
    session: Session, providers: Mapping[str, LLMProvider], facts: dict[str, Any]
) -> StructuredResult[AlternativeOutput]:
    rendered = json.dumps(facts, ensure_ascii=False)
    context = {
        "section": facts["section"],
        "current": facts["current_suggestion"],
        "skills": [s["name"] for s in facts["your_skills"]],
        "verified_skills": [s["name"] for s in facts["your_skills"] if s["verified"]],
        "numbers": _NUMBER.findall(sanitize_text(rendered)),
    }
    return llm_service.generate_structured(
        session,
        providers,
        load_prompt(*ALTERNATIVE_PROMPT),
        {"facts": rendered},
        AlternativeOutput,
        validation_context=context,
    )
