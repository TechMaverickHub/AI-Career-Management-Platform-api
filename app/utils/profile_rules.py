"""Evidence-only profile rules (version rules-1.0). Pure functions: no database, no LLM.

Every suggestion is built from facts the user already recorded (skills, verification,
target roles, experience) and how often scored jobs asked for each skill. Nothing claims a
skill the user does not have. The rules and their numbers are documented in
.claude/tasks/012-profile-optimizer.md.
"""

from dataclasses import dataclass, field
from typing import Any

RULES_VERSION = "rules-1.0"
MAX_KEY_SKILLS = 20
MAX_HEADLINE_SKILLS = 3
MAX_HEADLINE_LENGTH = 250


@dataclass(frozen=True)
class SkillFact:
    name: str
    verified: bool
    demand: int = 0  # jobs whose latest match lists this skill as matched


@dataclass(frozen=True)
class Suggestion:
    section: str
    content: str
    reason: str
    confidence: int
    evidence: list[dict[str, Any]] = field(default_factory=list)


def rank_skills(skills: list[SkillFact]) -> list[SkillFact]:
    """Verified first, then the most asked-for, then by name."""
    return sorted(skills, key=lambda s: (not s.verified, -s.demand, s.name.casefold()))


def key_skills(skills: list[SkillFact]) -> Suggestion | None:
    """The user's own skills in the order that helps most; confidence is the verified share."""
    ranked = rank_skills(skills)[:MAX_KEY_SKILLS]
    if not ranked:
        return None
    verified = sum(s.verified for s in ranked)
    return Suggestion(
        section="key_skills",
        content=", ".join(s.name for s in ranked),
        reason="Lists your skills with verified ones first, then those jobs ask for most.",
        confidence=(100 * verified + len(ranked) // 2) // len(ranked),
        evidence=[{"skill": s.name, "verified": s.verified, "demand": s.demand} for s in ranked],
    )


def _years(value: float) -> str:
    return f"{value:g} years" if value != 1 else "1 year"


def headline(
    target_roles: list[str], experience_years: float | None, skills: list[SkillFact]
) -> Suggestion | None:
    """'{role} | {n} years | {top verified skills}'. Needs a target role; only verified
    skills are named, so the headline claims nothing without evidence. Confidence: 50, + 25
    with experience, + 25 with a verified skill."""
    if not target_roles:
        return None
    verified = [s for s in rank_skills(skills) if s.verified][:MAX_HEADLINE_SKILLS]
    head = [target_roles[0]] + ([_years(experience_years)] if experience_years else [])
    named = list(verified)
    content = " | ".join([*head, ", ".join(s.name for s in named)] if named else head)
    while len(content) > MAX_HEADLINE_LENGTH and named:
        named.pop()  # drop the least-ranked skill until it fits
        content = " | ".join([*head, ", ".join(s.name for s in named)] if named else head)
    content = content[:MAX_HEADLINE_LENGTH]
    evidence: list[dict[str, Any]] = [{"target_role": target_roles[0]}]
    if experience_years:
        evidence.append({"experience_years": experience_years})
    evidence += [{"skill": s.name, "verified": True, "demand": s.demand} for s in named]
    return Suggestion(
        section="headline",
        content=content,
        reason="Puts your target role, experience and verified skills first.",
        confidence=50 + (25 if experience_years else 0) + (25 if named else 0),
        evidence=evidence,
    )
