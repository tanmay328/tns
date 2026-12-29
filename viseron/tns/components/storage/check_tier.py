"""Tier size/age checker for the storage component."""

from __future__ import annotations

import datetime
import logging
import os
import shutil
import threading
import time
from typing import TYPE_CHECKING, cast

import numpy as np
from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.orm import scoped_session, sessionmaker

from tns.components.storage.const import TIER_SUBCATEGORY_EVENT_CLIPS, get_worker_engine
from tns.components.storage.locks import (
    file_is_locked,
    is_path_locked,
    recording_is_locked,
)
from tns.components.storage.models import Files, Recordings
from tns.const import CAMERA_SEGMENT_DURATION
from tns.domains.camera.const import CHUNKS_DIR_NAME
from tns.domains.camera.schedule import schedule_state_changes
from tns.helpers import utcnow
from tns.helpers.platform import hide_path
from tns.helpers.recording_files import INIT_FILENAMES, is_hourly_file

if TYPE_CHECKING:
    from collections.abc import Callable

    from sqlalchemy import ColumnElement
    from sqlalchemy.orm import Session

    from tns.components.storage.storage_subprocess import (
        DataItem,
        DataItemDeleteFile,
        DataItemMoveFile,
    )

LOGGER = logging.getLogger(__name__)

# Upper bound on the schedule windows the fast-path gate resolves before giving
# up and letting the full check decide.
MAX_SCHEDULE_CHANGES = 100

DELETE_ATTEMPTS = 3
DELETE_PAUSE_SECONDS = 1.0

FILES_DTYPE = np.dtype(
    [
        ("id", np.int64),
        ("size", np.int64),
        ("orig_ctime", np.int64),
        ("path", "U512"),
        ("tier_path", "U512"),
        ("duration", np.float64),
    ]
)


def _get_file_durations(
    data: np.ndarray, segment_length: float = CAMERA_SEGMENT_DURATION
) -> np.ndarray:
    """Return per-file durations in seconds, defaulting missing/zero values."""
    if data.size == 0:
        return np.empty(0, dtype=np.float64)
    if "duration" in (data.dtype.names or ()):
        durations = data["duration"].astype(np.float64)
        return np.where(
            np.isnan(durations) | (durations <= 0),
            float(segment_length),
            durations,
        )
    return np.full(data.shape[0], float(segment_length), dtype=np.float64)


def _get_file_end_timestamps(
    data: np.ndarray, segment_length: float = CAMERA_SEGMENT_DURATION
) -> np.ndarray:
    """Return end-of-footage timestamps for age and schedule eviction checks."""
    if data.size == 0:
        return np.empty(0, dtype=np.float64)
    durations = _get_file_durations(data, segment_length)
    return data["orig_ctime"].astype(np.float64) + np.maximum(
        durations - float(segment_length), 0.0
    )


RECORDINGS_DTYPE = np.dtype(
    [
        ("id", np.int64),
        ("start_time", np.int64),
        ("adjusted_start_time", np.int64),
        ("end_time", np.int64),
        ("created_at", np.int64),
    ]
)

RECORDINGS_FILES_DTYPE = np.dtype(
    [
        ("recording_id", np.int64),
        ("id", np.int64),
        ("size", np.int64),
        ("orig_ctime", np.int64),
        ("path", "U512"),
        ("tier_path", "U512"),
    ]
)


