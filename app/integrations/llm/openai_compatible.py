"""An adapter for any provider that speaks the OpenAI chat-completions protocol (Groq, Ollama,
OpenRouter).

It sends one request and translates every failure into a ProviderError. Retries, fallback and
validation belong to llm_service.
"""

import time
from typing import Any

import httpx
from pydantic import SecretStr

from app.integrations.llm.base import HealthStatus, LLMRequest, LLMResponse, ProviderHealth
from app.integrations.llm.errors import ErrorKind, ProviderError

# Reasoning models (gpt-oss) spend the provider's default 2048 completion tokens thinking, and
# Groq then fails the call with an empty reply (400 json_validate_failed). Extraction needs
# little reasoning, so keep it low and leave room for the JSON.
_REASONING_EFFORT = "low"
_MAX_COMPLETION_TOKENS = 4096

# U+2010/U+2011: gpt-oss writes these for the hyphen in compound words.
_PLAIN_HYPHENS = str.maketrans("\u2010\u2011", "--")

_HEALTH_BY_KIND: dict[str, HealthStatus] = {"unavailable": "unreachable", "auth": "unauthorized"}


class OpenAICompatibleProvider:
    def __init__(
        self,
        name: str,
        base_url: str,
        api_key: SecretStr | None,
        *,
        requires_key: bool,
        strict_schema: bool,
        timeout_seconds: float,
        transport: httpx.BaseTransport | None = None,
        free_suffix: str = "",
        extra_body: dict[str, Any] | None = None,
    ) -> None:
        self.name = name
        self._api_key = api_key.get_secret_value() if api_key else ""
        self._requires_key = requires_key
        self._strict_schema = strict_schema
        # Set for a catalogue that also sells models: only ids with this suffix are ever used.
        self._free_suffix = free_suffix
        self._extra_body = extra_body or {}
        self._client = httpx.Client(
            base_url=base_url.rstrip("/") + "/", timeout=timeout_seconds, transport=transport
        )

    @property
    def configured(self) -> bool:
        return bool(self._api_key) or not self._requires_key

    def generate(self, request: LLMRequest) -> LLMResponse:
        if not request.model.endswith(self._free_suffix):
            raise ProviderError("rejected", f"{self.name}: only free models are allowed.")
        body = {
            **self._extra_body,
            "model": request.model,
            "messages": [
                {"role": "system", "content": request.system},
                {"role": "user", "content": request.user},
            ],
            "reasoning_effort": _REASONING_EFFORT,
            "max_completion_tokens": _MAX_COMPLETION_TOKENS,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": request.schema_name,
                    "strict": self._strict_schema,
                    "schema": request.output_schema,
                },
            },
        }
        return _parse(self._send("POST", "chat/completions", json=body), request.model)

    def list_models(self) -> list[str]:
        try:
            data = self._send("GET", "models").json()["data"]
            return sorted(str(item["id"]) for item in data if self._usable(item))
        except (ValueError, KeyError, TypeError) as exc:  # not JSON, or not a model list
            raise ProviderError("malformed", f"{self.name} sent no model list.") from exc

    def _usable(self, item: dict[str, Any]) -> bool:
        if not self._free_suffix:
            return True
        parameters = set(item.get("supported_parameters") or [])
        json_capable = parameters & {"structured_outputs", "response_format"}
        return str(item["id"]).endswith(self._free_suffix) and bool(json_capable)

    def health_check(self, model: str) -> ProviderHealth:
        if not self.configured:
            return ProviderHealth("not_configured", None, None)
        started = time.perf_counter()
        try:
            data = self._send("GET", "models").json()
        except ProviderError as exc:
            return ProviderHealth(_HEALTH_BY_KIND.get(exc.kind, "error"), None, None)
        except ValueError:  # a 200 that is not JSON
            return ProviderHealth("error", None, None)
        latency = round((time.perf_counter() - started) * 1000)
        offered = {item.get("id") for item in data.get("data", []) if isinstance(item, dict)}
        return ProviderHealth("ok", model in offered, latency)

    def _send(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        if not self.configured:
            raise ProviderError("not_configured", f"{self.name} has no API key.")
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        try:
            response = self._client.request(method, path, headers=headers, **kwargs)
        except httpx.TimeoutException as exc:
            raise ProviderError("unavailable", f"{self.name} timed out.") from exc
        except httpx.HTTPError as exc:  # connection refused, DNS, protocol errors
            raise ProviderError("unavailable", f"{self.name} could not be reached.") from exc
        _raise_for_status(self.name, response)
        return response


def _parse(response: httpx.Response, requested_model: str) -> LLMResponse:
    try:
        data = response.json()
        content = data["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:  # ValueError: not JSON
        raise _no_content(response) from exc
    if not isinstance(content, str) or not content.strip():
        raise _no_content(response)
    return LLMResponse(
        content=content.translate(_PLAIN_HYPHENS),
        model=str(data.get("model") or requested_model),
        body=response.text,
    )


def _no_content(response: httpx.Response) -> ProviderError:
    return ProviderError(
        "malformed",
        "The reply had no message content.",
        status=response.status_code,
        body=response.text,
    )


def _raise_for_status(name: str, response: httpx.Response) -> None:
    status = response.status_code
    if status < 400:
        return
    kind, message = _classify(name, response)
    raise ProviderError(kind, message, status=status, body=response.text)


def _classify(name: str, response: httpx.Response) -> tuple[ErrorKind, str]:
    status = response.status_code
    # Groq answers 400 when the model's own output broke the schema: a flaky generation, not
    # a bad request, so it is retried like any other invalid reply.
    if status == 400 and "json_validate_failed" in response.text:
        return "malformed", f"{name} could not produce valid JSON."
    # OpenRouter also answers 429 when the host behind a free model is busy for everyone.
    # That is an outage, not this account's quota, so it is retried and can fall back.
    if status == 429 and "upstream_provider_shared_pool" in response.text:
        return "unavailable", f"{name}: the model host is overloaded."
    if status == 429:
        return "quota", f"{name} rate limit or quota reached."
    if status in (401, 403):
        return "auth", f"{name} refused the API key."
    if status >= 500:
        return "unavailable", f"{name} failed ({status})."
    return "rejected", f"{name} rejected the request ({status})."
