# pylint: disable=invalid-name
"""Add tripwire_events table for persistent people-counter totals.

Revision ID: f3b8d5c2a1e4
Revises: e2a7c4b9d1f3
Create Date: 2026-12-19 16:45:00.000000

"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str | None = "f3b8d5c2a1e4"
down_revision: str | None = "e2a7c4b9d1f3"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """Create tripwire_events table and indexes if missing."""
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "tripwire_events" not in inspector.get_table_names():
        op.create_table(
            "tripwire_events",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("camera_identifier", sa.String(), nullable=False),
            sa.Column(
                "recording_id",
                sa.Integer(),
                sa.ForeignKey("recordings.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("direction", sa.String(length=8), nullable=False),
            sa.Column(
                "label", sa.String(length=64), nullable=False, server_default="person"
            ),
            sa.Column("crossed_at", sa.DateTime(timezone=False), nullable=False),
        )
        op.create_index(
            "idx_tripwire_events_camera_time_dir",
            "tripwire_events",
            ["camera_identifier", "crossed_at", "direction"],
        )
        op.create_index(
            "idx_tripwire_events_recording_id",
            "tripwire_events",
            ["recording_id"],
        )


def downgrade() -> None:
    """Drop tripwire_events table if present."""
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "tripwire_events" in inspector.get_table_names():
        op.drop_index("idx_tripwire_events_recording_id", table_name="tripwire_events")
        op.drop_index(
            "idx_tripwire_events_camera_time_dir", table_name="tripwire_events"
        )
        op.drop_table("tripwire_events")
