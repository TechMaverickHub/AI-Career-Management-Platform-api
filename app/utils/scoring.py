"""Deterministic job match scoring. Pure functions: no database, no LLM.

Model 1.0, documented in .claude/tasks/011-job-matching.md:

    overall = Σ factor * weight% / 100, rounded half up; each factor 0-100

Weights are whole percentages summing to 100, so the overall score is computed in integers:
exact, with no floating-point drift at the .5 boundary.

A factor without the data to judge it scores a neutral 50 and reports an uncertainty reason,
so missing data neither rewards nor punishes and stays visible. To add a factor or change a
weight, add or change it in FACTORS and SCORING_MODEL and bump the version.
"""

import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Literal

from app.utils.deduplication import normalise_text
from app.utils.skill_vocabulary import canonical_key, skills_in, user_skills_in

NEUTRAL = 50
STRETCH_MAX_GAP_YEARS = 3.0
_ROLE_STOP_WORDS = frozenset({"and", "of", "the", "a", "an", "for", "in", "with"})


@dataclass(frozen=True)
class MatchInput:
    job_title: str
    job_description: str
    job_location: str | None = None
    experience_min: float | None = None
    experience_max: float | None = None
    salary_min: int | None = None
    salary_max: int | None = None
    salary_type: str | None = None  # "annual" or "monthly"
    company_credibility: str = "unknown"
    company_watchlist: str = "none"
    target_roles: tuple[str, ...] = ()
    experience_years: float | None = None
    preferred_locations: tuple[str, ...] = ()
    expected_salary: int | None = None  # whole ₹ a year; private, never leaves this module
    skills: tuple[str, ...] = ()


@dataclass(frozen=True)
class FactorResult:
    score: int
    uncertainty: str | None = None


@dataclass(frozen=True)
class ScoringModel:
    version: str
    weights: MappingProxyType[str, int]  # whole percentages, summing to 100


@dataclass(frozen=True)
class MatchResult:
    overall_score: int
    factors: dict[str, int]
    matched_skills: list[str]
    missing_skills: list[str]
    uncertainty: list[dict[str, str]] = field(default_factory=list)
    is_stretch: bool = False
    scoring_model_version: str = ""


def round_half_up(value: float) -> int:
    # Halves go up (62.5 -> 63), as a reader expects; built-in round() sends them to even.
    return math.floor(value + 0.5)


def _neutral(reason: str) -> FactorResult:
    return FactorResult(NEUTRAL, reason)


def skill_overlap(data: MatchInput) -> tuple[list[str], list[str]]:
    """(matched, missing): the user's skills the JD names, and vocabulary skills it names that
    the user lacks. Both sorted, case-insensitively."""
    matched = user_skills_in(data.job_description, data.skills)
    missing = [s for s in skills_in(data.job_description) if canonical_key(s) not in matched]
    return sorted(matched.values(), key=str.casefold), sorted(missing, key=str.casefold)


def technical_fit(data: MatchInput) -> FactorResult:
    """100 * matched / (matched + missing); no skills found in the JD → neutral."""
    matched, missing = skill_overlap(data)
    total = len(matched) + len(missing)
    if total == 0:
        return _neutral("no_skills_detected")
    return FactorResult(round_half_up(100 * len(matched) / total))


def experience_fit(data: MatchInput) -> FactorResult:
    """In range → 100; 25 off per year short (floor 0); 10 off per year over (floor 50)."""
    if data.experience_years is None:
        return _neutral("profile_experience_missing")
    if data.experience_min is None and data.experience_max is None:
        return _neutral("job_experience_missing")
    years = data.experience_years
    if data.experience_min is not None and years < data.experience_min:
        return FactorResult(max(0, round_half_up(100 - 25 * (data.experience_min - years))))
    if data.experience_max is not None and years > data.experience_max:
        return FactorResult(max(50, round_half_up(100 - 10 * (years - data.experience_max))))
    return FactorResult(100)


def _words(text: str) -> set[str]:
    return set(re.findall(r"\w+", normalise_text(text))) - _ROLE_STOP_WORDS


