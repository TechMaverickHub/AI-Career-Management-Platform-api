import json
from typing import Any

import pytest
from pydantic import ValidationError

from app.agents.profile_writer import AlternativeOutput

HEADLINE_FACTS = {
    "section": "headline",
    "current": "AI Engineer | 4 years | Python, LangGraph",
    "skills": ["Python", "LangGraph", "Docker"],
    "verified_skills": ["Python", "LangGraph"],
    "numbers": ["4"],
}
KEY_SKILL_FACTS = {**HEADLINE_FACTS, "section": "key_skills", "current": "Python, LangGraph"}


def _validate(facts: dict[str, Any], **reply: Any) -> AlternativeOutput:
    body = {"content": "", "reason": "Leads with the role.", "skills_used": []} | reply
    return AlternativeOutput.model_validate_json(json.dumps(body), context=facts)


def test_an_evidence_only_headline_is_accepted() -> None:
    output = _validate(
        HEADLINE_FACTS,
        content="AI Engineer  with 4 years building LangGraph agents",
        skills_used=["LangGraph"],
    )

    assert output.content == "AI Engineer with 4 years building LangGraph agents"


def test_key_skills_take_the_users_spelling() -> None:
    output = _validate(KEY_SKILL_FACTS, content="langgraph, docker , python")

    assert output.content == "LangGraph, Docker, Python"
    assert output.skills_used == ["LangGraph", "Docker", "Python"]


@pytest.mark.parametrize(
    ("facts", "reply", "error"),
    [
        (HEADLINE_FACTS, {"content": "ai engineer | 4 years |  python, langgraph"}, "differ"),
        (HEADLINE_FACTS, {"content": " "}, "non-empty"),
        (HEADLINE_FACTS, {"content": "Docker expert", "skills_used": ["Docker"]}, "not a verified"),
        (HEADLINE_FACTS, {"content": "AI Engineer", "skills_used": ["Python"]}, "not named"),
        (HEADLINE_FACTS, {"content": "AI Engineer with 10 years"}, "numbers not in the facts"),
        (HEADLINE_FACTS, {"content": "x" * 251}, "at most 250"),
        (KEY_SKILL_FACTS, {"content": "Python, Rust"}, "not your skills"),
        (KEY_SKILL_FACTS, {"content": "Python, python"}, "different skills"),
        (KEY_SKILL_FACTS, {"content": "Python, LangGraph", "reason": ""}, "at least 1"),
        (KEY_SKILL_FACTS, {"content": "Docker", "salary": "1"}, "Extra inputs"),
    ],
)
def test_unsupported_alternatives_are_rejected(
    facts: dict[str, Any], reply: dict[str, Any], error: str
) -> None:
    with pytest.raises(ValidationError, match=error):
        _validate(facts, **reply)