class Worker:
    """Worker process for checking storage tiers in a separate shell."""

    def __init__(
        self,
    ) -> None:
        self._get_session: Callable[[], Session] = scoped_session(
            sessionmaker(bind=get_worker_engine())
        )
        self._last_call: dict[str, float] = {}
        self._check_locks: dict[str, threading.Lock] = {}
        self._checks_in_progress: dict[str, bool] = {}

    @staticmethod
    def _tier_files_filter(item: DataItem) -> tuple[ColumnElement[bool], ...]:
        """Return the filter selecting the files a DataItem covers."""
        return (
            Files.camera_identifier == item.camera_identifier,
            Files.tier_id == item.tier_id,
            Files.category == item.category,
            Files.subcategory.in_(item.subcategories),
            # Locked video stays, and must not push newer recordings out either
            *((~file_is_locked(),) if item.may_delete else ()),
        )

    def _inactive_files_exist(
        self,
        session: Session,
        item: DataItem,
        oldest_ctime: datetime.datetime,
        now: datetime.datetime,
    ) -> bool:
        """Return if the continuous schedule has anything left to evict.

        Files recorded while the schedule was inactive are kept only as event
        pre-roll, so they can go once they are older than the lookback buffer.

        Age alone is not enough to ask about: a tier nearly always holds files
        older than the lookback buffer, which would make the answer yes for
        every camera with a schedule. The inactive windows are worked out first
        instead, and only files falling inside one of them count.
        """
        cutoff = now - datetime.timedelta(
            seconds=item.continuous_lookback_seconds + CAMERA_SEGMENT_DURATION
        )
        if oldest_ctime >= cutoff:
            return False

        changes = schedule_state_changes(
            cast("list[dict[str, str]]", item.continuous_schedule),
            item.continuous_schedule_timezone or "UTC",
            oldest_ctime,
            cutoff,
            max_changes=MAX_SCHEDULE_CHANGES,
        )
        if len(changes) > MAX_SCHEDULE_CHANGES:
            # Too many windows to express as one query, let the full check decide
            return True

        inactive_windows: list[tuple[datetime.datetime, datetime.datetime]] = []
        for index, (timestamp, active) in enumerate(changes):
            if active:
                continue
            inactive_windows.append(
                (
                    # The first change is the range start, which is oldest_ctime
                    # itself. Use it verbatim to keep sub-second precision.
                    oldest_ctime
                    if index == 0
                    else datetime.datetime.fromtimestamp(
                        timestamp, tz=datetime.timezone.utc
                    ),
                    datetime.datetime.fromtimestamp(
                        changes[index + 1][0], tz=datetime.timezone.utc
                    )
                    if index + 1 < len(changes)
                    else cutoff,
                )
            )

        if not inactive_windows:
            return False

        short_inactive = (
            session.execute(
                select(Files.id)
                .where(
                    *self._tier_files_filter(item),
                    or_(
                        Files.duration.is_(None),
                        Files.duration <= CAMERA_SEGMENT_DURATION,
                    ),
                    or_(
                        *[
                            and_(
                                Files.orig_ctime >= window_start,
                                Files.orig_ctime < window_end,
                            )
                            for window_start, window_end in inactive_windows
                        ]
                    ),
                )
                .limit(1)
            ).first()
            is not None
        )
        if short_inactive:
            return True

        long_rows = session.execute(
            select(Files.orig_ctime, Files.duration).where(
                *self._tier_files_filter(item),
                Files.duration > CAMERA_SEGMENT_DURATION,
                Files.orig_ctime < cutoff,
            )
        ).all()
        for orig_ctime, duration in long_rows:
            file_start = (
                orig_ctime.replace(tzinfo=datetime.timezone.utc)
                if orig_ctime.tzinfo is None
                else orig_ctime.astimezone(datetime.timezone.utc)
            )
            file_end = file_start + datetime.timedelta(
                seconds=max(float(duration) - CAMERA_SEGMENT_DURATION, 0.0)
            )
            for window_start, window_end in inactive_windows:
                if window_start <= file_start and file_end < window_end:
                    return True
        return False

    def _should_check_tier_files(self, item: DataItem) -> bool:
        """Quick aggregate check if tier actually needs processing.

        For files-only checks, does a SUM(size)/MIN(orig_ctime) query
        to determine if any files exceed limits.
        """
        if not item.files_enabled:
            return False

        with self._get_session() as session:
            result = session.execute(
                select(func.sum(Files.size), func.min(Files.orig_ctime)).where(
                    *self._tier_files_filter(item)
                )
            ).first()

            if result is None or result[0] is None:
                return False

            total_size = result[0]
            oldest_ctime = result[1]
            now = utcnow()

            if 0 < item.max_bytes <= total_size:
                return True
            if (
                item.max_age.total_seconds() > 0
                and total_size >= item.min_bytes
                and oldest_ctime < now - item.max_age
            ):
                return True
            if (  # noqa: SIM103
                item.continuous_schedule is not None
                and self._inactive_files_exist(session, item, oldest_ctime, now)
            ):
                return True

            return False

    def _check_tier(self, item: DataItem) -> None:
        files = np.empty(0, dtype=FILES_DTYPE)
        if item.cmd == "check_tier" and item.files_enabled:
            LOGGER.debug(
                "Received check_tier command for files "
                "for %s tier %s category %s subcategory %s",
                item.camera_identifier,
                item.tier_id,
                item.category,
                item.subcategories[0],
            )
            files = self.check_tier_files(item)

        recordings = np.empty(0, dtype=RECORDINGS_DTYPE)
        if item.cmd == "check_tier" and item.events_enabled:
            LOGGER.debug(
                "Received check_tier command for recordings "
                "for %s tier %s category %s subcategory %s",
                item.camera_identifier,
                item.tier_id,
                item.category,
                item.subcategories[0],
            )
            recordings = self.check_tier_recordings(item)

        if item.events_enabled and not item.files_enabled:
            item.data = recordings
        elif item.files_enabled and not item.events_enabled:
            item.data = files
        elif item.events_enabled and item.files_enabled:
            LOGGER.debug(
                "Finding overlapping files and recordings "
                "for %s tier %s category %s subcategory %s",
                item.camera_identifier,
                item.tier_id,
                item.category,
                item.subcategories[0],
            )
            # Find overlapping IDs
            if files.size > 0 and recordings.size > 0:
                overlapping_ids = np.intersect1d(files["id"], recordings["id"])
                if overlapping_ids.size > 0:
                    # Return full recordings array for overlapping IDs
                    item.data = recordings[np.isin(recordings["id"], overlapping_ids)]
                else:
                    item.data = np.empty(0, dtype=recordings.dtype)
            else:
                item.data = np.empty(
                    0,
                    dtype=recordings.dtype if recordings.size > 0 else files.dtype,
                )
        else:
            item.data = np.empty(0, dtype=FILES_DTYPE)

        LOGGER.debug(
            "Found %d files to move for %s tier %s category %s subcategory %s",
            len(item.data) if item.data is not None else 0,
            item.camera_identifier,
            item.tier_id,
            item.category,
            item.subcategories[0],
        )

    def check_tier(self, item: DataItem) -> None:
        """Handle input commands in the child process.

        Calls are throttled based on the throttle_period defined in the tier.
        """
        if item.camera_identifier not in self._check_locks:
            self._check_locks[item.camera_identifier] = threading.Lock()
        if item.throttle_key not in self._last_call:
            self._last_call[item.throttle_key] = 0
        if item.camera_identifier not in self._checks_in_progress:
            self._checks_in_progress[item.camera_identifier] = False

        with self._check_locks[item.camera_identifier]:
            if self._checks_in_progress[item.camera_identifier]:
                return
            now = utcnow().timestamp()
            throttle_period = item.throttle_period.total_seconds()
            last_call = self._last_call[item.throttle_key]
            if throttle_period > 0 and (now - last_call) < throttle_period:
                item.data = None
                return
            self._checks_in_progress[item.camera_identifier] = True

        try:
            self._check_tier(item)
        finally:
            LOGGER.debug(
                "Execution took %.2f seconds for %s tier %s category %s subcategory %s",
                utcnow().timestamp() - now,
                item.camera_identifier,
                item.tier_id,
                item.category,
                item.subcategories[0],
            )
            with self._check_locks[item.camera_identifier]:
                self._last_call[item.throttle_key] = utcnow().timestamp()
                self._checks_in_progress[item.camera_identifier] = False

    def move_file(self, item: DataItemMoveFile) -> None:
        """Move file from source to destination."""
        move_file(
            self._get_session,
            item.src,
            item.dst,
            LOGGER,
        )

    def delete_file(self, item: DataItemDeleteFile) -> None:
        """Delete file."""
        delete_file(
            self._get_session,
            item.src,
            LOGGER,
        )

    def work_input(self, item: DataItem | DataItemMoveFile | DataItemDeleteFile):
        """Perform work on input item from child process."""
        try:
            if item.cmd == "check_tier":
                self.check_tier(item)
            if item.cmd == "move_file":
                self.move_file(item)
            if item.cmd == "delete_file":
                self.delete_file(item)
        except Exception as e:  # pylint: disable=broad-except
            LOGGER.error(
                "Error processing command: %s, error: %s",
                item,
                e,
            )
            item.error = str(e)

    def load_tier(self, item: DataItem):
        """Load the tier data for the camera."""
        data = load_tier(
            self._get_session,
            item.category,
            item.subcategories,
            item.tier_id,
            item.camera_identifier,
            without_locked=item.may_delete,
        )
        LOGGER.debug(
            "Loaded %d files into numpy array",
            len(data),
        )
        return data

    def load_recordings(self, item: DataItem):
        """Load the recordings data for the camera."""
        data = load_recordings(
            self._get_session,
            item.camera_identifier,
            without_locked=item.may_delete,
        )
        LOGGER.debug(
            "Loaded %d recordings into numpy array",
            len(data),
        )
        return data

    def check_tier_files(self, item: DataItem):
        """Check the tier using the loaded numpy array."""
        if not self._should_check_tier_files(item):
            LOGGER.debug(
                "Fast-path: skipping tier check for %s tier %s "
                "category %s subcategory %s (nothing to move)",
                item.camera_identifier,
                item.tier_id,
                item.category,
                item.subcategories[0],
            )
            return np.empty(0, dtype=FILES_DTYPE)

        data = self.load_tier(item)
        now = utcnow()

        # If min_age is not set, we want to ignore recent files.
        # This is to avoid moving files that are still being written to
        if item.min_age:
            min_age_timestamp = (now - item.min_age).timestamp()
        else:
            min_age_timestamp = (
                now - datetime.timedelta(seconds=CAMERA_SEGMENT_DURATION * 2)
            ).timestamp()

        if item.max_age:
            max_age_timestamp = (now - item.max_age).timestamp()
        else:
            max_age_timestamp = 0

        # We want to ignore files that are less than 5 times the
        # segment duration old. This is to improve HLS streaming
        file_min_age = (
            now - datetime.timedelta(seconds=CAMERA_SEGMENT_DURATION * 5)
        ).timestamp()

        LOGGER.debug(
            "Files to move parameters: "
            "camera_identifier(%s), tier_id(%s), category(%s), subcategories(%s), "
            "max_bytes(%s), min_age_timestamp(%s), min_bytes(%s), "
            "max_age_timestamp(%s)",
            item.camera_identifier,
            item.tier_id,
            item.category,
            item.subcategories,
            item.max_bytes,
            min_age_timestamp,
            item.min_bytes,
            max_age_timestamp,
        )

        return get_continuous_files_to_move(
            data=data,
            max_bytes=item.max_bytes,
            min_age_timestamp=min_age_timestamp,
            min_bytes=item.min_bytes,
            max_age_timestamp=max_age_timestamp,
            file_min_age_timestamp=file_min_age,
            drain=item.drain,
            now=now,
            schedule_entries=item.continuous_schedule,
            timezone=item.continuous_schedule_timezone,
            lookback_seconds=item.continuous_lookback_seconds,
        )

    def check_tier_recordings(
        self,
        item: DataItem,
        now: datetime.datetime | None = None,
    ):
        """Check the recordings tier using the loaded numpy array."""
        if (
            item.events_max_bytes is None
            or item.events_min_bytes is None
            or item.events_min_age is None
            or item.events_max_age is None
        ):
            raise ValueError(
                "events_max_bytes, events_min_bytes, events_min_age, and events_max_age"
                " must be set for check_tier_recordings"
            )

        if now is None:
            now = utcnow()

        files_data = self.load_tier(item)
        recordings_data = self.load_recordings(item)
        now = utcnow()

        # If min_age is not set, we want to ignore files that are less than 5 secs old
        # This is to avoid moving files that are still being written to
        if item.events_min_age:
            min_age_timestamp = (now - item.events_min_age).timestamp()
        else:
            min_age_timestamp = (
                now - datetime.timedelta(seconds=CAMERA_SEGMENT_DURATION * 2)
            ).timestamp()

        if item.events_max_age:
            max_age_timestamp = (now - item.events_max_age).timestamp()
        else:
            max_age_timestamp = 0

        # We want to ignore files that are less than 5 times the
        # segment duration old. This is to improve HLS streaming
        file_min_age = (
            now - datetime.timedelta(seconds=CAMERA_SEGMENT_DURATION * 5)
        ).timestamp()

        LOGGER.debug(
            "Recordings to move parameters: "
            "camera_identifier(%s), tier_id(%s), category(%s), subcategories(%s), "
            "events_max_bytes(%s), min_age_timestamp(%s), events_min_bytes(%s), "
            "max_age_timestamp(%s), file_min_age(%s)",
            item.camera_identifier,
            item.tier_id,
            item.category,
            item.subcategories,
            item.events_max_bytes,
            min_age_timestamp,
            item.events_min_bytes,
            max_age_timestamp,
            file_min_age,
        )
        rows_to_move = get_recordings_to_move(
            recordings_data,
            files_data,
            CAMERA_SEGMENT_DURATION,
            item.events_max_bytes,
            min_age_timestamp,
            item.events_min_bytes,
            max_age_timestamp,
            file_min_age,
            drain=item.drain,
        )

        return rows_to_move


