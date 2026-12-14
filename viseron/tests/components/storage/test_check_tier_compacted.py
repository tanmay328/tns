"""Regression tests for interval-aware retention of compacted hourly MP4 files."""

from __future__ import annotations

import datetime
from typing import TYPE_CHECKING, Any
from unittest.mock import patch

import numpy as np
from sqlalchemy import insert

from tns.components.storage.check_tier import (
    FILES_DTYPE,
    RECORDINGS_DTYPE,
    Worker,
    get_continuous_files_to_move,
    get_files_to_move,
    get_recordings_to_move,
    load_tier,
)
from tns.components.storage.models import Files
from tns.components.storage.storage_subprocess import DataItem
from tns.const import CAMERA_SEGMENT_DURATION

if TYPE_CHECKING:
    from collections.abc import Callable

    from sqlalchemy.orm import Session


def _ts(dt_value: datetime.datetime) -> int:
    return int(dt_value.timestamp())


def _compact_file_array(
    *entries: tuple[int, int, datetime.datetime, float, str],
) -> np.ndarray:
    return np.array(
        [
            (id_, size, _ts(orig_ctime), path, "/store", duration)
            for id_, size, orig_ctime, duration, path in entries
        ],
        dtype=FILES_DTYPE,
    )


def _recordings_array(
    *entries: tuple[int, datetime.datetime, datetime.datetime, datetime.datetime],
) -> np.ndarray:
    return np.array(
        [
            (rec_id, _ts(created_at), _ts(adj_start), _ts(end_time), _ts(created_at))
            for rec_id, adj_start, end_time, created_at in entries
        ],
        dtype=RECORDINGS_DTYPE,
    )


def test_compacted_hourly_mp4_with_mid_hour_event_is_associated_and_kept() -> None:
    """Event at 10:45 inside compacted 10:00 (3600s) is not marked unassociated (-1)."""
    hour_start = datetime.datetime(2026, 12, 14, 10, 0, 0, tzinfo=datetime.timezone.utc)
    event_adj_start = hour_start + datetime.timedelta(minutes=44, seconds=45)
    event_end = hour_start + datetime.timedelta(minutes=45, seconds=30)
    event_created = hour_start + datetime.timedelta(minutes=45)
    now = hour_start + datetime.timedelta(hours=3)

    files_data = _compact_file_array(
        (
            101,
            1_500_000_000,
            hour_start,
            3600.0,
            "/store/segments/cam1/2026-12-14_10-00.mp4",
        )
    )
    recordings_data = _recordings_array(
        (1, event_adj_start, event_end, event_created)
    )

    # max_age = 4h -> 10:45 event is still within events_max_age
    to_move = get_recordings_to_move(
        recordings_data=recordings_data,
        files_data=files_data,
        segment_length=CAMERA_SEGMENT_DURATION,
        max_bytes=0,
        min_age_timestamp=now.timestamp(),
        min_bytes=0,
        max_age_timestamp=(now - datetime.timedelta(hours=4)).timestamp(),
        file_min_age_timestamp=now.timestamp(),
        drain=False,
    )
    assert len(to_move) == 0


