"""let an attempt answer an earlier attempt's follow-up question

Revision ID: 0030
Revises: 0029
Create Date: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0030"
down_revision: str | None = "0029"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("question_attempts") as batch_op:
        batch_op.add_column(sa.Column("parent_id", sa.String(length=36), nullable=True))
        batch_op.create_index(batch_op.f("ix_question_attempts_parent_id"), ["parent_id"])
        batch_op.create_foreign_key(
            batch_op.f("fk_question_attempts_parent_id_question_attempts"),
            "question_attempts",
            ["parent_id"],
            ["id"],
            ondelete="CASCADE",
        )


def downgrade() -> None:
    with op.batch_alter_table("question_attempts") as batch_op:
        batch_op.drop_constraint(
            batch_op.f("fk_question_attempts_parent_id_question_attempts"), type_="foreignkey"
        )
        batch_op.drop_index(batch_op.f("ix_question_attempts_parent_id"))
        batch_op.drop_column("parent_id")
