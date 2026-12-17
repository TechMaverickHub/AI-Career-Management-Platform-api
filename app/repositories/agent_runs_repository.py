"""Queries for agent runs and their audit rows."""

from sqlalchemy.orm import Session

from app.models.agent import AgentAuditLog, AgentRun


def add(session: Session, row: AgentRun | AgentAuditLog) -> None:
    session.add(row)
    session.flush()


def get(session: Session, run_id: str) -> AgentRun | None:
    return session.get(AgentRun, run_id)
