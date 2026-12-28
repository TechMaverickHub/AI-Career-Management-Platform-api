import json
from collections.abc import Callable

import httpx
import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.integrations.llm.base import LLMRequest
from app.integrations.llm.errors import ProviderError
from app.integrations.llm.openai_compatible import OpenAICompatibleProvider
from app.integrations.llm.registry import PROVIDER_FACTORIES

REQUEST = LLMRequest(
    model="openai/gpt-oss-20b",
    system="Answer in JSON.",
    user="Explain the match.",
    schema_name="Explanation",
    output_schema={"type": "object", "properties": {}, "additionalProperties": False},
)
SECRET_BODY = "the provider echoed: Explain the match."


def _provider(
    handler: Callable[[httpx.Request], httpx.Response],
    key: str | None = "test-key",
    requires_key: bool = True,
) -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider(
        "groq",
        "https://llm.test/openai/v1",
        SecretStr(key) if key is not None else None,
        requires_key=requires_key,
        strict_schema=True,
        timeout_seconds=5,
        transport=httpx.MockTransport(handler),
    )


def _reply(content: object) -> httpx.Response:
    return httpx.Response(
        200, json={"model": "served", "choices": [{"message": {"content": content}}]}
    )


def test_generate_sends_a_strict_json_schema_request() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _reply('{"ok": true}')

    response = _provider(handler).generate(REQUEST)

    assert (response.content, response.model) == ('{"ok": true}', "served")
    sent = seen[0]
    assert str(sent.url) == "https://llm.test/openai/v1/chat/completions"
    assert sent.headers["Authorization"] == "Bearer test-key"
    body = json.loads(sent.content)
    assert body["model"] == "openai/gpt-oss-20b"
    assert [m["role"] for m in body["messages"]] == ["system", "user"]
    assert body["response_format"]["type"] == "json_schema"
    assert body["response_format"]["json_schema"]["strict"] is True
    assert body["reasoning_effort"] == "low"
    assert body["max_completion_tokens"] >= 4096
    assert body["response_format"]["json_schema"]["schema"] == REQUEST.output_schema


@pytest.mark.parametrize(
    ("status", "kind"),
    [
        (429, "quota"),
        (401, "auth"),
        (403, "auth"),
        (500, "unavailable"),
        (503, "unavailable"),
        (400, "rejected"),
        (404, "rejected"),
    ],
)
def test_http_errors_become_provider_error_kinds(status: int, kind: str) -> None:
    provider = _provider(lambda _: httpx.Response(status, text=SECRET_BODY))

    with pytest.raises(ProviderError) as caught:
        provider.generate(REQUEST)

    assert caught.value.kind == kind
    assert SECRET_BODY not in caught.value.message  # the body could echo the prompt


def test_a_generation_that_broke_the_schema_is_malformed_not_rejected() -> None:
    body = {"error": {"code": "json_validate_failed", "message": SECRET_BODY}}
    provider = _provider(lambda _: httpx.Response(400, json=body))

    with pytest.raises(ProviderError) as caught:
        provider.generate(REQUEST)

    assert caught.value.kind == "malformed"
    assert SECRET_BODY not in caught.value.message


@pytest.mark.parametrize("error", [httpx.ReadTimeout("slow"), httpx.ConnectError("refused")])
def test_network_failures_are_unavailable(error: Exception) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise error

    with pytest.raises(ProviderError) as caught:
        _provider(handler).generate(REQUEST)

    assert caught.value.kind == "unavailable"


@pytest.mark.parametrize(
    "body",
    [{"choices": []}, {"choices": [{"message": {}}]}, {"choices": [{"message": {"content": " "}}]}],
)
def test_a_reply_without_content_is_malformed(body: dict[str, object]) -> None:
    with pytest.raises(ProviderError) as caught:
        _provider(lambda _: httpx.Response(200, json=body)).generate(REQUEST)

    assert caught.value.kind == "malformed"


def test_a_missing_key_sends_nothing() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return _reply("{}")

    for key in (None, ""):
        provider = _provider(handler, key=key)
        assert provider.configured is False
        with pytest.raises(ProviderError) as caught:
            provider.generate(REQUEST)
        assert caught.value.kind == "not_configured"
    assert calls == []


def test_a_keyless_local_provider_sends_no_authorization() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _reply("{}")

    provider = _provider(handler, key=None, requires_key=False)
    provider.generate(REQUEST)

    assert provider.configured is True
    assert "Authorization" not in seen[0].headers


