# pylint: disable=invalid-name
"""Move event clips to /event_clips.

Revision ID: 7b1f82f2ec39
Revises: 620b4d1e5736
Create Date: 2025-02-06 07:11:12.890722

"""

from __future__ import annotations

import os
import shutil

import sqlalchemy as sa
from alembic import op

from tns.helpers import create_directory

# revision identifiers, used by Alembic.
revision: str | None = "7b1f82f2ec39"
down_revision: str | None = "620b4d1e5736"
branch_labels: str | None = None
depends_on: str | None = None

# The tables as they are at this revision. The ORM models gain columns in later
# revisions, which would be referenced before they exist.
files_table = sa.table(
    "files",
    sa.column("id", sa.Integer),
    sa.column("category", sa.String),
    sa.column("subcategory", sa.String),
    sa.column("path", sa.String),
    sa.column("directory", sa.String),
)
recordings_table = sa.table("recordings", sa.column("clip_path", sa.String))


def move_clip_to_new_folder(
    connection: sa.Connection,
    old_subcategory: str,
    new_subcategory: str,
    file_record: sa.Row,
) -> None:
    """Move a clip to the new folder."""
    new_path = file_record.path.replace(old_subcategory, new_subcategory)
    new_dir = os.path.dirname(new_path)
    create_directory(new_dir)
    shutil.move(file_record.path, new_path)

    connection.execute(
        sa.update(files_table)
        .where(files_table.c.id == file_record.id)
        .values(path=new_path)
        .values(directory=new_dir)
        .values(subcategory=new_subcategory)
    )
    connection.execute(
        sa.update(recordings_table)
        .where(recordings_table.c.clip_path == file_record.path)
        .values(clip_path=new_path)
    )


def process_clip(old_subcategory: str, new_subcategory: str) -> None:
    """Move clips from old_subcategory to new_subcategory."""
    connection = op.get_bind()
    files = connection.execute(
        sa.select(files_table.c.id, files_table.c.path)
        .where(files_table.c.category == "recorder")
        .where(files_table.c.subcategory == old_subcategory)
    )
    for file in files:
        if file.path.startswith(f"/{old_subcategory}") and not os.path.exists(
            f"/{new_subcategory}"
        ):
            raise ValueError(
                f"The /{new_subcategory} folder does not exist. "
                "Please mount it to the container."
            )

        try:
            move_clip_to_new_folder(
                connection,
                old_subcategory,
                new_subcategory,
                file,
            )
        except Exception as e:  # pylint: disable=broad-except # noqa: BLE001
            print(  # noqa: T201
                f"Failed to move {file.path} to {new_subcategory}. Error: {e}",
            )
            print("Skipping this file, database will not be updated.")  # noqa: T201


def upgrade() -> None:
    """Run the upgrade migrations."""
    process_clip("recordings", "event_clips")


def downgrade() -> None:
    """Run the downgrade migrations."""
    process_clip("event_clips", "recordings")
