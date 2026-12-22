# pylint: disable=invalid-name
"""Widen files.size to BIGINT.

The model was changed to BigInteger without a migration, so databases created
before that change kept a 32-bit column that cannot hold a file of 2 GiB or more.
Databases created from the models already have BIGINT, for which this is a no-op.

Revision ID: 5e3769490133
Revises: a1b2c3d4e5f6
Create Date: 2026-12-22 00:00:00.000000

"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str | None = "5e3769490133"
down_revision: str | None = "a1b2c3d4e5f6"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """Run the upgrade migrations."""
    op.alter_column(
        "files",
        "size",
        existing_type=sa.Integer(),
        type_=sa.BigInteger(),
        existing_nullable=False,
    )


def downgrade() -> None:
    """Run the downgrade migrations.

    Fails if a stored file is 2 GiB or larger, rather than truncating its size.
    """
    op.alter_column(
        "files",
        "size",
        existing_type=sa.BigInteger(),
        type_=sa.Integer(),
        existing_nullable=False,
    )
