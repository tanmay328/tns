# pylint: disable=invalid-name
"""Add audit_log table.

Revision ID: a1c5e8d24b70
Revises: b7d4e1f60a92
Create Date: 2026-12-26 04:00:00.000000

"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str | None = "a1c5e8d24b70"
down_revision: str | None = "b7d4e1f60a92"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """Create the table for the activity log if it is missing."""
    if "audit_log" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "audit_log",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("created_at", sa.DateTime(timezone=False), nullable=False),
        sa.Column("user_name", sa.String(), nullable=True),
        sa.Column("user_role", sa.String(length=16), nullable=True),
        sa.Column("address", sa.String(), nullable=True),
        sa.Column("forwarded_for", sa.String(), nullable=True),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("description", sa.String(), nullable=False),
        sa.Column("target", sa.String(), nullable=False),
        sa.Column("cameras", postgresql.JSONB(), nullable=False),
        sa.Column("result", sa.String(length=16), nullable=False),
    )
    op.create_index("idx_audit_log_created_at", "audit_log", ["created_at"])


def downgrade() -> None:
    """Drop the table for the activity log if it is there."""
    if "audit_log" not in sa.inspect(op.get_bind()).get_table_names():
        return
    op.drop_index("idx_audit_log_created_at", table_name="audit_log")
    op.drop_table("audit_log")
