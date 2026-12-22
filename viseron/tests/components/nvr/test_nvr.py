"""Tests for NVR component."""

import datetime
import logging
from queue import SimpleQueue
import time
from types import SimpleNamespace
from unittest.mock import ANY, MagicMock, Mock, patch

import numpy as np
import pytest

from tns.components.nvr.const import (
    MOTION_DETECTOR,
    OBJECT_DETECTOR,
)
from tns.components.nvr.nvr import EVENT_MOTION_DETECTOR_RESULT, NVR
from tns.components.storage.models import TriggerTypes
from tns.domain_registry import DomainState
from tns.domains.camera import EventFrameBytesData
from tns.domains.camera.const import (
    CONFIG_CONTINUOUS_RECORDING,
    CONFIG_RECORDER,
    CONFIG_SCHEDULE_CONTINUOUS,
    CONFIG_SCHEDULE_EVENTS,
    CONFIG_SCHEDULE_TIMEZONE,
)
from tns.domains.camera.recorder import ManualRecording
from tns.domains.object_detector.tripwire_capture import TripwireRecordingRequest
from tns.events import Event
from tns.helpers import utcnow
from tns.tns_types import Domain
from tns.watchdog.thread_watchdog import RestartableThread

from tests.common import (
    MockCamera,
    MockMotionDetector,
    MockMotionDetectorExternal,
    MockObjectDetector,
)
from tests.conftest import MockTNS


class FakeTime:
    """Controlled clock for tests."""

    def __init__(self, start: datetime.datetime | None = None):
        if start is None:
            start = datetime.datetime(2025, 1, 1, tzinfo=datetime.timezone.utc)
        self.now = start

    def advance(self, seconds: int):
        """Advance time by given seconds."""
        self.now += datetime.timedelta(seconds=seconds)


def patch_nvr_utcnow(monkeypatch, fake_time: FakeTime) -> None:
    """Patch utcnow used by the NVR module."""
    monkeypatch.setattr("tns.components.nvr.nvr.utcnow", lambda: fake_time.now)


def patch_schedule_now(monkeypatch, fake_time: FakeTime) -> None:
    """Patch the clock used by the recording schedule evaluator."""
    monkeypatch.setattr(
        "tns.domains.camera.schedule.utcnow",
        lambda: fake_time.now,
    )


def configure_camera_for_recording_tests(
    camera: MagicMock,
    fake_time: FakeTime,
    *,
    idle_timeout: int = 2,
) -> None:
    """Prep camera for recording tests."""
    camera.config[CONFIG_RECORDER][CONFIG_CONTINUOUS_RECORDING] = False
    camera.is_recording = False
    camera.recorder.idle_timeout = idle_timeout
    camera.recorder.max_recording_time_exceeded = False
    camera.recorder.active_recording = None
    camera.shared_frames = MagicMock()
    camera.shared_frames.get_decoded_frame_rgb.return_value = np.zeros(
        (2, 2, 3), dtype=np.uint8
    )

    def start_recorder_side_effect(_shared_frame, _objects_in_fov, trigger_type):
        camera.is_recording = True
        camera.recorder.active_recording = SimpleNamespace(
            start_time=fake_time.now, trigger_type=trigger_type
        )

    def stop_recorder_side_effect():
        camera.is_recording = False
        camera.recorder.active_recording = None

    camera.start_recorder.side_effect = start_recorder_side_effect
    camera.stop_recorder.side_effect = stop_recorder_side_effect


def safe_put(queue, item) -> None:
    """Put item into queue, removing oldest if full."""
    try:
        queue.put_nowait(item)
    except Exception:  # pylint: disable=broad-except
        try:
            queue.get_nowait()
        except Exception:  # pylint: disable=broad-except
            pass
        queue.put_nowait(item)


def feed_frame_to_nvr(nvr) -> None:
    """Queue frame + scanner tokens."""
    for scanner in nvr._frame_scanners.values():
        safe_put(scanner.result_queue, object())
    frame = Event(
        "dummy",
        EventFrameBytesData(
            camera_identifier=nvr._camera.identifier,
            shared_frame=SimpleNamespace(  # type: ignore[arg-type]
                name="dummy_frame",
                capture_time=time.time(),
            ),
        ),
        utcnow().timestamp(),
    )
    nvr._frame_queue.put_nowait(frame)


def make_nvr(
    vis: MockTNS,
    *,
    camera_output_fps=10,
    camera_source_fps=None,
    object_detector=None,
    motion_detector=None,
):
    """Create NVR instance."""
    extra = {} if camera_source_fps is None else {"source_fps": camera_source_fps}
    camera = MockCamera(
        vis=vis,
        output_fps=camera_output_fps,
        **extra,
    )

    with (
        patch("tns.components.nvr.nvr.OperationStateSensor", return_value=MagicMock()),
        patch(
            "tns.components.nvr.nvr.RestartableThread",
            return_value=MagicMock(spec=RestartableThread),
        ),
    ):
        nvr = NVR(
            vis=vis,
            config={},
            camera_identifier=camera.identifier,
            object_detector=object_detector or False,
            motion_detector=motion_detector or False,
        )
    vis._domain_registry.register(
        component_name="test",
        component_path="test",
        domain=Domain.NVR.value,
        identifier=camera.identifier,
        config={},
        require_domains=None,
        optional_domains=None,
    )
    vis.register_domain(Domain.NVR, camera.identifier, nvr)
    vis._domain_registry.set_state(
        domain=Domain.NVR,
        identifier=camera.identifier,
        state=DomainState.LOADED,
        instance=nvr,
    )
    nvr.stop_recorder = Mock(  # type: ignore[method-assign]
        side_effect=nvr.stop_recorder,
    )
    return nvr, camera


