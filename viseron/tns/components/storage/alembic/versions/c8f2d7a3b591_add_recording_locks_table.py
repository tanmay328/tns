# pylint: disable=invalid-name
"""Add recording_locks table.

Revision ID: c8f2d7a3b591
Revises: a1c5e8d24b70
Create Date: 2026-12-26 10:30:00.000000

"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str | None = "c8f2d7a3b591"
down_revision: str | None = "a1c5e8d24b70"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """Create the table for locked video if it is missing."""
    if "recording_locks" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "recording_locks",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("camera_identifier", sa.String(), nullable=False),
        sa.Column("camera_name", sa.String(), nullable=False),
        sa.Column("start_time", sa.DateTime(timezone=False), nullable=False),
        sa.Column("end_time", sa.DateTime(timezone=False), nullable=False),
        sa.Column("reason", sa.String(), nullable=False),
        sa.Column("locked_by", sa.String(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=False), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=False), nullable=True),
    )
    op.create_index(
        "idx_recording_locks_camera_times",
        "recording_locks",
        ["camera_identifier", "start_time", "end_time"],
    )


def downgrade() -> None:
    """Drop the table for locked video if it is there."""
    if "recording_locks" not in sa.inspect(op.get_bind()).get_table_names():
        return
    op.drop_index("idx_recording_locks_camera_times", table_name="recording_locks")
    op.drop_table("recording_locks")