def load_tier(
    get_session: Callable[..., Session],
    category: str,
    subcategories: list[str],
    tier_id: int,
    camera_identifier: str,
    *,
    without_locked: bool = False,
):
    """Load the tier files data for the camera."""
    with get_session() as session:
        stmt = select(
            Files.id,
            Files.size,
            Files.orig_ctime,
            Files.path,
            Files.tier_path,
            Files.duration,
        ).where(
            Files.camera_identifier == camera_identifier,
            Files.tier_id == tier_id,
            Files.category == category,
            Files.subcategory.in_(subcategories),
        )
        if without_locked:
            stmt = stmt.where(~file_is_locked())
        result = session.execute(stmt).yield_per(1000)
        data = [
            (
                row.id,
                row.size,
                int(row.orig_ctime.timestamp()),
                row.path,
                row.tier_path,
                (
                    float(row.duration)
                    if row.duration is not None and row.duration > 0
                    else float(CAMERA_SEGMENT_DURATION)
                ),
            )
            for row in result
        ]
        return np.array(
            data,
            dtype=FILES_DTYPE,
        )


def load_recordings(
    get_session: Callable[..., Session],
    camera_identifier: str,
    *,
    without_locked: bool = False,
):
    """Load the tier recordings data for the camera."""
    with get_session() as session:
        stmt = select(
            Recordings.id,
            Recordings.start_time,
            Recordings.end_time,
            Recordings.adjusted_start_time,
            Recordings.created_at,
        ).where(
            Recordings.camera_identifier == camera_identifier,
        )
        if without_locked:
            stmt = stmt.where(~recording_is_locked())
        result = session.execute(stmt).yield_per(1000)
        data = [
            (
                row.id,
                int(row.start_time.timestamp()),
                int(row.adjusted_start_time.timestamp()),
                int(row.end_time.timestamp() if row.end_time else utcnow().timestamp()),
                int(row.created_at.timestamp()),
            )
            for row in result
        ]

    return np.array(
        data,
        dtype=RECORDINGS_DTYPE,
    )


