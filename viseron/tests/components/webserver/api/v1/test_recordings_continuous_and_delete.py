"""Tests for continuous 24/7 recordings query/deletion and Delete All API."""

from __future__ import annotations

import asyncio
import datetime
import json
import os
import shutil
import subprocess as sp
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from http import HTTPStatus
from typing import Any
from unittest.mock import MagicMock, PropertyMock, patch

import pytest
from sqlalchemy import insert, select
from sqlalchemy.orm import Session, sessionmaker
from tornado.simple_httpclient import HTTPTimeoutError

from tns import TNS
from tns.components.storage import Storage
from tns.components.storage.const import (
    COMPONENT as STORAGE_COMPONENT,
    TIER_CATEGORY_RECORDER,
    TIER_CATEGORY_SNAPSHOTS,
    TIER_SUBCATEGORY_EVENT_CLIPS,
    TIER_SUBCATEGORY_MOTION_DETECTOR,
    TIER_SUBCATEGORY_SEGMENTS,
    TIER_SUBCATEGORY_THUMBNAILS,
)
from tns.components.storage.models import Files, Recordings
from tns.components.webserver.api.v1 import recordings
from tns.components.webserver.auth import Role, User
from tns.domains.camera.const import CONFIG_RECORDER
from tns.domains.camera.hourly_compactor import prepare_continuous_download
from tns.domains.camera.recorder import (
    RecorderBase,
    delete_all_recordings,
    delete_camera_snapshots,
    delete_continuous_segments,
    get_continuous_recordings,
)
from tns.helpers import utcnow
from tns.helpers.platform import find_ffmpeg_binary, to_files_url

from tests.common import MockCamera
from tests.components.webserver.common import TestAppBaseAuth, TestAppBaseNoAuth


def _insert_segment(
    session: Session,
    *,
    camera_identifier: str,
    path: str,
    filename: str,
    orig_ctime: datetime.datetime,
    duration: float | None = 5.0,
    size: int = 1024,
    tier_id: int = 0,
    subcategory: str = TIER_SUBCATEGORY_SEGMENTS,
    category: str = TIER_CATEGORY_RECORDER,
) -> None:
    """Insert a Files row into the test database."""
    session.execute(
        insert(Files).values(
            tier_id=tier_id,
            tier_path=os.path.dirname(os.path.dirname(path)) or "/tmp",
            camera_identifier=camera_identifier,
            category=category,
            subcategory=subcategory,
            path=path,
            directory=os.path.dirname(path) or "/tmp",
            filename=filename,
            size=size,
            duration=duration,
            orig_ctime=orig_ctime,
        )
    )


def _insert_recording(
    session: Session,
    *,
    camera_identifier: str,
    start_time: datetime.datetime,
    end_time: datetime.datetime | None = None,
    clip_path: str | None = None,
    thumbnail_path: str | None = None,
) -> None:
    """Insert a Recordings row into the test database."""
    session.execute(
        insert(Recordings).values(
            camera_identifier=camera_identifier,
            start_time=start_time,
            adjusted_start_time=start_time,
            end_time=end_time,
            clip_path=clip_path,
            thumbnail_path=thumbnail_path,
        )
    )