class TestNVRInit:
    """Init tests."""

    def test_init_no_detectors_no_scanners(self, vis: MockTNS):
        """No detectors -> no frame scanners, output fps still recalculated."""
        nvr, cam = make_nvr(vis)

        # Without any detectors there is nothing to scan, so no frame scanners
        # are created.
        assert nvr._frame_scanners == {}
        assert OBJECT_DETECTOR not in nvr._frame_scanners
        assert MOTION_DETECTOR not in nvr._frame_scanners

        # Subscribed to camera bytes
        vis.listen_event.assert_any_call(cam.frame_bytes_topic, ANY)

        # Output fps is recalculated with an empty scanner list, which lets the
        # camera fall back to its default low output fps.
        cam.calculate_output_fps.assert_called_once_with([])

        # Camera started and NVR registered
        cam.start_camera.assert_called_once()
        assert vis.get_registered_domain(Domain.NVR, cam.identifier) is nvr

    def test_init_object_only_scanner_enabled(self, vis):
        """Object only -> object scan on."""
        object_detector = MockObjectDetector(fps=5, scan_on_motion_only=False)
        nvr, _ = make_nvr(vis, object_detector=object_detector)

        assert OBJECT_DETECTOR in nvr._frame_scanners
        assert nvr._frame_scanners[OBJECT_DETECTOR].scan is True
        assert MOTION_DETECTOR not in nvr._frame_scanners

    def test_init_motion_only_scanner_enabled(self, vis: MockTNS):
        """Motion only -> motion scan on."""
        motion_detector = MockMotionDetector(fps=5, trigger_event_recording=True)
        nvr, cam = make_nvr(vis, motion_detector=motion_detector)

        assert MOTION_DETECTOR in nvr._frame_scanners
        assert nvr._frame_scanners[MOTION_DETECTOR].scan is True

        # Subscribed to motion result topic
        vis.listen_event.assert_any_call(
            EVENT_MOTION_DETECTOR_RESULT.format(camera_identifier=cam.identifier),
            ANY,
        )

    def test_init_external_motion_only_no_scanners(self, vis: MockTNS):
        """External motion only -> no frame scanners, output fps still recalculated."""
        motion_detector = MockMotionDetectorExternal(trigger_event_recording=True)
        nvr, cam = make_nvr(vis, motion_detector=motion_detector)

        # An external (event-driven) detector does not scan frames, so no frame
        # scanners are created
        assert nvr._frame_scanners == {}
        assert MOTION_DETECTOR not in nvr._frame_scanners

        # Output fps is still recalculated with an empty scanner list, which lets
        # the camera fall back to its default low output fps.
        cam.calculate_output_fps.assert_called_once_with([])

    def test_init_both_scan_on_motion_only_true(self, vis):
        """Both with motion-only -> motion on object off."""
        object_detector = MockObjectDetector(fps=5, scan_on_motion_only=True)
        motion_detector = MockMotionDetector(fps=5, trigger_event_recording=True)
        nvr, _ = make_nvr(
            vis, object_detector=object_detector, motion_detector=motion_detector
        )

        assert nvr._frame_scanners[MOTION_DETECTOR].scan is True
        assert nvr._frame_scanners[OBJECT_DETECTOR].scan is False

    @pytest.mark.parametrize(
        "trigger_event_recording,expected_motion_scan", [(True, True), (False, False)]
    )
    def test_init_both_scan_on_motion_only_false_motion_trigger_flag(
        self, vis, trigger_event_recording, expected_motion_scan
    ):
        """Both -> object on, motion per flag."""
        object_detector = MockObjectDetector(fps=5, scan_on_motion_only=False)
        motion_detector = MockMotionDetector(
            fps=5, trigger_event_recording=trigger_event_recording
        )
        nvr, _ = make_nvr(
            vis, object_detector=object_detector, motion_detector=motion_detector
        )

        assert nvr._frame_scanners[OBJECT_DETECTOR].scan is True
        assert nvr._frame_scanners[MOTION_DETECTOR].scan is expected_motion_scan

    def test_init_scanner_fps_above_output_logs_warning_and_clamps_interval(
        self, vis, caplog
    ):
        """Scanner fps > output fps should warn and clamp scan interval to 1."""
        object_detector = MockObjectDetector(fps=20, scan_on_motion_only=False)
        nvr, _cam = make_nvr(
            vis,
            camera_output_fps=5,
            object_detector=object_detector,
        )

        scanner = nvr._frame_scanners[OBJECT_DETECTOR]
        assert scanner.scan_interval == 1  # 5/5 after clamping scan_fps to output_fps

        # Warning logged about FPS too high
        warnings = [
            rec.message
            for rec in caplog.records
            if rec.levelno == logging.WARNING
            and "FPS for object_detector is too high" in rec.message
        ]
        assert warnings, "Expected warning about FPS too high for object detector"

    def test_init_object_filter_requires_motion_without_motion_detector(
        self, vis, caplog
    ):
        """require_motion disabled and warning logged if no motion detector."""
        caplog.set_level(logging.WARNING, logger="tns.components.nvr.nvr")
        object_detector = MockObjectDetector(fps=5, scan_on_motion_only=False)
        object_detector.object_filters = {
            "person": SimpleNamespace(require_motion=True, require_motion_overlap=False)
        }
        make_nvr(vis, object_detector=object_detector)
        assert object_detector.object_filters["person"].require_motion is False
        warnings = [
            rec.message
            for rec in caplog.records
            if "requires motion detection, but motion detector is not configured"
            in rec.message
        ]
        assert warnings, "Expected warning about require_motion without motion detector"


class TestNVRObjectEventScanError:
    """process_object_event tests for the scan/scan_error gate."""

    def test_stale_objects_do_not_trigger_recording_after_scan_error(self, vis):
        """Objects must be ignored while the last scan errored.

        The gate used to skip only when the scanner was idle AND error-free,
        so after a scan error (scanner marked failed, results stale) processing
        continued and stale detections could start recordings.
        """
        object_detector = MockObjectDetector(fps=5, scan_on_motion_only=False)
        nvr, camera = make_nvr(vis, object_detector=object_detector)
        configure_camera_for_recording_tests(camera, FakeTime())

        scanner = nvr._frame_scanners[OBJECT_DETECTOR]
        scanner.scan = False
        scanner.scan_error = True
        object_detector.objects_in_fov = [
            SimpleNamespace(trigger_event_recording=True, label="person")
        ]

        nvr.process_object_event()
        assert nvr._start_recorder is False

    def test_objects_trigger_recording_when_scan_is_healthy(self, vis):
        """Objects trigger recording when scanning and error-free (control)."""
        object_detector = MockObjectDetector(fps=5, scan_on_motion_only=False)
        nvr, camera = make_nvr(vis, object_detector=object_detector)
        configure_camera_for_recording_tests(camera, FakeTime())

        scanner = nvr._frame_scanners[OBJECT_DETECTOR]
        scanner.scan = True
        scanner.scan_error = False
        object_detector.objects_in_fov = [
            SimpleNamespace(trigger_event_recording=True, label="person")
        ]

        nvr.process_object_event()
        assert nvr._start_recorder is True


class TestNVRRunMotionOnly:
    """_run tests (motion only)."""

    def test_run_motion_countdown_resets_on_new_motion(
        self, vis, monkeypatch, caplog: pytest.LogCaptureFixture
    ):
        """Motion countdown reset."""
        caplog.set_level(logging.DEBUG)
        motion_detector = MockMotionDetector(
            fps=5, trigger_event_recording=True, recorder_keepalive=True
        )
        nvr, camera = make_nvr(
            vis, camera_output_fps=5, motion_detector=motion_detector
        )

        # Configure camera and time control
        fake_time = FakeTime()
        patch_nvr_utcnow(monkeypatch, fake_time)
        configure_camera_for_recording_tests(camera, fake_time, idle_timeout=2)

        # Start recording with motion
        motion_detector.motion_detected = True
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording
        assert nvr._stop_recorder_at is None

        # Motion stops -> countdown starts at full idle_timeout
        caplog.clear()
        motion_detector.motion_detected = False
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording
        assert nvr._stop_recorder_at is not None
        assert nvr._seconds_left == 2  # type: ignore[unreachable]
        assert "Stopping recording in: 2s" in caplog.text

        # Advance 1s -> countdown decremented
        fake_time.advance(1)
        caplog.clear()
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording
        assert nvr._stop_recorder_at is not None
        assert nvr._seconds_left == 1
        assert "Stopping recording in: 1s" in caplog.text

        # Motion resumes -> countdown should reset (stop_recorder_at cleared)
        motion_detector.motion_detected = True
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording
        assert nvr._stop_recorder_at is None

        # Motion stops again -> countdown restarts from full idle_timeout
        caplog.clear()
        motion_detector.motion_detected = False
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording
        assert nvr._stop_recorder_at is not None
        assert nvr._seconds_left == 2
        assert "Stopping recording in: 2s" in caplog.text

        # Advance to timeout -> recording stops
        fake_time.advance(1)
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording
        fake_time.advance(1)
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert not camera.is_recording
        camera.stop_recorder.assert_called()


