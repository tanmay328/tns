"""Tests for the camera domain."""

from __future__ import annotations

import datetime
import os
import subprocess
from types import MethodType, SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, patch

import cv2
import numpy as np
import pytest
from apscheduler.jobstores.base import JobLookupError

from tns.components.storage.models import TriggerTypes
from tns.domains.camera import AbstractCamera
from tns.domains.camera.const import DEFAULT_OUTPUT_FPS
from tns.domains.camera.entity.sensor import CameraNotificationsPausedSensor
from tns.domains.camera.shared_frames import SharedFrame
from tns.helpers.platform import find_ffmpeg_binary
from tns.tns_types import SnapshotDomain

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    import numpy.typing as npt


RESOLUTION = (1920, 1080)
SNAPSHOTS_FOLDER = "/snapshots/face_recognition/test_camera"


def _calculate_output_fps(scan_fps: list[int]) -> int:
    """Run AbstractCamera.calculate_output_fps against a lightweight stub.

    Using a SimpleNamespace as ``self`` avoids the heavy camera ``__init__`` and
    the abstract ``output_fps`` property while still exercising the real logic.
    """
    stub = SimpleNamespace(output_fps=None)
    scanners = [SimpleNamespace(scan_fps=fps) for fps in scan_fps]
    AbstractCamera.calculate_output_fps(stub, scanners)  # type: ignore[arg-type]
    return stub.output_fps


class TestCalculateOutputFps:
    """Tests for AbstractCamera.calculate_output_fps."""

    def test_no_scanners_uses_default_output_fps(self):
        """No scanners -> output fps falls back to the default."""
        assert _calculate_output_fps([]) == DEFAULT_OUTPUT_FPS

    def test_single_scanner_uses_its_scan_fps(self):
        """Single scanner -> output fps equals its scan fps."""
        assert _calculate_output_fps([5]) == 5

    @pytest.mark.parametrize(
        ("scan_fps", "expected"),
        [
            ([1, 5, 3], 5),
            ([10, 2], 10),
            ([4, 4], 4),
        ],
    )
    def test_multiple_scanners_use_highest_scan_fps(
        self, scan_fps: list[int], expected: int
    ):
        """Multiple scanners -> output fps equals the highest scan fps."""
        assert _calculate_output_fps(scan_fps) == expected


@pytest.mark.parametrize(
    ("is_recording", "trigger_type", "expected"),
    [
        pytest.param(False, None, False, id="idle"),
        pytest.param(True, TriggerTypes.MANUAL, True, id="manual"),
        pytest.param(True, TriggerTypes.OBJECT, False, id="object_event"),
        pytest.param(True, TriggerTypes.MOTION, False, id="motion_event"),
    ],
)
def test_is_manual_recording(
    is_recording: bool, trigger_type: TriggerTypes | None, expected: bool
) -> None:
    """Only a manually triggered recording counts as a manual recording.

    The frontend reads the value from as_dict, so check it is exposed there too.
    """
    active_recording = (
        SimpleNamespace(trigger_type=trigger_type) if trigger_type else None
    )
    stub = MagicMock(
        is_recording=is_recording,
        recorder=SimpleNamespace(active_recording=active_recording),
    )
    assert AbstractCamera.is_manual_recording.fget(stub) is expected  # type: ignore[attr-defined]

    stub.is_manual_recording = expected
    assert AbstractCamera.as_dict(stub)["is_manual_recording"] is expected


@pytest.mark.parametrize(
    "ability", ["can_record_sub_stream", "records_sub_stream", "saves_video_unchanged"]
)
def test_other_components_need_no_change(ability: str) -> None:
    """A camera that knows nothing of the two streams is never switched."""
    assert getattr(AbstractCamera, ability).fget(MagicMock()) is False
    with pytest.raises(NotImplementedError):
        AbstractCamera.record_sub_stream(MagicMock(), True)


@pytest.mark.parametrize(
    ("method", "expected_order"),
    [
        pytest.param(
            AbstractCamera.start_camera,
            ["fragmenter.start", "_start_camera"],
            id="start_camera",
        ),
        pytest.param(
            AbstractCamera.stop_camera,
            ["_stop_camera", "fragmenter.stop"],
            id="stop_camera",
        ),
    ],
)
def test_fragmenter_follows_camera_lifecycle(
    method: Callable[[AbstractCamera], None], expected_order: list[str]
) -> None:
    """The fragmenter runs only while the camera does, so no process is left behind.

    It starts before the stream so segments are picked up right away, and stops
    after the stream so no new segments are written without a fragmenter.
    """
    stub = MagicMock(_recording_writers_paused=False, unloading=False)

    method(stub)

    calls = [name for name, _, _ in stub.mock_calls if name in expected_order]
    assert calls == expected_order