def test_health_check_reports_the_model() -> None:
    models = {"data": [{"id": "openai/gpt-oss-20b"}, {"id": "other"}]}
    provider = _provider(lambda _: httpx.Response(200, json=models))

    present = provider.health_check("openai/gpt-oss-20b")
    absent = provider.health_check("llama3.1:8b")

    assert (present.status, present.model_available) == ("ok", True)
    assert present.latency_ms is not None
    assert (absent.status, absent.model_available) == ("ok", False)


@pytest.mark.parametrize(
    ("response", "status"),
    [
        (httpx.Response(401), "unauthorized"),
        (httpx.Response(500), "unreachable"),
        (httpx.Response(429), "error"),
        (httpx.Response(200, text="not json"), "error"),
    ],
)
def test_health_check_never_raises(response: httpx.Response, status: str) -> None:
    health = _provider(lambda _: response).health_check("m")

    assert (health.status, health.model_available) == (status, None)


def test_health_check_without_a_key_is_not_configured() -> None:
    assert _provider(lambda _: _reply("{}"), key=None).health_check("m").status == "not_configured"


def _openrouter(handler: Callable[[httpx.Request], httpx.Response]) -> OpenAICompatibleProvider:
    settings = Settings(_env_file=None, jwt_secret_key="k" * 48, openrouter_api_key="or-key")
    provider = PROVIDER_FACTORIES["openrouter"](settings)
    provider._client = httpx.Client(
        base_url="https://openrouter.test/api/v1/", transport=httpx.MockTransport(handler)
    )
    return provider


def test_openrouter_denies_data_collection() -> None:
    sent: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    _openrouter(handler).generate(LLMRequest("a/b:free", "s", "u", "Out", {}))

    assert sent[0]["provider"] == {"data_collection": "deny"}


def test_openrouter_never_calls_a_paid_model() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("nothing may be sent")

    with pytest.raises(ProviderError):
        _openrouter(handler).generate(LLMRequest("openai/gpt-5", "s", "u", "Out", {}))


def test_openrouter_lists_only_free_json_models() -> None:
    models = [
        {"id": "a/b:free", "supported_parameters": ["structured_outputs"]},
        {"id": "c/d:free", "supported_parameters": ["tools"]},
        {"id": "e/paid", "supported_parameters": ["structured_outputs"]},
    ]

    listed = _openrouter(lambda _: httpx.Response(200, json={"data": models})).list_models()

    assert listed == ["a/b:free"]


def test_an_overloaded_free_host_is_unavailable_not_a_used_up_quota() -> None:
    # OpenRouter answers 429 when the host behind a free model is busy for everyone.
    body = {"error": {"code": 429, "metadata": {"limit_source": "upstream_provider_shared_pool"}}}
    provider = _provider(lambda _: httpx.Response(429, json=body))

    with pytest.raises(ProviderError) as caught:
        provider.generate(REQUEST)

    assert caught.value.kind == "unavailable"


def test_non_breaking_hyphens_in_a_reply_become_plain_hyphens() -> None:
    # gpt-oss writes them; saved as-is, "Multi-tenant" would be a second, different skill.
    reply = {"choices": [{"message": {"content": '{"name": "Multi\u2011tenant"}'}}]}
    provider = _provider(lambda _: httpx.Response(200, json=reply))

    assert provider.generate(REQUEST).content == '{"name": "Multi-tenant"}'


@pytest.mark.parametrize(
    ("response", "kind"),
    [
        (httpx.Response(400, text=SECRET_BODY), "rejected"),
        (httpx.Response(200, text=SECRET_BODY), "malformed"),
    ],
)
def test_a_failure_carries_status_and_body_apart_from_the_message(
    response: httpx.Response, kind: str
) -> None:
    with pytest.raises(ProviderError) as caught:
        _provider(lambda _: response).generate(REQUEST)

    error = caught.value
    assert (error.kind, error.status, error.body) == (kind, response.status_code, SECRET_BODY)
    assert SECRET_BODY not in error.message


def test_a_reply_keeps_the_body_as_received() -> None:
    response = _provider(lambda _: _reply('{"ok": true}')).generate(REQUEST)

    assert json.loads(response.body)["choices"][0]["message"]["content"] == '{"ok": true}'