class TestNVRRunObjectOnly:
    """_run tests (object only)."""

    def test_run_object_start_and_stop_with_idle_timeout(
        self, vis, monkeypatch, caplog: pytest.LogCaptureFixture
    ):
        """Object start/stop idle timeout."""
        caplog.set_level(logging.DEBUG)
        object_detector = MockObjectDetector(fps=5, scan_on_motion_only=False)
        nvr, camera = make_nvr(
            vis, camera_output_fps=5, object_detector=object_detector
        )

        # Configure camera and time control
        fake_time = FakeTime()
        patch_nvr_utcnow(monkeypatch, fake_time)
        configure_camera_for_recording_tests(camera, fake_time, idle_timeout=2)

        # 1) First frame: no objects -> no recording
        object_detector.objects_in_fov = []
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert not camera.is_recording
        camera.start_recorder.assert_not_called()

        # 2) Second frame: object detected -> recording starts
        object_detector.objects_in_fov = [
            SimpleNamespace(trigger_event_recording=True, label="person")
        ]
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording
        camera.start_recorder.assert_called_once()
        assert nvr._stop_recorder_at is None

        # 3) Third frame: object disappears -> countdown to idle_timeout begins
        caplog.clear()
        object_detector.objects_in_fov = []
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording
        assert nvr._stop_recorder_at is not None
        assert nvr._seconds_left == 2  # type: ignore[unreachable]
        assert "Stopping recording in: 2s" in caplog.text

        # 4) Fourth frame: object still gone -> countdown continues
        fake_time.advance(1)
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording
        assert nvr._seconds_left == 1
        assert "Stopping recording in: 1s" in caplog.text

        # 5) Fifth frame: object still gone -> recording stops after timeout
        fake_time.advance(1)
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording is False
        assert nvr._stop_recorder_at is None
        assert nvr._seconds_left == 0
        assert "Stopping recording in: 0s" in caplog.text
        camera.stop_recorder.assert_called()

    def test_run_object_countdown_resets_on_new_object(
        self, vis, monkeypatch, caplog: pytest.LogCaptureFixture
    ):
        """Object countdown reset."""
        caplog.set_level(logging.DEBUG)
        object_detector = MockObjectDetector(fps=5, scan_on_motion_only=False)
        nvr, camera = make_nvr(
            vis, camera_output_fps=5, object_detector=object_detector
        )

        # Configure camera and time control
        fake_time = FakeTime()
        patch_nvr_utcnow(monkeypatch, fake_time)
        configure_camera_for_recording_tests(camera, fake_time, idle_timeout=2)

        # Start recording with an object
        object_detector.objects_in_fov = [
            SimpleNamespace(trigger_event_recording=True, label="person")
        ]
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording
        assert nvr._stop_recorder_at is None

        # Object disappears -> countdown starts
        caplog.clear()
        object_detector.objects_in_fov = []
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording
        assert nvr._stop_recorder_at is not None
        assert nvr._seconds_left == 2  # type: ignore[unreachable]
        assert "Stopping recording in: 2s" in caplog.text

        # Advance 1s -> countdown decremented
        fake_time.advance(1)
        caplog.clear()
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording
        assert nvr._seconds_left == 1
        assert "Stopping recording in: 1s" in caplog.text

        # Object appears again -> countdown should reset (stop_recorder_at cleared)
        object_detector.objects_in_fov = [
            SimpleNamespace(trigger_event_recording=True, label="person")
        ]
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording
        assert nvr._stop_recorder_at is None

        # Object disappears again -> countdown restarts from full idle_timeout
        caplog.clear()
        object_detector.objects_in_fov = []
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording
        assert nvr._stop_recorder_at is not None
        assert nvr._seconds_left == 2
        assert "Stopping recording in: 2s" in caplog.text

        # Advance to timeout -> recording stops
        fake_time.advance(1)
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording
        fake_time.advance(1)
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert not camera.is_recording
        camera.stop_recorder.assert_called()

    def test_run_object_max_recording_timeout_exceeded(
        self, vis, monkeypatch, caplog: pytest.LogCaptureFixture
    ):
        """Object countdown reset."""
        caplog.set_level(logging.DEBUG)
        object_detector = MockObjectDetector(fps=5, scan_on_motion_only=False)
        nvr, camera = make_nvr(
            vis, camera_output_fps=5, object_detector=object_detector
        )

        # Configure camera and time control
        fake_time = FakeTime()
        patch_nvr_utcnow(monkeypatch, fake_time)
        configure_camera_for_recording_tests(camera, fake_time, idle_timeout=2)

        # Start recording with an object
        object_detector.objects_in_fov = [
            SimpleNamespace(trigger_event_recording=True, label="person")
        ]
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording
        assert nvr._stop_recorder_at is None

        # Advance time indefinitely -> recording continues
        for _ in range(1, 6):
            fake_time.advance(1)
            feed_frame_to_nvr(nvr)
            nvr._run()
            assert camera.is_recording

        # Max recording time exceeded -> recording stops
        camera.recorder.max_recording_time_exceeded = True
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert "Max recording time exceeded, stopping recorder" in caplog.text
        nvr.stop_recorder.assert_called_once_with(force=True)
        assert not camera.is_recording


