"""Tests for continuous-mode event coalescing, DEBUG logs, and WS throttle."""

from __future__ import annotations

import datetime
import logging
import os
import time
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
from sqlalchemy import select

from tns.components.nvr.nvr import (
    CONTINUOUS_EVENT_IDLE_FLOOR_SECONDS,
    EventOperationState,
    NVR,
    OperationState,
)
from tns.components.nvr.sensor import OperationStateSensor
from tns.components.storage.models import Recordings
from tns.domains.camera import EventFrameBytesData
from tns.domains.camera.const import (
    CONFIG_CONTINUOUS_RECORDING,
    CONFIG_CREATE_EVENT_CLIP,
    CONFIG_FILENAME_PATTERN,
    CONFIG_IDLE_TIMEOUT,
    CONFIG_LOOKBACK,
    CONFIG_MAX_RECORDING_TIME,
    CONFIG_RECORDER,
    CONFIG_SAVE_TO_DISK,
    CONFIG_SCHEDULE,
    CONFIG_THUMBNAIL,
)
from tns.domains.camera.recorder import (
    AbstractRecorder,
    drain_thumbnail_futures,
    shutdown_thumbnail_executor,
)
from tns.domains.object_detector.detected_object import DetectedObject
from tns.events import Event
from tns.watchdog.thread_watchdog import RestartableThread

from tests.common import MockCamera, MockMotionDetector, MockObjectDetector

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

    from sqlalchemy.orm import Session

    from tests.conftest import MockTNS


class _FakeClock:
    """Deterministic UTC clock for NVR and recorder tests."""

    def __init__(self) -> None:
        self.now = datetime.datetime(2026, 12, 14, 10, 0, tzinfo=datetime.timezone.utc)

    def advance(self, seconds: int) -> None:
        """Advance fake UTC clock."""
        self.now += datetime.timedelta(seconds=seconds)


class _DBRecorder(AbstractRecorder):
    """Concrete AbstractRecorder backed by the test PostgreSQL session."""

    def __init__(
        self, vis: MockTNS, config: dict[str, Any], camera: MockCamera
    ) -> None:
        super().__init__(vis, "test", config, camera)

    def _start(self, recording, shared_frame, objects_in_fov) -> None:
        pass

    def _stop(self, recording) -> None:
        pass


@pytest.fixture(autouse=True)
def _cleanup_executors() -> Generator[None, None, None]:
    """Drain thumbnail futures after each test."""
    yield
    drain_thumbnail_futures(timeout=5.0)
    shutdown_thumbnail_executor(wait=True)


def _build_camera_and_nvr(
    vis: MockTNS,
    get_db_session: Callable[[], Session],
    base_dir: str,
    *,
    continuous_recording: bool,
    create_event_clip: bool,
    idle_timeout: int = 10,
    max_recording_time: int = 300,
    motion_detector: MockMotionDetector | None = None,
    object_detector: MockObjectDetector | None = None,
) -> tuple[NVR, MockCamera, _DBRecorder]:
    """Build an NVR wired with a real DB-backed AbstractRecorder."""
    recorder_cfg = {
        CONFIG_RECORDER: {
            CONFIG_CONTINUOUS_RECORDING: continuous_recording,
            CONFIG_CREATE_EVENT_CLIP: create_event_clip,
            CONFIG_IDLE_TIMEOUT: idle_timeout,
            CONFIG_LOOKBACK: 5,
            CONFIG_MAX_RECORDING_TIME: max_recording_time,
            CONFIG_FILENAME_PATTERN: "%H-%M-%S",
            CONFIG_SCHEDULE: None,
            CONFIG_THUMBNAIL: {CONFIG_SAVE_TO_DISK: True},
        }
    }
    cam = MockCamera(
        vis=vis,
        identifier="cam_coalesce",
        config=recorder_cfg,
        output_fps=5,
    )
    cam.thumbnails_folder = os.path.join(base_dir, "thumbnails")
    cam.event_clips_folder = os.path.join(base_dir, "event_clips")
    cam.segments_folder = os.path.join(base_dir, "segments")
    cam.temp_segments_folder = os.path.join(base_dir, "temp_segments")
    cam.shared_frames = MagicMock()
    cam.shared_frames.get_decoded_frame_rgb.return_value = np.full(
        (360, 640, 3), 120, dtype=np.uint8
    )

    vis.data["storage"].get_session = get_db_session
    recorder = _DBRecorder(vis, recorder_cfg, cam)
    cam.recorder = recorder
    type(cam).is_recording = property(lambda self: self.recorder.is_recording)
    cam.start_recorder.side_effect = (
        lambda sf, objs, trig: recorder.start(sf, objs or [], trig)
    )
    cam.stop_recorder.side_effect = lambda: recorder.stop(recorder.active_recording)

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
            camera_identifier=cam.identifier,
            object_detector=object_detector or False,
            motion_detector=motion_detector or False,
        )
    return nvr, cam, recorder


