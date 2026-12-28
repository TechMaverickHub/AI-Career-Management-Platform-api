"""The provider interface every LLM adapter implements, and its request and response types."""

from dataclasses import dataclass
from typing import Any, Literal, Protocol

HealthStatus = Literal["ok", "unreachable", "unauthorized", "not_configured", "error"]


@dataclass(frozen=True)
class LLMRequest:
    model: str
    system: str
    user: str
    schema_name: str
    output_schema: dict[str, Any]  # JSON schema the reply must follow


@dataclass(frozen=True)
class LLMResponse:
    content: str  # the raw JSON text; the service validates it
    model: str
    body: str = ""  # the whole reply as received, for the call log


@dataclass(frozen=True)
class ProviderHealth:
    status: HealthStatus
    model_available: bool | None  # None when the model list could not be read
    latency_ms: int | None


class LLMProvider(Protocol):
    name: str

    @property
    def configured(self) -> bool:
        """Whether the provider has what it needs to be called (a key, for cloud providers)."""
        ...

    def generate(self, request: LLMRequest) -> LLMResponse:
        """One completion. Raises ProviderError for every failure."""
        ...

    def list_models(self) -> list[str]:
        """The model ids this app may use. Raises ProviderError."""
        ...

    def health_check(self, model: str) -> ProviderHealth:
        """Reachability and whether `model` is offered. Never raises."""
        ...
