"""The profile optimizer: evidence-only rules propose, the user decides.

Approving a Naukri section (key skills, headline) queues an update for the browser helper
(task 019); at most one update is queued per day, and later approvals wait as "approved".
Approving a verified-skill draft applies the change to the skill. An alternative suggestion
(015d) is written by the LLM under the same evidence rules and replaces the pending one.
Nothing here contacts Naukri.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.agents import profile_writer
from app.agents.execution import run_agent
from app.agents.profile_writer import AlternativeOutput
from app.core.exceptions import ConflictError, FieldValidationError
from app.integrations.llm.base import LLMProvider
from app.models.agent import AgentRun
from app.models.base import utc_now
from app.models.profile_optimizer import (
    NAUKRI_SECTIONS,
    ProfileRecommendation,
    ProfileUpdateQueueItem,
)
from app.repositories import profile_optimizer_repository as repository
from app.repositories.profile_optimizer_repository import RecommendationFilters
from app.schemas.profile_optimizer import RecommendationSearchParams
from app.services import (
    agent_run_service,
    audit_service,
    career_profile_service,
    job_matching_service,
    memory_service,
    profile_recommendation_service,
    skill_service,
)
from app.services.agent_run_service import AuditEntry
from app.services.llm_service import StructuredResult
from app.services.profile_recommendation_service import RECOMMENDATION_LIFETIME, Draft
from app.utils import profile_rules
from app.utils.profile_rules import SkillFact, Suggestion
from app.utils.skill_vocabulary import canonical_key

MAX_HEADLINE_LENGTH = profile_rules.MAX_HEADLINE_LENGTH


@dataclass(frozen=True)
class EvaluationResult:
    created: list[ProfileRecommendation]
    superseded: int
    unchanged: int
    missing_profile_fields: list[str]


def evaluate(session: Session) -> EvaluationResult:
    profile_recommendation_service.expire_stale(session)
    profile = career_profile_service.find_profile(session)
    facts = _skill_facts(session)
    suggestions = [
        profile_rules.key_skills(facts),
        profile_rules.headline(
            list(profile.target_roles) if profile else [],
            profile.experience_years if profile else None,
            facts,
        ),
    ]
    created: list[ProfileRecommendation] = []
    superseded = unchanged = 0
    for suggestion in filter(None, suggestions):
        proposal = profile_recommendation_service.propose(session, _draft(suggestion))
        superseded += proposal.superseded
        if proposal.recommendation is None:
            unchanged += 1
        else:
            created.append(proposal.recommendation)
    counts = {"created": len(created), "superseded": superseded, "unchanged": unchanged}
    audit_service.record_event(
        session, "optimizer.evaluated", "Profile evaluated.", metadata=counts
    )
    session.commit()
    missing = career_profile_service.missing_fields(profile)
    return EvaluationResult(created, superseded, unchanged, missing)


def approve(
    session: Session, recommendation_id: str, decided_by: str = "api"
) -> ProfileRecommendation:
    return _decide(session, recommendation_id, "approved", decided_by)


def reject(
    session: Session, recommendation_id: str, decided_by: str = "api"
) -> ProfileRecommendation:
    return _decide(session, recommendation_id, "rejected", decided_by)


def _decide(
    session: Session, recommendation_id: str, decision: str, decided_by: str
) -> ProfileRecommendation:
    recommendation = profile_recommendation_service.get_pending(session, recommendation_id)
    handler = _DECISION_HANDLERS.get(recommendation.section, _queue_naukri_update)
    handler(session, recommendation, decision)
    recommendation.status = decision
    profile_recommendation_service.record_decision(
        session, recommendation, decision, decided_by=decided_by
    )
    session.commit()
    return recommendation


def _apply_skill_change(
    session: Session, recommendation: ProfileRecommendation, decision: str
) -> None:
    if decision == "approved":
        changes = recommendation.proposed_changes or {}
        skill_service.apply_approved_change(session, recommendation.entity_id or "", changes)


def _queue_naukri_update(
    session: Session, recommendation: ProfileRecommendation, decision: str
) -> None:
    if decision == "approved":
        _queue_update(session, recommendation)


# What a decision does, per section; Naukri sections (the default) queue an update. A new
# kind of approval adds an entry here (coding-standards: add, don't branch).
_DECISION_HANDLERS: dict[str, Callable[[Session, ProfileRecommendation, str], None]] = {
    "verified_skill": _apply_skill_change,
    "career_memory": memory_service.apply_decision,
}
# Sections whose drafts are structured changes, not text: they can't be edited.
_STRUCTURED_SECTIONS = ("verified_skill", "career_memory")


def edit(session: Session, recommendation_id: str, content: str) -> ProfileRecommendation:
    """Replace the suggestion with the user's text. It stays pending: approval is separate."""
    recommendation = profile_recommendation_service.get_pending(session, recommendation_id)
    if recommendation.section in _STRUCTURED_SECTIONS:
        raise ConflictError("This change can't be edited; reject it and request the change again.")
    if recommendation.section == "headline" and len(content) > MAX_HEADLINE_LENGTH:
        message = f"must be at most {MAX_HEADLINE_LENGTH} characters for a headline"
        raise FieldValidationError("body.suggested_content", message)
    recommendation.suggested_content = content
    recommendation.expires_at = utc_now() + RECOMMENDATION_LIFETIME  # fresh content, fresh clock
    profile_recommendation_service.record_decision(session, recommendation, "edited", content)
    session.commit()
    return recommendation