def _build_snapshot_frame(
    frame: npt.NDArray[np.uint8], **kwargs
) -> npt.NDArray[np.uint8]:
    """Run AbstractCamera.build_snapshot_frame against a lightweight stub."""
    stub = SimpleNamespace(
        _annotate_snapshot=AbstractCamera._annotate_snapshot,
        shared_frames=SimpleNamespace(
            get_decoded_frame_rgb=lambda _shared_frame: frame
        ),
        resolution=RESOLUTION,
    )
    return AbstractCamera.build_snapshot_frame(
        stub,  # type: ignore[arg-type]
        MagicMock(spec=SharedFrame),
        **kwargs,
    )


def _write_snapshot(frame: npt.NDArray[np.uint8], **kwargs) -> tuple[str, MagicMock]:
    """Run AbstractCamera.write_snapshot against a lightweight stub."""
    stub = SimpleNamespace(
        _get_folder=lambda _domain: SNAPSHOTS_FOLDER,
        _logger=MagicMock(),
    )
    with (
        patch("tns.domains.camera.cv2.imwrite") as mock_imwrite,
        patch("tns.domains.camera.create_directory"),
    ):
        path = AbstractCamera.write_snapshot(
            stub,  # type: ignore[arg-type]
            frame,
            SnapshotDomain.FACE_RECOGNITION,
            **kwargs,
        )
    return path, mock_imwrite


class TestBuildSnapshotFrame:
    """Tests for AbstractCamera.build_snapshot_frame."""

    def test_plain_frame_is_returned_unchanged(self) -> None:
        """No annotations -> the decoded frame is returned as-is."""
        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)

        assert _build_snapshot_frame(frame) is frame

    def test_detected_object_is_drawn(self) -> None:
        """A detected object is drawn onto the frame."""
        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        detected_object = MagicMock()

        with patch("tns.domains.camera.draw_objects") as mock_draw_objects:
            result = _build_snapshot_frame(frame, detected_object=detected_object)

        mock_draw_objects.assert_called_once_with(
            frame, [detected_object], resolution=(1920, 1080), show_filter=False
        )
        assert result is frame

    def test_bbox_is_annotated_with_absolute_coords(self) -> None:
        """A relative bbox is annotated using absolute coordinates."""
        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)

        with patch("tns.domains.camera.annotate_frame") as mock_annotate_frame:
            _build_snapshot_frame(frame, bbox=(0.1, 0.1, 0.2, 0.2), text="ABC123 90%")

        mock_annotate_frame.assert_called_once_with(
            frame, (192, 108, 384, 216), "ABC123 90%"
        )

    def test_zoom_crops_the_frame(self) -> None:
        """Zoom coordinates crop the frame down to the zoomed region."""
        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)

        result = _build_snapshot_frame(frame, zoom_coordinates=(0.1, 0.1, 0.2, 0.2))

        # zoom_boundingbox enforces a 300px minimum crop size
        assert result.shape == (300, 300, 3)


class TestGrabMainstreamStill:
    """Tests for AbstractCamera.grab_mainstream_still HD snapshot source."""

    def test_prefers_segment_frame_over_go2rtc(self) -> None:
        """Newest mainstream segment is used before go2rtc JPEG."""
        hd = np.zeros((1080, 1920, 3), dtype=np.uint8)
        stub = SimpleNamespace(
            identifier="cam_1",
            _logger=MagicMock(),
            _newest_mainstream_segment_path=lambda: "/segments/cam_1/chunk.mp4",
            _ffmpeg_still_from_source=MagicMock(return_value=hd),
            _still_from_go2rtc_jpeg=MagicMock(return_value=None),
            _still_from_go2rtc_restream=MagicMock(return_value=None),
        )

        result = AbstractCamera.grab_mainstream_still(stub)  # type: ignore[arg-type]

        assert result is hd
        stub._ffmpeg_still_from_source.assert_called_once_with(
            "/segments/cam_1/chunk.mp4", from_file=True
        )
        stub._still_from_go2rtc_jpeg.assert_not_called()

    def test_falls_back_to_go2rtc_when_no_segment(self) -> None:
        """go2rtc JPEG is used when no segment file is available."""
        hd = np.zeros((720, 1280, 3), dtype=np.uint8)
        stub = SimpleNamespace(
            identifier="cam_1",
            _logger=MagicMock(),
            _newest_mainstream_segment_path=lambda: None,
            _ffmpeg_still_from_source=MagicMock(return_value=None),
            _still_from_go2rtc_jpeg=MagicMock(return_value=hd),
            _still_from_go2rtc_restream=MagicMock(return_value=None),
        )

        result = AbstractCamera.grab_mainstream_still(stub)  # type: ignore[arg-type]

        assert result is hd
        stub._still_from_go2rtc_jpeg.assert_called_once()