def get_files_to_move(
    data: np.ndarray,
    max_bytes: int,
    min_age_timestamp: float,
    min_bytes: int,
    max_age_timestamp: float,
    file_min_age_timestamp: float,
    drain: bool,
):
    """Get id of files to move.

    The processing is done in the following steps:
    1. First the array is sorted by the timestamp.
    2. np.cumsum is used to calculate the cumulative sum of the sizes.
    3. Any rows where the cumulative size exceeds the tier size are marked
        for moving to the next tier.
    4. file_min_age_timestamp is applied as a hard floor on the selected files,
        the same way get_recordings_to_move does it. min_age_timestamp only
        gates the bytes branch, so this is what keeps files that are still
        being written to from being moved by the age branch. Like
        get_recordings_to_move, drain bypasses it.
    """
    # Sort by timestamp
    sorted_indices = np.argsort(data["orig_ctime"])
    data = data[sorted_indices][::-1]

    # Calculate cumulative size
    cumulative_size = np.cumsum(data["size"])
    file_ends = _get_file_end_timestamps(data)

    # Find indices where cumulative size exceeds the tier size
    bytes_indices_to_move = np.empty(0, dtype=np.int64)
    if max_bytes > 0:
        bytes_indices_to_move = np.where(
            (cumulative_size >= max_bytes) & (file_ends <= min_age_timestamp)
        )[0]

    age_indices_to_move = np.empty(0, dtype=np.int64)
    if max_age_timestamp > 0:
        age_indices_to_move = np.where(
            (file_ends < max_age_timestamp) & (cumulative_size >= min_bytes)
        )[0]

    rows_to_move = np.empty(0, dtype=data.dtype)
    if drain and (bytes_indices_to_move.size > 0 or age_indices_to_move.size > 0):
        # If drain is set, move all files
        rows_to_move = data
    else:
        # Combine the indices to move based on size and age
        indices_to_move = np.unique(
            np.concatenate((bytes_indices_to_move, age_indices_to_move))
        )

        if indices_to_move.size > 0:
            rows_to_move = data[indices_to_move]

        rows_to_move = rows_to_move[
            _get_file_end_timestamps(rows_to_move) <= file_min_age_timestamp
        ]

    stripped_rows = rows_to_move[["id", "path", "tier_path"]]
    return stripped_rows[::-1]


