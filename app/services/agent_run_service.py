"""Agent runs and their step-by-step audit (agent_runs, agent_audit_logs).

Audit rows hold references and metadata only: never prompt, context or answer text. Nothing
here commits; the assistant service commits around the workflow.
"""

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models.agent import AgentAuditLog, AgentRun
from app.models.base import utc_now
from app.repositories import agent_runs_repository as repository


@dataclass(frozen=True)
class AuditEntry:
    event_type: str
    input_reference: str | None = None
    output_reference: str | None = None
    sources: list[str] = field(default_factory=list)
    validation_result: dict[str, Any] | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


def start_run(
    session: Session,
    agent_name: str,
    workflow_name: str,
    conversation_id: str | None,
    resumed_from_run_id: str | None = None,
) -> AgentRun:
    run = AgentRun(
        agent_name=agent_name,
        workflow_name=workflow_name,
        conversation_id=conversation_id,
        resumed_from_run_id=resumed_from_run_id,
    )
    repository.add(session, run)
    return run


def log(session: Session, run_id: str, entry: AuditEntry) -> None:
    repository.add(
        session,
        AgentAuditLog(
            agent_run_id=run_id,
            step=repository.next_step(session, run_id),
            event_type=entry.event_type,
            sanitized_input_reference=entry.input_reference,
            sanitized_output_reference=entry.output_reference,
            sources=entry.sources,
            validation_result=entry.validation_result,
            event_metadata=entry.metadata,
        ),
    )


def set_intent(session: Session, run_id: str, intent: str) -> None:
    """Recorded as soon as it is known, so a run that fails later still shows it."""
    get_run(session, run_id).intent = intent


def complete_run(session: Session, run: AgentRun, output_reference: str) -> None:
    run.status = "completed"
    run.completed_at = utc_now()
    log(session, run.id, AuditEntry("run.completed", output_reference=output_reference))


def pause_run(session: Session, run: AgentRun, output_reference: str, pending: int) -> None:
    """The run reached a sensitive action: it waits for the user's decision (approval rows)."""
    run.status = "awaiting_approval"
    entry = AuditEntry(
        "run.paused", output_reference=output_reference, metadata={"pending_approvals": pending}
    )
    log(session, run.id, entry)


def resolve_paused_run(session: Session, run: AgentRun) -> None:
    """Every approval the run waited for has been decided."""
    run.status = "completed"
    run.completed_at = utc_now()
    log(session, run.id, AuditEntry("approvals.resolved"))


def fail_run(session: Session, run: AgentRun, error_code: str) -> None:
    """Mark the run failed. The summary is the error code only: messages may carry detail."""
    run.status = "failed"
    run.completed_at = utc_now()
    run.error_summary = error_code
    log(session, run.id, AuditEntry("run.failed", metadata={"error_code": error_code}))


def get_run(session: Session, run_id: str) -> AgentRun:
    run = repository.get(session, run_id)
    if run is None:
        raise NotFoundError("Agent run")
    return run
