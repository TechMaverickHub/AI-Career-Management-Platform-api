"""In-memory limiter for failed attempts (login), keyed by a string such as the username."""

import math
import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable

from app.core.exceptions import RateLimitedError


class FailureRateLimiter:
    """Allows at most `max_failures` failures per key within a sliding `window_seconds`.

    One process, in memory: a restart clears it, which is acceptable for a local app.
    """

    def __init__(
        self,
        max_failures: int,
        window_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max_failures = max_failures
        self._window = window_seconds
        self._clock = clock
        self._failures: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str) -> None:
        """Raise RateLimitedError while the key has used up its failures."""
        with self._lock:
            failures = self._recent_failures(key)
            if len(failures) < self._max_failures:
                return
            retry_after = failures[0] + self._window - self._clock()
        raise RateLimitedError(max(1, math.ceil(retry_after)))

    def record_failure(self, key: str) -> None:
        with self._lock:
            self._recent_failures(key).append(self._clock())

    def reset(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)

    def _recent_failures(self, key: str) -> deque[float]:
        failures = self._failures[key]
        cutoff = self._clock() - self._window
        while failures and failures[0] <= cutoff:
            failures.popleft()
        return failures
