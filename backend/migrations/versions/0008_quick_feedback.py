"""quick feedback on an evaluation run, shown before the coach finishes

Revision ID: 0008
Revises: 0007

``evaluation_run`` is referenced by other tables, so the column is added with a plain
``ALTER TABLE ... ADD COLUMN`` (see 0004).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008"
down_revision: str | Sequence[str] | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE evaluation_run ADD COLUMN quick_json JSON")


def downgrade() -> None:
    op.execute("ALTER TABLE evaluation_run DROP COLUMN quick_json")
