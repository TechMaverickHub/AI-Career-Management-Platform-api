"""Read-only figures for the dashboard, assembled from the modules that own them."""

from collections.abc import Mapping
from datetime import timedelta

from sqlalchemy.orm import Session

from app import __version__
from app.core import migrations
from app.integrations.llm.base import LLMProvider
from app.models.base import utc_now
from app.schemas.dashboard import (
    ActivityOverview,
    ApplicationsOverview,
    DashboardHealth,
    DashboardOverview,
    InterviewsOverview,
    JobsOverview,
    LearningOverview,
    MigrationStatus,
    NotificationsOverview,
    ProfileOverview,
    SkillsOverview,
)
from app.services import (
    application_service,
    audit_service,
    career_profile_service,
    interview_service,
    job_service,
    learning_service,
    notification_service,
    skill_service,
)

RECENT_ACTIVITY_WINDOW = timedelta(days=7)


def overview(session: Session) -> DashboardOverview:
    return DashboardOverview(
        profile=_profile_overview(session),
        activity=_activity(session),
        jobs=_jobs(session),
        applications=_applications(session),
        skills=_skills(session),
        learning=LearningOverview(
            by_status=learning_service.count_by_status(session),
            hours_total=learning_service.total_hours(session),
        ),
        interviews=InterviewsOverview(
            total=interview_service.count_all(session),
            upcoming=interview_service.count_upcoming(session),
            next_scheduled_at=interview_service.next_scheduled_at(session),
        ),
        notifications=NotificationsOverview(unread=notification_service.count_unread(session)),
    )


def _skills(session: Session) -> SkillsOverview:
    by_status = skill_service.count_by_status(session)
    return SkillsOverview(total=sum(by_status.values()), verified=by_status["verified"])


def _applications(session: Session) -> ApplicationsOverview:
    by_status = application_service.count_by_status(session)
    return ApplicationsOverview(
        total=sum(by_status.values()),
        by_status=by_status,
        follow_ups_due=application_service.count_follow_ups_due(session),
    )


def _jobs(session: Session) -> JobsOverview:
    by_status = job_service.count_by_status(session)
    return JobsOverview(total=sum(by_status.values()), by_status=by_status)


def _profile_overview(session: Session) -> ProfileOverview:
    profile = career_profile_service.find_profile(session)
    missing = career_profile_service.missing_fields(profile)
    total = len(career_profile_service.COMPLETENESS_FIELDS)
    return ProfileOverview(
        completeness_percent=round(100 * (total - len(missing)) / total),
        missing_fields=missing,
        latest_snapshot_version=career_profile_service.latest_snapshot_version(session),
        updated_at=profile.updated_at if profile else None,
    )


def _activity(session: Session) -> ActivityOverview:
    since = utc_now() - RECENT_ACTIVITY_WINDOW
    return ActivityOverview(
        events_last_7_days=audit_service.count_events_since(session, since),
        last_login_at=audit_service.last_event_at(session, "auth.login"),
    )


def health(session: Session, providers: Mapping[str, LLMProvider]) -> DashboardHealth:
    """Detailed health for the signed-in user. Degraded, not failing, when migrations lag:
    the point of this endpoint is to show the state."""
    current, head = migrations.current_revision(session), migrations.head_revision()
    up_to_date = current == head
    return DashboardHealth(
        status="ok" if up_to_date else "degraded",
        database="ok",
        migrations=MigrationStatus(current=current, head=head, up_to_date=up_to_date),
        version=__version__,
        providers={
            name: "configured" if provider.configured else "not_configured"
            for name, provider in providers.items()
        },
    )