def alternative(
    session: Session, providers: Mapping[str, LLMProvider], recommendation_id: str
) -> ProfileRecommendation:
    """An LLM-written alternative to a pending headline or key-skills suggestion. It is a new
    pending recommendation and supersedes the current one; the user still decides."""
    current = profile_recommendation_service.get_pending(session, recommendation_id)
    if current.section not in NAUKRI_SECTIONS:
        raise ConflictError(
            "Only headline and key-skills suggestions have alternatives.",
            field="section",
            detail=current.section,
        )
    facts = _alternative_facts(session, current)
    run = agent_run_service.start_run(session, "profile", "alternative", None)
    session.commit()
    result = run_agent(
        session, run, lambda: profile_writer.write_alternative(session, providers, facts)
    )
    draft = Draft(
        section=current.section,
        content=result.value.content,
        reason=result.value.reason,
        confidence=current.confidence,  # the same evidence as the suggestion it replaces
        evidence=[*current.supporting_evidence, {"alternative_to": current.id, "run_id": run.id}],
        prompt_version="/".join(profile_writer.ALTERNATIVE_PROMPT),
    )
    created = profile_recommendation_service.propose(session, draft).recommendation
    if created is None:  # already the last approved content: nothing new to decide
        raise ConflictError("The alternative matches your last approved content.")
    profile_recommendation_service.record(session, created, "created")
    _finish_alternative_run(session, run, result, created)
    session.commit()
    return created


def get_recommendation(session: Session, recommendation_id: str) -> ProfileRecommendation:
    recommendation = profile_recommendation_service.get(session, recommendation_id)
    session.commit()  # keeps any expiry that get() applied
    return recommendation


def search_recommendations(
    session: Session, params: RecommendationSearchParams
) -> tuple[Sequence[ProfileRecommendation], int]:
    profile_recommendation_service.expire_stale(session)
    session.commit()
    filters = RecommendationFilters(status=params.status, section=params.section)
    found = repository.search(session, filters, params.offset, params.page_size)
    return found, repository.count(session, filters)


def _queue_update(session: Session, recommendation: ProfileRecommendation) -> None:
    """Queue the approved content, unless an update was already queued today."""
    queue_now = repository.queued_since(session, _local_midnight()) == 0
    item = ProfileUpdateQueueItem(
        recommendation=recommendation,
        idempotency_key=f"profile_update:{recommendation.id}",
        section=recommendation.section,
        approved_content=recommendation.suggested_content,
        status="queued" if queue_now else "approved",
        queued_at=utc_now() if queue_now else None,
    )
    repository.add(session, item)
    audit_service.record_event(
        session,
        "profile_update.queued",
        "Profile update added to the queue.",
        entity_type="profile_update",
        entity_id=item.id,
        metadata={"status": item.status, "section": item.section},
    )


def _local_midnight() -> datetime:
    # "One update per day" means the user's day; the API runs on the user's machine.
    return (
        datetime.now()
        .astimezone()
        .replace(hour=0, minute=0, second=0, microsecond=0)
        .astimezone(UTC)
    )


def _skill_facts(session: Session) -> list[SkillFact]:
    demand = job_matching_service.skill_demand(session)
    return [
        SkillFact(
            name=skill.name,
            verified=skill.verification_status == "verified",
            demand=demand[canonical_key(skill.name)],
        )
        for skill in skill_service.all_skills(session)
    ]


def _alternative_facts(session: Session, current: ProfileRecommendation) -> dict[str, Any]:
    profile = career_profile_service.find_profile(session)
    years = profile.experience_years if profile else None
    return {
        "section": current.section,
        "current_suggestion": current.suggested_content,
        "target_roles": list(profile.target_roles) if profile else [],
        # 4.0 is written "4", so the headline's number check matches how it reads.
        "experience_years": f"{years:g}" if years is not None else None,
        "your_skills": [
            {"name": s.name, "verified": s.verified, "jobs_matching": s.demand}
            for s in _skill_facts(session)
        ],
    }


def _finish_alternative_run(
    session: Session,
    run: AgentRun,
    result: StructuredResult[AlternativeOutput],
    created: ProfileRecommendation,
) -> None:
    run.provider, run.model = result.provider, result.model
    run.prompt_version = created.prompt_version
    step = AuditEntry(
        "step.write_alternative",
        input_reference=f"profile_recommendations:{created.supporting_evidence[-1]['alternative_to']}",
        sources=["profile", "skills"],
        validation_result={"valid": True, "model": "AlternativeOutput"},
        metadata={"section": created.section, "skills_used": len(result.value.skills_used)},
    )
    agent_run_service.log(session, run.id, step)
    agent_run_service.complete_run(session, run, f"profile_recommendations:{created.id}")


def _draft(suggestion: Suggestion) -> Draft:
    return Draft(
        section=suggestion.section,
        content=suggestion.content,
        reason=suggestion.reason,
        confidence=suggestion.confidence,
        evidence=suggestion.evidence,
    )
