from collections.abc import Iterator
from pathlib import Path

import pytest
from pydantic import BaseModel, ConfigDict, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import ProviderQuotaExceededError, ProviderUnavailableError
from app.integrations.llm.errors import ProviderError
from app.integrations.llm.prompts import Prompt, load_prompt
from app.models.audit import AuditEvent
from app.schemas.settings import SettingsUpdate
from app.services import llm_service, settings_service
from tests.fakes import FakeProvider

VALID = '{"summary": "Strong Python match", "skills": ["Python"]}'
WRONG_SHAPE = '{"summary": "x"}'
NOT_JSON = "Sure! Here is the JSON you asked for"
KNOWN_SKILLS = {"Python", "LangGraph"}


class Explanation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: str
    skills: list[str]

    @field_validator("skills")
    @classmethod
    def only_known_skills(cls, skills: list[str]) -> list[str]:
        # An unsupported claim: a skill the user never recorded is rejected.
        unknown = set(skills) - KNOWN_SKILLS
        if unknown:
            raise ValueError(f"unsupported skills: {sorted(unknown)}")
        return skills


@pytest.fixture(autouse=True)
def no_retry_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm_service, "RETRY_DELAY_SECONDS", 0)


@pytest.fixture
def prompt(tmp_path: Path) -> Prompt:
    folder = tmp_path / "match_explanation"
    folder.mkdir()
    (folder / "v1.md").write_text(
        "[system]\nReply in JSON.\n[user]\nGoals: $goals\n", encoding="utf-8"
    )
    return load_prompt("match_explanation", "v1", root=tmp_path)


@pytest.fixture
def providers() -> Iterator[dict[str, FakeProvider]]:
    yield {
        "groq": FakeProvider("groq"),
        "ollama": FakeProvider("ollama"),
        "openrouter": FakeProvider("openrouter", configured=False),
    }


def _run(
    session: Session, providers: dict[str, FakeProvider], prompt: Prompt
) -> llm_service.StructuredResult[Explanation]:
    return llm_service.generate_structured(
        session, providers, prompt, {"goals": "write to me@example.com"}, Explanation
    )


def _outcomes(session: Session) -> list[tuple[str, str, int]]:
    events = session.scalars(
        select(AuditEvent)
        .where(AuditEvent.event_type == "llm.call")
        .order_by(AuditEvent.created_at)
    ).all()
    return [
        (e.event_metadata["provider"], e.event_metadata["outcome"], e.event_metadata["attempt"])
        for e in events
    ]


def test_a_valid_reply_from_the_primary(
    db_session: Session, providers: dict[str, FakeProvider], prompt: Prompt
) -> None:
    providers["groq"].script = [VALID]

    result = _run(db_session, providers, prompt)

    assert result.value == Explanation(summary="Strong Python match", skills=["Python"])
    assert (result.provider, result.model) == ("groq", "openai/gpt-oss-20b")
    request = providers["groq"].requests[0]
    assert request.user == "Goals: write to [email]"  # sanitized before it leaves
    assert request.schema_name == "Explanation"
    assert request.output_schema["additionalProperties"] is False
    assert providers["ollama"].requests == []
    assert _outcomes(db_session) == [("groq", "ok", 1)]


def test_an_invalid_reply_is_retried_once(
    db_session: Session, providers: dict[str, FakeProvider], prompt: Prompt
) -> None:
    providers["groq"].script = [NOT_JSON, VALID]

    assert _run(db_session, providers, prompt).provider == "groq"
    assert _outcomes(db_session) == [("groq", "invalid_output", 1), ("groq", "ok", 2)]


def test_unsupported_claims_are_never_returned(
    db_session: Session, providers: dict[str, FakeProvider], prompt: Prompt
) -> None:
    invented = '{"summary": "x", "skills": ["Kubernetes"]}'
    providers["groq"].script = [invented, WRONG_SHAPE]
    providers["ollama"].script = [VALID]

    result = _run(db_session, providers, prompt)

    assert result.provider == "ollama"
    assert result.value.skills == ["Python"]
    assert _outcomes(db_session) == [
        ("groq", "invalid_output", 1),
        ("groq", "invalid_output", 2),
        ("ollama", "ok", 1),
    ]


