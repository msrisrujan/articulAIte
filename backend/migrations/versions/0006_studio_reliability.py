"""rubric studio, score disputes, audit trail, calibration runs, role wording (milestone 3)

Revision ID: 0006
Revises: 0005

``rubric_version``, ``evaluation_run`` and ``turn`` are referenced by other tables, so
their new columns are added with plain ``ALTER TABLE ... ADD COLUMN`` (see 0004). The
three new tables are created normally.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | Sequence[str] | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ADDED = (
    ("rubric_version", "origin", "VARCHAR(10) NOT NULL DEFAULT 'seed'"),
    ("rubric_version", "parent_semver", "VARCHAR(20)"),
    ("rubric_version", "updated_at", "DATETIME"),
    ("evaluation_run", "trigger", "VARCHAR(20) NOT NULL DEFAULT 'first'"),
    ("evaluation_run", "dispute_id", "VARCHAR(36)"),
    ("turn", "role_level", "VARCHAR(50)"),
)


def upgrade() -> None:
    for table, column, definition in ADDED:
        op.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
    op.create_table(
        "score_dispute",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("attempt_id", sa.String(36), sa.ForeignKey("attempt.id", ondelete="CASCADE"), nullable=False),
        sa.Column(
            "run_id", sa.String(36), sa.ForeignKey("evaluation_run.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("criterion_id", sa.String(64)),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="open"),
        sa.Column("resolution_run_id", sa.String(36)),
        sa.Column("outcome_json", sa.JSON, nullable=False, server_default="{}"),
        sa.Column("error_code", sa.String(60)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("status IN ('open','rescored','failed')", name="ck_dispute_status"),
    )
    op.create_index("ix_score_dispute_attempt_id", "score_dispute", ["attempt_id"])
    op.create_index("ix_score_dispute_run_id", "score_dispute", ["run_id"])
    op.create_table(
        "audit_event",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("action", sa.String(60), nullable=False),
        sa.Column("subject_type", sa.String(40), nullable=False),
        sa.Column("subject_id", sa.String(80), nullable=False, server_default=""),
        sa.Column("details_json", sa.JSON, nullable=False, server_default="{}"),
    )
    op.create_index("ix_audit_event_at", "audit_event", ["at"])
    op.create_index("ix_audit_event_action", "audit_event", ["action"])
    op.create_table(
        "calibration_run",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("dataset_version", sa.String(20), nullable=False),
        sa.Column("repeats", sa.Integer, nullable=False, server_default="3"),
        sa.Column("status", sa.String(20), nullable=False, server_default="queued"),
        sa.Column("is_fixture", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("cancel_requested", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("scope_json", sa.JSON, nullable=False, server_default="{}"),
        sa.Column("summary_json", sa.JSON, nullable=False, server_default="{}"),
        sa.Column("results_json", sa.JSON, nullable=False, server_default="[]"),
        sa.Column("error_code", sa.String(60)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "status IN ('queued','running','completed','stopped','failed')", name="ck_calibration_status"
        ),
    )


def downgrade() -> None:
    op.drop_table("calibration_run")
    op.drop_table("audit_event")
    op.drop_table("score_dispute")
    for table, column, _ in reversed(ADDED):
        op.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