def _feed_nvr_frame(nvr: NVR) -> None:
    """Queue one fresh frame and scanner tokens into NVR."""
    for scanner in nvr._frame_scanners.values():
        try:
            scanner.result_queue.get_nowait()
        except Exception:
            pass
        scanner.result_queue.put_nowait(object())
    event = Event(
        "frame",
        EventFrameBytesData(
            camera_identifier=nvr.camera.identifier,
            shared_frame=SimpleNamespace(  # type: ignore[arg-type]
                name="f1",
                capture_time=time.time(),
            ),
        ),
        time.time(),
    )
    nvr._frame_queue.put_nowait(event)


def test_continuous_mode_enforces_20s_idle_floor_and_reopens_within_15s(
    vis: MockTNS,
    get_db_session: Callable[[], Session],
    tmp_path,
    monkeypatch,
) -> None:
    """Continuous mode without event clips uses 20s floor and reopens within 15s."""
    clock = _FakeClock()
    monkeypatch.setattr("tns.components.nvr.nvr.utcnow", lambda: clock.now)
    monkeypatch.setattr("tns.domains.camera.recorder.utcnow", lambda: clock.now)

    motion = MockMotionDetector(
        fps=5, trigger_event_recording=True, recorder_keepalive=True
    )
    nvr, cam, recorder = _build_camera_and_nvr(
        vis,
        get_db_session,
        str(tmp_path),
        continuous_recording=True,
        create_event_clip=False,
        idle_timeout=10,
        motion_detector=motion,
    )

    with patch(
        "tns.domains.camera.recorder.cv2.imwrite", return_value=True
    ) as mock_write:
        # Initial motion triggers recording #1
        motion.motion_detected = True
        _feed_nvr_frame(nvr)
        nvr._run()
        assert recorder.is_recording is True
        assert recorder.active_recording is not None
        first_rec_id = recorder.active_recording.id

        # Motion pauses -> 20s idle floor applies (not 10s)
        motion.motion_detected = False
        _feed_nvr_frame(nvr)
        nvr._run()
        assert nvr._seconds_left == CONTINUOUS_EVENT_IDLE_FLOOR_SECONDS

        clock.advance(10)
        _feed_nvr_frame(nvr)
        nvr._run()
        assert recorder.is_recording is True

        # Reaches 20s -> closes recording #1
        clock.advance(10)
        _feed_nvr_frame(nvr)
        nvr._run()
        assert recorder.is_recording is False
        assert cam.start_recorder.call_count == 1

        # Re-triggered 8s later (<=15s) with same TriggerTypes.MOTION -> reopens row #1
        clock.advance(8)
        motion.motion_detected = True
        _feed_nvr_frame(nvr)
        nvr._run()
        assert recorder.is_recording is True
        assert recorder.active_recording is not None
        assert recorder.active_recording.id == first_rec_id
        assert recorder.active_recording.end_time is None
        assert cam.start_recorder.call_count == 1
        drain_thumbnail_futures(timeout=5.0)
        # Only initial recording encoded thumbnails (1 id + 1 latest_thumbnail)
        assert mock_write.call_count == 2

    with get_db_session() as session:
        rows = session.execute(select(Recordings)).scalars().all()
        assert len(rows) == 1
        assert rows[0].id == first_rec_id
        assert rows[0].end_time is None

    # Close again and wait >15s -> next trigger creates a distinct row #2
    motion.motion_detected = False
    _feed_nvr_frame(nvr)
    nvr._run()
    clock.advance(20)
    _feed_nvr_frame(nvr)
    nvr._run()
    assert recorder.is_recording is False

    clock.advance(16)
    motion.motion_detected = True
    _feed_nvr_frame(nvr)
    nvr._run()
    assert recorder.is_recording is True
    assert recorder.active_recording is not None
    assert recorder.active_recording.id != first_rec_id

    with get_db_session() as session:
        rows = session.execute(select(Recordings)).scalars().all()
        assert len(rows) == 2