class TestNVRRunBoth:
    """_run tests (both detectors)."""

    def test_both_initial_scanners_and_toggle_on_recording_then_pause_on_stop(
        self, vis, monkeypatch, caplog: pytest.LogCaptureFixture
    ):
        """Both scanners toggle."""
        caplog.set_level(logging.DEBUG)
        object_detector = MockObjectDetector(fps=5, scan_on_motion_only=False)
        motion_detector = MockMotionDetector(
            fps=5, trigger_event_recording=False, recorder_keepalive=True
        )
        nvr, camera = make_nvr(
            vis,
            camera_output_fps=5,
            object_detector=object_detector,
            motion_detector=motion_detector,
        )

        # Initial scanner states
        assert nvr._frame_scanners[OBJECT_DETECTOR].scan is True
        assert nvr._frame_scanners[MOTION_DETECTOR].scan is False

        # Configure camera and time
        fake_time = FakeTime()
        patch_nvr_utcnow(monkeypatch, fake_time)
        configure_camera_for_recording_tests(camera, fake_time, idle_timeout=2)

        # Start recording due to object detection
        object_detector.objects_in_fov = [
            SimpleNamespace(trigger_event_recording=True, label="person")
        ]
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording
        # Motion scanner should start due to recorder_keepalive
        assert nvr._frame_scanners[MOTION_DETECTOR].scan is True

        # Objects gone and no motion -> countdown begins
        object_detector.objects_in_fov = []  # type: ignore[unreachable]
        motion_detector.motion_detected = False
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert nvr._stop_recorder_at is not None

        # Complete countdown and stop
        fake_time.advance(1)
        feed_frame_to_nvr(nvr)
        nvr._run()
        fake_time.advance(1)
        feed_frame_to_nvr(nvr)
        nvr._run()

        assert not camera.is_recording
        # Motion scanner should be paused after stopping
        assert nvr._frame_scanners[MOTION_DETECTOR].scan is False

    def test_both_motion_keepalive_extends_recording_until_motion_stops(
        self, vis, monkeypatch, caplog: pytest.LogCaptureFixture
    ):
        """Keepalive extends until motion ends."""
        caplog.set_level(logging.DEBUG)
        object_detector = MockObjectDetector(fps=5, scan_on_motion_only=False)
        motion_detector = MockMotionDetector(
            fps=5, trigger_event_recording=False, recorder_keepalive=True
        )
        nvr, camera = make_nvr(
            vis,
            camera_output_fps=5,
            object_detector=object_detector,
            motion_detector=motion_detector,
        )

        fake_time = FakeTime()
        patch_nvr_utcnow(monkeypatch, fake_time)
        configure_camera_for_recording_tests(camera, fake_time, idle_timeout=2)

        # Start via object
        object_detector.objects_in_fov = [
            SimpleNamespace(trigger_event_recording=True, label="person")
        ]
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording
        assert nvr._frame_scanners[MOTION_DETECTOR].scan is True

        # Objects gone, motion present -> keepalive active (no countdown)
        object_detector.objects_in_fov = []
        motion_detector.motion_detected = True
        for _ in range(3):
            feed_frame_to_nvr(nvr)
            nvr._run()
            assert camera.is_recording
            assert nvr._stop_recorder_at is None

        # Motion stops -> countdown begins
        motion_detector.motion_detected = False
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert nvr._stop_recorder_at is not None

        # Stop after idle timeout
        fake_time.advance(1)
        feed_frame_to_nvr(nvr)
        nvr._run()
        fake_time.advance(1)
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert not camera.is_recording
        assert nvr._frame_scanners[MOTION_DETECTOR].scan is False

    def test_both_motion_keepalive_capped_by_max_recorder_keepalive(
        self, vis, monkeypatch, caplog: pytest.LogCaptureFixture
    ):
        """Keepalive capped."""
        caplog.set_level(logging.DEBUG)
        object_detector = MockObjectDetector(fps=5, scan_on_motion_only=False)
        motion_detector = MockMotionDetector(
            fps=5,
            trigger_event_recording=False,
            recorder_keepalive=True,
            max_recorder_keepalive=1,
        )
        nvr, camera = make_nvr(
            vis,
            camera_output_fps=5,
            object_detector=object_detector,
            motion_detector=motion_detector,
        )

        fake_time = FakeTime()
        patch_nvr_utcnow(monkeypatch, fake_time)
        configure_camera_for_recording_tests(camera, fake_time, idle_timeout=2)

        # Start via object
        object_detector.objects_in_fov = [
            SimpleNamespace(trigger_event_recording=True, label="person")
        ]
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording
        assert nvr._frame_scanners[MOTION_DETECTOR].scan is True

        # Objects gone, motion stays -> after ~1s (5 frames) countdown should begin
        object_detector.objects_in_fov = []
        motion_detector.motion_detected = True
        for _ in range(6):
            feed_frame_to_nvr(nvr)
            nvr._run()
        assert nvr._stop_recorder_at is not None

        # Finish countdown even though motion still detected
        fake_time.advance(1)
        feed_frame_to_nvr(nvr)
        nvr._run()
        fake_time.advance(1)
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert not camera.is_recording
        assert nvr._frame_scanners[MOTION_DETECTOR].scan is False

    def test_both_countdown_resets_on_object_or_motion(
        self, vis, monkeypatch, caplog: pytest.LogCaptureFixture
    ):
        """Countdown reset by object/motion."""
        caplog.set_level(logging.DEBUG)
        object_detector = MockObjectDetector(fps=5, scan_on_motion_only=False)
        motion_detector = MockMotionDetector(
            fps=5, trigger_event_recording=False, recorder_keepalive=True
        )
        nvr, camera = make_nvr(
            vis,
            camera_output_fps=5,
            object_detector=object_detector,
            motion_detector=motion_detector,
        )

        fake_time = FakeTime()
        patch_nvr_utcnow(monkeypatch, fake_time)
        configure_camera_for_recording_tests(camera, fake_time, idle_timeout=2)

        # Start via object
        object_detector.objects_in_fov = [
            SimpleNamespace(trigger_event_recording=True, label="person")
        ]
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording
        assert nvr._frame_scanners[MOTION_DETECTOR].scan is True

        # Remove all -> start countdown
        object_detector.objects_in_fov = []
        motion_detector.motion_detected = False
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert nvr._stop_recorder_at is not None
        assert nvr._seconds_left == 2

        # Advance 1s -> seconds_left becomes 1
        fake_time.advance(1)
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert nvr._seconds_left == 1

        # Reset by object reappearing
        object_detector.objects_in_fov = [
            SimpleNamespace(trigger_event_recording=True, label="person")
        ]
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert nvr._stop_recorder_at is None

        # Remove object again -> countdown restarts from full timeout
        object_detector.objects_in_fov = []
        caplog.clear()
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert nvr._seconds_left == 2
        assert "Stopping recording in: 2s" in caplog.text

        # Reset by motion starting
        motion_detector.motion_detected = True
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert nvr._stop_recorder_at is None

        # Remove motion -> countdown restarts again from full timeout
        motion_detector.motion_detected = False
        caplog.clear()
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert nvr._seconds_left == 2
        assert "Stopping recording in: 2s" in caplog.text

        # Finish countdown
        fake_time.advance(1)
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert "Stopping recording in: 1s" in caplog.text
        fake_time.advance(1)
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert not camera.is_recording
        assert nvr._frame_scanners[MOTION_DETECTOR].scan is False

    def test_require_motion_blocks_start_without_motion(self, vis, monkeypatch):
        """require_motion blocks start until motion."""
        object_detector = MockObjectDetector(fps=5, scan_on_motion_only=False)
        motion_detector = MockMotionDetector(
            fps=5, trigger_event_recording=False, recorder_keepalive=True
        )
        object_detector.object_filters = {
            "person": SimpleNamespace(require_motion=True, require_motion_overlap=False)
        }
        nvr, camera = make_nvr(
            vis,
            camera_output_fps=5,
            object_detector=object_detector,
            motion_detector=motion_detector,
        )

        fake_time = FakeTime()
        patch_nvr_utcnow(monkeypatch, fake_time)
        configure_camera_for_recording_tests(camera, fake_time, idle_timeout=2)

        object_detector.objects_in_fov = [
            SimpleNamespace(trigger_event_recording=True, label="person")
        ]
        motion_detector.motion_detected = False
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert not camera.is_recording

        motion_detector.motion_detected = True
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording
        assert nvr._frame_scanners[MOTION_DETECTOR].scan is True

    def test_require_motion_overlap_gates_start_and_stop(self, vis, monkeypatch):
        """require_motion_overlap gates recording start and stop."""
        object_detector = MockObjectDetector(fps=5, scan_on_motion_only=False)
        motion_detector = MockMotionDetector(
            fps=5, trigger_event_recording=False, recorder_keepalive=False
        )
        object_detector.object_filters = {
            "person": SimpleNamespace(
                require_motion=False,
                require_motion_overlap=True,
                motion_overlap_threshold=0.1,
            )
        }
        nvr, camera = make_nvr(
            vis,
            camera_output_fps=5,
            object_detector=object_detector,
            motion_detector=motion_detector,
        )

        fake_time = FakeTime()
        patch_nvr_utcnow(monkeypatch, fake_time)
        configure_camera_for_recording_tests(camera, fake_time, idle_timeout=2)

        # Object sits in the top-left corner of the frame.
        object_detector.objects_in_fov = [
            SimpleNamespace(
                trigger_event_recording=True,
                label="person",
                rel_x1=0.0,
                rel_y1=0.0,
                rel_x2=0.2,
                rel_y2=0.2,
            )
        ]

        # Motion is present, but its contour is in the bottom-right corner and
        # does not overlap the object -> recording must not start.
        non_overlapping_contour = np.array(
            [[[0.7, 0.7]], [[0.9, 0.7]], [[0.9, 0.9]], [[0.7, 0.9]]],
            dtype=np.float32,
        )
        motion_detector.motion_detected = True
        motion_detector.motion_contours = SimpleNamespace(
            rel_contours=[non_overlapping_contour]
        )
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert not camera.is_recording

        # Motion contour now overlaps the object -> recording starts.
        overlapping_contour = np.array(
            [[[0.0, 0.0]], [[0.2, 0.0]], [[0.2, 0.2]], [[0.0, 0.2]]],
            dtype=np.float32,
        )
        motion_detector.motion_contours = SimpleNamespace(
            rel_contours=[overlapping_contour]
        )
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording

        # Motion no longer overlaps the object -> recording stops.
        motion_detector.motion_contours = SimpleNamespace(
            rel_contours=[non_overlapping_contour]
        )
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert nvr._stop_recorder_at is not None

        fake_time.advance(1)
        feed_frame_to_nvr(nvr)
        nvr._run()
        fake_time.advance(1)
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert not camera.is_recording

    def test_require_motion_overlap_allows_external_motion_without_contours(self, vis):
        """External motion without contours satisfies overlap."""
        motion_detector = MockMotionDetectorExternal(
            motion_detected=True,
            motion_contours=None,
        )
        nvr, _ = make_nvr(vis, motion_detector=motion_detector)
        filter_obj = SimpleNamespace(require_motion_overlap=True)

        assert nvr._object_has_motion_overlap(SimpleNamespace(), filter_obj)

    def test_require_motion_stops_when_motion_lost(self, vis, monkeypatch):
        """Stops via countdown when motion lost."""
        object_detector = MockObjectDetector(fps=5, scan_on_motion_only=False)
        motion_detector = MockMotionDetector(
            fps=5, trigger_event_recording=False, recorder_keepalive=True
        )
        object_detector.object_filters = {
            "person": SimpleNamespace(require_motion=True, require_motion_overlap=False)
        }
        nvr, camera = make_nvr(
            vis,
            camera_output_fps=5,
            object_detector=object_detector,
            motion_detector=motion_detector,
        )

        fake_time = FakeTime()
        patch_nvr_utcnow(monkeypatch, fake_time)
        configure_camera_for_recording_tests(camera, fake_time, idle_timeout=2)

        object_detector.objects_in_fov = [
            SimpleNamespace(trigger_event_recording=True, label="person")
        ]
        motion_detector.motion_detected = True
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording

        motion_detector.motion_detected = False
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert nvr._stop_recorder_at is not None

        fake_time.advance(1)
        feed_frame_to_nvr(nvr)
        nvr._run()
        fake_time.advance(1)
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert not camera.is_recording

    def test_require_motion_keepalive_when_object_gone_motion_present(
        self, vis, monkeypatch
    ):
        """Keepalive holds after object disappears."""
        object_detector = MockObjectDetector(fps=5, scan_on_motion_only=False)
        motion_detector = MockMotionDetector(
            fps=5, trigger_event_recording=False, recorder_keepalive=True
        )
        object_detector.object_filters = {
            "person": SimpleNamespace(require_motion=True, require_motion_overlap=False)
        }
        nvr, camera = make_nvr(
            vis,
            camera_output_fps=5,
            object_detector=object_detector,
            motion_detector=motion_detector,
        )

        fake_time = FakeTime()
        patch_nvr_utcnow(monkeypatch, fake_time)
        configure_camera_for_recording_tests(camera, fake_time, idle_timeout=2)

        object_detector.objects_in_fov = [
            SimpleNamespace(trigger_event_recording=True, label="person")
        ]
        motion_detector.motion_detected = True
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording

        object_detector.objects_in_fov = []
        for _ in range(3):
            feed_frame_to_nvr(nvr)
            nvr._run()
            assert camera.is_recording
            assert nvr._stop_recorder_at is None

        motion_detector.motion_detected = False
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert nvr._stop_recorder_at is not None

        fake_time.advance(1)
        feed_frame_to_nvr(nvr)
        nvr._run()
        fake_time.advance(1)
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert not camera.is_recording


