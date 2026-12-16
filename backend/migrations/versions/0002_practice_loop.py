"""practice loop columns (milestone 1a)

Revision ID: 0002
Revises: 0001
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | Sequence[str] | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("attempt") as b:
        b.add_column(sa.Column("error_code", sa.String(length=60), nullable=True))
    with op.batch_alter_table("audio_asset") as b:
        b.add_column(sa.Column("normalized_key", sa.String(length=80), nullable=True))
    with op.batch_alter_table("evaluation_run") as b:
        b.add_column(sa.Column("transcript_id", sa.String(length=36), nullable=True))
        b.add_column(sa.Column("error_code", sa.String(length=60), nullable=True))
        b.create_index("ix_evaluation_run_transcript_id", ["transcript_id"])
        b.create_foreign_key(
            "fk_evaluation_run_transcript", "transcript", ["transcript_id"], ["id"], ondelete="SET NULL"
        )


def downgrade() -> None:
    with op.batch_alter_table("evaluation_run") as b:
        b.drop_constraint("fk_evaluation_run_transcript", type_="foreignkey")
        b.drop_index("ix_evaluation_run_transcript_id")
        b.drop_column("error_code")
        b.drop_column("transcript_id")
    with op.batch_alter_table("audio_asset") as b:
        b.drop_column("normalized_key")
    with op.batch_alter_table("attempt") as b:
        b.drop_column("error_code")