def _touch_file(path: str, data: bytes = b"test") -> str:
    """Create a file on disk, creating parent directories if needed."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(data)
    return path


class _DummyRecorder(RecorderBase):
    """Minimal RecorderBase subclass for unit tests."""

    @property
    def lookback(self) -> int:
        """Return lookback."""
        return 5


@pytest.fixture(autouse=True)
def mock_storage_for_continuous_api(
    request: pytest.FixtureRequest,
) -> Iterator[None]:
    """Avoid spawning local PostgreSQL on 55432 during Tornado API tests."""
    if request.cls not in (
        TestContinuousAndDeleteAllAPI,
        TestContinuousAndDeleteAllRBAC,
    ):
        yield
        return

    def _fake_storage_setup(vis: TNS, _config: object) -> bool:
        storage = MagicMock(spec=Storage)
        storage.camera_requested_files_count = {}
        vis.data[STORAGE_COMPONENT] = storage
        return True

    with (
        patch("tns.components.storage.config._check_path_exists"),
        patch("tns.components.storage.setup", side_effect=_fake_storage_setup),
        patch.object(TNS, "start_event_writer"),
    ):
        yield


class TestContinuousRecordingHelpers:
    """Unit tests for continuous recording helpers in recorder.py."""

    def test_get_continuous_recordings_grouping_tz_and_init_exclusion(
        self, get_db_session: Callable[[], Session]
    ) -> None:
        """Group segments by local date + hour, exclude init.mp4, format URLs."""
        # 2025-05-10 20:30:00 UTC -> in UTC+05:30 this is 2025-05-11 02:00:00
        dt_day2_h2_a = datetime.datetime(
            2025, 5, 10, 20, 30, 0, tzinfo=datetime.timezone.utc
        )
        dt_day2_h2_b = datetime.datetime(
            2025, 5, 10, 20, 35, 0, tzinfo=datetime.timezone.utc
        )
        # 2025-05-10 17:00:00 UTC -> in UTC+05:30 this is 2025-05-10 22:30:00
        dt_day1_h22 = datetime.datetime(
            2025, 5, 10, 17, 0, 0, tzinfo=datetime.timezone.utc
        )
        # 2025-05-10 10:00:00 UTC -> in UTC+05:30 this is 2025-05-10 15:30:00
        dt_day1_h15 = datetime.datetime(
            2025, 5, 10, 10, 0, 0, tzinfo=datetime.timezone.utc
        )

        with get_db_session() as session:
            _insert_segment(
                session,
                camera_identifier="cam1",
                path="/store/segments/cam1/init.mp4",
                filename="init.mp4",
                orig_ctime=dt_day1_h15,
                duration=0.0,
                size=512,
            )
            _insert_segment(
                session,
                camera_identifier="cam1",
                path="/store/segments/cam1/seg_1.m4s",
                filename="seg_1.m4s",
                orig_ctime=dt_day1_h15,
                duration=None,
                size=2000,
            )
            _insert_segment(
                session,
                camera_identifier="cam1",
                path="/store/segments/cam1/seg_2.m4s",
                filename="seg_2.m4s",
                orig_ctime=dt_day1_h22,
                duration=10.5,
                size=3000,
            )
            _insert_segment(
                session,
                camera_identifier="cam1",
                path="/store/segments/cam1/seg_3.m4s",
                filename="seg_3.m4s",
                orig_ctime=dt_day2_h2_a,
                duration=5.0,
                size=4000,
            )
            _insert_segment(
                session,
                camera_identifier="cam1",
                path="/store/segments/cam1/seg_4.m4s",
                filename="seg_4.m4s",
                orig_ctime=dt_day2_h2_b,
                duration=7.5,
                size=5000,
            )
            # Duplicate of seg_4 on a second tier should not double-count
            _insert_segment(
                session,
                camera_identifier="cam1",
                path="/store2/segments/cam1/seg_4.m4s",
                filename="seg_4.m4s",
                orig_ctime=dt_day2_h2_b,
                duration=7.5,
                size=5000,
                tier_id=1,
            )
            # Segment for another camera should not appear
            _insert_segment(
                session,
                camera_identifier="cam2",
                path="/store/segments/cam2/seg_other.m4s",
                filename="seg_other.m4s",
                orig_ctime=dt_day2_h2_a,
                duration=5.0,
                size=999,
            )
            session.commit()

        ist = datetime.timedelta(hours=5, minutes=30)
        grouped = get_continuous_recordings(
            get_db_session, "cam1", utc_offset=ist, subpath="/tns"
        )

        # Dates sorted newest first
        assert list(grouped.keys()) == ["2025-05-11", "2025-05-10"]

        # 2025-05-11 has one hour block (hour 2) with 2 segments
        day2_blocks = grouped["2025-05-11"]
        assert len(day2_blocks) == 1
        blk = day2_blocks[0]
        expected_start = int(dt_day2_h2_a.timestamp())
        expected_end = int(dt_day2_h2_b.timestamp()) + 8  # ceil(7.5) == 8
        assert blk["id"] == f"continuous_{expected_start}_{expected_end}"
        assert blk["camera_identifier"] == "cam1"
        assert blk["date"] == "2025-05-11"
        assert blk["hour"] == 2
        assert blk["start_time"] == dt_day2_h2_a.isoformat()
        assert blk["start_timestamp"] == expected_start
        assert blk["end_timestamp"] == expected_end
        assert blk["duration_seconds"] == pytest.approx(12.5)
        assert blk["segment_count"] == 2
        assert blk["size_bytes"] == 9000
        assert blk["consolidated"] is False
        assert blk["video_url"] is None
        assert blk["recording_format"] == "copy"
        assert blk["hls_url"] == (
            f"/tns/api/v1/hls/cam1/index.m3u8"
            f"?start_timestamp={expected_start}&end_timestamp={expected_end}"
        )
        assert blk["thumbnail_path"] == (
            "/tns/api/v1/recordings/continuous/cam1/thumbnail"
            f"?timestamp={expected_start}"
        )

        # 2025-05-10 has 2 hour blocks sorted newest-hour first (22 then 15)
        day1_blocks = grouped["2025-05-10"]
        assert [b["hour"] for b in day1_blocks] == [22, 15]
        # Hour 15 had duration=None, so end_timestamp >= start_timestamp + 1
        h15_blk = day1_blocks[1]
        assert h15_blk["segment_count"] == 1  # init.mp4 excluded
        assert h15_blk["end_timestamp"] == h15_blk["start_timestamp"] + 1
        assert h15_blk["duration_seconds"] == 1.0

        # Filtering by date returns only that local date
        only_day1 = get_continuous_recordings(
            get_db_session, "cam1", utc_offset=ist, date="2025-05-10"
        )
        assert list(only_day1.keys()) == ["2025-05-10"]
        assert len(only_day1["2025-05-10"]) == 2

    @pytest.mark.parametrize(
        ("filenames", "consolidated", "in_progress", "has_sub_stream"),
        [
            (["2025-05-10_10-00.mp4"], True, False, False),
            (["2025-05-10_10-00_sd.mp4"], True, False, True),
            # Several joined files are one finished hour, but not a single file
            (
                ["2025-05-10_10-00-00.mp4", "2025-05-10_10-20-00_sd.mp4"],
                False,
                False,
                True,
            ),
            (["2025-05-10_10-00-00.mp4", "20250510102000.mp4"], False, True, False),
            (["20250510100000.mp4", "20250510102000_sd.mp4"], False, True, True),
        ],
    )
    def test_hour_that_consists_of_several_files(
        self,
        get_db_session: Callable[[], Session],
        filenames: list[str],
        consolidated: bool,
        in_progress: bool,
        has_sub_stream: bool,
    ) -> None:
        """It stays one entry in the list, and tells if a part has less detail."""
        start = datetime.datetime(2025, 5, 10, 10, tzinfo=datetime.timezone.utc)
        with get_db_session() as session:
            for index, filename in enumerate(filenames):
                _insert_segment(
                    session,
                    camera_identifier="cam1",
                    path=f"/store/segments/cam1/{filename}",
                    filename=filename,
                    orig_ctime=start + datetime.timedelta(minutes=20 * index),
                    duration=1200.0,
                )
            session.commit()

        with patch("tns.domains.camera.recorder.utcnow") as now:
            now.return_value = start + datetime.timedelta(minutes=41)
            grouped = get_continuous_recordings(
                get_db_session, "cam1", utc_offset=datetime.timedelta(0)
            )

        (block,) = grouped["2025-05-10"]
        assert block["segment_count"] == len(filenames)
        assert block["consolidated"] is consolidated
        assert block["in_progress"] is in_progress
        assert block["has_sub_stream"] is has_sub_stream

    def test_delete_continuous_segments_block_date_camera_and_init_preservation(
        self, get_db_session: Callable[[], Session]
    ) -> None:
        """Delete by time block, date, and camera while preserving init.mp4."""
        with tempfile.TemporaryDirectory() as tmpdir:
            init_path = _touch_file(os.path.join(tmpdir, "cam1", "init.mp4"))
            seg_a_path = _touch_file(os.path.join(tmpdir, "cam1", "a.m4s"))
            seg_b_path = _touch_file(os.path.join(tmpdir, "cam1", "b.m4s"))
            seg_c_path = _touch_file(os.path.join(tmpdir, "cam1", "c.m4s"))
            seg_missing_path = os.path.join(tmpdir, "cam1", "missing.m4s")
            cam2_path = _touch_file(os.path.join(tmpdir, "cam2", "d.m4s"))

            t_a = datetime.datetime(2025, 6, 1, 10, 0, 0, tzinfo=datetime.timezone.utc)
            t_b = datetime.datetime(2025, 6, 1, 10, 5, 0, tzinfo=datetime.timezone.utc)
            t_c = datetime.datetime(2025, 6, 1, 14, 0, 0, tzinfo=datetime.timezone.utc)
            t_d = datetime.datetime(2025, 6, 2, 8, 0, 0, tzinfo=datetime.timezone.utc)

            with get_db_session() as session:
                _insert_segment(
                    session,
                    camera_identifier="cam1",
                    path=init_path,
                    filename="init.mp4",
                    orig_ctime=t_a,
                )
                _insert_segment(
                    session,
                    camera_identifier="cam1",
                    path=seg_a_path,
                    filename="a.m4s",
                    orig_ctime=t_a,
                )
                _insert_segment(
                    session,
                    camera_identifier="cam1",
                    path=seg_b_path,
                    filename="b.m4s",
                    orig_ctime=t_b,
                )
                _insert_segment(
                    session,
                    camera_identifier="cam1",
                    path=seg_c_path,
                    filename="c.m4s",
                    orig_ctime=t_c,
                )
                _insert_segment(
                    session,
                    camera_identifier="cam1",
                    path=seg_missing_path,
                    filename="missing.m4s",
                    orig_ctime=t_d,
                )
                _insert_segment(
                    session,
                    camera_identifier="cam2",
                    path=cam2_path,
                    filename="d.m4s",
                    orig_ctime=t_a,
                )
                session.commit()

            # 1. Delete specific time block (t_a..t_b) for cam1
            res_block = delete_continuous_segments(
                get_db_session,
                camera_identifier="cam1",
                start_timestamp=int(t_a.timestamp()),
                end_timestamp=int(t_b.timestamp()),
            )
            assert res_block == {"deleted_segments": 2, "deleted_files_on_disk": 2}
            assert not os.path.exists(seg_a_path)
            assert not os.path.exists(seg_b_path)
            assert os.path.exists(init_path)
            assert os.path.exists(seg_c_path)
            assert os.path.exists(cam2_path)

            # 2. Delete specific date (2025-06-01) for cam1 -> removes seg_c only
            res_date = delete_continuous_segments(
                get_db_session,
                camera_identifier="cam1",
                utc_offset=datetime.timedelta(0),
                date="2025-06-01",
            )
            assert res_date == {"deleted_segments": 1, "deleted_files_on_disk": 1}
            assert not os.path.exists(seg_c_path)
            assert os.path.exists(init_path)
            assert os.path.exists(cam2_path)

            # 3. Delete remaining cam1 segments (missing file on disk still deleted)
            res_cam = delete_continuous_segments(
                get_db_session,
                camera_identifier="cam1",
            )
            assert res_cam == {"deleted_segments": 1, "deleted_files_on_disk": 0}
            assert os.path.exists(init_path)
            assert os.path.exists(cam2_path)

            with get_db_session() as session:
                remaining = session.execute(select(Files)).scalars().all()
                remaining_names = sorted(
                    (f.camera_identifier, f.filename) for f in remaining
                )
                assert remaining_names == [("cam1", "init.mp4"), ("cam2", "d.m4s")]

    def test_continuous_recordings_and_delete_with_mp4_segments(
        self, get_db_session: Callable[[], Session]
    ) -> None:
        """Continuous listing & deletion work with standalone .mp4 segments."""
        with tempfile.TemporaryDirectory() as tmpdir:
            init_path = _touch_file(os.path.join(tmpdir, "cam1", "init.mp4"))
            seg1_path = _touch_file(os.path.join(tmpdir, "cam1", "1723111140.mp4"))
            seg2_path = _touch_file(os.path.join(tmpdir, "cam1", "1723111145.mp4"))

            t1 = datetime.datetime(2025, 8, 1, 9, 0, 0, tzinfo=datetime.timezone.utc)
            t2 = datetime.datetime(2025, 8, 1, 9, 0, 5, tzinfo=datetime.timezone.utc)
            with get_db_session() as session:
                _insert_segment(
                    session,
                    camera_identifier="cam1",
                    path=init_path,
                    filename="init.mp4",
                    orig_ctime=t1,
                    duration=0.0,
                    size=512,
                )
                _insert_segment(
                    session,
                    camera_identifier="cam1",
                    path=seg1_path,
                    filename="1723111140.mp4",
                    orig_ctime=t1,
                    duration=5.0,
                    size=4096,
                )
                _insert_segment(
                    session,
                    camera_identifier="cam1",
                    path=seg2_path,
                    filename="1723111145.mp4",
                    orig_ctime=t2,
                    duration=5.0,
                    size=4096,
                )
                session.commit()

            grouped = get_continuous_recordings(
                get_db_session, "cam1", utc_offset=datetime.timedelta(0)
            )
            assert list(grouped.keys()) == ["2025-08-01"]
            assert len(grouped["2025-08-01"]) == 1
            block = grouped["2025-08-01"][0]
            assert block["segment_count"] == 2
            assert block["size_bytes"] == 8192
            assert block["duration_seconds"] == pytest.approx(10.0)
            assert block["consolidated"] is False
            assert block["video_url"] is None
            assert block["recording_format"] == "copy"

            deleted = delete_continuous_segments(
                get_db_session,
                camera_identifier="cam1",
                utc_offset=datetime.timedelta(0),
                date="2025-08-01",
            )
            assert deleted == {"deleted_segments": 2, "deleted_files_on_disk": 2}
            assert not os.path.exists(seg1_path)
            assert not os.path.exists(seg2_path)
            assert os.path.exists(init_path)

    def test_delete_all_recordings_and_recorder_base_include_continuous(
        self, get_db_session: Callable[[], Session], vis: Any
    ) -> None:
        """Delete all event recordings + files on disk + continuous segments."""
        with tempfile.TemporaryDirectory() as tmpdir:
            clip1 = _touch_file(os.path.join(tmpdir, "clips", "cam1_1.mp4"))
            thumb1 = _touch_file(os.path.join(tmpdir, "thumbs", "1.jpg"))
            seg1 = _touch_file(os.path.join(tmpdir, "segments", "cam1", "1.m4s"))
            init1 = _touch_file(os.path.join(tmpdir, "segments", "cam1", "init.mp4"))
            clip2 = _touch_file(os.path.join(tmpdir, "clips", "cam2_1.mp4"))
            seg2 = _touch_file(os.path.join(tmpdir, "segments", "cam2", "2.m4s"))

            t0 = datetime.datetime(2025, 7, 1, 12, 0, 0, tzinfo=datetime.timezone.utc)
            with get_db_session() as session:
                _insert_recording(
                    session,
                    camera_identifier="cam1",
                    start_time=t0,
                    end_time=t0 + datetime.timedelta(seconds=30),
                    clip_path=clip1,
                    thumbnail_path=thumb1,
                )
                _insert_recording(
                    session,
                    camera_identifier="cam2",
                    start_time=t0,
                    end_time=t0 + datetime.timedelta(seconds=30),
                    clip_path=clip2,
                )
                _insert_segment(
                    session,
                    camera_identifier="cam1",
                    path=clip1,
                    filename="cam1_1.mp4",
                    orig_ctime=t0,
                    subcategory=TIER_SUBCATEGORY_EVENT_CLIPS,
                )
                _insert_segment(
                    session,
                    camera_identifier="cam1",
                    path=thumb1,
                    filename="1.jpg",
                    orig_ctime=t0,
                    subcategory=TIER_SUBCATEGORY_THUMBNAILS,
                )
                _insert_segment(
                    session,
                    camera_identifier="cam1",
                    path=seg1,
                    filename="1.m4s",
                    orig_ctime=t0,
                )
                _insert_segment(
                    session,
                    camera_identifier="cam1",
                    path=init1,
                    filename="init.mp4",
                    orig_ctime=t0,
                )
                _insert_segment(
                    session,
                    camera_identifier="cam2",
                    path=seg2,
                    filename="2.m4s",
                    orig_ctime=t0,
                )
                session.commit()

            # Delete only cam1 with include_continuous=True
            res_cam1 = delete_all_recordings(
                get_db_session,
                utc_offset=datetime.timedelta(0),
                camera_identifiers=["cam1"],
                include_continuous=True,
            )
            assert res_cam1 == {
                "deleted_recordings": 1,
                "deleted_segments": 1,
                "deleted_files_on_disk": 3,
                "deleted_snapshots": 0,
                "deleted_motion": 0,
                "deleted_objects": 0,
                "deleted_post_processor_results": 0,
                "deleted_tripwire_events": 0,
            }
            assert not os.path.exists(clip1)
            assert not os.path.exists(thumb1)
            assert not os.path.exists(seg1)
            assert os.path.exists(init1)
            assert os.path.exists(clip2)
            assert os.path.exists(seg2)

            # Delete cam2 event recordings only (include_continuous=False)
            res_cam2_events = delete_all_recordings(
                get_db_session,
                utc_offset=datetime.timedelta(0),
                camera_identifiers=["cam2"],
                include_continuous=False,
            )
            assert res_cam2_events == {
                "deleted_recordings": 1,
                "deleted_segments": 0,
                "deleted_files_on_disk": 1,
                "deleted_snapshots": 0,
                "deleted_motion": 0,
                "deleted_objects": 0,
                "deleted_post_processor_results": 0,
                "deleted_tripwire_events": 0,
            }
            assert not os.path.exists(clip2)
            assert os.path.exists(seg2)

            # RecorderBase.delete_recording with include_continuous=False returns False
            # when only continuous segments remain; True when include_continuous=True.
            vis.data["storage"].get_session = get_db_session
            recorder = _DummyRecorder(vis, {}, MockCamera(identifier="cam2"))
            assert recorder.delete_recording(datetime.timedelta(0)) is False
            assert os.path.exists(seg2)
            assert (
                recorder.delete_recording(
                    datetime.timedelta(0), include_continuous=True
                )
                is True
            )
            assert not os.path.exists(seg2)

    def test_delete_camera_snapshots_removes_db_and_disk(
        self, get_db_session: Callable[[], Session]
    ) -> None:
        """Snapshot purge removes analytics Files rows and on-disk JPEGs."""
        with tempfile.TemporaryDirectory() as tmpdir:
            snap1 = _touch_file(os.path.join(tmpdir, "cam1", "motion_1.jpg"))
            snap2 = _touch_file(os.path.join(tmpdir, "cam2", "motion_2.jpg"))
            t0 = datetime.datetime(2025, 7, 1, 12, 0, 0, tzinfo=datetime.timezone.utc)
            with get_db_session() as session:
                _insert_segment(
                    session,
                    camera_identifier="cam1",
                    path=snap1,
                    filename="motion_1.jpg",
                    orig_ctime=t0,
                    category=TIER_CATEGORY_SNAPSHOTS,
                    subcategory=TIER_SUBCATEGORY_MOTION_DETECTOR,
                    duration=None,
                )
                _insert_segment(
                    session,
                    camera_identifier="cam2",
                    path=snap2,
                    filename="motion_2.jpg",
                    orig_ctime=t0,
                    category=TIER_CATEGORY_SNAPSHOTS,
                    subcategory=TIER_SUBCATEGORY_MOTION_DETECTOR,
                    duration=None,
                )
                session.commit()

            result = delete_camera_snapshots(
                get_db_session, camera_identifiers=["cam1"]
            )
            assert result == {
                "deleted_snapshots": 1,
                "deleted_files_on_disk": 1,
            }
            assert not os.path.exists(snap1)
            assert os.path.exists(snap2)


class TestContinuousAndDeleteAllAPI(TestAppBaseNoAuth):
    """API tests for continuous recordings and delete endpoints (no auth)."""

    @pytest.fixture(autouse=True)
    def setup_db_and_cameras(self, get_db_session: sessionmaker[Session]) -> Any:
        """Bind a fresh PostgreSQL test database and mock cameras per test."""
        self.db_sessionmaker = get_db_session
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.cam1 = MockCamera(identifier="cam1")
        self.cam1.recorder = MagicMock()
        self.cam2 = MockCamera(identifier="cam2")
        self.cam2.recorder = MagicMock()
        self.cameras = {"cam1": self.cam1, "cam2": self.cam2}

        def _lookup_camera(
            _handler: Any, camera_identifier: str, *, failed: bool = False
        ) -> Any:
            del failed
            return self.cameras.get(camera_identifier)

        with (
            patch(
                "tns.components.webserver.request_handler.TNSRequestHandler._get_cameras",
                return_value=self.cameras,
            ),
            patch(
                "tns.components.webserver.request_handler.TNSRequestHandler._get_failed_cameras",
                return_value={},
            ),
            patch(
                "tns.components.webserver.request_handler.TNSRequestHandler._get_camera",
                new=_lookup_camera,
            ),
            patch(
                "tns.components.webserver.request_handler.TNSRequestHandler._get_session",
                side_effect=get_db_session,
            ),
        ):
            yield
        self.tmp_dir.cleanup()

    def _seed_sample_data(self) -> dict[str, Any]:
        """Insert sample continuous segments + event recordings for cam1 and cam2."""
        t1 = datetime.datetime(2025, 8, 10, 9, 0, 0, tzinfo=datetime.timezone.utc)
        t2 = datetime.datetime(2025, 8, 10, 11, 0, 0, tzinfo=datetime.timezone.utc)
        t3 = datetime.datetime(2025, 8, 11, 9, 0, 0, tzinfo=datetime.timezone.utc)

        p_init = _touch_file(os.path.join(self.tmp_dir.name, "cam1", "init.mp4"))
        p_s1 = _touch_file(os.path.join(self.tmp_dir.name, "cam1", "s1.m4s"))
        p_s2 = _touch_file(os.path.join(self.tmp_dir.name, "cam1", "s2.m4s"))
        p_s3 = _touch_file(os.path.join(self.tmp_dir.name, "cam1", "s3.m4s"))
        p_c2 = _touch_file(os.path.join(self.tmp_dir.name, "cam2", "c2.m4s"))
        p_clip = _touch_file(os.path.join(self.tmp_dir.name, "clips", "ev1.mp4"))
        p_thumb = _touch_file(os.path.join(self.tmp_dir.name, "thumbs", "ev1.jpg"))

        with self.db_sessionmaker() as session:
            _insert_segment(
                session,
                camera_identifier="cam1",
                path=p_init,
                filename="init.mp4",
                orig_ctime=t1,
            )
            _insert_segment(
                session,
                camera_identifier="cam1",
                path=p_s1,
                filename="s1.m4s",
                orig_ctime=t1,
                duration=6.0,
                size=1000,
            )
            _insert_segment(
                session,
                camera_identifier="cam1",
                path=p_s2,
                filename="s2.m4s",
                orig_ctime=t2,
                duration=6.0,
                size=2000,
            )
            _insert_segment(
                session,
                camera_identifier="cam1",
                path=p_s3,
                filename="s3.m4s",
                orig_ctime=t3,
                duration=6.0,
                size=3000,
            )
            _insert_segment(
                session,
                camera_identifier="cam2",
                path=p_c2,
                filename="c2.m4s",
                orig_ctime=t3,
                duration=5.0,
                size=4000,
            )
            _insert_recording(
                session,
                camera_identifier="cam2",
                start_time=t3,
                end_time=t3 + datetime.timedelta(seconds=20),
                clip_path=p_clip,
                thumbnail_path=p_thumb,
            )
            session.commit()

        return {
            "t1": t1,
            "t2": t2,
            "t3": t3,
            "p_init": p_init,
            "p_s1": p_s1,
            "p_s2": p_s2,
            "p_s3": p_s3,
            "p_c2": p_c2,
            "p_clip": p_clip,
            "p_thumb": p_thumb,
        }

    def test_get_continuous_recordings_endpoints(self) -> None:
        """GET /recordings/continuous and camera/date variants return grouped blocks."""
        # Empty DB returns 200 with empty dicts per camera
        empty_resp = self.fetch(
            "/api/v1/recordings/continuous", headers={"X-Client-UTC-Offset": "0"}
        )
        assert empty_resp.code == HTTPStatus.OK
        assert json.loads(empty_resp.body) == {"cam1": {}, "cam2": {}}

        self._seed_sample_data()

        # Configure cam1 with h265_plus and cam2 with mp4; seed one consolidated
        # hourly file on cam2 for 2025-08-10 08:00 UTC.
        self.cam1.config = {
            CONFIG_RECORDER: {
                "codec": "libx265",
                "output_args": [
                    "-preset",
                    "faster",
                    "-crf",
                    "28",
                    "-tag:v",
                    "hvc1",
                    "-x265-params",
                    "keyint=150:min-keyint=25:scenecut=40:bframes=4",
                ],
            }
        }
        self.cam2.config = {
            CONFIG_RECORDER: {
                "codec": "libx264",
                "output_args": ["-preset", "veryfast", "-crf", "23"],
            }
        }
        hourly_path = _touch_file(
            os.path.join(self.tmp_dir.name, "cam2", "2025-08-10_08-00.mp4")
        )
        t_hourly = datetime.datetime(
            2025, 8, 10, 8, 0, 0, tzinfo=datetime.timezone.utc
        )
        with self.db_sessionmaker() as session:
            _insert_segment(
                session,
                camera_identifier="cam2",
                path=hourly_path,
                filename="2025-08-10_08-00.mp4",
                orig_ctime=t_hourly,
                duration=3600.0,
                size=52428800,
            )
            session.commit()

        all_resp = self.fetch(
            "/api/v1/recordings/continuous", headers={"X-Client-UTC-Offset": "0"}
        )
        assert all_resp.code == HTTPStatus.OK
        all_data = json.loads(all_resp.body)
        assert list(all_data["cam1"].keys()) == ["2025-08-11", "2025-08-10"]
        assert [b["hour"] for b in all_data["cam1"]["2025-08-10"]] == [11, 9]
        assert list(all_data["cam2"].keys()) == ["2025-08-11", "2025-08-10"]

        cam1_block = all_data["cam1"]["2025-08-10"][0]
        assert cam1_block["consolidated"] is False
        assert cam1_block["video_url"] is None
        assert cam1_block["recording_format"] == "h265_plus"

        cam2_consolidated = all_data["cam2"]["2025-08-10"][0]
        assert cam2_consolidated["consolidated"] is True
        assert cam2_consolidated["video_url"] == to_files_url("", hourly_path)
        assert cam2_consolidated["recording_format"] == "mp4"
        assert cam2_consolidated["segment_count"] == 1

        cam2_uncompacted = all_data["cam2"]["2025-08-11"][0]
        assert cam2_uncompacted["consolidated"] is False
        assert cam2_uncompacted["video_url"] is None
        assert cam2_uncompacted["recording_format"] == "mp4"

        date_resp = self.fetch(
            "/api/v1/recordings/continuous?date=2025-08-10",
            headers={"X-Client-UTC-Offset": "0"},
        )
        assert date_resp.code == HTTPStatus.OK
        date_data = json.loads(date_resp.body)
        assert list(date_data["cam1"].keys()) == ["2025-08-10"]
        assert list(date_data["cam2"].keys()) == ["2025-08-10"]
        assert date_data["cam2"]["2025-08-10"][0]["consolidated"] is True

        cam_resp = self.fetch(
            "/api/v1/recordings/continuous/cam1", headers={"X-Client-UTC-Offset": "0"}
        )
        assert cam_resp.code == HTTPStatus.OK
        cam1_body = json.loads(cam_resp.body)
        assert list(cam1_body.keys()) == ["2025-08-11", "2025-08-10"]
        assert cam1_body["2025-08-11"][0]["recording_format"] == "h265_plus"

        cam_date_resp = self.fetch(
            "/api/v1/recordings/continuous/cam1/2025-08-10",
            headers={"X-Client-UTC-Offset": "0"},
        )
        assert cam_date_resp.code == HTTPStatus.OK
        cam_date_data = json.loads(cam_date_resp.body)
        assert list(cam_date_data.keys()) == ["2025-08-10"]
        assert len(cam_date_data["2025-08-10"]) == 2

        missing_cam_resp = self.fetch("/api/v1/recordings/continuous/unknown_cam")
        assert missing_cam_resp.code == HTTPStatus.NOT_FOUND

        bad_date_resp = self.fetch("/api/v1/recordings/continuous/cam1/2025-02-30")
        assert bad_date_resp.code == HTTPStatus.BAD_REQUEST

        with patch(
            "tns.components.webserver.request_handler.TNSRequestHandler._get_cameras",
            return_value=None,
        ):
            no_cams_resp = self.fetch("/api/v1/recordings/continuous")
            assert no_cams_resp.code == HTTPStatus.OK
            assert json.loads(no_cams_resp.body) == {}

    def test_delete_continuous_endpoints(self) -> None:
        """DELETE /recordings/continuous/<cam> supports block, date, and full wipe."""
        data = self._seed_sample_data()
        t1_ts = int(data["t1"].timestamp())

        # Invalid range rejected with 400
        bad_range = self.fetch(
            f"/api/v1/recordings/continuous/cam1"
            f"?start_timestamp={t1_ts + 100}&end_timestamp={t1_ts}",
            method="DELETE",
            headers={"X-Client-UTC-Offset": "0"},
        )
        assert bad_range.code == HTTPStatus.BAD_REQUEST

        # Delete single time block around t1
        block_resp = self.fetch(
            f"/api/v1/recordings/continuous/cam1"
            f"?start_timestamp={t1_ts}&end_timestamp={t1_ts + 10}",
            method="DELETE",
            headers={"X-Client-UTC-Offset": "0"},
        )
        assert block_resp.code == HTTPStatus.OK
        assert json.loads(block_resp.body) == {
            "deleted_segments": 1,
            "deleted_files_on_disk": 1,
            "locked_cameras": [],
        }
        assert not os.path.exists(data["p_s1"])
        assert os.path.exists(data["p_s2"])
        assert os.path.exists(data["p_init"])

        # Delete date 2025-08-10 for cam1 -> removes s2 only
        day_resp = self.fetch(
            "/api/v1/recordings/continuous/cam1/2025-08-10",
            method="DELETE",
            headers={"X-Client-UTC-Offset": "0"},
        )
        assert day_resp.code == HTTPStatus.OK
        assert json.loads(day_resp.body) == {
            "deleted_segments": 1,
            "deleted_files_on_disk": 1,
            "locked_cameras": [],
        }
        assert not os.path.exists(data["p_s2"])
        assert os.path.exists(data["p_s3"])

        # Delete all continuous for cam1 -> removes s3, preserves init.mp4 and cam2
        cam_resp = self.fetch(
            "/api/v1/recordings/continuous/cam1",
            method="DELETE",
            headers={"X-Client-UTC-Offset": "0"},
        )
        assert cam_resp.code == HTTPStatus.OK
        assert json.loads(cam_resp.body) == {
            "deleted_segments": 1,
            "deleted_files_on_disk": 1,
            "locked_cameras": [],
        }
        assert not os.path.exists(data["p_s3"])
        assert os.path.exists(data["p_init"])
        assert os.path.exists(data["p_c2"])

    def test_delete_all_and_include_continuous_flag(self) -> None:
        """DELETE /recordings and include_continuous=true delete across both tables."""
        data = self._seed_sample_data()

        # DELETE /recordings/cam1/2025-08-10?include_continuous=true succeeds (200)
        # even though cam1 has 0 rows in Recordings table.
        cam1_day_resp = self.fetch(
            "/api/v1/recordings/cam1/2025-08-10?include_continuous=true",
            method="DELETE",
            headers={"X-Client-UTC-Offset": "0"},
        )
        assert cam1_day_resp.code == HTTPStatus.OK
        assert json.loads(cam1_day_resp.body) == {
            "deleted_recordings": 0,
            "deleted_segments": 2,
            "deleted_files_on_disk": 2,
            "locked_cameras": [],
        }
        assert not os.path.exists(data["p_s1"])
        assert not os.path.exists(data["p_s2"])
        assert os.path.exists(data["p_s3"])

        # DELETE /recordings?camera_identifiers=cam1 is fire-and-forget: the
        # HTTP response returns immediately with {accepted: True} and the
        # actual purge runs as a background task on the event loop. Wait on
        # that task before asserting on-disk state.
        from tns.components.webserver.api.v1.recordings import (
            wait_pending_background_purges,
        )

        filtered_resp = self.fetch(
            "/api/v1/recordings?camera_identifiers=cam1",
            method="DELETE",
            headers={"X-Client-UTC-Offset": "0"},
        )
        assert filtered_resp.code == HTTPStatus.OK
        body = json.loads(filtered_resp.body)
        assert body["accepted"] is True
        assert body["camera_identifiers"] == ["cam1"]
        self.io_loop.run_sync(wait_pending_background_purges)
        assert not os.path.exists(data["p_s3"])
        assert os.path.exists(data["p_c2"])
        assert os.path.exists(data["p_clip"])

        # DELETE /recordings (no filter) wipes remaining cam2 recording + segment
        all_resp = self.fetch(
            "/api/v1/recordings",
            method="DELETE",
            headers={"X-Client-UTC-Offset": "0"},
        )
        assert all_resp.code == HTTPStatus.OK
        body = json.loads(all_resp.body)
        assert body["accepted"] is True
        self.io_loop.run_sync(wait_pending_background_purges)
        assert not os.path.exists(data["p_c2"])
        assert not os.path.exists(data["p_clip"])
        assert not os.path.exists(data["p_thumb"])
        assert os.path.exists(data["p_init"])

    def test_in_progress_flag_distinguishes_live_hour_from_completed(self) -> None:
        """Current live hour has in_progress=True; compacted/old hours False."""
        now_utc = utcnow()
        current_hour_start = now_utc.replace(minute=0, second=5, microsecond=0)
        past_hour_start = current_hour_start - datetime.timedelta(hours=3)
        past_date = past_hour_start.date().isoformat()
        past_hour = past_hour_start.hour

        with self.db_sessionmaker() as session:
            _insert_segment(
                session,
                camera_identifier="cam1",
                path=os.path.join(
                    self.tmp_dir.name, "segments", "cam1", "live_seg.mp4"
                ),
                filename="live_seg.mp4",
                orig_ctime=current_hour_start,
                duration=5.0,
            )
            _insert_segment(
                session,
                camera_identifier="cam1",
                path=os.path.join(
                    self.tmp_dir.name,
                    "segments",
                    "cam1",
                    f"{past_date}_{past_hour:02d}-00.mp4",
                ),
                filename=f"{past_date}_{past_hour:02d}-00.mp4",
                orig_ctime=past_hour_start,
                duration=3600.0,
            )
            session.commit()

        resp = self.fetch(
            "/api/v1/recordings/continuous/cam1",
            headers={"X-Client-UTC-Offset": "0"},
        )
        assert resp.code == HTTPStatus.OK
        payload = json.loads(resp.body)
        all_blocks = [
            block for blocks in payload.values() for block in blocks
        ]
        by_consolidated = {blk["consolidated"]: blk for blk in all_blocks}
        assert by_consolidated[False]["in_progress"] is True
        assert by_consolidated[True]["in_progress"] is False

    def test_download_progress_can_be_asked_for(self) -> None:
        """The page that started a download can ask how much is converted."""
        download_id = "0f8fad5b-d9cb-469f-a165-70867728950e"
        path = "/api/v1/recordings/continuous/cam1/download"
        asked = []

        def prepare(*_args, on_progress, **_kwargs) -> None:
            on_progress(42.5)
            asked.append(dict(recordings._DOWNLOAD_PROGRESS))

        with patch.object(recordings, "prepare_continuous_download", prepare):
            response = self.fetch(
                f"{path}?start_timestamp=1&end_timestamp=2&download_id={download_id}"
            )
        assert response.code == HTTPStatus.NOT_FOUND
        assert asked == [{("cam1", download_id): 42.5}]
        assert not recordings._DOWNLOAD_PROGRESS

        progress = f"{path}/progress?download_id={download_id}"
        assert json.loads(self.fetch(progress).body) == {"percent": None}
        with patch.dict(recordings._DOWNLOAD_PROGRESS, {("cam1", download_id): 42.5}):
            assert json.loads(self.fetch(progress).body) == {"percent": 42.5}
        response = self.fetch(f"{path}/progress?download_id=../x")
        assert response.code == HTTPStatus.BAD_REQUEST

    def test_download_ends_when_nobody_waits(self) -> None:
        """Closing the page stops the conversion, which would use the CPU for nothing."""
        ended = threading.Event()

        def prepare(*_args, on_progress, **_kwargs) -> None:
            try:
                for _ in range(200):
                    on_progress(1.0)
                    time.sleep(0.05)
            except recordings.DownloadCancelled:
                ended.set()
                raise

        with patch.object(recordings, "prepare_continuous_download", prepare):
            with pytest.raises(HTTPTimeoutError):
                self.fetch(
                    "/api/v1/recordings/continuous/cam1/download"
                    "?start_timestamp=1&end_timestamp=2",
                    request_timeout=0.5,
                )
            self.io_loop.run_sync(lambda: asyncio.to_thread(ended.wait, 5))
        assert ended.is_set()

    def test_download_continuous_recording_fast_path_and_transcode(self) -> None:
        """Continuous download supports copy, matching format, and transcoding."""
        ffmpeg_bin = find_ffmpeg_binary() or shutil.which("ffmpeg")
        ffprobe_bin = shutil.which("ffprobe")
        if not ffmpeg_bin:
            pytest.skip("ffmpeg not available")

        # Configure cam1 as H.265+
        self.cam1.config = {
            CONFIG_RECORDER: {
                "codec": "libx265",
                "output_args": [
                    "-preset",
                    "faster",
                    "-crf",
                    "28",
                    "-tag:v",
                    "hvc1",
                    "-x265-params",
                    "keyint=150:min-keyint=25:scenecut=40:bframes=4",
                ],
            }
        }

        t0 = datetime.datetime(2025, 8, 10, 14, 0, 0, tzinfo=datetime.timezone.utc)
        src_path = os.path.join(
            self.tmp_dir.name, "segments", "cam1", "2025-08-10_14-00.mp4"
        )
        os.makedirs(os.path.dirname(src_path), exist_ok=True)
        # Generate a tiny 1-second HEVC MP4 clip
        gen_proc = sp.run(
            [
                ffmpeg_bin,
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=c=blue:s=160x120:d=1",
                "-c:v",
                "libx265",
                "-preset",
                "ultrafast",
                "-tag:v",
                "hvc1",
                "-y",
                src_path,
            ],
            capture_output=True,
            check=False,
        )
        assert gen_proc.returncode == 0, gen_proc.stderr.decode(
            "utf-8", errors="replace"
        )

        with self.db_sessionmaker() as session:
            _insert_segment(
                session,
                camera_identifier="cam1",
                path=src_path,
                filename="2025-08-10_14-00.mp4",
                orig_ctime=t0,
                duration=1.0,
                size=os.path.getsize(src_path),
            )
            session.commit()

        start_ts = int(t0.timestamp())
        end_ts = start_ts + 5

        # 1. Fast path: stored format (h265_plus) returns original bytes directly
        artifact = prepare_continuous_download(
            self.db_sessionmaker,
            "cam1",
            start_ts,
            end_ts,
            requested_format="h265_plus",
            stored_format="h265_plus",
            utc_offset=datetime.timedelta(0),
            temp_dir=self.tmp_dir.name,
        )
        assert artifact is not None
        assert artifact.file_path == src_path
        assert artifact.delete_after_send is False
        assert artifact.download_filename == "cam1_2025-08-10_14-00_h265_plus.mp4"

        # 2. HTTP download matching format (h265_plus)
        resp_match = self.fetch(
            f"/api/v1/recordings/continuous/cam1/download"
            f"?start_timestamp={start_ts}&end_timestamp={end_ts}&format=h265_plus",
            headers={"X-Client-UTC-Offset": "0"},
        )
        assert resp_match.code == HTTPStatus.OK
        assert resp_match.headers["Content-Type"] == "video/mp4"
        assert (
            'filename="cam1_2025-08-10_14-00_h265_plus.mp4"'
            in resp_match.headers["Content-Disposition"]
        )
        with open(src_path, "rb") as src_handle:
            assert resp_match.body == src_handle.read()

        # 3. HTTP download transcoding HEVC -> H.264 MP4 (format=mp4)
        resp_h264 = self.fetch(
            f"/api/v1/recordings/continuous/cam1/download"
            f"?start_timestamp={start_ts}&end_timestamp={end_ts}&format=mp4",
            headers={"X-Client-UTC-Offset": "0"},
        )
        assert resp_h264.code == HTTPStatus.OK
        assert resp_h264.headers["Content-Type"] == "video/mp4"
        assert (
            'filename="cam1_2025-08-10_14-00_h264.mp4"'
            in resp_h264.headers["Content-Disposition"]
        )
        assert len(resp_h264.body) > 0
        if ffprobe_bin:
            probe_file = os.path.join(self.tmp_dir.name, "probed_h264.mp4")
            with open(probe_file, "wb") as out_handle:
                out_handle.write(resp_h264.body)
            probe = sp.run(
                [
                    ffprobe_bin,
                    "-v",
                    "error",
                    "-select_streams",
                    "v:0",
                    "-show_entries",
                    "stream=codec_name",
                    "-of",
                    "default=noprint_wrappers=1:nokey=1",
                    probe_file,
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            assert probe.returncode == 0
            assert probe.stdout.strip() == "h264"

        # 4. Container selection produces a real file type, not always MP4
        resp_mkv = self.fetch(
            f"/api/v1/recordings/continuous/cam1/download"
            f"?start_timestamp={start_ts}&end_timestamp={end_ts}"
            "&format=copy&container=mkv",
            headers={"X-Client-UTC-Offset": "0"},
        )
        assert resp_mkv.code == HTTPStatus.OK
        assert resp_mkv.headers["Content-Type"] == "video/x-matroska"
        assert (
            'filename="cam1_2025-08-10_14-00_original.mkv"'
            in resp_mkv.headers["Content-Disposition"]
        )
        if ffprobe_bin:
            probe_mkv = os.path.join(self.tmp_dir.name, "probed.mkv")
            with open(probe_mkv, "wb") as out_handle:
                out_handle.write(resp_mkv.body)
            mkv_probe = sp.run(
                [
                    ffprobe_bin,
                    "-v",
                    "error",
                    "-show_entries",
                    "format=format_name:stream=codec_name",
                    "-of",
                    "default=noprint_wrappers=1:nokey=1",
                    probe_mkv,
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            assert mkv_probe.returncode == 0
            assert "matroska" in mkv_probe.stdout
            assert "hevc" in mkv_probe.stdout

        resp_avi_h264 = self.fetch(
            f"/api/v1/recordings/continuous/cam1/download"
            f"?start_timestamp={start_ts}&end_timestamp={end_ts}"
            "&format=mp4&container=avi",
            headers={"X-Client-UTC-Offset": "0"},
        )
        assert resp_avi_h264.code == HTTPStatus.OK
        assert resp_avi_h264.headers["Content-Type"] == "video/x-msvideo"
        assert (
            'filename="cam1_2025-08-10_14-00_h264.avi"'
            in resp_avi_h264.headers["Content-Disposition"]
        )

        # HEVC cannot go into AVI, whether re-encoded or stream-copied
        for fmt in ("h265", "copy"):
            resp_avi_hevc = self.fetch(
                f"/api/v1/recordings/continuous/cam1/download"
                f"?start_timestamp={start_ts}&end_timestamp={end_ts}"
                f"&format={fmt}&container=avi",
            )
            assert resp_avi_hevc.code == HTTPStatus.BAD_REQUEST
            assert b"HEVC" in resp_avi_hevc.body

        resp_bad_container = self.fetch(
            f"/api/v1/recordings/continuous/cam1/download"
            f"?start_timestamp={start_ts}&end_timestamp={end_ts}"
            "&format=copy&container=wmv",
        )
        assert resp_bad_container.code == HTTPStatus.BAD_REQUEST

        # 5. Invalid format -> 400; inverted timestamps -> 400; empty range -> 404
        resp_bad_fmt = self.fetch(
            f"/api/v1/recordings/continuous/cam1/download"
            f"?start_timestamp={start_ts}&end_timestamp={end_ts}&format=avi",
        )
        assert resp_bad_fmt.code == HTTPStatus.BAD_REQUEST

        resp_bad_range = self.fetch(
            f"/api/v1/recordings/continuous/cam1/download"
            f"?start_timestamp={end_ts}&end_timestamp={start_ts}&format=copy",
        )
        assert resp_bad_range.code == HTTPStatus.BAD_REQUEST

        resp_missing = self.fetch(
            "/api/v1/recordings/continuous/cam1/download"
            "?start_timestamp=1000&end_timestamp=2000&format=copy",
        )
        assert resp_missing.code == HTTPStatus.NOT_FOUND


class TestContinuousAndDeleteAllRBAC(TestAppBaseAuth):
    """RBAC tests verifying READ=403 and WRITE/ADMIN=200 on new endpoints."""

    @pytest.fixture(autouse=True)
    def setup_db_and_cameras(self, get_db_session: sessionmaker[Session]) -> Any:
        """Bind a fresh PostgreSQL test database and mock cameras per test."""
        self.db_sessionmaker = get_db_session
        self.cam1 = MockCamera(identifier="cam1")
        self.cam2 = MockCamera(identifier="cam2")
        self.cameras = {"cam1": self.cam1, "cam2": self.cam2}

        def _lookup_camera(
            _handler: Any, camera_identifier: str, *, failed: bool = False
        ) -> Any:
            del failed
            return self.cameras.get(camera_identifier)

        with (
            patch(
                "tns.components.webserver.request_handler.TNSRequestHandler._get_cameras",
                return_value=self.cameras,
            ),
            patch(
                "tns.components.webserver.request_handler.TNSRequestHandler._get_failed_cameras",
                return_value={},
            ),
            patch(
                "tns.components.webserver.request_handler.TNSRequestHandler._get_camera",
                new=_lookup_camera,
            ),
            patch(
                "tns.components.webserver.request_handler.TNSRequestHandler._get_session",
                side_effect=get_db_session,
            ),
        ):
            yield

    def _fetch_as_role(
        self,
        role: Role,
        path: str,
        *,
        assigned_cameras: list[str] | None = None,
        **kwargs: Any,
    ) -> Any:
        """Issue an authenticated API request impersonating a specific Role."""
        user = User(
            name=f"User {role.value}",
            username=f"user_{role.value}",
            password="pw",
            role=role,
            assigned_cameras=assigned_cameras,
        )
        with (
            patch(
                "tns.components.webserver.request_handler.TNSRequestHandler.current_user",
                new_callable=PropertyMock,
                return_value=user,
            ),
            patch(
                "tns.components.webserver.request_handler.TNSRequestHandler.validate_access_token",
                return_value=True,
            ),
        ):
            return self.fetch_with_auth(path, **kwargs)

    def test_rbac_read_forbidden_write_and_admin_allowed(self) -> None:
        """Playback is Live View + Playback and up; deleting is Super Admin only."""
        endpoints = [
            ("GET", "/api/v1/recordings/continuous", HTTPStatus.OK),
            ("GET", "/api/v1/recordings/continuous/cam1", HTTPStatus.OK),
            ("DELETE", "/api/v1/recordings/continuous/cam1", HTTPStatus.FORBIDDEN),
            ("DELETE", "/api/v1/recordings", HTTPStatus.FORBIDDEN),
        ]
        for method, path, write_expected in endpoints:
            read_resp = self._fetch_as_role(Role.READ, path, method=method)
            assert read_resp.code == HTTPStatus.FORBIDDEN, (
                f"Expected 403 for READ on {method} {path}"
            )

            write_resp = self._fetch_as_role(Role.WRITE, path, method=method)
            assert write_resp.code == write_expected, (
                f"Expected {write_expected} for WRITE on {method} {path}"
            )

            admin_resp = self._fetch_as_role(Role.ADMIN, path, method=method)
            assert admin_resp.code == HTTPStatus.OK, (
                f"Expected 200 for ADMIN on {method} {path}"
            )

    def test_delete_all_is_super_admin_only(self) -> None:
        """Live View + Playback cannot delete, not even its assigned cameras."""
        t0 = datetime.datetime(2025, 9, 1, 10, 0, 0, tzinfo=datetime.timezone.utc)
        with self.db_sessionmaker() as session:
            _insert_segment(
                session,
                camera_identifier="cam1",
                path="/tmp/rbac_cam1.m4s",
                filename="rbac_cam1.m4s",
                orig_ctime=t0,
            )
            _insert_segment(
                session,
                camera_identifier="cam2",
                path="/tmp/rbac_cam2.m4s",
                filename="rbac_cam2.m4s",
                orig_ctime=t0,
            )
            session.commit()

        for path in (
            "/api/v1/recordings?camera_identifiers=cam2",
            "/api/v1/recordings?camera_identifiers=cam1",
            "/api/v1/recordings",
        ):
            resp = self._fetch_as_role(
                Role.WRITE, path, assigned_cameras=["cam1"], method="DELETE"
            )
            assert resp.code == HTTPStatus.FORBIDDEN, path

        with self.db_sessionmaker() as session:
            remaining = sorted(
                session.execute(select(Files.camera_identifier)).scalars().all()
            )
            assert remaining == ["cam1", "cam2"]

    def test_download_continuous_rbac_and_assigned_cameras(self) -> None:
        """Download endpoint enforces READ=403 and assigned_cameras for WRITE."""
        tmp_dir = tempfile.mkdtemp(prefix="tns_dl_rbac_")
        try:
            t0 = datetime.datetime(2025, 9, 1, 10, 0, 0, tzinfo=datetime.timezone.utc)
            seg_path = _touch_file(
                os.path.join(tmp_dir, "2025-09-01_10-00.mp4"), b"ftypmp42"
            )
            with self.db_sessionmaker() as session:
                _insert_segment(
                    session,
                    camera_identifier="cam2",
                    path=seg_path,
                    filename="2025-09-01_10-00.mp4",
                    orig_ctime=t0,
                    size=8,
                )
                session.commit()

            start_ts = int(t0.timestamp())
            end_ts = start_ts + 5
            url = (
                f"/api/v1/recordings/continuous/cam2/download"
                f"?start_timestamp={start_ts}&end_timestamp={end_ts}&format=copy"
            )

            read_resp = self._fetch_as_role(Role.READ, url, method="GET")
            assert read_resp.code == HTTPStatus.FORBIDDEN

            unassigned_write = self._fetch_as_role(
                Role.WRITE, url, assigned_cameras=["cam1"], method="GET"
            )
            assert unassigned_write.code == HTTPStatus.FORBIDDEN

            assigned_write = self._fetch_as_role(
                Role.WRITE, url, assigned_cameras=["cam2"], method="GET"
            )
            assert assigned_write.code == HTTPStatus.OK
            assert assigned_write.body == b"ftypmp42"
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)