def get_continuous_files_to_move(
    *,
    data: np.ndarray,
    max_bytes: int,
    min_age_timestamp: float,
    min_bytes: int,
    max_age_timestamp: float,
    file_min_age_timestamp: float,
    drain: bool,
    now: datetime.datetime,
    schedule_entries: list[dict[str, str]] | None,
    timezone: str | None,
    lookback_seconds: int,
) -> np.ndarray:
    """Get id of continuous files to move, aware of an optional recording schedule.

    Without a schedule this is identical to get_files_to_move. With a schedule,
    each file's own orig_ctime decides whether continuous recording was active
    when it was written:
    - Files written while active keep the full configured retention
      (max_bytes/max_age/etc), exactly as if there were no schedule.
    - Files written while inactive are capped to the lookback buffer, so they
      age out once no longer needed as event pre-roll instead of accumulating
      for the full retention window.
    """
    if schedule_entries is None or data.size == 0:
        return get_files_to_move(
            data=data,
            max_bytes=max_bytes,
            min_age_timestamp=min_age_timestamp,
            min_bytes=min_bytes,
            max_age_timestamp=max_age_timestamp,
            file_min_age_timestamp=file_min_age_timestamp,
            drain=drain,
        )

    # Evaluating the schedule per file parses two cron expressions per entry,
    # which does not scale to the thousands of rows a tier holds. The state only
    # flips where a cron fires, so the range the files span is resolved once and
    # each file is bisected into it.
    ctimes = data["orig_ctime"]
    file_ends = _get_file_end_timestamps(data)
    changes = schedule_state_changes(
        schedule_entries,
        cast("str", timezone),
        datetime.datetime.fromtimestamp(int(ctimes.min()), tz=datetime.timezone.utc),
        datetime.datetime.fromtimestamp(
            int(max(float(file_ends.max()), float(ctimes.max()))),
            tz=datetime.timezone.utc,
        ),
    )
    boundaries = np.array([timestamp for timestamp, _ in changes], dtype=np.float64)
    states = np.array([active for _, active in changes], dtype=bool)
    start_indices = np.searchsorted(boundaries, ctimes, side="right") - 1
    active_at_start = states[start_indices]
    has_next_boundary = (start_indices + 1) < boundaries.size
    next_boundary_idx = np.minimum(start_indices + 1, boundaries.size - 1)
    turns_active_before_end = has_next_boundary & (
        boundaries[next_boundary_idx] <= file_ends
    )
    active_mask = active_at_start | turns_active_before_end

    active_rows = get_files_to_move(
        data=data[active_mask],
        max_bytes=max_bytes,
        min_age_timestamp=min_age_timestamp,
        min_bytes=min_bytes,
        max_age_timestamp=max_age_timestamp,
        file_min_age_timestamp=file_min_age_timestamp,
        drain=drain,
    )

    inactive_max_age_timestamp = (
        now - datetime.timedelta(seconds=lookback_seconds + CAMERA_SEGMENT_DURATION)
    ).timestamp()
    inactive_rows = get_files_to_move(
        data=data[~active_mask],
        max_bytes=0,
        min_age_timestamp=0,
        min_bytes=0,
        max_age_timestamp=inactive_max_age_timestamp,
        file_min_age_timestamp=file_min_age_timestamp,
        drain=False,
    )

    return np.concatenate((active_rows, inactive_rows))