def test_still_of_a_piece_that_does_not_start_at_zero(tmp_path: Path) -> None:
    """Pieces carry the time since the recorder started."""
    ffmpeg = find_ffmpeg_binary()
    if not ffmpeg:
        pytest.skip("FFmpeg is not installed")
    piece = str(tmp_path / "piece.mp4")
    subprocess.run(  # noqa: S603
        [
            *(ffmpeg, "-v", "error", "-f", "lavfi", "-i", "testsrc=s=64x36:r=10:d=3"),
            *("-c:v", "mpeg4", "-output_ts_offset", "150", "-avoid_negative_ts"),
            *("disabled", "-movflags", "+frag_keyframe+empty_moov", piece),
        ],
        check=True,
    )
    stub = SimpleNamespace(
        _logger=MagicMock(), _decode_jpeg_bytes=AbstractCamera._decode_jpeg_bytes
    )
    still = AbstractCamera._ffmpeg_still_from_source(
        stub,  # type: ignore[arg-type]
        piece,
        from_file=True,
    )
    assert still is not None
    assert still.shape == (36, 64, 3)


class TestCacheRecordedPicture:
    """Tests for the picture of cameras that only record."""

    @staticmethod
    def _camera(folder: Path, piece: Path | None, frame: Any) -> Any:
        camera = SimpleNamespace(
            snapshots_folder=str(folder),
            still_image_available=False,
            _newest_mainstream_segment_path=lambda: str(piece) if piece else None,
            _ffmpeg_still_from_source=MagicMock(return_value=frame),
        )
        for name in (
            "get_cached_snapshot_path",
            "cache_latest_snapshot",
            "cached_snapshot_time",
        ):
            setattr(camera, name, MethodType(getattr(AbstractCamera, name), camera))
        return camera

    def test_takes_the_time_and_size_for_a_card(self, tmp_path: Path) -> None:
        """A new piece gives one new picture, an old one none."""
        piece = tmp_path / "piece.mp4"
        piece.touch()
        os.utime(piece, (1_700_000_000, 1_700_000_000))
        camera = self._camera(tmp_path, piece, np.zeros((1080, 1920, 3), np.uint8))
        assert AbstractCamera.cache_recorded_picture(camera) is True
        assert camera.cached_snapshot_time() == 1_700_000_000
        assert camera.still_image_available is True
        picture = cv2.imread(camera.get_cached_snapshot_path())
        assert picture.shape == (360, 640, 3)

        assert AbstractCamera.cache_recorded_picture(camera) is False
        camera._ffmpeg_still_from_source.assert_called_once()

    def test_without_a_usable_recording(self, tmp_path: Path) -> None:
        """Nothing recorded yet, or a broken piece."""
        assert not AbstractCamera.cache_recorded_picture(
            self._camera(tmp_path, None, None)
        )
        piece = tmp_path / "piece.mp4"
        piece.touch()
        camera = self._camera(tmp_path, piece, None)
        assert not AbstractCamera.cache_recorded_picture(camera)
        assert camera.cached_snapshot_time() is None


class TestWriteSnapshot:
    """Tests for AbstractCamera.write_snapshot."""

    @pytest.mark.parametrize(
        ("kwargs", "expected_path"),
        [
            pytest.param(
                {"filename": "snapshot.jpg"},
                os.path.join(SNAPSHOTS_FOLDER, "snapshot.jpg"),
                id="fixed_filename",
            ),
            pytest.param(
                {"subfolder": "alice", "filename": "snapshot.jpg"},
                os.path.join(SNAPSHOTS_FOLDER, "alice", "snapshot.jpg"),
                id="subfolder",
            ),
            pytest.param(
                {"filename": "latest_snapshot.jpg"},
                os.path.join(SNAPSHOTS_FOLDER, "latest_snapshot.jpg"),
                id="latest_snapshot_stays_in_domain_root",
            ),
        ],
    )
    def test_path_is_built_from_folder_subfolder_and_filename(
        self, kwargs: dict[str, str], expected_path: str
    ) -> None:
        """The returned path combines the domain folder, subfolder and filename."""
        frame = np.zeros((10, 10, 3), dtype=np.uint8)

        path, mock_imwrite = _write_snapshot(frame, **kwargs)

        assert path == expected_path
        mock_imwrite.assert_called_once_with(path, frame, [1, 100])

    def test_filename_is_generated_when_not_given(self) -> None:
        """Without a filename a unique one is generated in the domain folder."""
        frame = np.zeros((10, 10, 3), dtype=np.uint8)

        first, _ = _write_snapshot(frame)
        second, _ = _write_snapshot(frame)

        assert first.startswith(os.path.join(SNAPSHOTS_FOLDER, ""))
        assert first.endswith(".jpg")
        assert first != second


