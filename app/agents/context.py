"""Context for the assistant, built from services and limited to what may leave the machine.

Never included: recruiters, contact details, salaries, resumes, conversation history, and
memories that are not approved. The profile comes from build_snapshot_content (sanitized
goals, no salaries); memories are the user's own approved statements; everything else is
names, flags and counts.
"""

from collections.abc import Callable
from typing import Any

from sqlalchemy.orm import Session

from app.schemas.common import PageParams
from app.schemas.dashboard import DashboardOverview
from app.services import (
    career_profile_service,
    dashboard_service,
    job_service,
    memory_service,
    skill_service,
)

TOP_RECOMMENDATIONS = 5


def _profile(session: Session, _: DashboardOverview) -> dict[str, Any] | None:
    profile = career_profile_service.find_profile(session)
    return career_profile_service.build_snapshot_content(profile) if profile else None


def _memory(session: Session, _: DashboardOverview) -> list[dict[str, str]]:
    return memory_service.active_for_context(session)  # approved memories only


def _skills(session: Session, _: DashboardOverview) -> list[dict[str, Any]]:
    return [
        {
            "name": skill.name,
            "verified": skill.verification_status == "verified",
            "proficiency": skill.proficiency,
        }
        for skill in skill_service.all_skills(session)
    ]


def _jobs(session: Session, overview: DashboardOverview) -> dict[str, Any]:
    recommended, _ = job_service.recommend_jobs(
        session, PageParams(page=1, page_size=TOP_RECOMMENDATIONS)
    )
    return {
        "by_status": overview.jobs.by_status,
        "top_recommendations": [
            {"title": job.title, "company": job.company.name, "match_score": job.match_score}
            for job in recommended
        ],
    }


def _applications(_: Session, overview: DashboardOverview) -> dict[str, Any]:
    section = overview.applications
    return {"by_status": section.by_status, "follow_ups_due": section.follow_ups_due}


def _learning(_: Session, overview: DashboardOverview) -> dict[str, Any]:
    return overview.learning.model_dump()


def _interviews(_: Session, overview: DashboardOverview) -> dict[str, Any]:
    return {"total": overview.interviews.total, "upcoming": overview.interviews.upcoming}


_BUILDERS: dict[str, Callable[[Session, DashboardOverview], Any]] = {
    "profile": _profile,
    "memory": _memory,
    "skills": _skills,
    "jobs": _jobs,
    "applications": _applications,
    "learning": _learning,
    "interviews": _interviews,
}


def build(session: Session, sections: tuple[str, ...]) -> dict[str, Any]:
    """The requested sections that have data (a missing profile or no skills is left out)."""
    overview = dashboard_service.overview(session)
    context = {name: _BUILDERS[name](session, overview) for name in sections}
    return {name: value for name, value in context.items() if value}
