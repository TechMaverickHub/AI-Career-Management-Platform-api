"""Queries for the LLM call log."""

from collections.abc import Sequence

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models.llm_call_log import LLMCallLog

_NEWEST_FIRST = (LLMCallLog.created_at.desc(), LLMCallLog.id.desc())


def add(session: Session, row: LLMCallLog) -> None:
    session.add(row)
    session.flush()


def keep_newest(session: Session, count: int) -> None:
    newest = select(LLMCallLog.id).order_by(*_NEWEST_FIRST).limit(count)
    session.execute(delete(LLMCallLog).where(LLMCallLog.id.not_in(newest)))


def get(session: Session, call_id: str) -> LLMCallLog | None:
    return session.get(LLMCallLog, call_id)


def list_calls(
    session: Session, offset: int, limit: int, failed_only: bool
) -> Sequence[LLMCallLog]:
    query = select(LLMCallLog).order_by(*_NEWEST_FIRST).offset(offset).limit(limit)
    if failed_only:
        query = query.where(LLMCallLog.outcome != "ok")
    return session.scalars(query).all()


def count(session: Session, failed_only: bool) -> int:
    query = select(func.count()).select_from(LLMCallLog)
    if failed_only:
        query = query.where(LLMCallLog.outcome != "ok")
    return session.scalar(query) or 0


def delete_all(session: Session) -> int:
    return session.execute(delete(LLMCallLog)).rowcount
