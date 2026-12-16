"""interview plans, turn kind and slot, profile consent (milestone 2a)

Revision ID: 0004
Revises: 0003

Existing tables are changed with plain ``ALTER TABLE ... ADD COLUMN`` only. A batch
operation that rebuilds ``session`` or ``turn`` (adding a constraint, dropping a column)
drops the old table, and with foreign keys enforced that cascades and deletes every
turn and answer. New columns therefore carry no table-level constraints.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | Sequence[str] | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "interview_plan",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("target_role", sa.String(length=200), nullable=False),
        sa.Column("role_level", sa.String(length=50), nullable=False, server_default=""),
        sa.Column("style", sa.String(length=20), nullable=False, server_default="standard"),
        sa.Column("minutes", sa.Integer(), nullable=False, server_default="45"),
        sa.Column("difficulty", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("jd_text", sa.Text(), nullable=False),
        sa.Column("jd_sha256", sa.String(length=64), nullable=False),
        sa.Column("mapper", sa.String(length=20), nullable=False, server_default="keywords"),
        sa.Column("is_fixture", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("mapping_json", sa.JSON(), nullable=False),
        sa.Column("blueprint_json", sa.JSON(), nullable=False),
        sa.Column("notes_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.execute("ALTER TABLE session ADD COLUMN plan_id VARCHAR(36)")
    op.execute("CREATE INDEX ix_session_plan_id ON session (plan_id)")
    op.execute("ALTER TABLE turn ADD COLUMN kind VARCHAR(20) NOT NULL DEFAULT 'seed'")
    op.execute("ALTER TABLE turn ADD COLUMN slot_id VARCHAR(40)")
    # Until now a turn without a seed question was always an interviewer follow-up.
    op.execute("UPDATE turn SET kind = 'follow_up' WHERE question_id IS NULL")
    op.execute("ALTER TABLE profile ADD COLUMN share_with_coach BOOLEAN NOT NULL DEFAULT 0")


def downgrade() -> None:
    op.execute("ALTER TABLE profile DROP COLUMN share_with_coach")
    op.execute("ALTER TABLE turn DROP COLUMN slot_id")
    op.execute("ALTER TABLE turn DROP COLUMN kind")
    op.execute("DROP INDEX ix_session_plan_id")
    op.execute("ALTER TABLE session DROP COLUMN plan_id")
    op.drop_table("interview_plan")
