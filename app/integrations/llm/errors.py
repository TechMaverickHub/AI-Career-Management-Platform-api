"""Provider failures, translated at the adapter boundary into a small set of kinds.

The service decides what each kind means (retry, fall back, stop); the adapter only names it.
Messages are fixed text: a provider's body could echo the prompt, so it is never included.
The body is carried separately, only for the opt-in call log: never log or return it elsewhere.
"""

from typing import Literal

ErrorKind = Literal["unavailable", "quota", "auth", "rejected", "malformed", "not_configured"]


class ProviderError(Exception):
    def __init__(
        self, kind: ErrorKind, message: str, *, status: int | None = None, body: str | None = None
    ) -> None:
        super().__init__(message)
        self.kind: ErrorKind = kind
        self.message = message
        self.status = status
        self.body = body
