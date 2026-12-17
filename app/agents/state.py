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
    message_id: str  # the stored user message (memory proposals cite it)
    memory_proposals: list[dict[str, Any]]  # validated facts awaiting approval drafts
    pending_approvals: list[str]  # approval draft ids; non-empty means the run pauses
    validation_results: list[dict[str, Any]]
    error_state: str | None
    final_response: str
