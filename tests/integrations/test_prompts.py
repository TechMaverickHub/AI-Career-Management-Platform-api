from pathlib import Path

import pytest

from app.integrations.llm.prompts import PromptError, load_prompt

PROMPT = """Notes before the first marker are ignored.
[system]
Reply in JSON.

[user]
Role: $role
Goals: ${goals}; cost $$5
"""


def _write(
    root: Path, text: str, prompt_id: str = "match_explanation", version: str = "v1"
) -> None:
    folder = root / prompt_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{version}.md").write_text(text, encoding="utf-8")


def test_load_and_render_sanitizes_every_value(tmp_path: Path) -> None:
    _write(tmp_path, PROMPT)

    prompt = load_prompt("match_explanation", "v1", root=tmp_path)
    user = prompt.render({"role": "AI Engineer", "goals": "mail me at a.b@example.com"})

    assert (prompt.prompt_id, prompt.version, prompt.system) == (
        "match_explanation",
        "v1",
        "Reply in JSON.",
    )
    assert user == "Role: AI Engineer\nGoals: mail me at [email]; cost $5"


def test_a_missing_variable_is_a_prompt_error(tmp_path: Path) -> None:
    _write(tmp_path, PROMPT)
    prompt = load_prompt("match_explanation", "v1", root=tmp_path)

    with pytest.raises(PromptError):
        prompt.render({"role": "AI Engineer"})


@pytest.mark.parametrize(
    ("prompt_id", "version"),
    [("../secrets", "v1"), ("match_explanation", "../v1"), ("Match", "v1"), ("x", "1")],
)
def test_ids_cannot_leave_the_prompts_folder(tmp_path: Path, prompt_id: str, version: str) -> None:
    with pytest.raises(PromptError, match="invalid"):
        load_prompt(prompt_id, version, root=tmp_path)


@pytest.mark.parametrize(
    "text",
    ["[system]\nonly system\n", "[user]\nonly user\n", "[system]\na\n[system]\nb\n[user]\nc\n"],
)
def test_both_sections_are_required_once(tmp_path: Path, text: str) -> None:
    _write(tmp_path, text)

    with pytest.raises(PromptError, match="section"):
        load_prompt("match_explanation", "v1", root=tmp_path)


def test_a_missing_prompt_is_reported(tmp_path: Path) -> None:
    with pytest.raises(PromptError, match="not found"):
        load_prompt("match_explanation", "v2", root=tmp_path)
