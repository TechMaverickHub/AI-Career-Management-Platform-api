import json
from typing import Any

import pytest
from pydantic import ValidationError

from app.agents.interview_coach import PreparationOutput

QUESTIONS = [
    {"question": f"Question {n}?", "kind": "technical", "tips": "Be concrete."} for n in range(3)
]
REPLY: dict[str, Any] = {
    "focus_areas": [{"topic": "Retrieval", "reason": "The job builds RAG.", "skill": "rag"}],
    "questions": QUESTIONS,
    "questions_to_ask": ["How is the team organised?"],
}


def _validate(**changes: Any) -> PreparationOutput:
    return PreparationOutput.model_validate_json(
        json.dumps(REPLY | changes), context={"skills": ["Python", "RAG", "Kubernetes"]}
    )


def test_a_grounded_preparation_is_accepted() -> None:
    output = _validate(focus_areas=[{"topic": " System design ", "reason": "Senior role."}])

    assert output.focus_areas[0].topic == "System design"
    assert output.focus_areas[0].skill is None
    assert _validate().focus_areas[0].skill == "RAG"  # the facts' spelling


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"focus_areas": [{"topic": "Go", "reason": "x", "skill": "Go"}]}, "not one of the skills"),
        ({"focus_areas": []}, "at least 1"),
        ({"questions": QUESTIONS[:2]}, "at least 3"),
        ({"questions": [*QUESTIONS, {**QUESTIONS[0], "question": "question 0? "}]}, "repeated"),
        ({"questions": [{**QUESTIONS[0], "kind": "trivia"}, *QUESTIONS[1:]]}, "kind"),
        ({"questions_to_ask": ["a"] * 6}, "at most 5"),
        ({"questions_to_ask": ["  "]}, "at least 1"),
        ({"salary_advice": "ask for more"}, "Extra inputs"),
    ],
)
def test_unsupported_or_malformed_preparation_is_rejected(
    changes: dict[str, Any], error: str
) -> None:
    with pytest.raises(ValidationError, match=error):
        _validate(**changes)
