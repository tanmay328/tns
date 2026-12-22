# pylint: disable=invalid-name
"""Add initial_trigger_type column to recordings.

Revision ID: d8f1a2c3e4b5
Revises: c4a91e2b7d10
Create Date: 2026-12-18 15:35:00.000000

"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

from tns.components.storage.models import TriggerTypes

# revision identifiers, used by Alembic.
revision: str | None = "d8f1a2c3e4b5"
down_revision: str | None = "c4a91e2b7d10"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """Add nullable initial_trigger_type column to recordings."""
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {col["name"] for col in inspector.get_columns("recordings")}
    if "initial_trigger_type" not in columns:
        op.add_column(
            "recordings",
            sa.Column(
                "initial_trigger_type",
                sa.Enum(TriggerTypes, name="triggertypes"),
                nullable=True,
            ),
        )


def downgrade() -> None:
    """Drop initial_trigger_type column from recordings."""
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {col["name"] for col in inspector.get_columns("recordings")}
    if "initial_trigger_type" in columns:
        op.drop_column("recordings", "initial_trigger_type")
