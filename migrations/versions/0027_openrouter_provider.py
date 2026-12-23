"""allow openrouter as the primary provider

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-23
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CONSTRAINT = "ck_app_settings_llm_primary_provider_allowed"


def _allow(values: str) -> None:
    with op.batch_alter_table("app_settings") as batch_op:
        batch_op.drop_constraint(op.f(CONSTRAINT), type_="check")
        batch_op.create_check_constraint(op.f(CONSTRAINT), f"llm_primary_provider IN ({values})")


def upgrade() -> None:
    _allow("'groq', 'ollama', 'openrouter'")


def downgrade() -> None:
    op.execute(
        "UPDATE app_settings SET llm_primary_provider = 'groq' "
        "WHERE llm_primary_provider = 'openrouter'"
    )
    _allow("'groq', 'ollama'")
