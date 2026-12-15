"""Runs a workflow with tracing off and its failures recorded on the run.

LangSmith tracing is disabled for every run: langgraph would otherwise send run data to
LangSmith's cloud whenever LANGSMITH_TRACING is set in the environment.
"""

import logging
from collections.abc import Mapping

from langsmith.run_helpers import tracing_context
from sqlalchemy.orm import Session

from app.agents.graph import ASSISTANT_GRAPH
from app.agents.state import AssistantState
from app.core.exceptions import AppError
from app.integrations.llm.base import LLMProvider
from app.models.agent import AgentRun
from app.schemas.common import ErrorDetail
from app.services import agent_run_service

logger = logging.getLogger(__name__)


def run_assistant(
    session: Session,
    providers: Mapping[str, LLMProvider],
    run: AgentRun,
    initial: AssistantState,
) -> AssistantState:
    config = {"configurable": {"session": session, "providers": providers}}
    try:
        with tracing_context(enabled=False):
            return ASSISTANT_GRAPH.invoke(initial, config)  # type: ignore[return-value]
    except AppError as exc:  # provider unavailable or quota: expected, reported to the client
        _fail(session, run, exc.code)
        exc.details.append(ErrorDetail(field="run_id", message=run.id))
        raise
    except Exception:  # the agent runner is one of the places allowed to catch everything
        logger.exception("assistant run failed", extra={"run_id": run.id})
        _fail(session, run, "INTERNAL_ERROR")
        raise


def _fail(session: Session, run: AgentRun, error_code: str) -> None:
    session.rollback()  # drop any half-written step; the run row itself is already committed
    agent_run_service.fail_run(session, run, error_code)
    session.commit()
