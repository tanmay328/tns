"""Locked video: the only place that says what must not be deleted.

A lock covers a period of one camera. Everything that TNS deletes by itself or for a
user asks here first. If the locks can't be read, that raises, so nothing is deleted.
"""

from __future__ import annotations

import datetime
import os
import re
from collections.abc import Collection
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Final

from sqlalchemy import and_, case, func, or_, select

from tns.components.storage.const import (
    TIER_CATEGORY_RECORDER,
    TIER_CATEGORY_SNAPSHOTS,
    TIER_SUBCATEGORY_SEGMENTS,
)
from tns.components.storage.models import Files, RecordingLocks, Recordings
from tns.const import CAMERA_SEGMENT_DURATION
from tns.helpers import utcnow

if TYPE_CHECKING:
    from sqlalchemy import ColumnElement
    from sqlalchemy.orm import Session

# A snapshot belongs to an event that begins or ends a moment earlier or later
_SNAPSHOT_MARGIN: Final = datetime.timedelta(seconds=5)
# An hour is joined, and a clip is cut, some time after the video was recorded
_WRITTEN_LATER: Final = datetime.timedelta(hours=2)


class LockedError(Exception):
    """Raised when something locked should be deleted."""


def lock_is_active() -> ColumnElement[bool]:
    """Return the condition for locks that did not run out."""
    return or_(
        RecordingLocks.expires_at.is_(None), RecordingLocks.expires_at > utcnow()
    )


def period_is_locked(camera: Any, start: Any, end: Any) -> ColumnElement[bool]:
    """Return the condition for rows with these columns that a lock touches."""
    return (
        select(RecordingLocks.id)
        .where(
            RecordingLocks.camera_identifier == camera,
            RecordingLocks.start_time <= end,
            RecordingLocks.end_time >= start,
            lock_is_active(),
        )
        .correlate_except(RecordingLocks)
        .exists()
    )


def recording_is_locked() -> ColumnElement[bool]:
    """Return the condition for events that are locked."""
    return period_is_locked(
        Recordings.camera_identifier,
        Recordings.start_time,
        func.coalesce(Recordings.end_time, utcnow()),
    )


def _seconds(column: Any) -> Any:
    return func.make_interval(0, 0, 0, 0, 0, 0, column)


def file_end() -> Any:
    """Return the moment up to which a file reaches."""
    return Files.orig_ctime + _seconds(
        case((Files.duration > 0, Files.duration), else_=float(CAMERA_SEGMENT_DURATION))
    )


def file_is_locked() -> ColumnElement[bool]:
    """Return the condition for files that are locked. It is never NULL."""
    # Clips and thumbnails are written after their event, so their own time says little
    of_events = [
        Files.path.in_(select(path).where(path.is_not(None), recording_is_locked()))
        for path in (Recordings.clip_path, Recordings.thumbnail_path)
    ]
    return or_(
        and_(
            Files.category == TIER_CATEGORY_RECORDER,
            Files.subcategory == TIER_SUBCATEGORY_SEGMENTS,
            period_is_locked(Files.camera_identifier, Files.orig_ctime, file_end()),
        ),
        and_(
            Files.category == TIER_CATEGORY_SNAPSHOTS,
            period_is_locked(
                Files.camera_identifier,
                Files.orig_ctime - _SNAPSHOT_MARGIN,
                Files.orig_ctime + _SNAPSHOT_MARGIN,
            ),
        ),
        *of_events,
    )


def _normalized(path: str) -> str:
    return os.path.normcase(os.path.normpath(path))


@dataclass
class LockedFiles:
    """Says for files on disk if they are locked, also when no row names them."""

    paths: set[str] = field(default_factory=set)
    periods: dict[str, list[tuple[float, float]]] = field(default_factory=dict)

    @classmethod
    def read(cls, session: Session) -> LockedFiles:
        """Read what is locked now."""
        locked = cls()
        for camera, start, end in session.execute(
            select(
                RecordingLocks.camera_identifier,
                RecordingLocks.start_time,
                RecordingLocks.end_time,
            ).where(lock_is_active())
        ):
            locked.periods.setdefault(camera, []).append(
                (start.timestamp(), end.timestamp())
            )
        if not locked.periods:
            return locked
        for stmt in (
            select(Files.path).where(file_is_locked()),
            select(Recordings.clip_path).where(recording_is_locked()),
            select(Recordings.thumbnail_path).where(recording_is_locked()),
        ):
            paths = session.scalars(stmt)
            locked.paths |= {_normalized(path) for path in paths if path}
        return locked

    def __contains__(self, path: str) -> bool:
        """Return if a file must stay. When that is not clear, it must."""
        if not self.periods:
            return False
        if _normalized(path) in self.paths:
            return True
        folders = re.split(r"[\\/]", os.path.dirname(path))
        periods = [
            period
            for camera, found in self.periods.items()
            if camera in folders
            for period in found
        ]
        if not periods:
            return False
        try:
            written = os.path.getmtime(path)
        except FileNotFoundError:
            return False
        except OSError:
            return True
        later = _WRITTEN_LATER.total_seconds()
        return any(start <= written <= end + later for start, end in periods)


def is_path_locked(session: Session, path: str) -> bool:
    """Return if one file is locked."""
    any_lock = select(RecordingLocks.id).where(lock_is_active()).limit(1)
    if session.scalar(any_lock) is None:
        return False
    known = session.execute(
        select(file_is_locked()).select_from(Files).where(Files.path == path)
    ).first()
    if known is not None:
        return bool(known[0])
    return path in LockedFiles.read(session)


def active_locks(
    session: Session,
    cameras: Collection[str] | None = None,
    *,
    start: datetime.datetime | None = None,
    end: datetime.datetime | None = None,
) -> list[RecordingLocks]:
    """Return the locks of cameras, or of all, that touch a period."""
    stmt = select(RecordingLocks).where(lock_is_active())
    if cameras is not None:
        stmt = stmt.where(RecordingLocks.camera_identifier.in_(list(cameras)))
    if start is not None:
        stmt = stmt.where(RecordingLocks.end_time >= start)
    if end is not None:
        stmt = stmt.where(RecordingLocks.start_time <= end)
    return list(session.scalars(stmt.order_by(RecordingLocks.start_time.desc())))


def locked_size(
    session: Session,
    lock: RecordingLocks | None = None,
    tier_paths: Collection[str] | None = None,
) -> tuple[int, int]:
    """Return how many recorded files are locked and their bytes, for a lock or for all.

    A file that two locks share only counts once in the total.
    """
    stmt = select(func.count(Files.id), func.coalesce(func.sum(Files.size), 0)).where(
        Files.category == TIER_CATEGORY_RECORDER,
        Files.subcategory == TIER_SUBCATEGORY_SEGMENTS,
    )
    if lock is None:
        stmt = stmt.where(file_is_locked())
    else:
        stmt = stmt.where(
            Files.camera_identifier == lock.camera_identifier,
            Files.orig_ctime <= lock.end_time,
            file_end() >= lock.start_time,
        )
    if tier_paths is not None:
        stmt = stmt.where(Files.tier_path.in_(list(tier_paths)))
    count, size = session.execute(stmt).one()
    return int(count), int(size)


def describe_lock(lock: RecordingLocks) -> str:
    """Return who locked something, and why."""
    who = f" by {lock.locked_by}" if lock.locked_by else ""
    return f"locked{who}: {lock.reason}"