@pytest.mark.parametrize(
    ("timelapse_folder", "expected"),
    [
        pytest.param("/timelapse/test_camera", True, id="enabled"),
        pytest.param(None, False, id="disabled"),
    ],
)
def test_as_dict_exposes_timelapse(
    timelapse_folder: str | None, expected: bool
) -> None:
    """The frontend uses the flag to decide whether to show the timelapse page."""
    camera = MagicMock()
    camera.resolution = RESOLUTION
    camera.mainstream_resolution = RESOLUTION
    camera.timelapse_folder = timelapse_folder

    assert AbstractCamera.as_dict(camera)["timelapse"] is expected


NOW = datetime.datetime(2026, 1, 1, 12, 0, tzinfo=datetime.timezone.utc)


class _NotificationsStub:
    """Carries only the camera's notification pause logic."""

    notifications_paused = AbstractCamera.notifications_paused
    notifications_paused_until = AbstractCamera.notifications_paused_until
    pause_notifications = AbstractCamera.pause_notifications
    resume_notifications = AbstractCamera.resume_notifications
    _cancel_notifications_resume_job = (
        AbstractCamera._cancel_notifications_resume_job  # noqa: SLF001
    )

    def __init__(self) -> None:
        self._vis = MagicMock()
        self._logger = MagicMock()
        self._notifications_paused = False
        self._notifications_paused_until: datetime.datetime | None = None
        self._notifications_resume_job = None
        self._notifications_paused_entity = MagicMock()


def _sensor_state(camera: _NotificationsStub) -> str:
    sensor = SimpleNamespace(_camera=camera)
    return CameraNotificationsPausedSensor.state.fget(sensor)


@pytest.fixture(name="utcnow")
def fixture_utcnow():
    """Freeze the camera domain's clock at NOW."""
    with patch("tns.domains.camera.utcnow", return_value=NOW) as mock_utcnow:
        yield mock_utcnow


@pytest.mark.usefixtures("utcnow")
class TestNotificationsPause:
    """Tests for pausing camera notifications."""

    def test_not_paused_by_default(self) -> None:
        """A new camera sends notifications."""
        camera = _NotificationsStub()

        assert camera.notifications_paused is False
        assert camera.notifications_paused_until is None
        assert _sensor_state(camera) == "off"

    def test_pause_until_time(self) -> None:
        """A timed pause schedules its own resume."""
        camera = _NotificationsStub()

        camera.pause_notifications(NOW + datetime.timedelta(minutes=15))

        until = NOW + datetime.timedelta(minutes=15)
        assert camera.notifications_paused is True
        assert camera.notifications_paused_until == until
        assert _sensor_state(camera) == until.isoformat()
        camera._vis.background_scheduler.add_job.assert_called_once_with(
            camera.resume_notifications, "date", run_date=until
        )
        camera._notifications_paused_entity.set_state.assert_called_once()

    def test_pause_until_resumed(self) -> None:
        """A pause without an end lasts until resumed."""
        camera = _NotificationsStub()

        camera.pause_notifications()

        assert camera.notifications_paused is True
        assert camera.notifications_paused_until is None
        assert _sensor_state(camera) == "on"
        camera._vis.background_scheduler.add_job.assert_not_called()

    def test_resume(self) -> None:
        """Resuming clears the pause and cancels the resume job."""
        camera = _NotificationsStub()
        camera.pause_notifications(NOW + datetime.timedelta(minutes=15))
        job = camera._vis.background_scheduler.add_job.return_value

        camera.resume_notifications()

        assert camera.notifications_paused is False
        assert camera.notifications_paused_until is None
        job.remove.assert_called_once()
        assert camera._notifications_paused_entity.set_state.call_count == 2

    def test_repause_replaces_resume_job(self) -> None:
        """Pausing again cancels the earlier resume job."""
        camera = _NotificationsStub()
        first_job, second_job = MagicMock(), MagicMock()
        camera._vis.background_scheduler.add_job.side_effect = [
            first_job,
            second_job,
        ]

        camera.pause_notifications(NOW + datetime.timedelta(minutes=15))
        camera.pause_notifications(NOW + datetime.timedelta(hours=1))

        first_job.remove.assert_called_once()
        assert camera._notifications_resume_job is second_job
        assert camera.notifications_paused_until == NOW + datetime.timedelta(hours=1)

    def test_resume_after_job_ran(self) -> None:
        """A resume job that already ran is not an error."""
        camera = _NotificationsStub()
        camera.pause_notifications(NOW + datetime.timedelta(minutes=15))
        job = camera._vis.background_scheduler.add_job.return_value
        job.remove.side_effect = JobLookupError("gone")

        camera.resume_notifications()

        assert camera.notifications_paused is False

    def test_expired_pause_is_not_paused(self, utcnow: MagicMock) -> None:
        """A pause past its deadline no longer applies, even before the job runs."""
        camera = _NotificationsStub()
        camera.pause_notifications(NOW + datetime.timedelta(minutes=15))

        utcnow.return_value = NOW + datetime.timedelta(minutes=15)

        assert camera.notifications_paused is False
        assert camera.notifications_paused_until is None
        assert _sensor_state(camera) == "off"


