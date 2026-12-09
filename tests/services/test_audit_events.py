from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.audit import AuditEvent
from app.services import audit_service


def test_record_event_joins_the_callers_transaction(db_session: Session) -> None:
    audit_service.record_event(db_session, "test.event", "Something happened.")
    db_session.rollback()

    assert db_session.scalars(select(AuditEvent)).first() is None


def test_record_event_is_kept_when_the_caller_commits(db_session: Session) -> None:
    audit_service.record_event(
        db_session,
        "test.event",
        "Something happened.",
        entity_type="thing",
        entity_id="id-1",
        metadata={"version": 2},
    )
    db_session.commit()

    event = db_session.scalars(select(AuditEvent)).one()
    assert (event.event_type, event.entity_id, event.event_metadata) == (
        "test.event",
        "id-1",
        {"version": 2},
    )
