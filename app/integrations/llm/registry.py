"""The free-tier providers this app may call, registered in one place.

Chosen in task 013 (see .claude/tasks/013-llm-providers.md): Groq's free plan (no inference
data retained by default, strict JSON schema) and a local Ollama. A new provider is a new
entry here, never a branch in the code that calls it. No paid provider is ever registered.
"""

from collections.abc import Callable

from app.core.config import Settings
from app.integrations.llm.base import LLMProvider
from app.integrations.llm.openai_compatible import OpenAICompatibleProvider

ProviderFactory = Callable[[Settings], LLMProvider]

PROVIDER_NAMES = ("groq", "ollama", "openrouter")
FREE_SUFFIX = ":free"
DEFAULT_MODELS = {
    "groq": "openai/gpt-oss-20b",
    "ollama": "llama3.1:8b",
    "openrouter": "z-ai/glm-5.3:free",
}


def _groq(settings: Settings) -> LLMProvider:
    return OpenAICompatibleProvider(
        "groq",
        settings.groq_base_url,
        settings.groq_api_key,
        requires_key=True,
        strict_schema=True,  # constrained decoding on the gpt-oss models
        timeout_seconds=settings.llm_timeout_seconds,
    )


def _ollama(settings: Settings) -> LLMProvider:
    return OpenAICompatibleProvider(
        "ollama",
        settings.ollama_base_url,
        None,
        requires_key=False,
        strict_schema=False,
        timeout_seconds=settings.llm_timeout_seconds,
    )


def _openrouter(settings: Settings) -> LLMProvider:
    return OpenAICompatibleProvider(
        "openrouter",
        settings.openrouter_base_url,
        settings.openrouter_api_key,
        requires_key=True,
        strict_schema=False,
        timeout_seconds=settings.llm_timeout_seconds,
        free_suffix=FREE_SUFFIX,
        # Privacy: only hosts that do not store or train on prompts may serve the request.
        extra_body={"provider": {"data_collection": "deny"}},
    )


PROVIDER_FACTORIES: dict[str, ProviderFactory] = {
    "groq": _groq,
    "ollama": _ollama,
    "openrouter": _openrouter,
}


def build_providers(settings: Settings) -> dict[str, LLMProvider]:
    return {name: PROVIDER_FACTORIES[name](settings) for name in PROVIDER_NAMES}
