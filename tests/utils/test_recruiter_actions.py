from datetime import date

import pytest

from app.utils.recruiter_actions import due_date, extract

TUESDAY = date(2026, 12, 15)


def test_actions_are_found_once_each_with_their_sentence() -> None:
    message = (
        "Thanks for the chat. Please send your updated resume by Friday. Also share your "
        "current CTC and notice period. Can we schedule a call on 20 Dec? Let me know. "
        "Please forward your CV too."
    )

    actions = extract(message, TUESDAY)

    assert [(a["type"], a["due_date"]) for a in actions] == [
        ("send_resume", "2026-12-18"),
        ("schedule_call", "2026-12-20"),
        ("share_details", None),
        ("follow_up", None),
    ]
    assert actions[0]["evidence"] == "Please send your updated resume by Friday."


@pytest.mark.parametrize("message", [None, "", "Great talking to you, all the best."])
def test_nothing_to_do(message: str | None) -> None:
    assert extract(message, TUESDAY) == []


def test_evidence_is_capped() -> None:
    message = "Please send your resume " + "really " * 60 + "soon"

    assert len(extract(message, TUESDAY)[0]["evidence"]) == 200


@pytest.mark.parametrize(
    ("sentence", "expected"),
    [
        ("by EOD", TUESDAY),
        ("tonight please", TUESDAY),
        ("by tomorrow", date(2026, 12, 16)),
        ("next week", date(2026, 12, 22)),
        ("by Friday", date(2026, 12, 18)),
        ("on Tuesday", date(2026, 12, 22)),  # said on a Tuesday: next week's
        ("on 3rd January", date(2027, 1, 3)),
        ("Dec 31", date(2026, 12, 31)),
        ("by 1 Dec", date(2027, 12, 1)),  # already past: next year
        ("on 31 Feb", None),
        ("whenever you can", None),
    ],
)
def test_due_dates(sentence: str, expected: date | None) -> None:
    assert due_date(sentence, TUESDAY) == expected