def test_continuous_reopen_respects_trigger_type_and_max_recording_time(
    vis: MockTNS,
    get_db_session: Callable[[], Session],
    tmp_path,
    monkeypatch,
) -> None:
    """Reopen requires same trigger_type and total duration < max_recording_time."""
    clock = _FakeClock()
    monkeypatch.setattr("tns.components.nvr.nvr.utcnow", lambda: clock.now)
    monkeypatch.setattr("tns.domains.camera.recorder.utcnow", lambda: clock.now)

    motion = MockMotionDetector(
        fps=5, trigger_event_recording=True, recorder_keepalive=True
    )
    obj_det = MockObjectDetector(fps=5, scan_on_motion_only=False)
    nvr, _cam, recorder = _build_camera_and_nvr(
        vis,
        get_db_session,
        str(tmp_path),
        continuous_recording=True,
        create_event_clip=False,
        idle_timeout=10,
        max_recording_time=35,
        motion_detector=motion,
        object_detector=obj_det,
    )

    # Start by MOTION
    motion.motion_detected = True
    _feed_nvr_frame(nvr)
    nvr._run()
    rec1_id = recorder.active_recording.id  # type: ignore[union-attr]

    # Stop after 20s floor
    motion.motion_detected = False
    _feed_nvr_frame(nvr)
    nvr._run()
    clock.advance(20)
    _feed_nvr_frame(nvr)
    nvr._run()
    assert recorder.is_recording is False

    # Different trigger_type (OBJECT) within 5s -> creates new row
    clock.advance(5)
    person_obj = DetectedObject("person", 0.9, 0.1, 0.1, 0.5, 0.8, (640, 360))
    person_obj.trigger_event_recording = True
    obj_det.objects_in_fov = [person_obj]
    _feed_nvr_frame(nvr)
    nvr._run()
    assert recorder.active_recording is not None
    rec2_id = recorder.active_recording.id
    assert rec2_id != rec1_id

    # Stop rec2 after 20s and exceed max_recording_time=35 (advance 20 + 16s from start)
    obj_det.objects_in_fov = []
    _feed_nvr_frame(nvr)
    nvr._run()
    clock.advance(20)
    _feed_nvr_frame(nvr)
    nvr._run()
    assert recorder.is_recording is False

    # Re-trigger OBJECT within 15s (at +15s from close, total 35s >= max 35s)
    clock.advance(15)
    person_obj_2 = DetectedObject("person", 0.9, 0.1, 0.1, 0.5, 0.8, (640, 360))
    person_obj_2.trigger_event_recording = True
    obj_det.objects_in_fov = [person_obj_2]
    _feed_nvr_frame(nvr)
    nvr._run()
    assert recorder.active_recording is not None
    assert recorder.active_recording.id != rec2_id


