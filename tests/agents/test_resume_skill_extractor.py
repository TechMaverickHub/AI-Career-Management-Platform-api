import json
from typing import Any

import pytest
from pydantic import ValidationError

from app.agents.resume_skill_extractor import ResumeSkillsOutput, normalise

RESUME = normalise("Built ETL pipelines in Python at Acme (2021-2024).\nDeployed on Kubernetes.")
CONTEXT = {"resume_text": RESUME}


# The schema is strict (every property required); tests only spell out what they exercise.
_NULLS = {"category": None, "proficiency": None, "evidence_excerpt": None}


def _validate(*skills: dict[str, Any]) -> ResumeSkillsOutput:
    filled = [{**_NULLS, **skill} for skill in skills]
    return ResumeSkillsOutput.model_validate_json(json.dumps({"skills": filled}), context=CONTEXT)


def test_skills_found_in_the_resume_are_accepted() -> None:
    output = _validate(
        {
            "name": "python",
            "category": "Backend",
            "proficiency": "advanced",
            "evidence_excerpt": "Built ETL pipelines in  Python at Acme",
        },
        {"name": "Kubernetes"},
    )

    assert [skill.name for skill in output.skills] == ["python", "Kubernetes"]
    assert output.skills[1].evidence_excerpt is None


def test_markdown_escapes_and_emphasis_in_the_resume_do_not_hide_a_skill() -> None:
    resume = normalise(r"__Concepts: __Multi\-tenant Architecture, Node\.js \(legacy\)")

    output = ResumeSkillsOutput.model_validate_json(
        json.dumps(
            {
                "skills": [
                    {
                        **_NULLS,
                        "name": "Multi-tenant Architecture",
                        "evidence_excerpt": "Node.js (legacy)",
                    }
                ]
            }
        ),
        context={"resume_text": resume},
    )

    assert output.skills[0].name == "Multi-tenant Architecture"


@pytest.mark.parametrize(
    ("skill", "error"),
    [
        ({"name": "Rust"}, "skill not in the resume"),
        ({"name": "Python", "evidence_excerpt": "Led a team of ten"}, "excerpt not in the resume"),
        ({"name": "Python", "proficiency": "guru"}, "proficiency"),
        ({"name": "Python", "confidence": 0.9}, "Extra inputs"),
        ({"name": ""}, "name"),
    ],
)
def test_unsupported_or_malformed_skills_are_rejected(skill: dict[str, Any], error: str) -> None:
    with pytest.raises(ValidationError, match=error):
        _validate(skill)


def test_too_many_skills_are_rejected() -> None:
    with pytest.raises(ValidationError, match="at most 80"):
        _validate(*[{"name": "Python"}] * 81)


@pytest.mark.parametrize(
    ("in_resume", "in_reply"),
    [
        ("Built role-based access", "Built role\u2011based access"),  # non-breaking hyphen
        ("Jul 2023 \u2013 Present", "Jul 2023 - Present"),  # en dash
        ("the company\u2019s \u201cdata\u201d", 'the company\'s "data"'),
    ],
)
def test_typographic_dashes_and_quotes_do_not_hide_a_quote(in_resume: str, in_reply: str) -> None:
    assert normalise(in_reply) == normalise(in_resume)
