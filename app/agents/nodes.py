"""The assistant workflow's nodes. Each does one step and records it in the run's audit.

Dependencies (session, providers) arrive through LangGraph's config["configurable"], so the
compiled graph is shared and nothing here holds state between runs.
"""

import json
from typing import Any

from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel, ConfigDict, ValidationInfo, field_validator

from app.agents import context as context_builder
from app.agents import intents
from app.agents.state import AssistantState
from app.integrations.llm.prompts import load_prompt
from app.services import agent_run_service, llm_service
from app.services.agent_run_service import AuditEntry

ANSWER_PROMPT = ("assistant_answer", "v1")
MAX_ANSWER_LENGTH = 4000


class AssistantAnswer(BaseModel):
    """The reply the LLM must return. Limits are validators, not schema keywords, because
    strict structured-output modes reject some keywords."""

    model_config = ConfigDict(extra="forbid")

    answer: str
    sources: list[str]

    @field_validator("answer")
    @classmethod
    def answer_has_text(cls, value: str) -> str:
        value = value.strip()
        if not value or len(value) > MAX_ANSWER_LENGTH:
            raise ValueError(f"answer must be 1-{MAX_ANSWER_LENGTH} characters")
        return value

    @field_validator("sources")
    @classmethod
    def sources_were_given(cls, value: list[str], info: ValidationInfo) -> list[str]:
        # Citing a section that was not sent is an unsupported claim: the reply is rejected.
        allowed = set((info.context or {}).get("allowed_sources", ()))
        unknown = sorted(set(value) - allowed)
        if unknown:
            raise ValueError(f"unsupported sources: {unknown}")
        return list(dict.fromkeys(value))


def classify_intent(state: AssistantState, config: RunnableConfig) -> dict[str, Any]:
    intent = intents.classify(state["question"])
    agent_run_service.set_intent(config["configurable"]["session"], state["task_id"], intent)
    _log(config, state, AuditEntry("node.classify_intent", metadata={"intent": intent}))
    return {"intent": intent}


def gather_context(state: AssistantState, config: RunnableConfig) -> dict[str, Any]:
    session = config["configurable"]["session"]
    context = context_builder.build(session, intents.sections_for(state["intent"]))
    _log(config, state, AuditEntry("node.gather_context", sources=sorted(context)))
    return {"context": context, "context_references": sorted(context)}


def answer(state: AssistantState, config: RunnableConfig) -> dict[str, Any]:
    deps = config["configurable"]
    result = llm_service.generate_structured(
        deps["session"],
        deps["providers"],
        load_prompt(*ANSWER_PROMPT),
        {"question": state["question"], "context": json.dumps(state["context"], default=str)},
        AssistantAnswer,
        validation_context={"allowed_sources": state["context_references"]},
    )
    validation = {"valid": True, "model": AssistantAnswer.__name__}
    entry = AuditEntry(
        "node.answer",
        sources=result.value.sources,
        validation_result=validation,
        metadata={"provider": result.provider, "model": result.model},
    )
    _log(config, state, entry)
    return {
        "final_response": result.value.answer,
        "agent_results": {
            "answer": {
                "sources": result.value.sources,
                "provider": result.provider,
                "model": result.model,
                "prompt_version": "/".join(ANSWER_PROMPT),
            }
        },
        "validation_results": [validation],
    }


def _log(config: RunnableConfig, state: AssistantState, entry: AuditEntry) -> None:
    session = config["configurable"]["session"]
    agent_run_service.log(session, state["task_id"], entry)
