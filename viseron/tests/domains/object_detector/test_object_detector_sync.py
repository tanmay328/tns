"""Tests for non-blocking NVR and AbstractObjectDetector result synchronization."""

from __future__ import annotations

import logging
import time
from queue import LifoQueue
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock

import numpy as np

from tns.components.nvr.nvr import FrameIntervalCalculator
from tns.components.yolo.object_detector import (
    ObjectDetector as YoloObjectDetector,
    _SharedYoloRuntime,
)
from tns.domains.camera.shared_frames import SharedFrame
from tns.domains.object_detector import AbstractObjectDetector
from tns.domains.object_detector.const import (
    CONFIG_CAMERAS,
    CONFIG_FPS,
    CONFIG_LABELS,
    CONFIG_LOG_ALL_OBJECTS,
    CONFIG_MASK,
    CONFIG_MAX_FRAME_AGE,
    CONFIG_SCAN_ON_MOTION_ONLY,
    CONFIG_ZONES,
    EVENT_OBJECT_DETECTOR_RESULT,
    EVENT_OBJECT_DETECTOR_SCAN,
)
from tns.events import Event

from tests.common import MockCamera, MockComponent

if TYPE_CHECKING:
    from tests.conftest import MockTNS


class _SyncTestDetector(AbstractObjectDetector):
    """Concrete AbstractObjectDetector for testing result queue synchronization."""

    def __init__(
        self,
        vis: MockTNS,
        config: dict[str, Any],
        camera_identifier: str,
        *,
        behavior: str = "none",
    ) -> None:
        self._behavior = behavior
        super().__init__(vis, "test_od_sync", config, camera_identifier)

    def preprocess(self, frame: np.ndarray) -> np.ndarray:
        """Return frame unchanged."""
        return frame

    def return_objects(self, frame: np.ndarray):
        """Simulate None return or unexpected exception."""
        if self._behavior == "raise":
            raise RuntimeError("simulated inference crash")


def _make_config(max_frame_age: int = 2) -> dict[str, Any]:
    """Build minimal ObjectDetector config for sync tests."""
    return {
        CONFIG_CAMERAS: {
            "cam1": {
                CONFIG_FPS: 1,
                CONFIG_SCAN_ON_MOTION_ONLY: False,
                CONFIG_LABELS: [],
                CONFIG_MAX_FRAME_AGE: max_frame_age,
                CONFIG_LOG_ALL_OBJECTS: False,
                CONFIG_MASK: [],
                CONFIG_ZONES: [],
            }
        }
    }


def _make_shared_frame(capture_time: float) -> SharedFrame:
    """Create a minimal SharedFrame with a controlled capture_time."""
    frame = SharedFrame(
        frame_bytes=b"\x00\x00\x00\x00",
        color_plane_width=2,
        color_plane_height=2,
        pixel_format="yuv420p",
        resolution=(640, 480),
        camera_identifier="cam1",
    )
    frame.capture_time = capture_time
    return frame


def test_stale_frame_none_return_and_exception_always_emit_result(
    vis: MockTNS,
) -> None:
    """Skipped, None, or crashing frames emit result events instead of stalling."""
    MockComponent(vis, "test_od_sync")
    cam = MockCamera(vis, identifier="cam1", resolution=(640, 480))
    cam.shared_frames.get_decoded_frame_rgb = MagicMock(
        return_value=np.zeros((480, 640, 3), dtype=np.uint8)
    )

    result_topic = EVENT_OBJECT_DETECTOR_RESULT.format(camera_identifier="cam1")

    def _result_dispatch_count() -> int:
        return sum(
            1
            for call in vis.dispatch_event.call_args_list
            if call.args and call.args[0] == result_topic
        )

    det = _SyncTestDetector(
        vis, _make_config(max_frame_age=1), "cam1", behavior="none"
    )
    try:
        # 1. Stale frame > max_frame_age must emit scanner result instead of hanging NVR
        stale_frame = _make_shared_frame(capture_time=time.time() - 10.0)
        det.object_detection_queue.put(
            Event(
                "object_detector/cam1/scan",
                MagicMock(shared_frame=stale_frame),
                time.time(),
            )
        )
        deadline = time.monotonic() + 2.0
        while _result_dispatch_count() < 1 and time.monotonic() < deadline:
            time.sleep(0.02)
        assert _result_dispatch_count() == 1

        # 2. return_objects() returning None must emit scanner result
        fresh_frame = _make_shared_frame(capture_time=time.time())
        det._detect(fresh_frame, time.time())
        assert _result_dispatch_count() == 2

        # 3. Exception during _detect must be caught and still emit scanner result
        det._behavior = "raise"
        det.object_detection_queue.put(
            Event(
                "object_detector/cam1/scan",
                MagicMock(shared_frame=fresh_frame),
                time.time(),
            )
        )
        deadline = time.monotonic() + 2.0
        while _result_dispatch_count() < 3 and time.monotonic() < deadline:
            time.sleep(0.02)
        assert _result_dispatch_count() == 3
    finally:
        det.stop()