class TestNVRRunManualRecording:
    """_run tests (manual recording)."""

    def test_manual_recording_start_when_idle(self, vis, monkeypatch):
        """Start manual recording when idle."""
        nvr, camera = make_nvr(vis, camera_output_fps=5)
        fake_time = FakeTime()
        patch_nvr_utcnow(monkeypatch, fake_time)
        configure_camera_for_recording_tests(camera, fake_time, idle_timeout=2)

        # Schedule manual recording
        nvr.start_manual_recording(ManualRecording(duration=3))
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording
        assert camera.recorder.active_recording.trigger_type == TriggerTypes.MANUAL

        # Advance less than duration -> still recording
        fake_time.advance(2)
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording

        # Advance beyond duration -> stops
        fake_time.advance(2)
        feed_frame_to_nvr(nvr)
        nvr._run()
        nvr.stop_recorder.assert_called_once_with(force=True)
        assert not camera.is_recording

    def test_manual_recording_overrides_object_event(self, vis, monkeypatch, caplog):
        """Manual overrides ongoing object event recording."""
        caplog.set_level(logging.DEBUG, logger="tns.components.nvr.nvr")
        object_detector = MockObjectDetector(fps=5, scan_on_motion_only=False)
        nvr, camera = make_nvr(
            vis, camera_output_fps=5, object_detector=object_detector
        )
        fake_time = FakeTime()
        patch_nvr_utcnow(monkeypatch, fake_time)
        configure_camera_for_recording_tests(camera, fake_time, idle_timeout=2)

        # Trigger object event recording
        object_detector.objects_in_fov = [
            SimpleNamespace(trigger_event_recording=True, label="person")
        ]
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording
        assert camera.recorder.active_recording.trigger_type == TriggerTypes.OBJECT

        # Start manual recording while event is active
        nvr.start_manual_recording(ManualRecording(duration=2))
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording
        assert camera.recorder.active_recording.trigger_type == TriggerTypes.MANUAL
        camera.stop_recorder.assert_called_once_with()
        assert "Event recording in progress" in caplog.text

        # End after duration
        fake_time.advance(3)
        feed_frame_to_nvr(nvr)
        nvr._run()
        nvr.stop_recorder.assert_called_with(force=True)
        assert not camera.is_recording

    def test_manual_recording_overrides_motion_event(self, vis, monkeypatch, caplog):
        """Manual overrides ongoing motion event recording."""
        caplog.set_level(logging.DEBUG, logger="tns.components.nvr.nvr")
        motion_detector = MockMotionDetector(fps=5, trigger_event_recording=True)
        nvr, camera = make_nvr(
            vis, camera_output_fps=5, motion_detector=motion_detector
        )
        fake_time = FakeTime()
        patch_nvr_utcnow(monkeypatch, fake_time)
        configure_camera_for_recording_tests(camera, fake_time, idle_timeout=2)

        # Trigger motion event recording
        motion_detector.motion_detected = True
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording
        assert camera.recorder.active_recording.trigger_type == TriggerTypes.MOTION

        # Start manual recording
        nvr.start_manual_recording(ManualRecording(duration=2))
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording
        assert camera.recorder.active_recording.trigger_type == TriggerTypes.MANUAL
        camera.stop_recorder.assert_called_once_with()
        assert "Event recording in progress" in caplog.text

        # Advance beyond duration -> stops
        fake_time.advance(3)
        feed_frame_to_nvr(nvr)
        nvr._run()
        nvr.stop_recorder.assert_called_with(force=True)
        assert not camera.is_recording

    def test_manual_recording_does_not_restart_each_frame(
        self, vis, monkeypatch, caplog
    ):
        """Manual recording only triggers once."""
        caplog.set_level(logging.DEBUG, logger="tns.components.nvr.nvr")
        nvr, camera = make_nvr(vis, camera_output_fps=5)
        fake_time = FakeTime()
        patch_nvr_utcnow(monkeypatch, fake_time)
        configure_camera_for_recording_tests(camera, fake_time, idle_timeout=2)

        nvr.start_manual_recording(ManualRecording(duration=4))
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording

        # Subsequent frames before duration end should not start again
        for _ in range(1, 3):
            fake_time.advance(1)
            feed_frame_to_nvr(nvr)
            nvr._run()
            assert camera.is_recording
            assert camera.start_recorder.call_count == 1

        # After duration exceeded, recording stops
        fake_time.advance(3)
        feed_frame_to_nvr(nvr)
        nvr._run()
        nvr.stop_recorder.assert_called_once_with(force=True)
        assert not camera.is_recording

    def test_manual_recording_no_duration(self, vis, monkeypatch, caplog):
        """Manual recording without duration."""
        caplog.set_level(logging.DEBUG, logger="tns.components.nvr.nvr")
        nvr, camera = make_nvr(vis, camera_output_fps=5)
        fake_time = FakeTime()
        patch_nvr_utcnow(monkeypatch, fake_time)
        configure_camera_for_recording_tests(camera, fake_time, idle_timeout=2)

        nvr.start_manual_recording(ManualRecording(duration=None))
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording

        # Advance time indefinitely -> recording continues
        for _ in range(1, 6):
            fake_time.advance(1)
            feed_frame_to_nvr(nvr)
            nvr._run()
            assert camera.is_recording

        nvr.stop_manual_recording()
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert "Received request to stop manual recording" in caplog.text
        nvr.stop_recorder.assert_called_once_with(force=True)
        assert not camera.is_recording

    def test_manual_recording_no_duration_max_recording_time_exceeded(
        self, vis, monkeypatch, caplog
    ):
        """Manual recording without duration."""
        caplog.set_level(logging.DEBUG, logger="tns.components.nvr.nvr")
        nvr, camera = make_nvr(vis, camera_output_fps=5)
        fake_time = FakeTime()
        patch_nvr_utcnow(monkeypatch, fake_time)
        configure_camera_for_recording_tests(camera, fake_time, idle_timeout=2)

        nvr.start_manual_recording(ManualRecording(duration=None))
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording

        camera.recorder.max_recording_time_exceeded = True
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert "Max recording time exceeded, stopping recorder" in caplog.text
        nvr.stop_recorder.assert_called_once_with(force=True)
        assert not camera.is_recording


