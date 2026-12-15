"""The job source interface: one adapter per public job-board API.

An adapter fetches one board's published postings and maps them to CollectedJob; the
collection service deduplicates and stores them. Adapters receive only the board name the
user configured: no personal data is ever sent.
"""

import re
from dataclasses import dataclass
from typing import Literal, Protocol

# A board name is a path segment of the API URL: restricting it means it can never change
# the host or path.
BOARD_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,100}$")
MAX_POSTINGS_PER_BOARD = 1000

ErrorKind = Literal["not_found", "unavailable", "malformed"]


@dataclass(frozen=True)
class CollectedJob:
    title: str
    description: str  # plain text
    url: str  # the posting's public page
    location: str | None = None


class JobSourceError(Exception):
    """A failure translated at the adapter boundary. The message is fixed text."""

    def __init__(self, kind: ErrorKind, message: str) -> None:
        super().__init__(message)
        self.kind: ErrorKind = kind


class JobSourceAdapter(Protocol):
    name: str

    def collect(self, board: str) -> list[CollectedJob]: ...