def test_frame_interval_calculator_drains_stale_result_before_scan(
    vis: MockTNS,
) -> None:
    """Late results after a prior timeout are cleared before dispatching a new scan."""
    calc = FrameIntervalCalculator(
        vis,
        camera_identifier="cam1",
        name="object_detector",
        logger=logging.getLogger(__name__),
        output_fps=5,
        scan_fps=1,
        topic_scan=EVENT_OBJECT_DETECTOR_SCAN.format(camera_identifier="cam1"),
        topic_result=EVENT_OBJECT_DETECTOR_RESULT.format(camera_identifier="cam1"),
        domain_instance=None,
    )
    try:
        calc.scan = True
        calc.scan_error = True
        calc.result_queue.put("stale_late_result")
        assert calc.result_queue.qsize() == 1

        dispatched = calc.check_scan_interval(_make_shared_frame(time.time()))
        assert dispatched is True
        assert calc.result_queue.empty()
    finally:
        calc.unload()


def test_detect_dispatches_scanner_result_before_insert_objects(
    vis: MockTNS,
) -> None:
    """Scanner result must notify NVR before slow snapshot/DB persistence runs."""
    MockComponent(vis, "test_od_sync")
    cam = MockCamera(vis, identifier="cam1", resolution=(640, 480))
    cam.shared_frames.get_decoded_frame_rgb = MagicMock(
        return_value=np.zeros((480, 640, 3), dtype=np.uint8)
    )

    order: list[str] = []
    result_topic = EVENT_OBJECT_DETECTOR_RESULT.format(camera_identifier="cam1")

    def _track_dispatch(*args: Any, **_kwargs: Any) -> None:
        if args and args[0] == result_topic:
            order.append("dispatch_result")

    vis.dispatch_event.side_effect = _track_dispatch

    det = _SyncTestDetector(
        vis, _make_config(max_frame_age=2), "cam1", behavior="none"
    )
    det.return_objects = lambda _frame: []  # type: ignore[method-assign]
    det._insert_objects = lambda _sf, _objs: order.append("insert_objects")  # type: ignore[method-assign]
    try:
        fresh_frame = _make_shared_frame(capture_time=time.time())
        det._detect(fresh_frame, time.time())
        assert order == ["dispatch_result", "insert_objects"]
        diag = det.scan_diagnostics()
        assert "stage=" in diag
        assert "last_infer=" in diag
    finally:
        det.stop()


def test_yolo_busy_slot_respects_active_frame_deadline() -> None:
    """YoloObjectDetector skips inference instead of hanging when slot stays busy."""
    fake = YoloObjectDetector.__new__(YoloObjectDetector)
    fake._camera_identifier = "cam_busy"
    fake._detector = object()
    fake._runtime_entry = _SharedYoloRuntime(
        key=("yolov8n.pt", "cpu", "cpu", False),
        target_concurrency=1,
        primary_detector=fake._detector,
        slots=LifoQueue(),  # Empty = simulated busy slot held by another camera
        total_slots=1,
    )
    fake._active_frame_deadline = time.time() + 0.05

    started = time.monotonic()
    res = YoloObjectDetector.return_objects(fake, np.zeros((16, 16, 3), dtype=np.uint8))
    elapsed = time.monotonic() - started
    assert res is None
    assert elapsed < 1.0