@pytest.mark.parametrize(
    ("continuous_recording", "create_event_clip"),
    [
        (False, False),
        (True, True),
    ],
)
def test_event_only_and_event_clip_modes_keep_exact_idle_timeout(
    vis: MockTNS,
    get_db_session: Callable[[], Session],
    tmp_path,
    monkeypatch,
    caplog: pytest.LogCaptureFixture,
    continuous_recording: bool,
    create_event_clip: bool,
) -> None:
    """Non-continuous or event-clip mode uses exact idle_timeout and DEBUG logs."""
    clock = _FakeClock()
    monkeypatch.setattr("tns.components.nvr.nvr.utcnow", lambda: clock.now)
    monkeypatch.setattr("tns.domains.camera.recorder.utcnow", lambda: clock.now)
    caplog.set_level(logging.INFO)

    motion = MockMotionDetector(
        fps=5, trigger_event_recording=True, recorder_keepalive=True
    )
    nvr, _cam, recorder = _build_camera_and_nvr(
        vis,
        get_db_session,
        str(tmp_path),
        continuous_recording=continuous_recording,
        create_event_clip=create_event_clip,
        idle_timeout=10,
        motion_detector=motion,
    )

    motion.motion_detected = True
    _feed_nvr_frame(nvr)
    nvr._run()
    rec1_id = recorder.active_recording.id  # type: ignore[union-attr]

    # Motion stops -> exact 10s timeout, zero INFO countdown log lines
    caplog.clear()
    motion.motion_detected = False
    _feed_nvr_frame(nvr)
    nvr._run()
    assert nvr._seconds_left == 10
    info_countdown = [
        r
        for r in caplog.records
        if r.levelno >= logging.INFO and "Stopping recording in:" in r.message
    ]
    assert info_countdown == []

    # Verify DEBUG log level is emitted when DEBUG capture is active
    with caplog.at_level(logging.DEBUG):
        clock.advance(1)
        _feed_nvr_frame(nvr)
        nvr._run()
        assert any(
            r.levelno == logging.DEBUG and "Stopping recording in: 9s" in r.message
            for r in caplog.records
        )

    clock.advance(9)
    _feed_nvr_frame(nvr)
    nvr._run()
    assert recorder.is_recording is False

    # Re-triggering after 2s creates a distinct row (no coalescing)
    clock.advance(2)
    motion.motion_detected = True
    _feed_nvr_frame(nvr)
    nvr._run()
    assert recorder.active_recording is not None
    assert recorder.active_recording.id != rec1_id


def test_operation_state_sensor_dedups_and_throttles_ws_except_recording(
    vis: MockTNS,
) -> None:
    """Rapid scanning/idle flips within <2s emit <=1 WS update; recording is instant."""
    cam = MockCamera(identifier="cam_op_throttle")
    mock_nvr = SimpleNamespace(camera=cam)
    sensor = OperationStateSensor(vis, mock_nvr)  # type: ignore[arg-type]
    sensor.entity_id = "sensor.cam_op_throttle_operation_state"
    sensor.vis = vis

    set_state_mock = MagicMock()
    vis.states.set_state = set_state_mock  # type: ignore[method-assign]
    clock = {"now": 50.0}

    def emit(op_state: OperationState) -> None:
        sensor.handle_event(
            Event(
                "op",
                EventOperationState(
                    camera_identifier=cam.identifier, operation_state=op_state
                ),
                clock["now"],
            )
        )

    with patch(
        "tns.components.nvr.sensor.time.monotonic", side_effect=lambda: clock["now"]
    ):
        emit(OperationState.SCANNING_FOR_MOTION)
        assert set_state_mock.call_count == 1

        # Redundant duplicate state+attributes skipped
        clock["now"] = 50.1
        emit(OperationState.SCANNING_FOR_MOTION)
        assert set_state_mock.call_count == 1

        # Rapid scanning <-> idle flip-flops within <2.0s throttled
        clock["now"] = 50.4
        emit(OperationState.IDLE)
        clock["now"] = 50.9
        emit(OperationState.SCANNING_FOR_OBJECTS)
        clock["now"] = 51.3
        emit(OperationState.IDLE)
        assert set_state_mock.call_count == 1
        assert sensor.state == "idle"

        # Recording transition emits immediately even inside 2.0s window
        clock["now"] = 51.5
        emit(OperationState.RECORDING)
        assert set_state_mock.call_count == 2
        assert sensor.state == "recording"

        # Leaving recording also emits immediately so UI badge clears
        clock["now"] = 52.0
        emit(OperationState.IDLE)
        assert set_state_mock.call_count == 3
        assert sensor.state == "idle"

        # Another flip <2.0s after leaving recording is throttled until >=2.0s
        clock["now"] = 53.0
        emit(OperationState.SCANNING_FOR_MOTION)
        assert set_state_mock.call_count == 3

        clock["now"] = 54.1
        sensor.flush_if_due()
        assert set_state_mock.call_count == 4
