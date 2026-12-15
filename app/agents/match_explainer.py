"""The match explanation agent: puts a deterministic score into words. It never scores.

The LLM sees only the score's facts (factor scores, band, skill names, uncertainty codes, the
job title and company) and must stay within them:
- every skill it cites is one of the score's matched or missing skills, on the right side, and
  named in the text;
- every number in the text is a number from the facts, so it cannot state another score.
A reply that breaks a rule is invalid, and llm_service retries or falls back.
"""

import json
import re
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationInfo, field_validator, model_validator
from sqlalchemy.orm import Session

from app.integrations.llm.base import LLMProvider
from app.integrations.llm.prompts import load_prompt
from app.models.job import Job
from app.models.job_match import FACTOR_COLUMNS, JobMatchScore
from app.services import llm_service
from app.services.llm_service import StructuredResult
from app.utils.sanitization import sanitize_text
from app.utils.scoring import band

EXPLANATION_PROMPT = ("match_explanation", "v1")
MAX_EXPLANATION_LENGTH = 1500
_NUMBER = re.compile(r"\d+(?:\.\d+)?")


class ExplanationOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    explanation: str
    matched_skills_cited: list[str]
    missing_skills_cited: list[str]

    @field_validator("explanation")
    @classmethod
    def readable_length(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value or len(value) > MAX_EXPLANATION_LENGTH:
            raise ValueError(f"explanation must be 1-{MAX_EXPLANATION_LENGTH} characters")
        return value

    @model_validator(mode="after")
    def only_supported_claims(self, info: ValidationInfo) -> "ExplanationOutput":
        facts = info.context or {}
        _check_cited(self.matched_skills_cited, facts.get("matched_skills", []), "matched")
        _check_cited(self.missing_skills_cited, facts.get("missing_skills", []), "missing")
        text = self.explanation.casefold()
        for skill in (*self.matched_skills_cited, *self.missing_skills_cited):
            if skill.casefold() not in text:
                raise ValueError(f"cited skill {skill!r} is not named in the explanation")
        unknown = set(_NUMBER.findall(self.explanation)) - set(facts.get("numbers", []))
        if unknown:
            raise ValueError(f"numbers not in the facts: {sorted(unknown)}")
        return self


def _check_cited(cited: list[str], allowed: list[str], side: str) -> None:
    known = {skill.casefold() for skill in allowed}
    invented = [skill for skill in cited if skill.casefold() not in known]
    if invented:
        raise ValueError(f"{side} skills not in the score: {invented}")


def match_facts(job: Job, score: JobMatchScore) -> dict[str, Any]:
    """Everything the explanation may rest on. No description, no salary amount."""
    return {
        "job_title": job.title,
        "company": job.company.name,
        "overall_score": score.overall_score,
        "band": band(score.overall_score),
        "is_stretch": score.is_stretch,
        "factors": {factor: getattr(score, factor) for factor in FACTOR_COLUMNS},
        "matched_skills": score.matched_skills,
        "missing_skills": score.missing_skills,
        "uncertain_factors": score.uncertainty,
    }


def explain(
    session: Session, providers: Mapping[str, LLMProvider], job: Job, score: JobMatchScore
) -> StructuredResult[ExplanationOutput]:
    facts = json.dumps(match_facts(job, score), ensure_ascii=False)
    context = {
        "matched_skills": score.matched_skills,
        "missing_skills": score.missing_skills,
        # As the provider sees them: the facts are sanitized on the way out.
        "numbers": _NUMBER.findall(sanitize_text(facts)),
    }
    return llm_service.generate_structured(
        session,
        providers,
        load_prompt(*EXPLANATION_PROMPT),
        {"facts": facts},
        ExplanationOutput,
        validation_context=context,
    )
