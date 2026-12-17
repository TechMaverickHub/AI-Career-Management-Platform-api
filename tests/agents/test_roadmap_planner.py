import json
from typing import Any

import pytest
from pydantic import ValidationError

from app.agents.roadmap_planner import RoadmapOutput

GAPS = ["Kubernetes", "RAG", "Docker"]
ITEM = {
    "skill": "Kubernetes",
    "activity": "Deploy a small FastAPI service to a local kind cluster",
    "reason": "Asked for by the most open jobs.",
    "estimated_hours": 12,
}


def _validate(*items: dict[str, Any]) -> RoadmapOutput:
    return RoadmapOutput.model_validate_json(
        json.dumps({"items": list(items)}), context={"gaps": GAPS}
    )


def test_items_take_the_gaps_spelling() -> None:
    output = _validate({**ITEM, "skill": "kubernetes", "activity": "  Deploy  it\n locally "})

    item = output.items[0]
    assert (item.skill, item.activity) == ("Kubernetes", "Deploy it locally")


@pytest.mark.parametrize(
    ("items", "error"),
    [
        ([{**ITEM, "skill": "Rust"}], "not one of the skill gaps"),
        ([], "at least 1"),
        ([{**ITEM, "activity": f"Step {n}"} for n in range(9)], "at most 8"),
        ([ITEM, {**ITEM, "activity": ITEM["activity"].upper()}], "repeated"),
        ([{**ITEM, "estimated_hours": 0}], "greater than or equal to 1"),
        ([{**ITEM, "estimated_hours": 201}], "less than or equal to 200"),
        ([{**ITEM, "activity": "x" * 201}], "at most 200"),
        ([{**ITEM, "reason": " "}], "at least 1"),
        ([{**ITEM, "url": "https://x"}], "Extra inputs"),
    ],
)
def test_unsupported_or_malformed_items_are_rejected(
    items: list[dict[str, Any]], error: str
) -> None:
    with pytest.raises(ValidationError, match=error):
        _validate(*items)
