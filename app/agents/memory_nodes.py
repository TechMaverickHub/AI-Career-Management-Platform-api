"""Memory extraction and the approval pause.

extract_memory asks the LLM for durable facts the user stated, only when the message has a
first-person statement (saving free quota on plain questions). Each fact must quote the
message: a quote that is not there is an unsupported claim and the reply is rejected.
request_approval turns accepted facts into pending memories with approval drafts; the run then
pauses until the user decides.

Extraction failing is a partial result: the answer is already made, so the chat still
succeeds and the failure is recorded on the run.
"""

import re
from typing import Any

from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel, ConfigDict, ValidationInfo, field_validator

from app.agents.state import AssistantState
from app.core.exceptions import ProviderQuotaExceededError, ProviderUnavailableError
from app.integrations.llm.prompts import load_prompt
from app.models.career_memory import MAX_MEMORY_LENGTH, MemoryKind
from app.services import agent_run_service, llm_service, memory_service
from app.services.agent_run_service import AuditEntry
from app.utils.sanitization import EMAIL_MASK, PHONE_MASK, URL_MASK, sanitize_text

EXTRACTION_PROMPT = ("memory_extraction", "v1")
MAX_PROPOSALS = 3
_PERSONAL = re.compile(r"\b(i|i'm|i've|i'd|i'll|my|me|we|our)\b", re.IGNORECASE)
_MASKS = (EMAIL_MASK, PHONE_MASK, URL_MASK)


def _normalise(text: str) -> str:
    return " ".join(text.casefold().split())


class ProposedMemory(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: MemoryKind
    content: str
    quote: str

    @field_validator("content")
    @classmethod
    def content_is_storable(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value or len(value) > MAX_MEMORY_LENGTH:
            raise ValueError(f"content must be 1-{MAX_MEMORY_LENGTH} characters")
        if any(mask in value for mask in _MASKS):
            raise ValueError("contact details are never stored as memory")
        return value

    @field_validator("quote")
    @classmethod
    def quote_is_in_the_message(cls, value: str, info: ValidationInfo) -> str:
        message = (info.context or {}).get("message", "")
        if not value.strip() or _normalise(value) not in _normalise(message):
            raise ValueError("quote does not appear in the message")
        return value.strip()


class MemoryProposals(BaseModel):
    model_config = ConfigDict(extra="forbid")

    memories: list[ProposedMemory]

    @field_validator("memories")
    @classmethod
    def at_most_a_few(cls, value: list[ProposedMemory]) -> list[ProposedMemory]:
        if len(value) > MAX_PROPOSALS:
            raise ValueError(f"at most {MAX_PROPOSALS} memories")
        return value


def has_personal_statement(message: str) -> bool:
    return bool(_PERSONAL.search(message))


def extract_memory(state: AssistantState, config: RunnableConfig) -> dict[str, Any]:
    deps = config["configurable"]
    if not has_personal_statement(state["question"]):
        _log(config, state, AuditEntry("node.extract_memory", metadata={"skipped": True}))
        return {"memory_proposals": []}
    try:
        result = llm_service.generate_structured(
            deps["session"],
            deps["providers"],
            load_prompt(*EXTRACTION_PROMPT),
            {"message": state["question"]},
            MemoryProposals,
            validation_context={"message": sanitize_text(state["question"])},
        )
    except (ProviderUnavailableError, ProviderQuotaExceededError) as exc:
        # The answer is already made: keep it, record the failed extraction.
        failure = {"valid": False, "error_code": exc.code}
        _log(config, state, AuditEntry("node.extract_memory", validation_result=failure))
        return {
            "memory_proposals": [],
            "validation_results": [*state.get("validation_results", []), failure],
        }
    proposals = [m.model_dump() for m in result.value.memories]
    entry = AuditEntry(
        "node.extract_memory",
        validation_result={"valid": True, "model": MemoryProposals.__name__},
        metadata={"proposed": len(proposals), "kinds": sorted({p["kind"] for p in proposals})},
    )
    _log(config, state, entry)
    return {"memory_proposals": proposals}


def request_approval(state: AssistantState, config: RunnableConfig) -> dict[str, Any]:
    session = config["configurable"]["session"]
    proposals = [memory_service.Proposal(**p) for p in state["memory_proposals"]]
    draft_ids = memory_service.propose_from_run(
        session, state["task_id"], state["message_id"], proposals
    )
    entry = AuditEntry(
        "node.request_approval",
        output_reference=None,
        metadata={"proposed": len(proposals), "pending_approvals": len(draft_ids)},
    )
    _log(config, state, entry)
    return {"pending_approvals": draft_ids}


def route_after_extraction(state: AssistantState) -> str:
    return "request_approval" if state.get("memory_proposals") else "done"


def _log(config: RunnableConfig, state: AssistantState, entry: AuditEntry) -> None:
    agent_run_service.log(config["configurable"]["session"], state["task_id"], entry)
