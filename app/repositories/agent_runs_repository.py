"""Queries for agent runs and their audit rows."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.agent import AgentAuditLog, AgentRun


def add(session: Session, row: AgentRun | AgentAuditLog) -> None:
    session.add(row)
    session.flush()


def next_step(session: Session, run_id: str) -> int:
    query = select(func.coalesce(func.max(AgentAuditLog.step), 0)).where(
        AgentAuditLog.agent_run_id == run_id
    )
    return (session.scalar(query) or 0) + 1


def get(session: Session, run_id: str) -> AgentRun | None:
    return session.get(AgentRun, run_id)
