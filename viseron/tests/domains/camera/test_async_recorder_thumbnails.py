"""Tests for off-transaction async recorder thumbnails and ThumbnailImage throttling."""

from __future__ import annotations

import datetime
import os
import threading
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, patch

import cv2
import numpy as np
import pytest
from sqlalchemy import select

from tns.components.storage.models import Recordings, TriggerTypes
from tns.components.storage.tier_handler import _is_temp_staging_file
from tns.domains.camera.const import (
    CONFIG_CREATE_EVENT_CLIP,
    CONFIG_FILENAME_PATTERN,
    CONFIG_IDLE_TIMEOUT,
    CONFIG_LOOKBACK,
    CONFIG_MAX_RECORDING_TIME,
    CONFIG_RECORDER,
    CONFIG_SAVE_TO_DISK,
    CONFIG_THUMBNAIL,
)
from tns.domains.camera.entity.image import ThumbnailImage
from tns.domains.camera.recorder import (
    THUMBNAIL_JPEG_QUALITY,
    THUMBNAIL_MAX_WIDTH,
    AbstractRecorder,
    EventRecorderData,
    Recording,
    drain_thumbnail_futures,
    shutdown_thumbnail_executor,
)
from tns.domains.object_detector.detected_object import DetectedObject
from tns.events import Event

from tests.common import MockCamera

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

    from sqlalchemy.orm import Session

    from tests.conftest import MockTNS


class _ConcreteAsyncRecorder(AbstractRecorder):
    """Concrete AbstractRecorder subclass for unit tests."""

    def __init__(
        self, vis: MockTNS, config: dict[str, Any], camera: MockCamera
    ) -> None:
        super().__init__(vis, "test", config, camera)

    def _start(self, recording, shared_frame, objects_in_fov) -> None:
        pass

    def _stop(self, recording) -> None:
        pass


def _make_recorder_config(*, save_to_disk: bool = True) -> dict[str, Any]:
    """Return a minimal valid recorder config dict."""
    return {
        CONFIG_RECORDER: {
            CONFIG_LOOKBACK: 5,
            CONFIG_IDLE_TIMEOUT: 10,
            CONFIG_MAX_RECORDING_TIME: 300,
            CONFIG_FILENAME_PATTERN: "%H-%M-%S",
            CONFIG_CREATE_EVENT_CLIP: False,
            CONFIG_THUMBNAIL: {CONFIG_SAVE_TO_DISK: save_to_disk},
        }
    }


def _make_camera(
    base_dir: str, *, cached_snapshot_path: str | None = None
) -> MockCamera:
    """Create a MockCamera wired with filesystem directories under base_dir."""
    thumbs_dir = os.path.join(base_dir, "thumbnails")
    os.makedirs(thumbs_dir, exist_ok=True)
    cam = MockCamera(identifier="cam_async_test")
    cam.thumbnails_folder = thumbs_dir
    cam.event_clips_folder = os.path.join(base_dir, "event_clips")
    cam.segments_folder = os.path.join(base_dir, "segments")
    cam.temp_segments_folder = os.path.join(base_dir, "temp_segments")
    cam.get_cached_snapshot_path = MagicMock(return_value=cached_snapshot_path)
    return cam


@pytest.fixture(autouse=True)
def _cleanup_thumbnail_executor() -> Generator[None, None, None]:
    """Ensure thumbnail executor drains and shuts down cleanly per test."""
    yield
    drain_thumbnail_futures(timeout=5.0)
    shutdown_thumbnail_executor(wait=True)


