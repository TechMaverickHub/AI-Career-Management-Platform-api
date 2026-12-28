"""Writing, reading and clearing the LLM call log."""

from collections.abc import Sequence

from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models.llm_call_log import LLMCallLog
from app.repositories import llm_log_repository as repository

MAX_ROWS = 200
MAX_TEXT = 20_000
CUT_MARK = "\n[cut]"


def record(session: Session, row: LLMCallLog) -> None:
    """Add to the caller's transaction and drop the oldest rows over the cap."""
    for name in ("system_text", "user_text", "response_body", "error_detail"):
        setattr(row, name, _storable(getattr(row, name)))
    repository.add(session, row)
    repository.keep_newest(session, MAX_ROWS)


def _storable(text: str | None) -> str | None:
    if text is None:
        return None
    text = text.replace("\x00", "")  # Postgres refuses NUL, which would fail the whole call
    return text if len(text) <= MAX_TEXT else text[:MAX_TEXT] + CUT_MARK


def list_calls(
    session: Session, offset: int, limit: int, failed_only: bool
) -> tuple[Sequence[LLMCallLog], int]:
    rows = repository.list_calls(session, offset, limit, failed_only)
    return rows, repository.count(session, failed_only)


def get(session: Session, call_id: str) -> LLMCallLog:
    row = repository.get(session, call_id)
    if row is None:
        raise NotFoundError("LLM call")
    return row


def clear(session: Session) -> int:
    deleted = repository.delete_all(session)
    session.commit()
    return deleted
