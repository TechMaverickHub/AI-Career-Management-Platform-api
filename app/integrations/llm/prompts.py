"""Versioned prompts, loaded by id from `prompts/{prompt_id}/{version}.md`.

A file has a `[system]` section and a `[user]` section (each marker on its own line). The user
section is a string.Template: `$name` placeholders, filled by render() with sanitized values.
"""

import re
from dataclasses import dataclass
from pathlib import Path
from string import Template

from app.utils.sanitization import sanitize_text

PROMPTS_DIR = Path(__file__).resolve().parents[3] / "prompts"
_ID = re.compile(r"^[a-z0-9_]+$")
_VERSION = re.compile(r"^v\d+$")
_SECTION = re.compile(r"^\[(system|user)\]\s*$", re.MULTILINE)


class PromptError(Exception):
    """A prompt that is missing or malformed: a programming error, not a provider failure."""


@dataclass(frozen=True)
class Prompt:
    prompt_id: str
    version: str
    system: str
    user_template: str

    def render(self, variables: dict[str, str]) -> str:
        """The user message. Every value passes the sanitization gate before it is inserted."""
        clean = {key: sanitize_text(value) for key, value in variables.items()}
        try:
            return Template(self.user_template).substitute(clean)
        except (KeyError, ValueError) as exc:
            raise PromptError(f"{self.prompt_id}/{self.version}: bad variables") from exc


def load_prompt(prompt_id: str, version: str, root: Path = PROMPTS_DIR) -> Prompt:
    # Checked, so an id can never point outside the prompts folder.
    if not _ID.match(prompt_id) or not _VERSION.match(version):
        raise PromptError(f"invalid prompt id or version: {prompt_id!r} {version!r}")
    path = root / prompt_id / f"{version}.md"
    if not path.is_file():
        raise PromptError(f"prompt not found: {prompt_id}/{version}")
    sections = _sections(path.read_text(encoding="utf-8"))
    if set(sections) != {"system", "user"}:
        raise PromptError(f"{prompt_id}/{version} needs one [system] and one [user] section")
    return Prompt(prompt_id, version, sections["system"], sections["user"])


def _sections(text: str) -> dict[str, str]:
    parts = _SECTION.split(text)
    # split() gives [before, name, body, name, body, ...]; text before the first marker is ignored.
    names, bodies = parts[1::2], parts[2::2]
    if len(names) != len(set(names)):
        return {}
    return {name: body.strip() for name, body in zip(names, bodies, strict=True)}