def get_recordings_to_move(
    recordings_data: np.ndarray,
    files_data: np.ndarray,
    segment_length: int,
    max_bytes: int,
    min_age_timestamp: float,
    min_bytes: int,
    max_age_timestamp: float,
    file_min_age_timestamp: float,
    drain: bool,
):
    """Get files to move based on recording grouping."""
    # Sort recordings by adjusted start time (descending)
    sorted_indices_recordings = np.argsort(recordings_data["adjusted_start_time"])[::-1]
    recordings_data = recordings_data[sorted_indices_recordings]

    # Sort files_data by orig_ctime (ascending) for efficient searching
    files_data.sort(order="orig_ctime")

    recordings_size = np.zeros(len(recordings_data), dtype=np.int64)
    associated_files_data_list = []

    if files_data.size > 0:
        file_starts = files_data["orig_ctime"].astype(np.float64)
        file_durations = _get_file_durations(files_data, segment_length)
        file_overlap_ends = np.where(
            file_durations > float(segment_length),
            file_starts + file_durations,
            file_starts,
        )
        file_age_ends = _get_file_end_timestamps(files_data, segment_length)
        file_age_end_map = {
            int(fid): float(fend)
            for fid, fend in zip(files_data["id"], file_age_ends, strict=True)
        }
        compact_file_ids = {
            int(file_row["id"])
            for file_row, dur in zip(files_data, file_durations, strict=True)
            if float(dur) > float(segment_length)
            or is_hourly_file(os.path.basename(str(file_row["path"])))
        }
    else:
        file_starts = np.empty(0, dtype=np.float64)
        file_overlap_ends = np.empty(0, dtype=np.float64)
        file_age_end_map = {}
        compact_file_ids = set()

    for i, recording in enumerate(recordings_data):
        if files_data.size > 0:
            start_time_search = recording["adjusted_start_time"]
            end_time_search = recording["end_time"] + segment_length
            end_idx = int(np.searchsorted(file_starts, end_time_search, side="right"))
            if end_idx > 0:
                overlap_mask = file_overlap_ends[:end_idx] >= start_time_search
                relevant_files_for_recording = files_data[:end_idx][overlap_mask]
            else:
                relevant_files_for_recording = np.empty(0, dtype=files_data.dtype)
        else:
            relevant_files_for_recording = np.empty(0, dtype=files_data.dtype)

        current_recording_total_size = 0
        if relevant_files_for_recording.size > 0:
            for file_row in relevant_files_for_recording:
                associated_files_data_list.append(
                    (
                        recording["id"],
                        file_row["id"],
                        file_row["size"],
                        file_row["orig_ctime"],
                        file_row["path"],
                        file_row["tier_path"],
                    )
                )
                current_recording_total_size += file_row["size"]
        recordings_size[i] = current_recording_total_size

    associated_file_ids_set = {tup[1] for tup in associated_files_data_list}

    other_files_data_list = []
    if files_data.size > 0:
        for file_row in files_data:
            if file_row["id"] not in associated_file_ids_set:
                other_files_data_list.append(
                    (
                        -1,  # recording_id for unassociated files
                        file_row["id"],
                        file_row["size"],
                        file_row["orig_ctime"],
                        file_row["path"],
                        file_row["tier_path"],
                    )
                )

    combined_files_list = associated_files_data_list + other_files_data_list

    if not combined_files_list:
        return np.empty(0, dtype=RECORDINGS_FILES_DTYPE)

    recordings_files = np.array(combined_files_list, dtype=RECORDINGS_FILES_DTYPE)

    # Sort by id, then orig_ctime to ensure consistent unique selection if needed
    # Although file IDs should be unique.
    recordings_files.sort(order=["id", "orig_ctime"])

    recording_cumulative_sizes = np.cumsum(recordings_size)

    bytes_indices_to_move_recordings = np.empty(0, dtype=np.int64)
    if max_bytes > 0:
        bytes_indices_to_move_recordings = np.where(
            (recording_cumulative_sizes >= max_bytes)
            & (recordings_data["created_at"] <= min_age_timestamp)
        )[0]

    age_indices_to_move_recordings = np.empty(0, dtype=np.int64)
    if max_age_timestamp > 0:
        age_indices_to_move_recordings = np.where(
            (recordings_data["created_at"] < max_age_timestamp)
            & (recording_cumulative_sizes >= min_bytes)
        )[0]

    files_to_move_np = np.empty(0, dtype=RECORDINGS_FILES_DTYPE)
    if drain and (
        bytes_indices_to_move_recordings.size > 0
        or age_indices_to_move_recordings.size > 0
    ):
        # If drain is set, move all files
        files_to_move_np = recordings_files
    else:
        # Indices of recordings_data that need to be moved
        recording_indices_to_move = np.unique(
            np.concatenate(
                (bytes_indices_to_move_recordings, age_indices_to_move_recordings)
            )
        )

        moved_recording_ids: set[int] = set()
        if recording_indices_to_move.size > 0:
            moved_recording_ids = {
                int(rec_id)
                for rec_id in recordings_data[recording_indices_to_move]["id"].tolist()
            }
        kept_recording_ids = {
            int(rec_id)
            for rec_id in recordings_data["id"].tolist()
            if int(rec_id) not in moved_recording_ids
        }
        protected_file_ids: set[int] = (
            {
                int(r_file["id"])
                for r_file in recordings_files
                if int(r_file["recording_id"]) in kept_recording_ids
                and int(r_file["id"]) in compact_file_ids
            }
            if kept_recording_ids and compact_file_ids
            else set()
        )

        files_to_move_list = []
        for r_file in recordings_files:
            rec_id = int(r_file["recording_id"])
            file_id = int(r_file["id"])
            if file_id in protected_file_ids:
                continue
            if (rec_id in moved_recording_ids or rec_id == -1) and (
                file_age_end_map.get(file_id, float(r_file["orig_ctime"]))
                <= file_min_age_timestamp
            ):
                files_to_move_list.append(r_file)

        if not files_to_move_list:
            return np.empty(0, dtype=RECORDINGS_FILES_DTYPE)

        # Convert list of structured array rows to a new array
        files_to_move_np = np.array(files_to_move_list, dtype=RECORDINGS_FILES_DTYPE)

    # Ensure unique files by ID, taking the first occurrence after sorting
    if files_to_move_np.size > 0:
        _, unique_indices = np.unique(files_to_move_np["id"], return_index=True)
        files_to_move_np = files_to_move_np[unique_indices]
    else:
        return np.empty(0, dtype=RECORDINGS_FILES_DTYPE)

    # Strip to required columns
    stripped_files_to_move = files_to_move_np[
        ["recording_id", "id", "path", "tier_path"]
    ]

    # Keep only segment files (.m4s and .mp4, excluding headers and event clips)
    normalized_paths = np.char.replace(stripped_files_to_move["path"], "\\", "/")
    is_segment_ext = np.char.endswith(normalized_paths, ".m4s") | np.char.endswith(
        normalized_paths, ".mp4"
    )
    is_init_segment = np.zeros(normalized_paths.shape, dtype=bool)
    for init_name in INIT_FILENAMES:
        is_init_segment |= (normalized_paths == init_name) | np.char.endswith(
            normalized_paths, f"/{init_name}"
        )
    is_event_clip = (
        np.char.find(normalized_paths, f"/{TIER_SUBCATEGORY_EVENT_CLIPS}/") >= 0
    )
    stripped_files_to_move = stripped_files_to_move[
        is_segment_ext & ~is_init_segment & ~is_event_clip
    ]
    return stripped_files_to_move


