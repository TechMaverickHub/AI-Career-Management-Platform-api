from itertools import product

import pytest

from app.core.exceptions import ConflictError
from app.models.application import APPLICATION_STATUSES, FINAL_STATUSES, OPEN_STATUSES
from app.services.application_service import check_transition

ALLOWED = {
    ("planned", "applied"),
    ("planned", "withdrawn"),
    ("applied", "screening"),
    ("applied", "interview"),
    ("applied", "offer"),
    ("applied", "rejected"),
    ("applied", "withdrawn"),
    ("screening", "interview"),
    ("screening", "offer"),
    ("screening", "rejected"),
    ("screening", "withdrawn"),
    ("interview", "offer"),
    ("interview", "rejected"),
    ("interview", "withdrawn"),
    ("offer", "accepted"),
    ("offer", "rejected"),
    ("offer", "withdrawn"),
}
PAIRS = list(product(APPLICATION_STATUSES, repeat=2))


@pytest.mark.parametrize(("current", "target"), PAIRS, ids=[f"{a}->{b}" for a, b in PAIRS])
def test_every_status_pair_follows_the_lifecycle(current: str, target: str) -> None:
    if current == target or (current, target) in ALLOWED:
        check_transition(current, target)  # staying put is always allowed
        return
    with pytest.raises(ConflictError) as error:
        check_transition(current, target)
    assert error.value.details[0].field == "body.status"


def test_final_and_open_statuses_partition_the_lifecycle() -> None:
    assert set(FINAL_STATUSES) == {"accepted", "rejected", "withdrawn"}
    assert set(OPEN_STATUSES) | set(FINAL_STATUSES) == set(APPLICATION_STATUSES)


def test_a_forbidden_move_names_the_allowed_ones() -> None:
    with pytest.raises(ConflictError) as from_open:
        check_transition("interview", "planned")
    with pytest.raises(ConflictError) as from_final:
        check_transition("rejected", "applied")

    assert from_open.value.details[0].message == (
        "cannot move from interview to planned; allowed: offer, rejected, withdrawn"
    )
    assert from_final.value.details[0].message.endswith("allowed: none (final status)")
