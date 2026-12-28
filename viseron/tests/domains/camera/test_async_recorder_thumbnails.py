"""Tests for off-transaction async recorder thumbnails and ThumbnailImage throttling."""

from __future__ import annotations

import datetime
import os
import threading
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any
from unittest.mock import ANY, MagicMock, patch

import cv2
import numpy as np
import pytest
from sqlalchemy import select

from tns.components.storage.models import Recordings, TriggerTypes
from tns.components.storage.tier_handler import _is_temp_staging_file
from tns.const import CAMERA_SEGMENT_DURATION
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
from tns.tns_types import SnapshotDomain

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
    """AbstractRecorder.start() avoids cv2 I/O in DB session and writes HD (1080p-capped) q=82."""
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
    assert recording.thumbnail.shape == (1080, 1920, 3)

    expected_thumb_path = os.path.join(cam.thumbnails_folder, f"{recording.id}.jpg")
    latest_thumb_path = os.path.join(cam.thumbnails_folder, "latest_thumbnail.jpg")
    assert os.path.exists(expected_thumb_path)
    assert os.path.exists(latest_thumb_path)
    saved = cv2.imread(expected_thumb_path)
    assert saved is not None
    assert saved.shape == (1080, 1920, 3)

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
    """Frames already <=THUMBNAIL_MAX_WIDTH are not upscaled."""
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
    assert saved.shape == (720, 1280, 3)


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


def test_start_prefers_shared_frame_over_grab_mainstream_still(
    vis: MockTNS,
    get_db_session: Callable[[], Session],
    tmp_path,
) -> None:
    """When shared_frame is present, start() skips grab_mainstream_still()."""
    cam = _make_camera(str(tmp_path))
    shared_img = np.full((360, 640, 3), 30, dtype=np.uint8)
    hd_img = np.full((1080, 1920, 3), 240, dtype=np.uint8)
    cam.shared_frames = MagicMock()
    cam.shared_frames.get_decoded_frame_rgb.return_value = shared_img
    cam.grab_mainstream_still = MagicMock(return_value=hd_img)
    cam._analytics_snapshot_kinds = ["license_plate"]

    written_snapshots: list[tuple[SnapshotDomain, str | None, np.ndarray]] = []

    def _write_snapshot(frame, domain, _subfolder=None, filename=None):
        written_snapshots.append((domain, filename, frame.copy()))
        return f"/tmp/{domain.value}/{filename}"

    cam.write_snapshot = MagicMock(side_effect=_write_snapshot)
    vis.data["storage"].get_session = get_db_session

    recorder = _ConcreteAsyncRecorder(
        vis, _make_recorder_config(save_to_disk=True), cam
    )
    detected = [DetectedObject("person", 0.91, 0.1, 0.1, 0.5, 0.8, (640, 360))]

    with patch("tns.domains.camera.recorder.draw_objects") as draw_mock:
        recording = recorder.start(
            MagicMock(), detected, TriggerTypes.LICENSE_PLATE
        )
        drain_thumbnail_futures(timeout=5.0)

    cam.grab_mainstream_still.assert_not_called()
    cam.shared_frames.get_decoded_frame_rgb.assert_called_once()
    assert recording.thumbnail is not None
    assert recording.thumbnail.shape == (360, 640, 3)
    assert int(recording.thumbnail.mean()) == 30

    assert len(written_snapshots) == 1
    domain, filename, snap_frame = written_snapshots[0]
    assert domain == SnapshotDomain.LICENSE_PLATE
    assert filename is not None and filename.startswith(f"{recording.id}_")
    assert snap_frame.shape == (360, 640, 3)
    assert int(snap_frame.mean()) == 30
    assert draw_mock.call_count == 2