def delete_file(
    get_session: Callable[..., Session],
    path: str,
    logger: logging.Logger,
) -> None:
    """Delete file.

    Missing files are treated as success: the DB row is removed and no error is
    raised. Tier checks can hand us numpy scalar paths (``np.str_``); coerce to
    ``str`` so SQLAlchemy path matching and ``os.remove`` behave consistently.

    This is the last check for locked video. If it fails, nothing is deleted.
    """
    path = str(path)
    logger.debug("Deleting file %s", path)
    with get_session() as session:
        if is_path_locked(session, path):
            logger.debug("Keeping %s, because it is locked", path)
            return
        stmt = delete(Files).where(Files.path == path)
        session.execute(stmt)
        session.commit()

    for attempt in range(1, DELETE_ATTEMPTS + 1):
        try:
            os.remove(path)
        except FileNotFoundError as error:
            # Already gone on disk (manual delete, prior cleanup, or race). DB row
            # was removed above — do not re-raise or storage_subprocess logs ERROR.
            logger.debug("File already missing, DB row cleaned: %s (%s)", path, error)
        except PermissionError as error:
            # Windows does not delete what somebody reads, such as a piece that is
            # being joined to its hour or played
            if attempt < DELETE_ATTEMPTS:
                time.sleep(DELETE_PAUSE_SECONDS)
                continue
            logger.info("%s is in use, the clean-up deletes it later: %s", path, error)
        return