class _ConnectionStub:
    """Carries only the camera's connection timestamp and lifecycle logic."""

    connected = AbstractCamera.connected
    connected_since = AbstractCamera.connected_since
    stop_camera = AbstractCamera.stop_camera

    def __init__(self) -> None:
        self._vis = MagicMock()
        self.identifier = "test_camera"
        self._connected = False
        self._connected_since: float | None = None
        self._view_first_idle = False
        self.stopped = MagicMock()
        self.fragmenter = MagicMock()
        self.is_recording = False
        self.current_frame = None
        self.still_image_configured = False
        self.still_image_available = False

    def _stop_camera(self) -> None:
        pass

    def get_cached_snapshot_path(self) -> None:
        return None


@pytest.mark.usefixtures("utcnow")
class TestConnectedSince:
    """Tests for authoritative server-side camera connection uptime timestamps."""

    def test_connect_and_disconnect_updates_connected_since(
        self, utcnow: MagicMock
    ) -> None:
        """Connecting sets connected_since once and disconnecting clears it."""
        camera = _ConnectionStub()
        assert camera.connected_since is None

        camera.connected = True
        assert camera.connected_since == NOW.timestamp()

        # Repeated True assignments keep the initial connection timestamp
        utcnow.return_value = NOW + datetime.timedelta(seconds=30)
        camera.connected = True
        assert camera.connected_since == NOW.timestamp()

        # Disconnecting clears connected_since
        camera.connected = False
        assert camera.connected_since is None

    def test_stop_camera_clears_connected_since(self) -> None:
        """Stopping a connected camera (including View-First Idle) resets uptime."""
        camera = _ConnectionStub()
        camera.connected = True
        assert camera.connected_since == NOW.timestamp()

        camera.stop_camera()

        assert camera.connected is False
        assert camera.connected_since is None

    def test_as_dict_exposes_connected_since(self) -> None:
        """Camera as_dict exposes connected_since for the UI."""
        stub = MagicMock()
        stub.resolution = RESOLUTION
        stub.mainstream_resolution = RESOLUTION
        stub.connected = True
        stub.connected_since = NOW.timestamp()

        payload = AbstractCamera.as_dict(stub)
        assert payload["connected_since"] == NOW.timestamp()

    def test_stop_camera_stops_recording_before_stream_and_fragmenter(self) -> None:
        """stop_camera() stops active recordings before FFmpeg and fragmenter."""
        camera = _ConnectionStub()
        camera.is_recording = True
        order: list[str] = []

        def _stop_recorder() -> None:
            order.append("stop_recorder")
            camera.is_recording = False

        def _stop_stream() -> None:
            order.append("_stop_camera")

        camera.stop_recorder = _stop_recorder  # type: ignore[method-assign]
        camera._stop_camera = _stop_stream  # type: ignore[method-assign]
        camera.fragmenter.stop.side_effect = lambda: order.append("fragmenter_stop")

        camera.stop_camera()

        assert order == ["stop_recorder", "_stop_camera", "fragmenter_stop"]
