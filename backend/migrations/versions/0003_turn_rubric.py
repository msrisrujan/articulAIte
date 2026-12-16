"""turn.rubric_id (milestone 1b: sessions can mix rubrics)

Revision ID: 0003
Revises: 0002
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("turn") as b:
        b.add_column(sa.Column("rubric_id", sa.String(length=64), nullable=True))
    # Every turn created before this migration was a technical deep dive.
    op.execute("UPDATE turn SET rubric_id = 'technical' WHERE rubric_id IS NULL")


def downgrade() -> None:
    with op.batch_alter_table("turn") as b:
        b.drop_column("rubric_id")
