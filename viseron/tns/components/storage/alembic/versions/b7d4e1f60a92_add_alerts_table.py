# pylint: disable=invalid-name
"""Add alerts table.

Revision ID: b7d4e1f60a92
Revises: 5e3769490133
Create Date: 2026-12-25 02:30:00.000000

"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str | None = "b7d4e1f60a92"
down_revision: str | None = "5e3769490133"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """Create the alerts table if it is missing."""
    if "alerts" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "alerts",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("subjects", postgresql.JSONB(), nullable=False),
        sa.Column("failing", postgresql.JSONB(), nullable=False),
        sa.Column("details", postgresql.JSONB(), nullable=False),
        sa.Column("opened_at", sa.DateTime(timezone=False), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=False), nullable=True),
    )
    op.create_index("idx_alerts_opened_at", "alerts", ["opened_at"])


def downgrade() -> None:
    """Drop the alerts table if it is there."""
    if "alerts" not in sa.inspect(op.get_bind()).get_table_names():
        return
    op.drop_index("idx_alerts_opened_at", table_name="alerts")
    op.drop_table("alerts")
