"""The Naukri update state machine (task 019, architecture.md "Naukri update workflow").

The backend never touches Naukri. The Windows helper claims a queued update, fills the
content, and reports what happened; the user clicks Save themselves and says so; the helper
then records a screenshot verification (metadata only). Every move is one atomic transition
from an allowed status (409 otherwise) and is audited.
"""

from collections.abc import Sequence
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, NotFoundError
from app.models.base import utc_now
from app.models.notification import Notification
from app.models.profile_optimizer import ProfileUpdateQueueItem, ProfileUpdateVerification
from app.repositories import notifications_repository
from app.repositories import profile_optimizer_repository as repository
from app.services import audit_service
from app.services.profile_optimizer_service import local_midnight
from app.utils.sanitization import sanitize_text

# "Outdated approvals need reapproval."
APPROVAL_TTL = timedelta(days=14)
WAITING = ("approved", "queued")
IN_PROGRESS = ("local_revalidation", "ready_for_review", "user_saved")
# An update in any of these still holds the day's slot.
ACTIVE = ("queued", *IN_PROGRESS, "manual_action_required")
# Updates that will never reach Naukri.
DEAD = ("rejected", "stale", "expired", "failed")
FINAL = ("verified", "rejected", "stale", "expired")
CHALLENGE_LABELS = {
    "captcha": "CAPTCHA",
    "otp": "one-time password",
    "login": "login page",
    "unexpected": "unexpected page",
}
REASON_LENGTH = 500

# Reported actions: allowed starting statuses and the status they lead to.
_TRANSITIONS: dict[str, tuple[Sequence[str], str]] = {
    "start": (("queued",), "local_revalidation"),
    "filled": (("local_revalidation",), "ready_for_review"),
    "saved": (("ready_for_review",), "user_saved"),
    "challenge": (IN_PROGRESS, "manual_action_required"),
    "fail": (IN_PROGRESS, "failed"),
    "retry": (("manual_action_required", "failed"), "queued"),
    "cancel": (("approved", "queued", "ready_for_review", "manual_action_required"), "rejected"),
}


def get_update(session: Session, update_id: str) -> ProfileUpdateQueueItem:
    item = repository.get_update(session, update_id)
    if item is None:
        raise NotFoundError("Profile update")
    return item


def search(
    session: Session, status: str | None, offset: int, limit: int
) -> tuple[Sequence[ProfileUpdateQueueItem], int]:
    return (
        repository.search_updates(session, status, offset, limit),
        repository.count_updates(session, status),
    )


def next_update(session: Session) -> ProfileUpdateQueueItem | None:
    """What the helper should do next: expires outdated approvals, promotes one waiting
    update if today's slot is free, and returns the oldest queued one (or None)."""
    _expire_outdated(session)
    _promote_waiting(session)
    session.commit()
    return repository.oldest_update(session, "queued")


def start(session: Session, update_id: str) -> ProfileUpdateQueueItem:
    """The helper claims a queued update; it is revalidated before anything is filled."""
    item = _transition(session, update_id, "start")
    problem = _revalidation_problem(session, item)
    if problem is not None:
        status, reason = problem
        _finish(session, item, status, "revalidate", reason)
    session.commit()
    return item


def report(
    session: Session, update_id: str, action: str, reason: str | None = None
) -> ProfileUpdateQueueItem:
    """filled, saved, fail, retry or cancel."""
    item = _transition(session, update_id, action)
    if action == "fail":
        _close(item, _clean(reason) or "The helper reported a failure.")
    if action == "cancel":
        _close(item, None)
    if action == "retry":
        item.queued_at, item.failure_reason, item.processed_at = utc_now(), None, None
    session.commit()
    return item


def challenge(session: Session, update_id: str, kind: str) -> ProfileUpdateQueueItem:
    """CAPTCHA, OTP or an unexpected page: stop, keep the update, tell the user."""
    item = _transition(session, update_id, "challenge")
    label = CHALLENGE_LABELS[kind]
    item.failure_reason = f"Stopped at a {label}."
    notifications_repository.add(
        session,
        Notification(
            notification_type="naukri_action_required",
            title="Naukri update needs you",
            message=f"The helper stopped at a {label}. Complete it on Naukri, then retry "
            f"the {item.section.replace('_', ' ')} update.",
            priority="high",
            entity_type="profile_update",
            entity_id=item.id,
        ),
    )
    session.commit()
    return item


def verify(
    session: Session,
    update_id: str,
    screenshot_sha256: str,
    screenshot_ref: str | None,
    content_matched: bool,
    captured_at: datetime,
) -> ProfileUpdateQueueItem:
    """Record what the helper saw after the user saved: verified, or failed on a mismatch."""
    item = get_update(session, update_id)
    to_status = "verified" if content_matched else "failed"
    _move(session, item, ("user_saved",), to_status, "verification")
    item.verifications.append(
        ProfileUpdateVerification(
            screenshot_sha256=screenshot_sha256,
            screenshot_ref=screenshot_ref,
            content_matched=content_matched,
            captured_at=captured_at,
        )
    )
    reason = None if content_matched else "The saved profile does not show the approved content."
    _close(item, reason)
    session.commit()
    return item


def _transition(session: Session, update_id: str, action: str) -> ProfileUpdateQueueItem:
    item = get_update(session, update_id)
    from_statuses, to_status = _TRANSITIONS[action]
    _move(session, item, from_statuses, to_status, action)
    return item


def _move(
    session: Session,
    item: ProfileUpdateQueueItem,
    from_statuses: Sequence[str],
    to_status: str,
    action: str,
) -> None:
    previous = item.status
    if not repository.transition_update(session, item.id, from_statuses, to_status):
        session.refresh(item)
        raise ConflictError(
            f"This update is {item.status}; it cannot be moved by '{action}'.",
            field="status",
            detail=item.status,
        )
    session.refresh(item)
    audit_service.record_event(
        session,
        "profile_update.transitioned",
        "Profile update moved.",
        entity_type="profile_update",
        entity_id=item.id,
        metadata={"from": previous, "to": to_status, "action": action},
    )


def _finish(
    session: Session, item: ProfileUpdateQueueItem, status: str, action: str, reason: str
) -> None:
    _move(session, item, (item.status,), status, action)
    _close(item, reason)


def _close(item: ProfileUpdateQueueItem, reason: str | None) -> None:
    item.processed_at = utc_now()
    item.failure_reason = reason


def _revalidation_problem(session: Session, item: ProfileUpdateQueueItem) -> tuple[str, str] | None:
    if item.recommendation.status != "approved":
        return "stale", "The approval no longer stands."
    if repository.newer_update_exists(session, item, DEAD):
        return "stale", "A newer approved update for this section replaces this one."
    if item.created_at < utc_now() - APPROVAL_TTL:
        return "expired", "The approval is older than 14 days; approve it again."
    return None


def _expire_outdated(session: Session) -> None:
    for item in repository.updates_created_before(session, utc_now() - APPROVAL_TTL, WAITING):
        _finish(session, item, "expired", "expire", "The approval is older than 14 days.")


def _promote_waiting(session: Session) -> None:
    """At most one update per local day, and none while another is in flight."""
    if repository.queued_since(session, local_midnight()) or repository.count_updates_in(
        session, ACTIVE
    ):
        return
    waiting = repository.oldest_update(session, "approved")
    if waiting is not None:
        _move(session, waiting, ("approved",), "queued", "promote")
        waiting.queued_at = utc_now()


def _clean(reason: str | None) -> str | None:
    """Helper text may quote the page: sanitized and capped."""
    return sanitize_text(reason)[:REASON_LENGTH] if reason else None
