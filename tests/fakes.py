"""Test doubles for external services. No test reaches a real LLM, job board or the network."""

from dataclasses import dataclass, field

from app.integrations.jobs.base import CollectedJob, JobSourceError
from app.integrations.llm.base import LLMRequest, LLMResponse, ProviderHealth
from app.integrations.llm.errors import ProviderError


@dataclass
class FakeProvider:
    """Replies from a script: a string is the reply content, a ProviderError is raised."""

    name: str
    script: list[str | ProviderError] = field(default_factory=list)
    configured: bool = True
    health: ProviderHealth = field(default_factory=lambda: ProviderHealth("ok", True, 12))
    requests: list[LLMRequest] = field(default_factory=list)

    def generate(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        reply = self.script.pop(0)
        if isinstance(reply, ProviderError):
            raise reply
        return LLMResponse(content=reply, model=request.model)

    def health_check(self, model: str) -> ProviderHealth:
        return self.health


@dataclass
class FakeJobSource:
    """Postings per board: a list is returned, a JobSourceError is raised, a missing board
    is "not_found"."""

    name: str
    boards: dict[str, list[CollectedJob] | JobSourceError] = field(default_factory=dict)
    calls: list[str] = field(default_factory=list)

    def collect(self, board: str) -> list[CollectedJob]:
        self.calls.append(board)
        postings = self.boards.get(board, JobSourceError("not_found", "unknown board"))
        if isinstance(postings, JobSourceError):
            raise postings
        return list(postings)
