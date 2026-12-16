"""source details, run invalidation, daily plan details (milestone 2b)

Revision ID: 0005
Revises: 0004

Plain ``ALTER TABLE ... ADD COLUMN`` only: ``source`` and ``evaluation_run`` are
referenced by other tables, and rebuilding either would cascade-delete its children
(see 0004).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005"
down_revision: str | Sequence[str] | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ADDED = (
    ("source", "category", "VARCHAR(20) NOT NULL DEFAULT 'user_notes'"),
    ("source", "author", "VARCHAR(200) NOT NULL DEFAULT ''"),
    ("source", "published", "VARCHAR(10) NOT NULL DEFAULT ''"),
    ("source", "original_name", "VARCHAR(200) NOT NULL DEFAULT ''"),
    ("source", "char_count", "INTEGER NOT NULL DEFAULT 0"),
    ("source", "notes_json", "JSON NOT NULL DEFAULT '[]'"),
    ("evaluation_run", "invalidated_reason", "VARCHAR(40)"),
    ("practice_plan", "minutes", "INTEGER NOT NULL DEFAULT 45"),
    ("practice_plan", "notes_json", "JSON NOT NULL DEFAULT '[]'"),
    ("practice_plan", "created_at", "DATETIME"),
)


def upgrade() -> None:
    for table, column, definition in ADDED:
        op.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
    op.execute("CREATE INDEX ix_practice_plan_date ON practice_plan (date)")


def downgrade() -> None:
    op.execute("DROP INDEX ix_practice_plan_date")
    for table, column, _ in reversed(ADDED):
        op.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
