"""Market insights: deterministic aggregates over open jobs (no LLM, no salary amounts)."""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy.orm import Session

from app.models.base import utc_now
from app.models.job import Job
from app.repositories import jobs_repository
from app.utils.skill_vocabulary import skills_in

TOP = 10
RECENT = timedelta(days=7)


@dataclass(frozen=True)
class Count:
    name: str
    jobs: int


@dataclass(frozen=True)
class MarketInsights:
    open_jobs: int
    new_last_7_days: int
    top_skills: list[Count]  # skills the descriptions mention, by how many jobs
    top_locations: list[Count]
    top_companies: list[Count]
    by_source: list[Count]  # "manual" or a feed's provider


def market_insights(session: Session) -> MarketInsights:
    jobs = jobs_repository.open_jobs(session)
    since = utc_now() - RECENT
    return MarketInsights(
        open_jobs=len(jobs),
        new_last_7_days=sum(1 for job in jobs if job.collected_at >= since),
        top_skills=_top(skill for job in jobs for skill in skills_in(job.description)),
        top_locations=_top(job.location.strip() for job in jobs if job.location),
        top_companies=_top(job.company.name for job in jobs),
        # A job counts once per provider, however many of its sources share it.
        by_source=_top(provider for job in jobs for provider in _providers(job)),
    )


def _providers(job: Job) -> set[str]:
    """`manual`, or the provider part of a feed's `{provider}:{board}` source name."""
    return {source.source_name.split(":", 1)[0] for source in job.sources}


def _top(values: Iterable[str]) -> list[Count]:
    counts = Counter(values)
    ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0].casefold()))
    return [Count(name, jobs) for name, jobs in ranked[:TOP]]