def test_start_commits_without_cv2_imwrite_in_session_and_downscales(
    vis: MockTNS,
    get_db_session: Callable[[], Session],
    tmp_path,
) -> None:
    """AbstractRecorder.start() avoids cv2 I/O in DB session and writes <=640px q=82."""
    cam = _make_camera(str(tmp_path))
    full_frame = np.full((1080, 1920, 3), 128, dtype=np.uint8)
    cam.shared_frames = MagicMock()
    cam.shared_frames.get_decoded_frame_rgb.return_value = full_frame

    in_session = {"active": False}
    imwrite_observations: list[tuple[bool, str, Any]] = []
    real_imwrite = cv2.imwrite

    @contextmanager
    def tracked_session() -> Generator[Session, None, None]:
        with get_db_session() as session:
            in_session["active"] = True
            try:
                yield session
            finally:
                in_session["active"] = False

    def spy_imwrite(filename: str, img: np.ndarray, params=None) -> bool:
        imwrite_observations.append((in_session["active"], filename, params))
        return real_imwrite(filename, img, params)

    vis.data["storage"].get_session = tracked_session
    recorder = _ConcreteAsyncRecorder(
        vis, _make_recorder_config(save_to_disk=True), cam
    )
    detected = [DetectedObject("person", 0.92, 0.1, 0.1, 0.5, 0.8, (1920, 1080))]

    with patch("tns.domains.camera.recorder.cv2.imwrite", side_effect=spy_imwrite):
        recording = recorder.start(MagicMock(), detected, TriggerTypes.OBJECT)
        assert cam.shared_frames.get_decoded_frame_rgb.called
        drain_thumbnail_futures(timeout=5.0)

    assert imwrite_observations, "Expected async cv2.imwrite calls"
    for was_in_session, staging_path, params in imwrite_observations:
        assert was_in_session is False
        assert _is_temp_staging_file(staging_path)
        assert params == [int(cv2.IMWRITE_JPEG_QUALITY), THUMBNAIL_JPEG_QUALITY]

    assert recording.thumbnail is not None
    assert recording.thumbnail.shape == (360, THUMBNAIL_MAX_WIDTH, 3)

    expected_thumb_path = os.path.join(cam.thumbnails_folder, f"{recording.id}.jpg")
    latest_thumb_path = os.path.join(cam.thumbnails_folder, "latest_thumbnail.jpg")
    assert os.path.exists(expected_thumb_path)
    assert os.path.exists(latest_thumb_path)
    saved = cv2.imread(expected_thumb_path)
    assert saved is not None
    assert saved.shape == (360, THUMBNAIL_MAX_WIDTH, 3)

    with get_db_session() as session:
        row = session.execute(
            select(Recordings).where(Recordings.id == recording.id)
        ).scalar_one()
        assert row.thumbnail_path == expected_thumb_path


def test_start_keeps_small_frame_dimensions(
    vis: MockTNS,
    get_db_session: Callable[[], Session],
    tmp_path,
) -> None:
    """Frames already <=640px wide are not upscaled."""
    cam = _make_camera(str(tmp_path))
    small_frame = np.full((270, 480, 3), 64, dtype=np.uint8)
    cam.shared_frames = MagicMock()
    cam.shared_frames.get_decoded_frame_rgb.return_value = small_frame
    vis.data["storage"].get_session = get_db_session

    recorder = _ConcreteAsyncRecorder(
        vis, _make_recorder_config(save_to_disk=False), cam
    )
    recording = recorder.start(MagicMock(), [], TriggerTypes.MOTION)
    drain_thumbnail_futures(timeout=5.0)

    assert recording.thumbnail is not None
    assert recording.thumbnail.shape == (270, 480, 3)
    assert recording.thumbnail_path is None
    assert os.path.exists(os.path.join(cam.thumbnails_folder, f"{recording.id}.jpg"))
    assert not os.path.exists(
        os.path.join(cam.thumbnails_folder, "latest_thumbnail.jpg")
    )