def test_start_shared_frame_none_uses_grab_mainstream_still_with_empty_objects(
    vis: MockTNS,
    get_db_session: Callable[[], Session],
    tmp_path,
) -> None:
    """When shared_frame is None, grab_mainstream_still() is used with objects=[]."""
    cam = _make_camera(str(tmp_path))
    hd_img = np.full((720, 1280, 3), 180, dtype=np.uint8)
    cam.grab_mainstream_still = MagicMock(return_value=hd_img)
    cam._analytics_snapshot_kinds = ["license_plate"]
    written_snapshots: list[tuple[SnapshotDomain, np.ndarray]] = []
    def _write_hd_snapshot(frame, domain, **_kwargs):
        written_snapshots.append((domain, frame.copy()))
        return "/tmp/snap.jpg"

    cam.write_snapshot = MagicMock(side_effect=_write_hd_snapshot)
    vis.data["storage"].get_session = get_db_session

    recorder = _ConcreteAsyncRecorder(
        vis, _make_recorder_config(save_to_disk=True), cam
    )
    stale_objects = [DetectedObject("person", 0.9, 0.2, 0.2, 0.6, 0.8, (640, 360))]

    with patch("tns.domains.camera.recorder.draw_objects") as draw_mock:
        recording = recorder.start(
            None, stale_objects, TriggerTypes.LICENSE_PLATE
        )
        drain_thumbnail_futures(timeout=5.0)

    cam.grab_mainstream_still.assert_called_once()
    draw_mock.assert_not_called()
    assert recording.thumbnail is not None
    assert recording.thumbnail.shape == (720, 1280, 3)
    assert len(written_snapshots) == 1
    assert written_snapshots[0][0] == SnapshotDomain.LICENSE_PLATE
    assert written_snapshots[0][1].shape == (720, 1280, 3)


def test_refresh_thumbnail_from_clip_does_not_overwrite_existing(
    vis: MockTNS,
    tmp_path,
) -> None:
    """_refresh_thumbnail_from_clip() returns early if <recording_id>.jpg exists."""
    cam = _make_camera(str(tmp_path))
    recorder = _ConcreteAsyncRecorder(
        vis, _make_recorder_config(save_to_disk=True), cam
    )
    existing_thumb = os.path.join(cam.thumbnails_folder, "77.jpg")
    sentinel_bytes = b"existing-thumbnail-do-not-overwrite"
    with open(existing_thumb, "wb") as f:
        f.write(sentinel_bytes)

    clip_path = os.path.join(str(tmp_path), "clip.mp4")
    with open(clip_path, "wb") as f:
        f.write(b"fake-mp4")

    recording = Recording(
        id=77,
        start_time=datetime.datetime(2026, 12, 17, 10, 0, tzinfo=datetime.timezone.utc),
        start_timestamp=1.0,
        end_time=None,
        end_timestamp=None,
        date="2026-12-17",
        thumbnail=None,
        thumbnail_path=existing_thumb,
        clip_path=clip_path,
        objects=[],
        trigger_type=TriggerTypes.OBJECT,
    )

    with patch(
        "tns.domains.camera.recorder.sp.run",
        side_effect=AssertionError("sp.run must not be called when thumb exists"),
    ):
        recorder._refresh_thumbnail_from_clip(recording, clip_path)

    with open(existing_thumb, "rb") as f:
        assert f.read() == sentinel_bytes


@pytest.mark.parametrize(
    ("probed_duration", "expected_seek"),
    [
        (b"25.000000\n", f"{float(5 + CAMERA_SEGMENT_DURATION):.3f}"),
        (b"7.000000\n", "6.500"),
    ],
)
def test_refresh_thumbnail_from_clip_seeks_trigger_offset_without_boxes(
    vis: MockTNS,
    tmp_path,
    probed_duration: bytes,
    expected_seek: str,
) -> None:
    """Missing <id>.jpg seeks near trigger offset (clamped) with objects=[]."""
    cam = _make_camera(str(tmp_path))
    recorder = _ConcreteAsyncRecorder(
        vis, _make_recorder_config(save_to_disk=True), cam
    )

    clip_path = os.path.join(str(tmp_path), "clip.mp4")
    with open(clip_path, "wb") as f:
        f.write(b"fake-mp4")

    sample_frame = np.full((360, 640, 3), 110, dtype=np.uint8)
    ok, encoded = cv2.imencode(".jpg", sample_frame)
    assert ok
    jpeg_bytes = encoded.tobytes()

    commands_seen: list[list[str]] = []

    def fake_sp_run(cmd: list[str], **_kwargs: Any) -> MagicMock:
        commands_seen.append(cmd)
        if "-show_entries" in cmd:
            return MagicMock(returncode=0, stdout=probed_duration)
        return MagicMock(returncode=0, stdout=jpeg_bytes)

    stale_obj = DetectedObject("person", 0.95, 0.1, 0.1, 0.5, 0.9, (640, 360))
    recording = Recording(
        id=88,
        start_time=datetime.datetime(2026, 12, 17, 10, 0, tzinfo=datetime.timezone.utc),
        start_timestamp=1.0,
        end_time=None,
        end_timestamp=None,
        date="2026-12-17",
        thumbnail=None,
        thumbnail_path=None,
        clip_path=clip_path,
        objects=[stale_obj],
        trigger_type=TriggerTypes.OBJECT,
    )

    with (
        patch("tns.domains.camera.recorder.sp.run", side_effect=fake_sp_run),
        patch("tns.domains.camera.recorder.draw_objects") as draw_mock,
    ):
        recorder._refresh_thumbnail_from_clip(recording, clip_path)
        drain_thumbnail_futures(timeout=5.0)

    draw_mock.assert_not_called()
    ffmpeg_cmds = [cmd for cmd in commands_seen if "-ss" in cmd]
    assert len(ffmpeg_cmds) == 1
    ss_idx = ffmpeg_cmds[0].index("-ss")
    assert ffmpeg_cmds[0][ss_idx + 1] == expected_seek

    thumb_path = os.path.join(cam.thumbnails_folder, "88.jpg")
    assert os.path.isfile(thumb_path)
    saved = cv2.imread(thumb_path)
    assert saved is not None
    assert saved.shape == (360, 640, 3)


