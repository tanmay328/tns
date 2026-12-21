# pylint: disable=invalid-name
"""Add trigger_direction column to recordings.

Revision ID: e2a7c4b9d1f3
Revises: d8f1a2c3e4b5
Create Date: 2026-12-19 15:50:00.000000

"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str | None = "e2a7c4b9d1f3"
down_revision: str | None = "d8f1a2c3e4b5"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """Add nullable trigger_direction column to recordings."""
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {col["name"] for col in inspector.get_columns("recordings")}
    if "trigger_direction" not in columns:
        op.add_column(
            "recordings",
            sa.Column(
                "trigger_direction",
                sa.String(length=8),
                nullable=True,
            ),
        )


def downgrade() -> None:
    """Drop trigger_direction column from recordings."""
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {col["name"] for col in inspector.get_columns("recordings")}
    if "trigger_direction" in columns:
        op.drop_column("recordings", "trigger_direction")