class TestNVRRecordingSchedule:
    """Tests for event recording schedule gating."""

    def test_object_event_blocked_outside_schedule(self, vis, monkeypatch):
        """Object detected outside the configured schedule does not record."""
        object_detector = MockObjectDetector(fps=5, scan_on_motion_only=False)
        nvr, camera = make_nvr(
            vis, camera_output_fps=5, object_detector=object_detector
        )
        fake_time = FakeTime()  # 2025-01-01 00:00 UTC
        patch_nvr_utcnow(monkeypatch, fake_time)
        patch_schedule_now(monkeypatch, fake_time)
        configure_camera_for_recording_tests(camera, fake_time, idle_timeout=2)
        camera.config[CONFIG_RECORDER]["schedule"] = {
            CONFIG_SCHEDULE_EVENTS: [{"start": "0 8 * * *", "end": "0 18 * * *"}],
            CONFIG_SCHEDULE_CONTINUOUS: None,
            CONFIG_SCHEDULE_TIMEZONE: "UTC",
        }

        object_detector.objects_in_fov = [
            SimpleNamespace(trigger_event_recording=True, label="person")
        ]
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording is False
        camera.start_recorder.assert_not_called()

    def test_object_event_allowed_inside_schedule(self, vis, monkeypatch):
        """Object detected inside the configured schedule starts recording."""
        object_detector = MockObjectDetector(fps=5, scan_on_motion_only=False)
        nvr, camera = make_nvr(
            vis, camera_output_fps=5, object_detector=object_detector
        )
        fake_time = FakeTime()  # 2025-01-01 00:00 UTC
        patch_nvr_utcnow(monkeypatch, fake_time)
        patch_schedule_now(monkeypatch, fake_time)
        configure_camera_for_recording_tests(camera, fake_time, idle_timeout=2)
        camera.config[CONFIG_RECORDER]["schedule"] = {
            CONFIG_SCHEDULE_EVENTS: [{"start": "0 0 * * *", "end": "0 12 * * *"}],
            CONFIG_SCHEDULE_CONTINUOUS: None,
            CONFIG_SCHEDULE_TIMEZONE: "UTC",
        }

        object_detector.objects_in_fov = [
            SimpleNamespace(trigger_event_recording=True, label="person")
        ]
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording is True
        camera.start_recorder.assert_called_once()

    def test_motion_event_blocked_outside_schedule(self, vis, monkeypatch):
        """Motion detected outside the configured schedule does not record."""
        motion_detector = MockMotionDetector(fps=5, trigger_event_recording=True)
        nvr, camera = make_nvr(
            vis, camera_output_fps=5, motion_detector=motion_detector
        )
        fake_time = FakeTime()  # 2025-01-01 00:00 UTC
        patch_nvr_utcnow(monkeypatch, fake_time)
        patch_schedule_now(monkeypatch, fake_time)
        configure_camera_for_recording_tests(camera, fake_time, idle_timeout=2)
        camera.config[CONFIG_RECORDER]["schedule"] = {
            CONFIG_SCHEDULE_EVENTS: [{"start": "0 8 * * *", "end": "0 18 * * *"}],
            CONFIG_SCHEDULE_CONTINUOUS: None,
            CONFIG_SCHEDULE_TIMEZONE: "UTC",
        }

        motion_detector.motion_detected = True
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording is False
        camera.start_recorder.assert_not_called()

    def test_manual_recording_bypasses_schedule(self, vis, monkeypatch):
        """Manual recording starts even when outside the event schedule."""
        nvr, camera = make_nvr(vis, camera_output_fps=5)
        fake_time = FakeTime()  # 2025-01-01 00:00 UTC
        patch_nvr_utcnow(monkeypatch, fake_time)
        patch_schedule_now(monkeypatch, fake_time)
        configure_camera_for_recording_tests(camera, fake_time, idle_timeout=2)
        camera.config[CONFIG_RECORDER]["schedule"] = {
            CONFIG_SCHEDULE_EVENTS: [{"start": "0 8 * * *", "end": "0 18 * * *"}],
            CONFIG_SCHEDULE_CONTINUOUS: None,
            CONFIG_SCHEDULE_TIMEZONE: "UTC",
        }

        nvr.start_manual_recording(ManualRecording(duration=None))
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording is True

    def test_event_schedule_uses_configured_timezone(self, vis, monkeypatch):
        """The configured schedule timezone (not UTC) is used to gate recording.

        07:30 UTC is 08:30 in Europe/Stockholm (UTC+1 in January), so an
        08:00-18:00 Stockholm-time schedule is already active, even though
        the same schedule interpreted as plain UTC would not have started yet.
        """
        object_detector = MockObjectDetector(fps=5, scan_on_motion_only=False)
        nvr, camera = make_nvr(
            vis, camera_output_fps=5, object_detector=object_detector
        )
        fake_time = FakeTime(
            start=datetime.datetime(2025, 1, 1, 7, 30, tzinfo=datetime.timezone.utc)
        )
        patch_nvr_utcnow(monkeypatch, fake_time)
        patch_schedule_now(monkeypatch, fake_time)
        configure_camera_for_recording_tests(camera, fake_time, idle_timeout=2)
        camera.config[CONFIG_RECORDER]["schedule"] = {
            CONFIG_SCHEDULE_EVENTS: [{"start": "0 8 * * *", "end": "0 18 * * *"}],
            CONFIG_SCHEDULE_CONTINUOUS: None,
            CONFIG_SCHEDULE_TIMEZONE: "Europe/Stockholm",
        }

        object_detector.objects_in_fov = [
            SimpleNamespace(trigger_event_recording=True, label="person")
        ]
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording is True
        camera.start_recorder.assert_called_once()

    def test_no_schedule_configured_allows_recording(self, vis, monkeypatch):
        """Absent schedule (default) does not restrict event recording."""
        object_detector = MockObjectDetector(fps=5, scan_on_motion_only=False)
        nvr, camera = make_nvr(
            vis, camera_output_fps=5, object_detector=object_detector
        )
        fake_time = FakeTime()
        patch_nvr_utcnow(monkeypatch, fake_time)
        patch_schedule_now(monkeypatch, fake_time)
        configure_camera_for_recording_tests(camera, fake_time, idle_timeout=2)

        object_detector.objects_in_fov = [
            SimpleNamespace(trigger_event_recording=True, label="person")
        ]
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording is True


