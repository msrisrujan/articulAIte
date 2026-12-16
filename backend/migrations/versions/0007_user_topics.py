"""topics and questions the user adds (ADR 0013)

Revision ID: 0007
Revises: 0006

Two new tables, created normally; no existing table changes.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | Sequence[str] | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "user_topic",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("description", sa.Text, nullable=False, server_default=""),
        sa.Column("keywords_json", sa.JSON, nullable=False, server_default="[]"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("kind IN ('technical','leadership','behavioral')", name="ck_user_topic_kind"),
    )
    op.create_table(
        "user_question",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column(
            "topic_id", sa.String(40), sa.ForeignKey("user_topic.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("mode", sa.String(40), nullable=False),
        sa.Column("body", sa.Text, nullable=False),
        sa.Column("points_json", sa.JSON, nullable=False, server_default="[]"),
        sa.Column("mistakes_json", sa.JSON, nullable=False, server_default="[]"),
        sa.Column("difficulty", sa.Integer, nullable=False, server_default="3"),
        sa.Column("answer_seconds", sa.Integer),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("difficulty BETWEEN 1 AND 5", name="ck_user_question_difficulty"),
    )
    op.create_index("ix_user_question_topic_id", "user_question", ["topic_id"])


def downgrade() -> None:
    op.drop_index("ix_user_question_topic_id", table_name="user_question")
    op.drop_table("user_question")
    op.drop_table("user_topic")
