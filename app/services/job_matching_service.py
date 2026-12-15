"""Evaluating a job: gather the stored facts, score them deterministically, keep the result.

The score comes only from app/utils/scoring.py. The expected salary is read here, used in
memory and stored only as `salary_fit`: never as an amount, and never in the audit log.
"""

from collections import Counter

from sqlalchemy.orm import Session

from app.models.career_profile import CareerProfile
from app.models.job import Job
from app.models.job_match import JobMatchScore
from app.repositories import job_matches_repository as repository
from app.services import audit_service, career_profile_service, job_service, skill_service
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


def skill_demand(session: Session) -> Counter[str]:
    """How many scored jobs list each skill as matched (latest score per job), by skill key."""
    return Counter(
        canonical_key(skill)
        for matched in repository.latest_matched_skills(session)
        for skill in set(matched)
    )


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
