"""Test doubles for external services. No test reaches a real LLM, job board or the network."""

from dataclasses import dataclass, field

from app.integrations.github.client import GitHubError, RemoteFile
from app.integrations.jobs.base import CollectedJob, JobSourceError
from app.integrations.llm.base import LLMRequest, LLMResponse, ProviderHealth
from app.integrations.llm.errors import ProviderError
from app.integrations.telegram.client import IncomingMessage, TelegramError


@dataclass
class FakeProvider:
    """Replies from a script: a string is the reply content, a ProviderError is raised."""

    name: str
    script: list[str | ProviderError] = field(default_factory=list)
    configured: bool = True
    health: ProviderHealth = field(default_factory=lambda: ProviderHealth("ok", True, 12))
    requests: list[LLMRequest] = field(default_factory=list)
    models: list[str] | ProviderError = field(default_factory=list)

    def list_models(self) -> list[str]:
        if isinstance(self.models, ProviderError):
            raise self.models
        return self.models

    def generate(self, request: LLMRequest) -> LLMResponse:
        if not self.configured:  # like the real adapter without a key
            raise ProviderError("not_configured", "no key")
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


@dataclass
class FakeTelegram:
    """Records sent messages; returns queued updates from the requested offset on. An error
    in `fail_send` or `fail_updates` is raised instead."""

    updates: list[IncomingMessage] = field(default_factory=list)
    sent: list[tuple[int, str]] = field(default_factory=list)
    offsets: list[int] = field(default_factory=list)
    fail_send: TelegramError | None = None
    fail_updates: TelegramError | None = None

    def send_message(self, chat_id: int, text: str) -> None:
        if self.fail_send is not None:
            raise self.fail_send
        self.sent.append((chat_id, text))

    def get_updates(self, offset: int) -> list[IncomingMessage]:
        self.offsets.append(offset)
        if self.fail_updates is not None:
            raise self.fail_updates
        return [update for update in self.updates if update.update_id >= offset]


@dataclass
class FakeGitHub:
    """A repository in memory: path -> RemoteFile. Writing needs the current sha, as on
    GitHub. `fail` raises its error on every call."""

    files: dict[str, RemoteFile] = field(default_factory=dict)
    writes: list[str] = field(default_factory=list)
    fail: GitHubError | None = None
    _next_sha: int = 0

    def get_file(self, path: str) -> RemoteFile | None:
        if self.fail is not None:
            raise self.fail
        return self.files.get(path)

    def put_file(self, path: str, content: bytes, message: str, sha: str | None) -> str:
        if self.fail is not None:
            raise self.fail
        current = self.files.get(path)
        if (current.sha if current else None) != sha:
            raise GitHubError("conflict", "stale sha")
        return self.write(path, content, by_app=True)

    def write(self, path: str, content: bytes, by_app: bool = False) -> str:
        """Store a file; tests call it directly to stand for someone else's commit."""
        self._next_sha += 1
        sha = f"sha{self._next_sha}"
        self.files[path] = RemoteFile(sha=sha, content=content)
        if by_app:
            self.writes.append(path)
        return sha