def _queue_crossings(object_detector, *requests: TripwireRecordingRequest) -> None:
    """Attach the thread-safe tripwire request queue the real detector exposes."""
    queue: SimpleQueue = SimpleQueue()
    for request in requests:
        queue.put(request)
    object_detector.tripwire_recording_requests = queue


def _crossing(
    direction: str = "in",
    *,
    kinds: list[str] | None = None,
    frame=None,
    objects: list | None = None,
) -> TripwireRecordingRequest:
    return TripwireRecordingRequest(
        kinds=kinds or ["trespass"],
        direction=direction,
        timestamp=time.time(),
        shared_frame=frame,
        objects=objects or [],
    )


class TestNVRScannerFpsCeiling:
    """Scanner fps is capped by what the camera source can deliver."""

    def test_raised_fps_after_hot_reload_is_not_pinned_to_old_output_fps(
        self, vis: MockTNS
    ) -> None:
        """A reload keeps the old output fps (1); a 5 fps detector must still get 5."""
        object_detector = MockObjectDetector(fps=5)
        nvr, _camera = make_nvr(
            vis,
            camera_output_fps=1,
            camera_source_fps=25,
            object_detector=object_detector,
        )
        assert nvr._frame_scanners[OBJECT_DETECTOR].scan_fps == 5

    def test_scanner_fps_still_capped_at_source_fps(self, vis: MockTNS) -> None:
        object_detector = MockObjectDetector(fps=30)
        nvr, _camera = make_nvr(
            vis,
            camera_output_fps=1,
            camera_source_fps=12,
            object_detector=object_detector,
        )
        assert nvr._frame_scanners[OBJECT_DETECTOR].scan_fps == 12

    def test_unknown_source_fps_falls_back_to_output_fps(self, vis: MockTNS) -> None:
        object_detector = MockObjectDetector(fps=8)
        nvr, _camera = make_nvr(
            vis,
            camera_output_fps=6,
            camera_source_fps=0,
            object_detector=object_detector,
        )
        assert nvr._frame_scanners[OBJECT_DETECTOR].scan_fps == 6


