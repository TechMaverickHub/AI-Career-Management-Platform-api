"""Job feeds: the company boards the user wants collected. Adding one sends nothing."""

from collections.abc import Sequence

from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, NotFoundError
from app.models.job_feed import JobFeed
from app.repositories import job_feeds_repository as repository
from app.schemas.job_feeds import JobFeedCreate, JobFeedUpdate
from app.services import audit_service


def create_feed(session: Session, data: JobFeedCreate) -> JobFeed:
    if repository.find_feed(session, data.provider, data.board) is not None:
        raise ConflictError("This board is already a feed.", field="body.board", detail=data.board)
    feed = JobFeed(provider=data.provider, board=data.board, company_name=data.company_name)
    repository.add(session, feed)
    _record(session, feed, "created", "Job feed added.", {"provider": feed.provider})
    session.commit()
    return feed


def update_feed(session: Session, feed_id: str, data: JobFeedUpdate) -> JobFeed:
    feed = get_feed(session, feed_id)
    changes = data.model_dump(exclude_unset=True, exclude_none=True)
    for field, value in changes.items():
        setattr(feed, field, value)
    _record(session, feed, "updated", "Job feed updated.", {"fields": sorted(changes)})
    session.commit()
    return feed


def delete_feed(session: Session, feed_id: str) -> None:
    """Its jobs stay; no feed refreshes them, so they are archived after a while."""
    feed = get_feed(session, feed_id)
    _record(session, feed, "deleted", "Job feed removed.", {"provider": feed.provider})
    repository.delete_feed(session, feed)
    session.commit()


def get_feed(session: Session, feed_id: str) -> JobFeed:
    feed = repository.get_feed(session, feed_id)
    if feed is None:
        raise NotFoundError("Job feed")
    return feed


def list_feeds(session: Session) -> Sequence[JobFeed]:
    return repository.all_feeds(session)


def _record(session: Session, feed: JobFeed, action: str, summary: str, metadata: dict) -> None:
    audit_service.record_event(
        session,
        f"job_feed.{action}",
        summary,
        entity_type="job_feed",
        entity_id=feed.id,
        metadata=metadata,
    )