def test_shared_compacted_hourly_mp4_retained_while_any_overlapping_event_kept() -> (
    None
):
    """Shared 10:00 MP4 is kept if 10:05 expires while 10:55 remains retained."""
    hour_start = datetime.datetime(2026, 12, 14, 10, 0, 0, tzinfo=datetime.timezone.utc)
    files_data = _compact_file_array(
        (
            201,
            2_000_000_000,
            hour_start,
            3600.0,
            "/store/segments/cam1/2026-12-14_10-00.mp4",
        )
    )
    recordings_data = _recordings_array(
        (
            1,
            hour_start + datetime.timedelta(minutes=4, seconds=45),
            hour_start + datetime.timedelta(minutes=5, seconds=15),
            hour_start + datetime.timedelta(minutes=5),
        ),
        (
            2,
            hour_start + datetime.timedelta(minutes=54, seconds=45),
            hour_start + datetime.timedelta(minutes=55, seconds=15),
            hour_start + datetime.timedelta(minutes=55),
        ),
    )

    # At max_age cutoff 10:30: event 1 (10:05) is expired, event 2 (10:55) is kept.
    cutoff_partial = hour_start + datetime.timedelta(minutes=30)
    to_move_partial = get_recordings_to_move(
        recordings_data=recordings_data.copy(),
        files_data=files_data.copy(),
        segment_length=CAMERA_SEGMENT_DURATION,
        max_bytes=0,
        min_age_timestamp=(hour_start + datetime.timedelta(hours=2)).timestamp(),
        min_bytes=0,
        max_age_timestamp=cutoff_partial.timestamp(),
        file_min_age_timestamp=(hour_start + datetime.timedelta(hours=2)).timestamp(),
        drain=False,
    )
    assert len(to_move_partial) == 0

    # Once both 10:05 and 10:55 expire (cutoff 11:10), the shared file can move.
    cutoff_all = hour_start + datetime.timedelta(hours=1, minutes=10)
    to_move_all = get_recordings_to_move(
        recordings_data=recordings_data.copy(),
        files_data=files_data.copy(),
        segment_length=CAMERA_SEGMENT_DURATION,
        max_bytes=0,
        min_age_timestamp=(hour_start + datetime.timedelta(hours=2)).timestamp(),
        min_bytes=0,
        max_age_timestamp=cutoff_all.timestamp(),
        file_min_age_timestamp=(hour_start + datetime.timedelta(hours=2)).timestamp(),
        drain=False,
    )
    assert list(to_move_all["id"]) == [201]


def test_compacted_hourly_mp4_age_uses_footage_end_timestamp() -> None:
    """10:00-11:00 file (3600s) is evaluated by end time (~10:59:55), not 10:00."""
    hour_start = datetime.datetime(2026, 12, 14, 10, 0, 0, tzinfo=datetime.timezone.utc)
    files_data = _compact_file_array(
        (
            301,
            1_000_000,
            hour_start,
            3600.0,
            "/store/segments/cam1/2026-12-14_10-00.mp4",
        )
    )

    # At 11:30 with max_age=1h (cutoff 10:30): footage ended at ~11:00, so keep it.
    now_early = hour_start + datetime.timedelta(hours=1, minutes=30)
    res_early = get_files_to_move(
        data=files_data.copy(),
        max_bytes=0,
        min_age_timestamp=now_early.timestamp(),
        min_bytes=0,
        max_age_timestamp=(now_early - datetime.timedelta(hours=1)).timestamp(),
        file_min_age_timestamp=now_early.timestamp(),
        drain=False,
    )
    assert len(res_early) == 0

    # At 12:05 with max_age=1h (cutoff 11:05): ended at 10:59:55 < 11:05 -> evict.
    now_expired = hour_start + datetime.timedelta(hours=2, minutes=5)
    res_expired = get_files_to_move(
        data=files_data.copy(),
        max_bytes=0,
        min_age_timestamp=now_expired.timestamp(),
        min_bytes=0,
        max_age_timestamp=(now_expired - datetime.timedelta(hours=1)).timestamp(),
        file_min_age_timestamp=now_expired.timestamp(),
        drain=False,
    )
    assert list(res_expired["id"]) == [301]


def test_continuous_schedule_preserves_compacted_hour_overlapping_active_window() -> (
    None
):
    """Schedule active 10:30-11:30 preserves compacted 10:00-11:00 file."""
    hour_start = datetime.datetime(2026, 12, 14, 10, 0, 0, tzinfo=datetime.timezone.utc)
    now = hour_start + datetime.timedelta(hours=2)
    schedule = [{"start": "30 10 * * *", "end": "30 11 * * *"}]
    files_data = _compact_file_array(
        (
            401,
            1_000_000,
            hour_start,
            3600.0,
            "/store/segments/cam1/2026-12-14_10-00.mp4",
        ),
        (
            402,
            1_000_000,
            hour_start - datetime.timedelta(hours=2),
            3600.0,
            "/store/segments/cam1/2026-12-14_08-00.mp4",
        ),
    )

    result = get_continuous_files_to_move(
        data=files_data,
        max_bytes=0,
        min_age_timestamp=now.timestamp(),
        min_bytes=0,
        max_age_timestamp=(now - datetime.timedelta(days=7)).timestamp(),
        file_min_age_timestamp=now.timestamp(),
        drain=False,
        now=now,
        schedule_entries=schedule,
        timezone="UTC",
        lookback_seconds=30,
    )
    # 08:00-09:00 is purely inactive (evicted), 10:00-11:00 overlaps 10:30+ (kept).
    assert list(result["id"]) == [402]


