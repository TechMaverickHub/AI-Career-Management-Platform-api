"""Structured LLM calls: sanitized prompt in, validated Pydantic object out.

Policy (coding-standards.md "AI", architecture.md "Reliability"):
- Providers are tried in settings order: the primary, then the other one if the fallback is on.
  Both are free tier; no paid model is ever registered, so no fallback can cost money.
- A transient failure (timeout, 5xx, connection) or an invalid reply (not JSON, or the wrong
  shape) is retried once on the same provider; then the next provider is tried.
- A key problem, a rejected request or a missing key moves straight to the next provider.
- A quota error stops the call (PROVIDER_QUOTA_EXCEEDED): quotas are reported, not hidden.
- Every attempt is audited as `llm.call` with metadata only, never prompt or reply text. The
  audit rows are committed here, also on failure, so call this before changing other data.
- When the call log is switched on in settings, each attempt's prompt and reply are also kept
  (llm_log_service), in the same commit.
"""

import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from app.core.exceptions import ProviderQuotaExceededError, ProviderUnavailableError
from app.integrations.llm.base import LLMProvider, LLMRequest
from app.integrations.llm.errors import ProviderError
from app.integrations.llm.prompts import Prompt
from app.models.llm_call_log import LLMCallLog
from app.services import audit_service, llm_log_service, settings_service

RETRY_DELAY_SECONDS = 1.0
_RETRYABLE = frozenset({"unavailable", "malformed", "invalid_output"})


@dataclass(frozen=True)
class StructuredResult[T: BaseModel]:
    value: T
    provider: str
    model: str


@dataclass(frozen=True)
class _Call:
    prompt: Prompt
    user_message: str
    output_model: type[BaseModel]
    # Passed to the output model's validators, e.g. the context sections a reply may cite.
    validation_context: dict[str, Any] | None
    keep_log: bool


@dataclass(frozen=True)
class _Reply:
    """What came back, kept only for the call log."""

    status: int | None = None
    body: str | None = None
    error: str | None = None


def generate_structured[T: BaseModel](
    session: Session,
    providers: Mapping[str, LLMProvider],
    prompt: Prompt,
    variables: dict[str, str],
    output_model: type[T],
    validation_context: dict[str, Any] | None = None,
) -> StructuredResult[T]:
    settings = settings_service.get_or_create(session)
    call = _Call(
        prompt,
        prompt.render(variables),
        output_model,
        validation_context,
        settings.llm_call_log_enabled,
    )
    try:
        for name in settings_service.provider_order(settings):
            model = settings_service.model_for(settings, name)
            result = _try_provider(session, providers[name], model, call)
            if result is not None:
                return result  # type: ignore[return-value]  (validated as output_model)
    finally:
        session.commit()  # keep the audit of every attempt, whatever happened
    raise ProviderUnavailableError()


def _try_provider(
    session: Session, provider: LLMProvider, model: str, call: _Call
) -> StructuredResult[BaseModel] | None:
    """Up to two attempts on one provider. None means: try the next provider."""
    for attempt in (1, 2):
        outcome, result = _attempt(session, provider, model, call, attempt)
        if result is not None:
            return result
        if outcome == "quota":
            raise ProviderQuotaExceededError(provider.name)
        if outcome not in _RETRYABLE:
            return None
        if attempt == 1 and outcome == "unavailable":
            time.sleep(RETRY_DELAY_SECONDS)  # bounded backoff before the single retry
    return None


def _attempt(
    session: Session, provider: LLMProvider, model: str, call: _Call, attempt: int
) -> tuple[str, StructuredResult[BaseModel] | None]:
    request = LLMRequest(
        model=model,
        system=call.prompt.system,
        user=call.user_message,
        schema_name=call.output_model.__name__,
        output_schema=call.output_model.model_json_schema(),
    )
    started = time.perf_counter()
    outcome, result, reply = _send(provider, request, call)
    latency_ms = round((time.perf_counter() - started) * 1000)
    metadata = {
        "provider": provider.name,
        "model": model,
        "prompt_id": call.prompt.prompt_id,
        "prompt_version": call.prompt.version,
        "outcome": outcome,
        "latency_ms": latency_ms,
        "attempt": attempt,
    }
    message = "LLM call succeeded." if result else "LLM call failed."
    audit_service.record_event(session, "llm.call", message, metadata=metadata)
    if call.keep_log:
        llm_log_service.record(session, _log_row(metadata, request, reply))
    return outcome, result


def _send(
    provider: LLMProvider, request: LLMRequest, call: _Call
) -> tuple[str, StructuredResult[BaseModel] | None, _Reply]:
    try:
        response = provider.generate(request)
    except ProviderError as exc:
        return exc.kind, None, _Reply(exc.status, exc.body, exc.message)
    try:
        value = call.output_model.model_validate_json(
            response.content, context=call.validation_context
        )
    except ValidationError as exc:  # not JSON, or not the requested shape: never used
        return "invalid_output", None, _Reply(200, response.body, str(exc))
    result = StructuredResult(value, provider.name, response.model)
    return "ok", result, _Reply(200, response.body)


def _log_row(metadata: dict[str, Any], request: LLMRequest, reply: _Reply) -> LLMCallLog:
    return LLMCallLog(
        **metadata,
        schema_name=request.schema_name,
        system_text=request.system,
        user_text=request.user,
        http_status=reply.status,
        response_body=reply.body,
        error_detail=reply.error,
    )
