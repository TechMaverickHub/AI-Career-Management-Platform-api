import json
from typing import Any

import pytest
from pydantic import ValidationError

from app.agents.match_explainer import ExplanationOutput

CONTEXT = {
    "matched_skills": ["Python", "LangGraph"],
    "missing_skills": ["Kubernetes"],
    "numbers": ["84", "100", "50", "3", "6"],
}


def _validate(**reply: Any) -> ExplanationOutput:
    body = {
        "explanation": "A strong match: Python and LangGraph fit well.",
        "matched_skills_cited": ["Python", "LangGraph"],
        "missing_skills_cited": [],
    } | reply
    return ExplanationOutput.model_validate_json(json.dumps(body), context=CONTEXT)


def test_a_supported_explanation_is_accepted() -> None:
    output = _validate(
        explanation="Overall  84: python fits,\n but Kubernetes is missing.",
        matched_skills_cited=["python"],
        missing_skills_cited=["Kubernetes"],
    )

    assert output.explanation == "Overall 84: python fits, but Kubernetes is missing."


@pytest.mark.parametrize(
    ("reply", "error"),
    [
        ({"matched_skills_cited": ["Rust"]}, "matched skills not in the score"),
        ({"matched_skills_cited": ["Kubernetes"]}, "matched skills not in the score"),
        ({"missing_skills_cited": ["Python"]}, "missing skills not in the score"),
        ({"missing_skills_cited": ["Kubernetes"]}, "not named in the explanation"),
        ({"explanation": "Python and LangGraph: 95 out of 100."}, "numbers not in the facts"),
        ({"explanation": "Python and LangGraph, 7 years needed."}, "numbers not in the facts"),
        ({"explanation": "   "}, "1-1500 characters"),
        ({"explanation": "Python LangGraph " + "x" * 1500}, "1-1500 characters"),
        ({"score": 90}, "Extra inputs"),
    ],
)
def test_unsupported_claims_are_rejected(reply: dict[str, Any], error: str) -> None:
    with pytest.raises(ValidationError, match=error):
        _validate(**reply)