def test_worker_inactive_gate_and_load_tier_duration_db(
    get_db_session: Callable[[], Session],
) -> None:
    """Worker._inactive_files_exist and load_tier honor DB duration for 1h MP4s."""
    hour_start = datetime.datetime(2026, 12, 14, 10, 0, 0, tzinfo=datetime.timezone.utc)
    now = hour_start + datetime.timedelta(hours=2)
    with get_db_session() as session:
        session.execute(
            insert(Files).values(
                tier_id=0,
                tier_path="/store",
                camera_identifier="cam_sched",
                category="recorder",
                subcategory="segments",
                path="/store/segments/cam_sched/2026-12-14_10-00.mp4",
                directory="/store/segments/cam_sched",
                filename="2026-12-14_10-00.mp4",
                size=5000,
                duration=3600.0,
                orig_ctime=hour_start,
            )
        )
        session.execute(
            insert(Files).values(
                tier_id=0,
                tier_path="/store",
                camera_identifier="cam_sched",
                category="recorder",
                subcategory="segments",
                path="/store/segments/cam_sched/null_dur.mp4",
                directory="/store/segments/cam_sched",
                filename="null_dur.mp4",
                size=100,
                duration=None,
                orig_ctime=hour_start + datetime.timedelta(hours=1),
            )
        )
        session.commit()

    loaded = load_tier(
        get_session=get_db_session,
        category="recorder",
        subcategories=["segments"],
        tier_id=0,
        camera_identifier="cam_sched",
    )
    loaded_by_name = {row["path"]: row["duration"] for row in loaded}
    assert loaded_by_name["/store/segments/cam_sched/2026-12-14_10-00.mp4"] == 3600.0
    assert loaded_by_name["/store/segments/cam_sched/null_dur.mp4"] == float(
        CAMERA_SEGMENT_DURATION
    )

    worker = Worker.__new__(Worker)
    worker._get_session = get_db_session
    worker._last_call = {}
    worker._check_locks = {}
    worker._checks_in_progress = {}

    item_kwargs: dict[str, Any] = {
        "cmd": "check_tier",
        "camera_identifier": "cam_sched",
        "tier_id": 0,
        "category": "recorder",
        "subcategories": ["segments"],
        "throttle_period": datetime.timedelta(seconds=0),
        "max_bytes": 0,
        "min_age": datetime.timedelta(seconds=0),
        "max_age": datetime.timedelta(days=7),
        "min_bytes": 0,
        "drain": False,
        "files_enabled": True,
        "events_enabled": False,
        "continuous_schedule": [{"start": "30 10 * * *", "end": "30 11 * * *"}],
        "continuous_schedule_timezone": "UTC",
        "continuous_lookback_seconds": 30,
    }
    item = DataItem(**item_kwargs)
    with patch("tns.components.storage.check_tier.utcnow", return_value=now):
        # 10:00 file spans active 10:30-11:30, and 11:00 file is at active 11:00.
        assert worker._should_check_tier_files(item) is False

    # Legacy 5-field dtype without duration still works safely.
    legacy_dtype = np.dtype(
        [
            ("id", np.int64),
            ("size", np.int64),
            ("orig_ctime", np.int64),
            ("path", "U512"),
            ("tier_path", "U512"),
        ]
    )
    legacy_data = np.array(
        [(1, 100, _ts(hour_start), "/store/1.mp4", "/store")],
        dtype=legacy_dtype,
    )
    legacy_move = get_files_to_move(
        data=legacy_data,
        max_bytes=0,
        min_age_timestamp=now.timestamp(),
        min_bytes=0,
        max_age_timestamp=now.timestamp(),
        file_min_age_timestamp=now.timestamp(),
        drain=False,
    )
    assert list(legacy_move["id"]) == [1]