def move_file(
    get_session: Callable[..., Session],
    src: str,
    dst: str,
    logger: logging.Logger,
) -> None:
    """Move file from src to dst.

    To avoid race conditions where a file is referenced at the same time as it is being
    moved, causing a 404 in the browser, we copy the file to the new location and then
    delete the old one.
    """
    logger.debug("Moving file from %s to %s", src, dst)
    try:
        dst_dir = os.path.dirname(dst)
        os.makedirs(dst_dir, exist_ok=True)
        if os.path.basename(dst_dir) == CHUNKS_DIR_NAME:
            hide_path(dst_dir)
        shutil.copy(src, dst)
        os.remove(src)
    except FileNotFoundError as error:
        logger.debug(f"Failed to move file {src} to {dst}: {error}")
        with get_session() as session:
            stmt = delete(Files).where(Files.path == src)
            session.execute(stmt)
            session.commit()
        raise error
    except OSError as error:
        logger.debug(f"Failed to move file {src} to {dst}: {error}")
        with get_session() as session:
            if is_path_locked(session, src):
                raise
            stmt = delete(Files).where(Files.path == src)
            session.execute(stmt)
            session.commit()
        try:
            os.remove(src)
        except FileNotFoundError as _error:
            logger.debug(f"Failed to delete file {src}: {_error}")
        raise error
