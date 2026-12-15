import pytest
from pydantic import ValidationError

from app.agents import intents
from app.agents.nodes import AssistantAnswer


@pytest.mark.parametrize(
    ("question", "intent"),
    [
        ("How should I prepare for my interview on Friday?", "interviews"),
        ("Which applications need a follow-up?", "applications"),
        ("What should I learn next?", "learning"),
        ("Which of my skills are verified?", "skills"),
        ("Which jobs match me best?", "jobs"),
        ("How is my job search going overall?", "jobs"),
        ("Hello there", "general"),
        ("", "general"),
    ],
)
def test_classify(question: str, intent: str) -> None:
    assert intents.classify(question) == intent


def test_keywords_match_word_starts_only() -> None:
    # "major" contains "job" only as a substring, not a word start.
    assert intents.classify("A major change") == "general"


def test_every_intent_has_sections() -> None:
    assert intents.sections_for("general") == intents.CONTEXT_SECTIONS
    for intent in intents.INTENT_KEYWORDS:
        assert set(intents.sections_for(intent)) <= set(intents.CONTEXT_SECTIONS)


def _validate(payload: str, allowed: list[str]) -> AssistantAnswer:
    return AssistantAnswer.model_validate_json(payload, context={"allowed_sources": allowed})


def test_answer_cites_only_sections_it_was_given() -> None:
    answer = _validate('{"answer": " Focus on RAG. ", "sources": ["skills", "skills"]}', ["skills"])

    assert (answer.answer, answer.sources) == ("Focus on RAG.", ["skills"])
    with pytest.raises(ValidationError, match="unsupported sources"):
        _validate('{"answer": "x", "sources": ["salary"]}', ["skills"])


@pytest.mark.parametrize(
    "payload",
    [
        '{"answer": "  ", "sources": []}',
        '{"answer": "x", "sources": [], "confidence": 90}',
        '{"answer": "x"}',
        '{"answer": "' + "x" * 4001 + '", "sources": []}',
    ],
)
def test_answer_schema_is_enforced(payload: str) -> None:
    with pytest.raises(ValidationError):
        _validate(payload, [])


def test_the_schema_sent_to_providers_is_strict_compatible() -> None:
    schema = AssistantAnswer.model_json_schema()

    assert schema["additionalProperties"] is False
    assert sorted(schema["required"]) == ["answer", "sources"]
