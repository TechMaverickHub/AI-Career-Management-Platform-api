"""The AI career assistant: chat, stored conversations and agent run audit trails.

Only the current question (sanitized) and structured context leave the machine; conversation
history stays local.
"""

from fastapi import APIRouter

from app.core.database import DbSession
from app.core.dependencies import CurrentUser, LLMProviders
from app.schemas.assistant import (
    ChatInput,
    ChatResponse,
    ConversationDetail,
    ConversationSummary,
    MessageResponse,
    RunResponse,
)
from app.schemas.common import Envelope, Pagination, error_responses, page_meta, success_response
from app.services import agent_run_service, assistant_service

router = APIRouter(prefix="/assistant", tags=["assistant"])


@router.post(
    "/chat",
    summary="Ask the assistant",
    description=(
        "Runs the assistant workflow (intent, context, answer). Omit `conversation_id` to start "
        "a conversation. The answer cites the context sections it used (`sources`). Provider "
        "failures return 503 with a `run_id` detail; the question and the failed run are kept."
    ),
    responses=error_responses(401, 404, 422, 503),
)
def chat(
    body: ChatInput, user: CurrentUser, db: DbSession, providers: LLMProviders
) -> Envelope[ChatResponse]:
    result = assistant_service.chat(db, providers, user.user.id, body.message, body.conversation_id)
    response = ChatResponse(
        conversation_id=result.conversation.id,
        run_id=result.run.id,
        intent=result.intent,
        sources=result.sources,
        message=MessageResponse.model_validate(result.reply),
    )
    return success_response(response)


@router.get(
    "/conversations",
    summary="List conversations",
    description="Most recently active first.",
    responses=error_responses(401, 422),
)
def list_conversations(
    _: CurrentUser, db: DbSession, params: Pagination
) -> Envelope[list[ConversationSummary]]:
    rows, total = assistant_service.search_conversations(db, params)
    data = [
        ConversationSummary(
            id=conversation.id,
            title=conversation.title,
            message_count=count,
            created_at=conversation.created_at,
            updated_at=conversation.updated_at,
        )
        for conversation, count in rows
    ]
    return success_response(data, meta=page_meta(params, total))


@router.get(
    "/conversations/{conversation_id}",
    summary="Conversation history",
    responses=error_responses(401, 404),
)
def get_conversation(
    conversation_id: str, _: CurrentUser, db: DbSession
) -> Envelope[ConversationDetail]:
    conversation = assistant_service.get_conversation(db, conversation_id)
    return success_response(ConversationDetail.model_validate(conversation))


@router.get(
    "/runs/{run_id}",
    summary="Agent run details and audit trail",
    description="Provider, model, prompt version, status and one audit row per step. Rows "
    "hold references (`conversation_messages:{id}`), never prompt or answer text.",
    responses=error_responses(401, 404),
)
def get_run(run_id: str, _: CurrentUser, db: DbSession) -> Envelope[RunResponse]:
    return success_response(RunResponse.model_validate(agent_run_service.get_run(db, run_id)))
