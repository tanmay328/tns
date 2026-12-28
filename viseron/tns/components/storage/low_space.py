"""Make space on a drive by deleting the oldest continuous recordings."""

from __future__ import annotations

import datetime
import logging
import os
from typing import TYPE_CHECKING, Any, Final

from sqlalchemy import and_, exists, func, or_, select

from tns.components.storage.const import (
    TIER_CATEGORY_RECORDER,
    TIER_SUBCATEGORY_SEGMENTS,
)
from tns.components.storage.locks import file_end, file_is_locked
from tns.components.storage.models import Files, Recordings
from tns.components.storage.tier_handler import delete_file
from tns.helpers import utcnow
from tns.helpers.recording_files import INIT_FILENAMES

if TYPE_CHECKING:
    from collections.abc import Collection

    from sqlalchemy import ColumnElement
    from sqlalchemy.orm import Session

    from tns.components.storage import Storage

LOGGER = logging.getLogger(__name__)

# What was just recorded is still being joined and watched
KEEP_NEWEST: Final = datetime.timedelta(hours=1)
# A clip begins before its event, and is cut from the pieces a moment later
_EVENT_MARGIN: Final = datetime.timedelta(minutes=1)
_BATCH: Final = 500


def _overlaps_event(
    camera: Any, start: Any, end: Any
) -> tuple[ColumnElement[bool], ...]:
    """Return the conditions for events that are played from a period."""
    return (
        Recordings.camera_identifier == camera,
        Recordings.start_time <= end + _EVENT_MARGIN,
        func.coalesce(Recordings.end_time, utcnow()) >= start - _EVENT_MARGIN,
    )


def _event_without_clip_needs_file() -> ColumnElement[bool]:
    """Return the condition for files that an event without a clip is played from.

    The database answers this for all files at once. Asking for each file took over a
    millisecond, so with many events TNS was busy with nothing else.
    """
    return exists().where(
        *_overlaps_event(Files.camera_identifier, Files.orig_ctime, file_end()),
        func.coalesce(Recordings.clip_path, "") == "",
    )


def _lost_clip_needs_file(session: Session, row: Files) -> bool:
    """Return if the clip of an event is gone, so that it is played from this file."""
    end = row.orig_ctime + datetime.timedelta(seconds=row.duration or 0)
    clips = session.scalars(
        select(Recordings.clip_path).where(
            *_overlaps_event(row.camera_identifier, row.orig_ctime, end)
        )
    )
    return any(not clip or not os.path.isfile(clip) for clip in clips)


def delete_oldest_continuous(
    storage: Storage, tier_paths: Collection[str], needed_bytes: int
) -> int:
    """Delete the oldest continuous recordings and return how many bytes that frees.

    Only files in the database are touched, so nothing that TNS did not record. Event
    clips are never deleted, and neither is locked video, or video that an event without
    a clip needs.
    The files are deleted by the storage worker a moment later.
    """
    if needed_bytes <= 0 or not tier_paths:
        return 0
    freed = count = 0
    after: tuple[datetime.datetime, int] | None = None
    with storage.get_session() as session:
        while freed < needed_bytes:
            stmt = (
                select(Files)
                .where(Files.category == TIER_CATEGORY_RECORDER)
                .where(Files.subcategory == TIER_SUBCATEGORY_SEGMENTS)
                .where(Files.tier_path.in_(list(tier_paths)))
                .where(Files.filename.notin_(INIT_FILENAMES))
                .where(file_end() <= utcnow() - KEEP_NEWEST)
                .where(~file_is_locked())
                .where(~_event_without_clip_needs_file())
                .order_by(Files.orig_ctime, Files.id)
                .limit(_BATCH)
            )
            if after is not None:
                stmt = stmt.where(
                    or_(
                        Files.orig_ctime > after[0],
                        and_(Files.orig_ctime == after[0], Files.id > after[1]),
                    )
                )
            rows = session.scalars(stmt).all()
            if not rows:
                break
            after = rows[-1].orig_ctime, rows[-1].id
            for row in rows:
                if _lost_clip_needs_file(session, row):
                    continue
                delete_file(storage, row.path)
                freed += row.size
                count += 1
                if freed >= needed_bytes:
                    break
    if count:
        LOGGER.warning(
            "Deleted the %d oldest continuous recordings (%.1f GB) to make space",
            count,
            freed / 1024**3,
        )
    return freed