def test_promote_active_recording_analytics_updates_trigger_thumbnail_and_snapshots(
    vis: MockTNS,
    tmp_path,
) -> None:
    """Active MOTION/OBJECT recordings promote in-place to TRESPASS with fresh frame."""
    cam = _make_camera(str(tmp_path))
    sample_frame = np.full((360, 640, 3), 145, dtype=np.uint8)
    cam.shared_frames = MagicMock()
    cam.shared_frames.get_decoded_frame_rgb.return_value = sample_frame
    cam.config.setdefault("analytics", {})["trespass"] = {"enabled": True}

    recorder = _ConcreteAsyncRecorder(
        vis, _make_recorder_config(save_to_disk=True), cam
    )
    recording = Recording(
        id=42,
        start_time=datetime.datetime(
            2026, 12, 17, 10, 40, tzinfo=datetime.timezone.utc
        ),
        start_timestamp=10.0,
        end_time=None,
        end_timestamp=None,
        date="2026-12-17",
        thumbnail=None,
        thumbnail_path=None,
        clip_path=None,
        objects=[],
        trigger_type=TriggerTypes.OBJECT,
    )
    recorder._active_recording = recording

    mock_session = MagicMock()
    mock_session_cm = MagicMock()
    mock_session_cm.__enter__.return_value = mock_session
    mock_session_cm.__exit__.return_value = False
    recorder._storage = MagicMock()
    recorder._storage.get_session.return_value = mock_session_cm

    frame_obj = object()
    trigger_obj = DetectedObject("person", 0.91, 0.2, 0.2, 0.5, 0.8, (640, 360))

    with (
        patch.object(recorder, "_maybe_write_analytics_snapshots") as snap_mock,
        patch("tns.domains.camera.recorder.link_tripwire_events") as link_mock,
    ):
        promoted = recorder.promote_active_recording_analytics(
            trigger_type=TriggerTypes.TRESPASS,
            shared_frame=frame_obj,
            objects_in_fov=[trigger_obj],
            snapshot_kinds=["trespass"],
        )
        drain_thumbnail_futures(timeout=5.0)

    assert promoted is True
    assert recording.trigger_type == TriggerTypes.TRESPASS
    link_mock.assert_called_once()
    assert link_mock.call_args.args[2] == 42
    mock_session.execute.assert_called_once()
    mock_session.commit.assert_called_once()
    snap_mock.assert_called_once_with(
        recording_id=42,
        start_time=recording.start_time,
        trigger_type=TriggerTypes.TRESPASS,
        hd_frame=ANY,
        objects_in_fov=[trigger_obj],
        trigger_direction=None,
        shared_frame=frame_obj,
    )
    thumb_path = os.path.join(cam.thumbnails_folder, "42.jpg")
    latest_path = os.path.join(cam.thumbnails_folder, "latest_thumbnail.jpg")
    assert os.path.isfile(thumb_path)
    assert os.path.isfile(latest_path)


