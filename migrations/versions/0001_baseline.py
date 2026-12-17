"""baseline

Intentionally empty: the root revision every schema change builds on (task 002). It proves
that migrations run on an empty database; the first tables arrive in 0002 (task 003).

Revision ID: 0001
Revises:
Create Date: 2026-12-09 19:57:08.266040
"""

from collections.abc import Sequence

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
