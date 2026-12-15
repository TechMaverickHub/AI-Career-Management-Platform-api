"""Evaluating a job: gather the stored facts, score them deterministically, keep the result.
Explaining a score: the match explanation agent puts the current score into words (015a).

The score comes only from app/utils/scoring.py; the explanation never changes it. The expected
salary is read here, used in memory and stored only as `salary_fit`: never as an amount, and
never in the audit log (nor in the explanation's facts).
"""

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.agents import match_explainer
from app.agents.execution import run_agent
from app.core.exceptions import ConflictError
from app.integrations.llm.base import LLMProvider
from app.models.career_profile import CareerProfile
from app.models.job import Job
from app.models.job_match import JobMatchScore
from app.repositories import job_matches_repository as repository
from app.services import (
    agent_run_service,
    audit_service,
    career_profile_service,
    job_service,
    skill_service,
)
from app.services.agent_run_service import AuditEntry
from app.utils import scoring
from app.utils.scoring import MatchInput
from app.utils.skill_vocabulary import canonical_key


def evaluate_job(session: Session, job_id: str) -> JobMatchScore:
    job = job_service.get_job(session, job_id)
    data = _match_input(job, career_profile_service.find_profile(session), session)
    result = scoring.score(data)
    row = JobMatchScore(
        job_id=job.id,
        overall_score=result.overall_score,
        **result.factors,
        is_stretch=result.is_stretch,
        matched_skills=result.matched_skills,
        missing_skills=result.missing_skills,
        uncertainty=result.uncertainty,
        scoring_model_version=result.scoring_model_version,
    )
    repository.add(session, row)
    audit_service.record_event(
        session,
        "job.evaluated",
        "Job match evaluated.",
        entity_type="job",
        entity_id=job.id,
        metadata={
            "overall_score": result.overall_score,
            "band": scoring.band(result.overall_score),
            "scoring_model_version": result.scoring_model_version,
        },
    )
    session.commit()
    # The job's newest-first score list was loaded before this row existed.
    session.expire(job, ["match_scores"])
    return row


@dataclass(frozen=True)
class Explained:
    run_id: str
    score: JobMatchScore


def explain_job(session: Session, providers: Mapping[str, LLMProvider], job_id: str) -> Explained:
    """Write the explanation of the job's current score, as an agent run. Rewrites it if
    asked again; on failure the score keeps its previous explanation."""
    job = job_service.get_job(session, job_id)
    score = job.latest_match
    if score is None:
        raise ConflictError(
            "This job has no match score yet; evaluate it first.", field="job_id", detail=job.id
        )
    run = agent_run_service.start_run(session, "job_matching", "match_explanation", None)
    session.commit()
    result = run_agent(
        session, run, lambda: match_explainer.explain(session, providers, job, score)
    )
    score.explanation = result.value.explanation
    run.provider, run.model = result.provider, result.model
    run.prompt_version = "/".join(match_explainer.EXPLANATION_PROMPT)
    audit_service.record_event(
        session,
        "job.explained",
        "Job match explained.",
        entity_type="job",
        entity_id=job.id,
        metadata={"score_id": score.id, "run_id": run.id, "provider": result.provider},
    )
    step = AuditEntry(
        "step.explain",
        input_reference=f"job_match_scores:{score.id}",
        validation_result={"valid": True, "model": "ExplanationOutput"},
        metadata={
            "matched_cited": len(result.value.matched_skills_cited),
            "missing_cited": len(result.value.missing_skills_cited),
        },
    )
    agent_run_service.log(session, run.id, step)
    agent_run_service.complete_run(session, run, f"job_match_scores:{score.id}")
    session.commit()
    return Explained(run.id, score)


def skill_demand(session: Session) -> Counter[str]:
    """How many scored jobs list each skill as matched (latest score per job), by skill key."""
    return Counter(
        canonical_key(skill)
        for matched in repository.latest_matched_skills(session)
        for skill in set(matched)
    )


@dataclass(frozen=True)
class SkillGap:
    skill: str  # as the first job listing it spells it
    jobs: int  # open jobs whose current score lists it as missing


def skill_gaps(session: Session, limit: int) -> list[SkillGap]:
    """Skills open jobs ask for that the user lacks, most demanded first (ties by name).
    Skills added since a job was scored no longer count as gaps."""
    owned = {canonical_key(name) for name in skill_service.all_names(session)}
    counts: Counter[str] = Counter()
    spelling: dict[str, str] = {}
    for missing in repository.latest_missing_skills(session, job_service.OPEN_JOB_STATUSES):
        for skill in set(missing):
            key = canonical_key(skill)
            if key not in owned:
                counts[key] += 1
                spelling.setdefault(key, skill)
    ranked = sorted(counts.items(), key=lambda item: (-item[1], spelling[item[0]].casefold()))
    return [SkillGap(spelling[key], jobs) for key, jobs in ranked[:limit]]


def _match_input(job: Job, profile: CareerProfile | None, session: Session) -> MatchInput:
    # No profile yet: every profile-based factor is neutral and reported as uncertain.
    return MatchInput(
        job_title=job.title,
        job_description=job.description,
        job_location=job.location,
        experience_min=job.experience_min,
        experience_max=job.experience_max,
        salary_min=job.salary_min,
        salary_max=job.salary_max,
        salary_type=job.salary_type,
        company_credibility=job.company.credibility_status,
        company_watchlist=job.company.watchlist_status,
        target_roles=tuple(profile.target_roles) if profile else (),
        experience_years=profile.experience_years if profile else None,
        preferred_locations=tuple(profile.preferred_locations) if profile else (),
        expected_salary=profile.expected_salary if profile else None,
        skills=tuple(skill_service.all_names(session)),
    )
