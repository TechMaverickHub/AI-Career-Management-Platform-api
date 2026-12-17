"""Provider failures, translated at the adapter boundary into a small set of kinds.

The service decides what each kind means (retry, fall back, stop); the adapter only names it.
Messages are fixed text: a provider's body could echo the prompt, so it is never included.
"""

from typing import Literal

ErrorKind = Literal["unavailable", "quota", "auth", "rejected", "malformed", "not_configured"]


class ProviderError(Exception):
    def __init__(self, kind: ErrorKind, message: str) -> None:
        super().__init__(message)
        self.kind: ErrorKind = kind
        self.message = message
