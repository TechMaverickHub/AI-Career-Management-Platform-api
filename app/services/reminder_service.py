"""Deterministic reminders: follow-ups that are due and interviews coming up.

Run by `python -m app.cli send-reminders`; the scheduler chosen in task 020 calls the same
function. Each reminder has an idempotency key, so running it again creates nothing new.
Reminder text names the company and role: it stays local. A channel that sends it elsewhere
(Telegram, task 017) must sanitize it first.
"""

from dataclasses import dataclass
from datetime import UTC, timedelta

from sqlalchemy.orm import Session

from app.models.application import Application
from app.models.interview import Interview
from app.services import application_service, audit_service, interview_service
from app.services.notification_service import NewNotification, notify

INTERVIEW_WINDOW = timedelta(hours=24)


@dataclass(frozen=True)
class ReminderCounts:
    follow_up_due: int
    interview_upcoming: int


def generate_reminders(session: Session) -> ReminderCounts:
    follow_ups = [
        notify(session, _follow_up(application))
        for application in application_service.list_follow_ups_due(session)
    ]
    interviews = [
        notify(session, _interview(interview))
        for interview in interview_service.list_scheduled_within(session, INTERVIEW_WINDOW)
    ]
    counts = ReminderCounts(
        follow_up_due=sum(n is not None for n in follow_ups),
        interview_upcoming=sum(n is not None for n in interviews),
    )
    audit_service.record_event(
        session,
        "notifications.generated",
        "Reminders generated.",
        metadata={
            "follow_up_due": counts.follow_up_due,
            "interview_upcoming": counts.interview_upcoming,
        },
    )
    session.commit()
    return counts


# The queries above only return rows with a date, so the dates below are always set.


def _follow_up(application: Application) -> NewNotification:
    due = application.next_follow_up
    return NewNotification(
        notification_type="follow_up_due",
        title=f"Follow up with {application.company.name}",
        message=f"{application.role}: follow-up due {due}.",
        entity_type="application",
        entity_id=application.id,
        # A new follow-up date is a new reminder; the same date reminds once.
        idempotency_key=f"follow_up:{application.id}:{due}",
    )


def _interview(interview: Interview) -> NewNotification:
    application = interview.application
    when = interview.scheduled_at.astimezone(UTC) if interview.scheduled_at else None
    return NewNotification(
        notification_type="interview_upcoming",
        title=f"Interview with {application.company.name} soon",
        message=f"{application.role}, round {interview.round} ({interview.interview_type}) "
        f"at {when:%Y-%m-%d %H:%M} UTC.",
        priority="high",
        entity_type="interview",
        entity_id=interview.id,
        # Rescheduling gives a new reminder.
        idempotency_key=f"interview:{interview.id}:{when:%Y-%m-%dT%H:%MZ}",
    )