def test_a_transient_failure_is_retried_then_falls_back(
    db_session: Session, providers: dict[str, FakeProvider], prompt: Prompt
) -> None:
    down = ProviderError("unavailable", "groq timed out.")
    providers["groq"].script = [down, down]
    providers["ollama"].script = [VALID]

    assert _run(db_session, providers, prompt).provider == "ollama"
    assert _outcomes(db_session) == [
        ("groq", "unavailable", 1),
        ("groq", "unavailable", 2),
        ("ollama", "ok", 1),
    ]


@pytest.mark.parametrize("kind", ["auth", "rejected", "not_configured"])
def test_non_transient_failures_fall_back_without_a_retry(
    db_session: Session, providers: dict[str, FakeProvider], prompt: Prompt, kind: str
) -> None:
    providers["groq"].script = [ProviderError(kind, "no")]  # type: ignore[arg-type]
    providers["ollama"].script = [VALID]

    assert _run(db_session, providers, prompt).provider == "ollama"
    assert _outcomes(db_session) == [("groq", kind, 1), ("ollama", "ok", 1)]


def test_a_quota_error_stops_the_call(
    db_session: Session, providers: dict[str, FakeProvider], prompt: Prompt
) -> None:
    providers["groq"].script = [ProviderError("quota", "groq rate limit or quota reached.")]
    providers["ollama"].script = [VALID]

    with pytest.raises(ProviderQuotaExceededError) as caught:
        _run(db_session, providers, prompt)

    assert caught.value.details[0].message == "groq"
    assert providers["ollama"].requests == []  # quotas are reported, not worked around
    assert _outcomes(db_session) == [("groq", "quota", 1)]  # committed despite the error


def test_no_fallback_when_it_is_disabled(
    db_session: Session, providers: dict[str, FakeProvider], prompt: Prompt
) -> None:
    settings_service.update(db_session, SettingsUpdate(fallback_enabled=False))
    providers["groq"].script = [ProviderError("auth", "no")]
    providers["ollama"].script = [VALID]

    with pytest.raises(ProviderUnavailableError):
        _run(db_session, providers, prompt)

    assert providers["ollama"].requests == []


def test_the_primary_and_models_come_from_settings(
    db_session: Session, providers: dict[str, FakeProvider], prompt: Prompt
) -> None:
    update = SettingsUpdate.model_validate(
        {"primary_provider": "ollama", "models": {"ollama": "qwen2.5:7b"}}
    )
    settings_service.update(db_session, update)
    providers["ollama"].script = [VALID]

    result = _run(db_session, providers, prompt)

    assert (result.provider, result.model) == ("ollama", "qwen2.5:7b")
    assert providers["groq"].requests == []


def test_every_provider_failing_is_unavailable(
    db_session: Session, providers: dict[str, FakeProvider], prompt: Prompt
) -> None:
    providers["groq"].script = [NOT_JSON, NOT_JSON]
    providers["ollama"].script = [ProviderError("unavailable", "x")] * 2

    with pytest.raises(ProviderUnavailableError):
        _run(db_session, providers, prompt)

    assert len(_outcomes(db_session)) == 5  # the last: openrouter has no key


def test_the_audit_holds_metadata_only(
    db_session: Session, providers: dict[str, FakeProvider], prompt: Prompt
) -> None:
    providers["groq"].script = [VALID]
    _run(db_session, providers, prompt)

    event = db_session.scalars(select(AuditEvent).where(AuditEvent.event_type == "llm.call")).one()

    assert set(event.event_metadata) == {
        "provider",
        "model",
        "prompt_id",
        "prompt_version",
        "outcome",
        "latency_ms",
        "attempt",
    }
    assert (event.event_metadata["prompt_id"], event.event_metadata["prompt_version"]) == (
        "match_explanation",
        "v1",
    )
    text = f"{event.summary} {event.event_metadata}"
    assert "Goals" not in text and "Strong Python" not in text
