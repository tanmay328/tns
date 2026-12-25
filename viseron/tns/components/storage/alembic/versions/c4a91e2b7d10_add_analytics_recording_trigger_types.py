# pylint: disable=invalid-name
"""Add analytics recording trigger types.

Revision ID: c4a91e2b7d10
Revises: 7f6d3739fcd6
Create Date: 2026-12-16 12:56:00.000000

"""

from __future__ import annotations

from alembic import op

# revision identifiers, used by Alembic.
revision: str | None = "c4a91e2b7d10"
down_revision: str | None = "3de25eba5ef4"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """Add trespass / people_counter / license_plate trigger enum values."""
    # PostgreSQL: ADD VALUE cannot run inside a transaction block on older versions;
    # Alembic typically autocommits these statements.
    op.execute("ALTER TYPE triggertypes ADD VALUE IF NOT EXISTS 'TRESPASS'")
    op.execute("ALTER TYPE triggertypes ADD VALUE IF NOT EXISTS 'PEOPLE_COUNTER'")
    op.execute("ALTER TYPE triggertypes ADD VALUE IF NOT EXISTS 'LICENSE_PLATE'")


def downgrade() -> None:
    """Enum value removal is not supported on PostgreSQL; no-op."""
    # Leaving values in place is safe; rows using them should be deleted manually
    # before attempting a full enum rebuild.
    return