class TestNVRTripwireAnalyticsPromotion:
    """Tests for tripwire analytics during active recordings and trigger priority."""

    def test_crossing_promotes_active_recording(
        self, vis: MockTNS, monkeypatch
    ) -> None:
        """A crossing during an active clip promotes it; no delayed start later."""
        object_detector = MockObjectDetector(fps=5, scan_on_motion_only=False)
        nvr, camera = make_nvr(
            vis, camera_output_fps=5, object_detector=object_detector
        )
        fake_time = FakeTime()
        patch_nvr_utcnow(monkeypatch, fake_time)
        patch_schedule_now(monkeypatch, fake_time)
        configure_camera_for_recording_tests(camera, fake_time, idle_timeout=2)
        camera.recorder.promote_active_recording_analytics = MagicMock(
            return_value=True
        )

        initial_obj = SimpleNamespace(trigger_event_recording=True, label="person")
        object_detector.objects_in_fov = [initial_obj]
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording is True
        assert camera.start_recorder.call_count == 1

        cross_frame = SimpleNamespace(name="cross_frame", capture_time=time.time())
        _queue_crossings(object_detector, _crossing("in", frame=cross_frame))
        nvr._stop_recorder_at = fake_time.now
        nvr._seconds_left = 1
        nvr.process_object_event(cross_frame)  # type: ignore[arg-type]

        camera.recorder.promote_active_recording_analytics.assert_called_once_with(
            trigger_type=TriggerTypes.TRESPASS,
            shared_frame=None,
            objects_in_fov=[],
            snapshot_kinds=[],
            trigger_direction="in",
        )
        assert object_detector.tripwire_recording_requests.empty()
        assert nvr._stop_recorder_at is None
        assert nvr._seconds_left == 0

        camera.stop_recorder()
        empty_frame = SimpleNamespace(name="empty_frame", capture_time=time.time())
        object_detector.objects_in_fov = []
        nvr.process_object_event(empty_frame)  # type: ignore[arg-type]
        assert camera.is_recording is False
        assert camera.start_recorder.call_count == 1

    def test_motion_does_not_overwrite_analytics_trigger_queued_same_frame(
        self, vis: MockTNS, monkeypatch
    ) -> None:
        """process_motion_event must not downgrade an analytics trigger on same tick."""
        object_detector = MockObjectDetector(fps=5, scan_on_motion_only=False)
        motion_detector = MockMotionDetector(fps=5, trigger_event_recording=True)
        nvr, camera = make_nvr(
            vis,
            camera_output_fps=5,
            object_detector=object_detector,
            motion_detector=motion_detector,
        )
        fake_time = FakeTime()
        patch_nvr_utcnow(monkeypatch, fake_time)
        patch_schedule_now(monkeypatch, fake_time)
        configure_camera_for_recording_tests(camera, fake_time, idle_timeout=2)

        cross_frame = SimpleNamespace(name="cross_frame", capture_time=time.time())
        cross_obj = SimpleNamespace(trigger_event_recording=True, label="person")
        _queue_crossings(
            object_detector, _crossing("in", frame=cross_frame, objects=[cross_obj])
        )
        motion_detector.motion_detected = True

        nvr.process_object_event(cross_frame)  # type: ignore[arg-type]
        nvr.process_motion_event()

        assert nvr._start_recorder is True
        assert nvr._trigger_type == TriggerTypes.TRESPASS

        nvr.start_recorder(
            SimpleNamespace(name="loop_frame"),  # type: ignore[arg-type]
            nvr._trigger_type,
        )
        camera.start_recorder.assert_called_once_with(
            cross_frame,
            [cross_obj],
            TriggerTypes.TRESPASS,
        )

    def test_motion_recording_updates_thumbnail_when_person_detected(
        self, vis: MockTNS, monkeypatch
    ) -> None:
        """Motion-started clip captures person bbox when YOLO detects one later."""
        object_detector = MockObjectDetector(fps=5, scan_on_motion_only=False)
        motion_detector = MockMotionDetector(fps=5, trigger_event_recording=True)
        nvr, camera = make_nvr(
            vis,
            camera_output_fps=5,
            object_detector=object_detector,
            motion_detector=motion_detector,
        )
        fake_time = FakeTime()
        patch_nvr_utcnow(monkeypatch, fake_time)
        patch_schedule_now(monkeypatch, fake_time)
        configure_camera_for_recording_tests(camera, fake_time, idle_timeout=2)
        camera.recorder.update_active_recording_objects_thumbnail = MagicMock(
            return_value=True
        )

        # Motion starts recording with no objects yet.
        motion_detector.motion_detected = True
        object_detector.objects_in_fov = []
        feed_frame_to_nvr(nvr)
        nvr._run()
        assert camera.is_recording is True
        assert camera.recorder.active_recording.trigger_type == TriggerTypes.MOTION
        camera.recorder.active_recording.objects = []

        # Person enters a frame later -> thumbnail updates in-place with bbox.
        person_frame = SimpleNamespace(name="person_frame", capture_time=time.time())
        person_obj = SimpleNamespace(trigger_event_recording=True, label="person")
        object_detector.objects_in_fov = [person_obj]
        nvr.process_object_event(person_frame)  # type: ignore[arg-type]

        updater = camera.recorder.update_active_recording_objects_thumbnail
        updater.assert_called_once_with(
            shared_frame=person_frame,
            objects_in_fov=[person_obj],
        )

    def test_active_recording_merges_all_queued_crossings(
        self, vis: MockTNS, monkeypatch
    ) -> None:
        """Every queued crossing reaches the active clip; directions merge."""
        object_detector = MockObjectDetector(fps=5, scan_on_motion_only=False)
        nvr, camera = make_nvr(
            vis, camera_output_fps=5, object_detector=object_detector
        )
        fake_time = FakeTime()
        patch_nvr_utcnow(monkeypatch, fake_time)
        patch_schedule_now(monkeypatch, fake_time)
        configure_camera_for_recording_tests(camera, fake_time, idle_timeout=2)
        promoter = MagicMock(return_value=True)
        camera.recorder.promote_active_recording_analytics = promoter

        camera.is_recording = True
        _queue_crossings(
            object_detector,
            _crossing("in", kinds=["trespass", "people_counter"]),
            _crossing("out", kinds=["people_counter"]),
        )
        nvr.process_object_event(SimpleNamespace(name="f"))  # type: ignore[arg-type]

        promoter.assert_called_once()
        assert promoter.call_args.kwargs["trigger_type"] == TriggerTypes.TRESPASS
        assert promoter.call_args.kwargs["trigger_direction"] == "both"
        assert object_detector.tripwire_recording_requests.empty()

    def test_idle_start_merges_queued_crossings_into_one_clip(
        self, vis: MockTNS, monkeypatch
    ) -> None:
        """Two crossings while idle start one clip from the first crossing's frame."""
        object_detector = MockObjectDetector(fps=5, scan_on_motion_only=False)
        nvr, camera = make_nvr(
            vis, camera_output_fps=5, object_detector=object_detector
        )
        fake_time = FakeTime()
        patch_nvr_utcnow(monkeypatch, fake_time)
        patch_schedule_now(monkeypatch, fake_time)
        configure_camera_for_recording_tests(camera, fake_time, idle_timeout=2)
        promoter = MagicMock(return_value=True)
        camera.recorder.promote_active_recording_analytics = promoter

        frame_a = SimpleNamespace(name="cross_a", capture_time=time.time())
        frame_b = SimpleNamespace(name="cross_b", capture_time=time.time())
        obj_a = SimpleNamespace(trigger_event_recording=True, label="person")
        obj_b = SimpleNamespace(trigger_event_recording=True, label="person")
        _queue_crossings(
            object_detector,
            _crossing("in", frame=frame_a, objects=[obj_a]),
            _crossing("out", frame=frame_b, objects=[obj_b]),
        )

        nvr.process_object_event(frame_b)  # type: ignore[arg-type]
        assert nvr._start_recorder is True
        assert nvr._analytics_trigger_direction == "both"

        nvr.start_recorder(frame_b, nvr._trigger_type)  # type: ignore[arg-type]
        camera.start_recorder.assert_called_once_with(
            frame_a, [obj_a], TriggerTypes.TRESPASS
        )
        promoter.assert_not_called()

    def test_crossings_off_schedule_are_drained_without_recording(
        self, vis: MockTNS, monkeypatch
    ) -> None:
        """Off-schedule crossings never pile up and never start a clip."""
        object_detector = MockObjectDetector(fps=5, scan_on_motion_only=False)
        nvr, camera = make_nvr(
            vis, camera_output_fps=5, object_detector=object_detector
        )
        nvr._event_recording_scheduled = lambda: False  # type: ignore[method-assign]
        _queue_crossings(object_detector, _crossing("in"), _crossing("out"))
        nvr.process_object_event(SimpleNamespace(name="f"))  # type: ignore[arg-type]
        assert object_detector.tripwire_recording_requests.empty()
        assert nvr._start_recorder is False
        camera.start_recorder.assert_not_called()

    def test_camera_license_plate_trigger_merges_and_triggers_generically(
        self, vis: MockTNS, monkeypatch
    ) -> None:
        """LPR camera triggers still promote; a same-tick crossing never drops them."""
        object_detector = MockObjectDetector(fps=5, scan_on_motion_only=False)
        nvr, camera = make_nvr(
            vis, camera_output_fps=5, object_detector=object_detector
        )
        fake_time = FakeTime()
        patch_nvr_utcnow(monkeypatch, fake_time)
        patch_schedule_now(monkeypatch, fake_time)
        configure_camera_for_recording_tests(camera, fake_time, idle_timeout=2)
        promoter = MagicMock(return_value=True)
        camera.recorder.promote_active_recording_analytics = promoter

        camera.pending_analytics_triggers = ["license_plate"]
        frame_lpr = SimpleNamespace(name="lpr_frame", capture_time=time.time())
        nvr.process_object_event(frame_lpr)  # type: ignore[arg-type]
        assert nvr._trigger_type == TriggerTypes.LICENSE_PLATE
        assert nvr._analytics_snapshot_kinds == ["license_plate"]
        assert camera.pending_analytics_triggers == []

        nvr._start_recorder = False
        nvr._trigger_type = None
        camera.is_recording = True
        camera.pending_analytics_triggers = ["license_plate"]
        frame_both = SimpleNamespace(name="both_frame", capture_time=time.time())
        _queue_crossings(object_detector, _crossing("in", frame=frame_both))
        nvr.process_object_event(frame_both)  # type: ignore[arg-type]
        nvr.process_object_event(frame_both)  # type: ignore[arg-type]

        promoted = [c.kwargs["trigger_type"] for c in promoter.call_args_list]
        assert promoted == [TriggerTypes.TRESPASS, TriggerTypes.LICENSE_PLATE]
        assert promoter.call_args_list[1].kwargs["snapshot_kinds"] == [
            "license_plate"
        ]
        assert camera.pending_analytics_triggers == []

    def test_nvr_stop_stops_recordings_before_camera_and_fragmenter(
        self, vis: MockTNS
    ) -> None:
        """NVR.stop() joins NVR thread, stops recordings, then stops camera."""
        nvr, camera = make_nvr(vis, camera_output_fps=5)
        camera.is_recording = True
        order: list[str] = []

        orig_join = nvr._nvr_thread.join

        def tracked_join(*args, **kwargs) -> None:
            order.append("nvr_thread_join")
            orig_join(*args, **kwargs)

        def tracked_stop_recorder(*, force: bool = False) -> None:
            order.append(f"stop_recorder(force={force})")
            camera.is_recording = False

        def tracked_stop_camera() -> None:
            order.append("camera_stop_camera")

        with (
            patch.object(nvr._nvr_thread, "join", side_effect=tracked_join),
            patch.object(nvr, "stop_recorder", side_effect=tracked_stop_recorder),
            patch.object(camera, "stop_camera", side_effect=tracked_stop_camera),
        ):
            nvr.stop()

        assert order == [
            "nvr_thread_join",
            "stop_recorder(force=True)",
            "camera_stop_camera",
        ]
        assert nvr._manual_recording is None