def role_relevance(data: MatchInput) -> FactorResult:
    """The best target role's share of words found in the job title."""
    roles = [_words(role) for role in data.target_roles if _words(role)]
    if not roles:
        return _neutral("profile_roles_missing")
    title = _words(data.job_title)
    return FactorResult(round_half_up(100 * max(len(role & title) / len(role) for role in roles)))


def location_fit(data: MatchInput) -> FactorResult:
    """100 when a preferred location and the job location contain one another, else 0."""
    if not data.job_location:
        return _neutral("job_location_missing")
    if not data.preferred_locations:
        return _neutral("profile_locations_missing")
    job = normalise_text(data.job_location)
    preferred = [normalise_text(p) for p in data.preferred_locations]
    return FactorResult(100 if any(p in job or job in p for p in preferred) else 0)


def salary_fit(data: MatchInput) -> FactorResult:
    """Annual pay (monthly * 12; the max, else the min) against the expectation, capped at
    100. No expectation (null or 0) → 100: any pay meets it."""
    pay = data.salary_max if data.salary_max is not None else data.salary_min
    if pay is None:
        return _neutral("job_salary_missing")
    if data.expected_salary is None:
        return _neutral("profile_salary_missing")
    if data.expected_salary == 0:
        return FactorResult(100)
    annual = pay * 12 if data.salary_type == "monthly" else pay
    return FactorResult(min(100, round_half_up(100 * annual / data.expected_salary)))


_CREDIBILITY_SCORES = {"verified": 100, "suspicious": 0}


def company_quality(data: MatchInput) -> FactorResult:
    """verified 100, unknown neutral, suspicious 0; an excluded company is 0."""
    if data.company_watchlist == "excluded":
        return FactorResult(0)
    if data.company_credibility not in _CREDIBILITY_SCORES:
        return _neutral("company_unverified")
    return FactorResult(_CREDIBILITY_SCORES[data.company_credibility])


Factor = Callable[[MatchInput], FactorResult]

# The registry: one place to add a factor. Keys are the stored column names.
FACTORS: MappingProxyType[str, Factor] = MappingProxyType(
    {
        "technical_fit": technical_fit,
        "experience_fit": experience_fit,
        "role_relevance": role_relevance,
        "location_fit": location_fit,
        "salary_fit": salary_fit,
        "company_quality": company_quality,
    }
)

SCORING_MODEL = ScoringModel(
    version="1.0",
    weights=MappingProxyType(
        {
            "technical_fit": 35,
            "experience_fit": 20,
            "role_relevance": 15,
            "location_fit": 10,
            "salary_fit": 10,
            "company_quality": 10,
        }
    ),
)


def is_stretch(data: MatchInput) -> bool:
    """1-3 years under the job's minimum: above the user's level, but worth trying."""
    if data.experience_years is None or data.experience_min is None:
        return False
    return 0 < data.experience_min - data.experience_years <= STRETCH_MAX_GAP_YEARS


Band = Literal["strong", "suitable", "secondary"]


def band(overall_score: int) -> Band:
    """80-100 strong, 60-79 suitable, below 60 secondary."""
    if overall_score >= 80:
        return "strong"
    return "suitable" if overall_score >= 60 else "secondary"


def score(data: MatchInput, model: ScoringModel = SCORING_MODEL) -> MatchResult:
    results = {name: factor(data) for name, factor in FACTORS.items()}
    weighted = sum(results[name].score * weight for name, weight in model.weights.items())
    overall = (weighted + 50) // 100  # integer half-up of weighted / 100
    matched, missing = skill_overlap(data)
    return MatchResult(
        overall_score=overall,
        factors={name: result.score for name, result in results.items()},
        matched_skills=matched,
        missing_skills=missing,
        uncertainty=[
            {"factor": name, "reason": result.uncertainty}
            for name, result in results.items()
            if result.uncertainty
        ],
        is_stretch=is_stretch(data),
        scoring_model_version=model.version,
    )
