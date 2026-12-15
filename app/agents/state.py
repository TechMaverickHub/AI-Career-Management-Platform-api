"""The typed state shared by the workflow's nodes (architecture.md "Agents")."""

from typing import Any, TypedDict


class AssistantState(TypedDict, total=False):
    conversation_id: str
    user_id: str
    task_id: str  # the agent run id
    question: str  # the user's message as typed; sanitized before it leaves the machine
    intent: str
    context_references: list[str]  # the context sections gathered for this question
    context: dict[str, Any]  # those sections' data, already limited to what may leave
    agent_results: dict[str, Any]
    pending_approvals: list[str]  # approval row ids (used from 014b)
    validation_results: list[dict[str, Any]]
    error_state: str | None
    final_response: str