def test_start_shared_frame_none_uses_cached_snapshot_off_thread(
    vis: MockTNS,
    get_db_session: Callable[[], Session],
    tmp_path,
) -> None:
    """shared_frame=None falls back to cached latest_snapshot.jpg off-thread."""
    snapshot_path = os.path.join(str(tmp_path), "snapshots", "latest_snapshot.jpg")
    os.makedirs(os.path.dirname(snapshot_path), exist_ok=True)
    cached_img = np.full((720, 1280, 3), 200, dtype=np.uint8)
    assert cv2.imwrite(snapshot_path, cached_img)

    cam = _make_camera(str(tmp_path), cached_snapshot_path=snapshot_path)
    vis.data["storage"].get_session = get_db_session
    recorder = _ConcreteAsyncRecorder(
        vis, _make_recorder_config(save_to_disk=True), cam
    )

    caller_thread_id = threading.get_ident()
    imread_threads: list[int] = []
    real_imread = cv2.imread

    def spy_imread(path: str, *args: Any, **kwargs: Any) -> np.ndarray | None:
        imread_threads.append(threading.get_ident())
        return real_imread(path, *args, **kwargs)

    with patch("tns.domains.camera.recorder.cv2.imread", side_effect=spy_imread):
        recording = recorder.start(None, [], TriggerTypes.MOTION)
        assert recording.thumbnail is None
        drain_thumbnail_futures(timeout=5.0)

    assert imread_threads, "Expected cv2.imread to load cached snapshot"
    assert all(tid != caller_thread_id for tid in imread_threads)

    thumb_path = os.path.join(cam.thumbnails_folder, f"{recording.id}.jpg")
    latest_path = os.path.join(cam.thumbnails_folder, "latest_thumbnail.jpg")
    assert os.path.exists(thumb_path)
    assert os.path.exists(latest_path)
    saved = real_imread(thumb_path)
    assert saved is not None
    assert saved.shape == (360, THUMBNAIL_MAX_WIDTH, 3)


def test_start_shared_frame_none_cold_cache_skips_write_cleanly(
    vis: MockTNS,
    get_db_session: Callable[[], Session],
    tmp_path,
) -> None:
    """shared_frame=None without cached snapshot succeeds and skips disk image write."""
    missing_snapshot = os.path.join(str(tmp_path), "snapshots", "latest_snapshot.jpg")
    cam = _make_camera(str(tmp_path), cached_snapshot_path=missing_snapshot)
    vis.data["storage"].get_session = get_db_session
    recorder = _ConcreteAsyncRecorder(
        vis, _make_recorder_config(save_to_disk=True), cam
    )

    recording = recorder.start(None, [], TriggerTypes.MOTION)
    drain_thumbnail_futures(timeout=5.0)

    assert recording.thumbnail is None
    assert not os.path.exists(
        os.path.join(cam.thumbnails_folder, f"{recording.id}.jpg")
    )
    assert not os.path.exists(
        os.path.join(cam.thumbnails_folder, "latest_thumbnail.jpg")
    )


def test_latest_thumbnail_single_flight_coalescing(
    vis: MockTNS,
    get_db_session: Callable[[], Session],
    tmp_path,
) -> None:
    """Rapid bursts coalesce latest_thumbnail.jpg writes single-flight per camera."""
    cam = _make_camera(str(tmp_path))
    cam.shared_frames = MagicMock()
    vis.data["storage"].get_session = get_db_session
    recorder = _ConcreteAsyncRecorder(
        vis, _make_recorder_config(save_to_disk=True), cam
    )

    first_latest_started = threading.Event()
    release_first_latest = threading.Event()
    latest_writes: list[str] = []
    real_imwrite = cv2.imwrite

    def blocked_imwrite(filename: str, img: np.ndarray, params=None) -> bool:
        if "latest_thumbnail.jpg" in os.path.basename(filename):
            latest_writes.append(filename)
            if len(latest_writes) == 1:
                first_latest_started.set()
                release_first_latest.wait(timeout=3.0)
        return real_imwrite(filename, img, params)

    with patch("tns.domains.camera.recorder.cv2.imwrite", side_effect=blocked_imwrite):
        for val in (20, 60, 100, 140, 220):
            cam.shared_frames.get_decoded_frame_rgb.return_value = np.full(
                (360, 640, 3), val, dtype=np.uint8
            )
            recorder.start(MagicMock(), [], TriggerTypes.MOTION)
            if val == 20:
                assert first_latest_started.wait(timeout=3.0)

        release_first_latest.set()
        drain_thumbnail_futures(timeout=5.0)

    assert len(latest_writes) <= 2
    latest_path = os.path.join(cam.thumbnails_folder, "latest_thumbnail.jpg")
    final_latest = cv2.imread(latest_path)
    assert final_latest is not None
    assert int(final_latest.mean()) > 200


