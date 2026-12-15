import json

import pytest
from pydantic import ValidationError

from app.agents.memory_nodes import MemoryProposals, has_personal_statement

MESSAGE = "I can't relocate before March, and my goal is an AI engineering role."


def _validate(memories: list[dict[str, str]], message: str = MESSAGE) -> MemoryProposals:
    return MemoryProposals.model_validate_json(
        json.dumps({"memories": memories}), context={"message": message}
    )


@pytest.mark.parametrize(
    ("message", "personal"),
    [
        ("I want a remote role", True),
        ("My notice period is 60 days", True),
        ("We moved to Pune", True),
        ("Which jobs match best?", False),
        ("Is this skill in demand?", False),
        ("Mind the gap", False),  # "mind" is not "my"
    ],
)
def test_the_first_person_gate(message: str, personal: bool) -> None:
    assert has_personal_statement(message) is personal


def test_a_quoted_fact_is_accepted() -> None:
    proposals = _validate(
        [
            {
                "kind": "constraint",
                "content": "Cannot  relocate before March",
                "quote": "  I CAN'T relocate before March ",
            }
        ]
    )

    memory = proposals.memories[0]
    assert (memory.kind, memory.content) == ("constraint", "Cannot relocate before March")
    assert memory.quote == "I CAN'T relocate before March"


@pytest.mark.parametrize(
    ("memory", "error"),
    [
        ({"kind": "goal", "content": "Wants to be a CTO", "quote": "I want to be a CTO"}, "quote"),
        ({"kind": "goal", "content": "Mail [email]", "quote": "my goal"}, "contact details"),
        ({"kind": "mood", "content": "Happy", "quote": "my goal"}, "kind"),
        ({"kind": "goal", "content": "  ", "quote": "my goal"}, "content"),
        ({"kind": "goal", "content": "x" * 301, "quote": "my goal"}, "content"),
        ({"kind": "goal", "content": "x", "quote": "my goal", "extra": "1"}, "extra"),
    ],
)
def test_unsupported_or_unsafe_facts_are_rejected(memory: dict[str, str], error: str) -> None:
    with pytest.raises(ValidationError, match=error):
        _validate([memory])


def test_at_most_three_facts() -> None:
    fact = {"kind": "goal", "content": "AI role", "quote": "my goal"}

    with pytest.raises(ValidationError, match="at most 3"):
        _validate([fact] * 4)
    assert len(_validate([]).memories) == 0
