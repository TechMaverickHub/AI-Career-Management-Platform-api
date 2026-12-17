"""Runs the assistant graph through the shared agent execution (tracing off, failures
recorded on the run)."""

from collections.abc import Mapping

from sqlalchemy.orm import Session

from app.agents.execution import run_agent
from app.agents.graph import ASSISTANT_GRAPH
from app.agents.state import AssistantState
from app.integrations.llm.base import LLMProvider
from app.models.agent import AgentRun


def run_assistant(
    session: Session,
    providers: Mapping[str, LLMProvider],
    run: AgentRun,
    initial: AssistantState,
) -> AssistantState:
    config = {"configurable": {"session": session, "providers": providers}}
    return run_agent(session, run, lambda: ASSISTANT_GRAPH.invoke(initial, config))  # type: ignore[arg-type, return-value]
