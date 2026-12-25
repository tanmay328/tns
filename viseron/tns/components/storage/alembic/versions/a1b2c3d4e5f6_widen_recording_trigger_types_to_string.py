# pylint: disable=invalid-name
"""Widen recording trigger types to VARCHAR(64) string.

Replaces the closed ``triggertypes`` enum storage on recordings with a plain
``VARCHAR(64)`` so custom/plugin event types need no future migration. Existing
uppercase enum labels are normalized to lowercase via ``LOWER(col::text)``. The
``triggertypes`` DB enum type is left intact so downgrade remains possible.

Revision ID: a1b2c3d4e5f6
Revises: f3b8d5c2a1e4
Create Date: 2026-12-22 00:00:00.000000

"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str | None = "a1b2c3d4e5f6"
down_revision: str | None = "f3b8d5c2a1e4"
branch_labels: str | None = None
depends_on: str | None = None

_TRIGGER_COLUMNS = ("trigger_type", "initial_trigger_type")
_INDEX_NAME = "idx_recordings_trigger_type"


def upgrade() -> None:
    """Convert trigger_type / initial_trigger_type to lowercase VARCHAR(64)."""
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_columns = {col["name"]: col for col in inspector.get_columns("recordings")}
    dialect = bind.dialect.name

    if dialect == "postgresql":
        for col_name in _TRIGGER_COLUMNS:
            if col_name not in existing_columns:
                continue
            # Idempotent: VARCHAR -> VARCHAR with LOWER() is a safe no-op on reruns,
            # and enum -> VARCHAR normalizes legacy uppercase labels in one pass.
            op.execute(
                sa.text(
                    f"ALTER TABLE recordings "
                    f"ALTER COLUMN {col_name} TYPE VARCHAR(64) "
                    f"USING LOWER({col_name}::text)"
                )
            )
    else:
        with op.batch_alter_table("recordings") as batch_op:
            for col_name in _TRIGGER_COLUMNS:
                if col_name in existing_columns:
                    batch_op.alter_column(
                        col_name,
                        type_=sa.String(length=64),
                        existing_nullable=True,
                    )

    existing_indexes = {ix["name"] for ix in inspector.get_indexes("recordings")}
    if _INDEX_NAME not in existing_indexes:
        op.create_index(_INDEX_NAME, "recordings", ["trigger_type"])


def downgrade() -> None:
    """Best-effort revert to the triggertypes enum (built-in values only)."""
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_columns = {col["name"] for col in inspector.get_columns("recordings")}
    dialect = bind.dialect.name

    existing_indexes = {ix["name"] for ix in inspector.get_indexes("recordings")}
    if _INDEX_NAME in existing_indexes:
        op.drop_index(_INDEX_NAME, table_name="recordings")

    if dialect == "postgresql":
        for col_name in _TRIGGER_COLUMNS:
            if col_name not in existing_columns:
                continue
            op.execute(
                sa.text(
                    f"ALTER TABLE recordings "
                    f"ALTER COLUMN {col_name} TYPE triggertypes "
                    f"USING UPPER({col_name})::triggertypes"
                )
            )
