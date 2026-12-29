"""Collects the v1 routers; mounted at /api/v1 by the app factory."""

from fastapi import APIRouter

from app.api.v1 import (
    applications,
    assistant,
    auth,
    career_profile,
    dashboard,
    health,
    interviews,
    job_sources,
    jobs,
    learning,
    naukri_updates,
    notifications,
    practice,
    profile_optimizer,
    projects,
    questions,
    recruiters,
    scheduled_jobs,
    settings,
    skills,
    sync,
    telegram,
)
from app.schemas.common import ErrorEnvelope

API_PREFIX = "/api/v1"

api_router = APIRouter(
    responses={500: {"model": ErrorEnvelope, "description": "Unexpected server error"}}
)
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(career_profile.router)
api_router.include_router(dashboard.router)
api_router.include_router(job_sources.router)  # before jobs: /jobs/feeds is not a job id
api_router.include_router(jobs.router)
api_router.include_router(applications.router)
api_router.include_router(recruiters.router)
api_router.include_router(skills.router)
api_router.include_router(learning.router)
api_router.include_router(interviews.router)
api_router.include_router(projects.router)
api_router.include_router(questions.router)
api_router.include_router(practice.router)
api_router.include_router(notifications.router)
api_router.include_router(naukri_updates.router)  # before profile_optimizer's {id} routes
api_router.include_router(profile_optimizer.router)
api_router.include_router(settings.router)
api_router.include_router(assistant.router)
api_router.include_router(telegram.router)
api_router.include_router(sync.router)
api_router.include_router(scheduled_jobs.router)
