"""agent audit log steps

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-18 13:07:22.172508
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0024"
down_revision: str | None = "0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Hand-edited (task 022): steps were ordered by timestamp, then SQLite's rowid, which
# Postgres does not have. Existing rows are numbered in that same order; a database that was
# never SQLite has no rowid, and its ties (if any) are broken by id.
_NUMBER_STEPS = """
UPDATE agent_audit_logs SET step = (
    SELECT numbered.n FROM (
        SELECT id, ROW_NUMBER() OVER (
            PARTITION BY agent_run_id ORDER BY timestamp, {tie_break}
        ) AS n
        FROM agent_audit_logs
    ) AS numbered
    WHERE numbered.id = agent_audit_logs.id
)
"""


def upgrade() -> None:
    with op.batch_alter_table("agent_audit_logs", schema=None) as batch_op:
        batch_op.add_column(sa.Column("step", sa.Integer(), nullable=True))
    tie_break = "rowid" if op.get_bind().dialect.name == "sqlite" else "id"
    op.execute(_NUMBER_STEPS.format(tie_break=tie_break))
    with op.batch_alter_table("agent_audit_logs", schema=None) as batch_op:
        batch_op.alter_column("step", existing_type=sa.Integer(), nullable=False)
        batch_op.create_unique_constraint(
            batch_op.f("uq_agent_audit_logs_agent_run_id"), ["agent_run_id", "step"]
        )


def downgrade() -> None:
    with op.batch_alter_table("agent_audit_logs", schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f("uq_agent_audit_logs_agent_run_id"), type_="unique")
        batch_op.drop_column("step")