def test_extend_or_reopen_recording_clears_end_time_and_restores_active(
    vis: MockTNS,
    get_db_session: Callable[[], Session],
    tmp_path,
) -> None:
    """extend_or_reopen_recording() clears end_time in DB and restores active state."""
    cam = _make_camera(str(tmp_path))
    vis.data["storage"].get_session = get_db_session
    recorder = _ConcreteAsyncRecorder(
        vis, _make_recorder_config(save_to_disk=True), cam
    )

    rec = recorder.start(None, [], TriggerTypes.MOTION)
    recorder.stop(rec)
    assert recorder.is_recording is False
    assert recorder.active_recording is None

    reopened = recorder.extend_or_reopen_recording(rec.id)
    assert reopened is True
    assert recorder.is_recording is True
    assert recorder.active_recording is not None
    assert recorder.active_recording.id == rec.id
    assert recorder.active_recording.end_time is None

    with get_db_session() as session:
        row = session.execute(
            select(Recordings).where(Recordings.id == rec.id)
        ).scalar_one()
        assert row.end_time is None

    assert recorder.extend_or_reopen_recording(999999) is False


def test_thumbnail_image_throttles_set_state_to_two_seconds(vis: MockTNS) -> None:
    """ThumbnailImage updates attributes immediately while throttling WS broadcasts."""
    cam = MockCamera(identifier="cam_thumb_throttle")
    entity = ThumbnailImage(vis, cam)
    entity.entity_id = "image.cam_thumb_throttle_latest_thumbnail"
    entity.vis = vis

    set_state_mock = MagicMock()
    vis.states.set_state = set_state_mock  # type: ignore[method-assign]

    t_base = datetime.datetime(2026, 12, 14, 12, 0, tzinfo=datetime.timezone.utc)
    clock = {"now": 100.0}

    def fake_monotonic() -> float:
        return clock["now"]

    def make_event(rec_id: int, img_val: int) -> Event[EventRecorderData]:
        rec = Recording(
            id=rec_id,
            start_time=t_base + datetime.timedelta(seconds=rec_id),
            start_timestamp=t_base.timestamp() + rec_id,
            end_time=None,
            end_timestamp=None,
            date="2026-12-14",
            thumbnail=np.full((10, 10, 3), img_val, dtype=np.uint8),
            thumbnail_path=f"/thumbs/{rec_id}.jpg",
            clip_path=None,
            objects=[],
            trigger_type=TriggerTypes.MOTION,
        )
        return Event("topic", EventRecorderData(camera=cam, recording=rec), 1.0)

    with patch(
        "tns.domains.camera.entity.image.time.monotonic", side_effect=fake_monotonic
    ):
        entity.handle_event(make_event(1, 10))
        assert set_state_mock.call_count == 1
        assert entity.extra_attributes["thumbnail_path"] == "/thumbs/1.jpg"

        clock["now"] = 100.8
        entity.handle_event(make_event(2, 50))
        assert set_state_mock.call_count == 1
        assert entity.extra_attributes["thumbnail_path"] == "/thumbs/2.jpg"
        assert entity.image is not None
        assert int(entity.image[0, 0, 0]) == 50

        clock["now"] = 102.1
        entity.handle_event(make_event(3, 90))
        assert set_state_mock.call_count == 2
        assert entity.extra_attributes["thumbnail_path"] == "/thumbs/3.jpg"