def test_promote_active_recording_analytics_preserves_manual_recording(
    vis: MockTNS,
    tmp_path,
) -> None:
    """Manual recordings keep trigger_type unchanged while saving analytics snaps."""
    cam = _make_camera(str(tmp_path))
    sample_frame = np.full((360, 640, 3), 120, dtype=np.uint8)
    cam.shared_frames = MagicMock()
    cam.shared_frames.get_decoded_frame_rgb.return_value = sample_frame

    recorder = _ConcreteAsyncRecorder(
        vis, _make_recorder_config(save_to_disk=True), cam
    )
    recording = Recording(
        id=43,
        start_time=datetime.datetime(
            2026, 12, 17, 10, 41, tzinfo=datetime.timezone.utc
        ),
        start_timestamp=20.0,
        end_time=None,
        end_timestamp=None,
        date="2026-12-17",
        thumbnail=None,
        thumbnail_path=None,
        clip_path=None,
        objects=[],
        trigger_type=TriggerTypes.MANUAL,
    )
    recorder._active_recording = recording
    recorder._storage = MagicMock()

    frame_obj = object()
    trigger_obj = DetectedObject("person", 0.88, 0.2, 0.2, 0.5, 0.8, (640, 360))

    with (
        patch.object(recorder, "_maybe_write_analytics_snapshots") as snap_mock,
        patch("tns.domains.camera.recorder.link_tripwire_events") as link_mock,
    ):
        promoted = recorder.promote_active_recording_analytics(
            trigger_type=TriggerTypes.TRESPASS,
            shared_frame=frame_obj,
            objects_in_fov=[trigger_obj],
            snapshot_kinds=["trespass"],
        )
        drain_thumbnail_futures(timeout=5.0)

    assert promoted is True
    assert recording.trigger_type == TriggerTypes.MANUAL
    recorder._storage.get_session.assert_not_called()
    link_mock.assert_called_once()
    snap_mock.assert_called_once()


def test_update_active_recording_objects_thumbnail_keeps_motion_trigger(
    vis: MockTNS,
    tmp_path,
) -> None:
    """MOTION recordings populate bounding-box thumbnails once YOLO spots an object."""
    cam = _make_camera(str(tmp_path))
    sample_frame = np.full((360, 640, 3), 135, dtype=np.uint8)
    cam.shared_frames = MagicMock()
    cam.shared_frames.get_decoded_frame_rgb.return_value = sample_frame

    recorder = _ConcreteAsyncRecorder(
        vis, _make_recorder_config(save_to_disk=True), cam
    )
    recording = Recording(
        id=44,
        start_time=datetime.datetime(
            2026, 12, 17, 10, 42, tzinfo=datetime.timezone.utc
        ),
        start_timestamp=30.0,
        end_time=None,
        end_timestamp=None,
        date="2026-12-17",
        thumbnail=None,
        thumbnail_path=None,
        clip_path=None,
        objects=[],
        trigger_type=TriggerTypes.MOTION,
    )
    recorder._active_recording = recording

    frame_obj = object()
    person_obj = DetectedObject("person", 0.89, 0.25, 0.2, 0.55, 0.85, (640, 360))

    assert (
        recorder.update_active_recording_objects_thumbnail(
            shared_frame=frame_obj,
            objects_in_fov=[person_obj],
        )
        is True
    )
    drain_thumbnail_futures(timeout=5.0)

    assert recording.trigger_type == TriggerTypes.MOTION
    assert recording.objects == [person_obj]
    assert os.path.isfile(os.path.join(cam.thumbnails_folder, "44.jpg"))
    assert os.path.isfile(os.path.join(cam.thumbnails_folder, "latest_thumbnail.jpg"))

    # Subsequent calls do not overwrite once objects are already captured.
    second_obj = DetectedObject("person", 0.72, 0.1, 0.1, 0.3, 0.4, (640, 360))
    assert (
        recorder.update_active_recording_objects_thumbnail(
            shared_frame=object(),
            objects_in_fov=[second_obj],
        )
        is False
    )
    assert recording.objects == [person_obj]


