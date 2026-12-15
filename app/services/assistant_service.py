"""The assistant: conversations stored locally, each message answered by the workflow.

Order matters: the conversation, the user's message and the run are committed before the
workflow runs, because the LLM layer commits its own audit and a failed run must still show
the question it failed on.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.agents import runner
from app.agents.state import AssistantState
from app.core.exceptions import NotFoundError
from app.integrations.llm.base import LLMProvider
from app.models.agent import AgentRun, Conversation, ConversationMessage
from app.repositories import conversations_repository as repository
from app.schemas.common import PageParams
from app.services import agent_run_service

AGENT_NAME = "assistant"
WORKFLOW_NAME = "assistant_chat"
TITLE_LENGTH = 80


@dataclass(frozen=True)
class ChatResult:
    conversation: Conversation
    run: AgentRun
    reply: ConversationMessage
    intent: str
    sources: list[str]
    pending_approvals: list[str]


def chat(
    session: Session,
    providers: Mapping[str, LLMProvider],
    user_id: str,
    message: str,
    conversation_id: str | None,
) -> ChatResult:
    conversation = _conversation(session, conversation_id, message)
    run = agent_run_service.start_run(session, AGENT_NAME, WORKFLOW_NAME, conversation.id)
    question = _add_message(session, conversation, "user", message, run.id)
    session.commit()

    initial: AssistantState = {
        "conversation_id": conversation.id,
        "user_id": user_id,
        "task_id": run.id,
        "question": message,
        "message_id": question.id,
        "pending_approvals": [],
        "error_state": None,
    }
    agent_run_service.log(
        session,
        run.id,
        agent_run_service.AuditEntry(
            "run.started", input_reference=f"conversation_messages:{question.id}"
        ),
    )
    state = runner.run_assistant(session, providers, run, initial)
    return _finish(session, conversation, run, state)


def _finish(
    session: Session, conversation: Conversation, run: AgentRun, state: AssistantState
) -> ChatResult:
    result = state["agent_results"]["answer"]
    run.provider, run.model = result["provider"], result["model"]
    run.prompt_version = result["prompt_version"]
    reply = _add_message(session, conversation, "assistant", state["final_response"], run.id)
    pending = state.get("pending_approvals", [])
    reference = f"conversation_messages:{reply.id}"
    if pending:  # a sensitive action is waiting: the run resumes on the user's decision
        agent_run_service.pause_run(session, run, reference, len(pending))
    else:
        agent_run_service.complete_run(session, run, reference)
    session.commit()
    return ChatResult(conversation, run, reply, state["intent"], result["sources"], pending)


def search_conversations(
    session: Session, params: PageParams
) -> tuple[Sequence[tuple[Conversation, int]], int]:
    return repository.search(session, params.offset, params.page_size), repository.count(session)


def get_conversation(session: Session, conversation_id: str) -> Conversation:
    conversation = repository.get(session, conversation_id)
    if conversation is None:
        raise NotFoundError("Conversation")
    return conversation


def _conversation(session: Session, conversation_id: str | None, message: str) -> Conversation:
    if conversation_id is not None:
        return get_conversation(session, conversation_id)
    conversation = Conversation(title=" ".join(message.split())[:TITLE_LENGTH])
    repository.add(session, conversation)
    return conversation


def _add_message(
    session: Session, conversation: Conversation, role: str, content: str, run_id: str
) -> ConversationMessage:
    message = ConversationMessage(
        conversation=conversation, role=role, content=content, agent_run_id=run_id
    )
    repository.add(session, message)
    conversation.updated_at = message.created_at  # the list is ordered by latest activity
    return message
