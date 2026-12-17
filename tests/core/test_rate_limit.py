import pytest

from app.core.exceptions import RateLimitedError
from app.core.rate_limit import FailureRateLimiter


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_blocks_after_max_failures_then_reopens_when_the_window_slides() -> None:
    clock = FakeClock()
    limiter = FailureRateLimiter(max_failures=2, window_seconds=60, clock=clock)
    limiter.record_failure("owner")
    clock.now += 10
    limiter.record_failure("owner")

    with pytest.raises(RateLimitedError) as blocked:
        limiter.check("owner")
    assert blocked.value.headers == {"Retry-After": "50"}

    clock.now += 50  # the first failure leaves the window
    limiter.check("owner")


def test_keys_are_independent_and_reset_clears_a_key() -> None:
    limiter = FailureRateLimiter(max_failures=1, window_seconds=60, clock=FakeClock())
    limiter.record_failure("owner")

    limiter.check("someone-else")
    limiter.reset("owner")
    limiter.check("owner")