def test_active_analytics_clip_preserves_initial_thumbnail_across_crossings(
    vis: MockTNS,
    tmp_path,
) -> None:
    """Subsequent crossings keep <id>.jpg locked and write unique snapshots."""
    cam = _make_camera(str(tmp_path))
    initial_obj = DetectedObject("person", 0.92, 0.1, 0.1, 0.3, 0.4, (640, 360))
    cross_frame_1 = object()
    cross_frame_2 = object()
    img_1 = np.full((360, 640, 3), 100, dtype=np.uint8)
    img_2 = np.full((360, 640, 3), 200, dtype=np.uint8)
    cam.shared_frames = MagicMock()
    cam.shared_frames.get_decoded_frame_rgb.side_effect = (
        lambda sf: img_1 if sf is cross_frame_1 else img_2
    )

    written_snaps: list[tuple[str, str]] = []

    def _write_snap(frame, domain, _subfolder=None, filename=None):
        snap_dir = os.path.join(str(tmp_path), "snapshots", domain.value)
        os.makedirs(snap_dir, exist_ok=True)
        out = os.path.join(snap_dir, filename or "snap.jpg")
        cv2.imwrite(out, frame)
        written_snaps.append((domain.value, filename or ""))
        return out

    recorder = _ConcreteAsyncRecorder(
        vis, _make_recorder_config(save_to_disk=True), cam
    )
    recording = Recording(
        id=45,
        start_time=datetime.datetime(
            2026, 12, 17, 11, 0, 0, tzinfo=datetime.timezone.utc
        ),
        start_timestamp=40.0,
        end_time=None,
        end_timestamp=None,
        date="2026-12-17",
        thumbnail=None,
        thumbnail_path=None,
        clip_path=None,
        objects=[initial_obj],
        trigger_type=TriggerTypes.TRESPASS,
    )
    recorder._active_recording = recording
    recorder._storage = MagicMock()

    thumb_path = os.path.join(cam.thumbnails_folder, "45.jpg")
    with open(thumb_path, "wb") as f:
        f.write(b"initial-clip-thumbnail")

    cross_obj_1 = DetectedObject("person", 0.85, 0.2, 0.2, 0.4, 0.7, (640, 360))
    cross_obj_2 = DetectedObject("person", 0.87, 0.5, 0.2, 0.7, 0.8, (640, 360))
    bystander = DetectedObject("person", 0.81, 0.8, 0.3, 0.9, 0.7, (640, 360))

    with (
        patch.object(cam, "write_snapshot", side_effect=_write_snap),
        patch("tns.domains.camera.recorder.link_tripwire_events") as link_mock,
    ):
        assert (
            recorder.promote_active_recording_analytics(
                trigger_type=TriggerTypes.LICENSE_PLATE,
                shared_frame=cross_frame_1,
                objects_in_fov=[cross_obj_1, bystander],
                snapshot_kinds=["license_plate", "trespass", "people_counter"],
                capture_time=datetime.datetime(
                    2026, 12, 17, 11, 0, 4, 123000, tzinfo=datetime.timezone.utc
                ),
            )
            is True
        )
        assert (
            recorder.promote_active_recording_analytics(
                trigger_type=TriggerTypes.LICENSE_PLATE,
                shared_frame=cross_frame_2,
                objects_in_fov=[cross_obj_2, bystander],
                snapshot_kinds=["license_plate", "trespass", "people_counter"],
                capture_time=datetime.datetime(
                    2026, 12, 17, 11, 0, 4, 456000, tzinfo=datetime.timezone.utc
                ),
            )
            is True
        )
        drain_thumbnail_futures(timeout=5.0)

    # Initial clip thumbnail and objects stay untouched.
    with open(thumb_path, "rb") as f:
        assert f.read() == b"initial-clip-thumbnail"
    assert recording.objects == [initial_obj]
    assert recording.trigger_type == TriggerTypes.TRESPASS
    recorder._storage.get_session.assert_not_called()
    assert link_mock.call_count == 2

    plate_files = sorted(f for dom, f in written_snaps if dom == "license_plate")
    # Tripwire kinds are saved at the crossing by tripwire_capture, not here.
    assert {dom for dom, _f in written_snaps} == {"license_plate"}
    assert len(plate_files) == 2
    assert plate_files[0] != plate_files[1]
    assert plate_files[0].startswith("45_11-00-04_123_")
    assert plate_files[1].startswith("45_11-00-04_456_")
