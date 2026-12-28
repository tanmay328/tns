"""Tests for tripwire crossing evidence (snapshot + event row), recording-free."""

from __future__ import annotations

import os
import re
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import cv2
import numpy as np
import pytest

from tns.domains.object_detector.detected_object import DetectedObject
from tns.domains.object_detector.tripwire import (
    LINE_MODE_EXTENDED,
    PendingCrossingCapture,
    TripwireCrossEvent,
)
from tns.domains.object_detector.tripwire_capture import (
    TripwireCaptureWriter,
    render_crossing_snapshot,
    resolve_snapshot_folder,
    tripwire_snapshot_filename,
)
from tns.helpers.platform import to_files_url

LINE = ((0.2, 0.5), (0.8, 0.5))
CROSSER = (0.45, 0.35, 0.55, 0.55)
CROSSED_AT = 1_766_400_000.25


def _camera(tmp_path, frame: np.ndarray | None = None) -> SimpleNamespace:
    image = frame if frame is not None else np.zeros((120, 200, 3), dtype=np.uint8)
    return SimpleNamespace(
        identifier="cam_synthetic",
        snapshots_trespass_folder=str(tmp_path / "trespass"),
        snapshots_people_counter_folder=str(tmp_path / "people_counter"),
        shared_frames=SimpleNamespace(get_decoded_frame_rgb=lambda _sf: image.copy()),
    )


def _capture(**overrides: Any) -> PendingCrossingCapture:
    base: dict[str, Any] = {
        "kinds": ["trespass"],
        "events": [TripwireCrossEvent("in", "person", CROSSED_AT, track_id=1)],
        "objects": [],
        "shared_frame": object(),
        "timestamp": CROSSED_AT,
        "trigger_recording": False,
        "recording_kinds": [],
        "direction": "in",
        "line": LINE,
        "crosser_bbox": CROSSER,
    }
    base.update(overrides)
    return PendingCrossingCapture(**base)


@pytest.fixture(autouse=True)
def inline_executor():
    with patch(
        "tns.domains.camera.recorder._submit_thumbnail_future", return_value=None
    ):
        yield


def test_filename_encodes_crossing_time_and_direction() -> None:
    name = tripwire_snapshot_filename(CROSSED_AT, 7, "out")
    assert name == "tw_1766400000250_7_out.jpg"
    assert re.match(r"^tw_\d+_\d+_(in|out)\.jpg$", name)


def test_snapshot_folder_resolved_through_event_registry(tmp_path) -> None:
    cam = _camera(tmp_path)
    assert resolve_snapshot_folder(cam, "trespass") == cam.snapshots_trespass_folder
    assert (
        resolve_snapshot_folder(cam, "people_counter")
        == cam.snapshots_people_counter_folder
    )
    assert resolve_snapshot_folder(cam, "not_a_kind") is None
    assert resolve_snapshot_folder(SimpleNamespace(), "trespass") is None


def test_snapshot_and_event_saved_with_recording_disabled(tmp_path) -> None:
    """The proof snapshot + DB row never depend on a clip being recorded."""
    get_session = MagicMock()
    writer = TripwireCaptureWriter(_camera(tmp_path), get_session)
    capture = _capture(kinds=["trespass", "people_counter"])

    with patch("tns.domains.camera.recorder.record_tripwire_events") as mock_rec:
        requests = writer.process([capture])

    assert requests == []
    mock_rec.assert_called_once()
    args = mock_rec.call_args.args
    assert args[1] == "cam_synthetic"
    assert args[2] is None
    assert args[3] == capture.events

    for kind in ("trespass", "people_counter"):
        files = os.listdir(tmp_path / kind)
        assert len(files) == 1
        name = files[0]
        assert name.startswith("tw_1766400000250_") and name.endswith("_in.jpg")
        assert os.path.getmtime(tmp_path / kind / name) == pytest.approx(
            CROSSED_AT, abs=1e-3
        )


def test_recording_request_only_when_trigger_enabled(tmp_path) -> None:
    writer = TripwireCaptureWriter(_camera(tmp_path), None)
    capture = _capture(trigger_recording=True, recording_kinds=["trespass"])
    requests = writer.process([capture])
    assert len(requests) == 1
    assert requests[0].kinds == ["trespass"]
    assert requests[0].direction == "in"
    assert requests[0].timestamp == CROSSED_AT


def test_each_crossing_gets_its_own_file(tmp_path) -> None:
    writer = TripwireCaptureWriter(_camera(tmp_path), None)
    writer.process(
        [
            _capture(direction="in"),
            _capture(direction="out", crosser_bbox=(0.1, 0.4, 0.2, 0.6)),
            _capture(direction="in", crosser_bbox=(0.7, 0.4, 0.8, 0.6)),
        ]
    )
    files = sorted(os.listdir(tmp_path / "trespass"))
    assert len(files) == 3
    assert sum(name.endswith("_out.jpg") for name in files) == 1


def test_failed_crossing_does_not_block_the_next(tmp_path) -> None:
    frames = iter([RuntimeError("decode failed"), np.zeros((120, 200, 3), np.uint8)])

    def _decode(_sf):
        item = next(frames)
        if isinstance(item, Exception):
            raise item
        return item

    cam = _camera(tmp_path)
    cam.shared_frames = SimpleNamespace(get_decoded_frame_rgb=_decode)
    logger = MagicMock()
    writer = TripwireCaptureWriter(cam, None, logger)
    writer.process([_capture(), _capture(direction="out")])

    files = os.listdir(tmp_path / "trespass")
    assert len(files) == 1 and files[0].endswith("_out.jpg")
    logger.warning.assert_called()


def test_db_failure_still_writes_snapshot(tmp_path) -> None:
    writer = TripwireCaptureWriter(_camera(tmp_path), MagicMock())
    with patch(
        "tns.domains.camera.recorder.record_tripwire_events",
        side_effect=RuntimeError("db down"),
    ):
        writer.process([_capture()])
    assert len(os.listdir(tmp_path / "trespass")) == 1


def test_missing_frame_skips_snapshot_but_keeps_event(tmp_path) -> None:
    writer = TripwireCaptureWriter(_camera(tmp_path), MagicMock())
    with patch("tns.domains.camera.recorder.record_tripwire_events") as mock_rec:
        writer.process([_capture(shared_frame=None)])
    mock_rec.assert_called_once()
    assert not os.path.exists(tmp_path / "trespass")


def _pixel(frame: np.ndarray, rel_x: float, rel_y: float) -> np.ndarray:
    h, w = frame.shape[:2]
    return frame[int(rel_y * (h - 1)), int(rel_x * (w - 1))]


def _box_edge_color(frame: np.ndarray, bbox) -> np.ndarray:
    h, w = frame.shape[:2]
    x1 = int(bbox[0] * w)
    ys = range(int(bbox[1] * h) + 4, int(bbox[3] * h) - 4)
    edge = np.array(
        [
            max(
                (frame[y, x] for x in range(x1 - 2, x1 + 3)),
                key=lambda px: int(px.sum()),
            )
            for y in ys
        ]
    )
    return np.median(edge, axis=0)


def test_render_marks_in_green_out_red_and_fades_bystanders() -> None:
    """IN crosser green, OUT co-crosser red, bystander grey (BGR frames)."""
    frame = np.zeros((300, 400, 3), dtype=np.uint8)
    co = (0.1, 0.3, 0.2, 0.6)
    bystander_box = (0.8, 0.1, 0.95, 0.35)
    bystander = DetectedObject("person", 0.9, *bystander_box, (400, 300))
    crosser_obj = DetectedObject("person", 0.9, *CROSSER, (400, 300))
    capture = _capture(
        objects=[crosser_obj, bystander],
        co_crossers=[(co, "out")],
    )
    render_crossing_snapshot(frame, capture)

    b, g, r = _box_edge_color(frame, CROSSER)
    assert g > 150 and g > r and g > b
    b, g, r = _box_edge_color(frame, co)
    assert r > 150 and r > g and r > b
    b, g, r = _box_edge_color(frame, bystander_box)
    assert max(b, g, r) < 200 and abs(int(b) - int(r)) < 60


def test_render_extended_mode_draws_beyond_drawn_endpoints() -> None:
    seg = np.zeros((200, 400, 3), dtype=np.uint8)
    ext = np.zeros((200, 400, 3), dtype=np.uint8)
    render_crossing_snapshot(seg, _capture(crosser_bbox=None))
    render_crossing_snapshot(
        ext, _capture(crosser_bbox=None, line_mode=LINE_MODE_EXTENDED)
    )
    left_strip = (slice(95, 106), slice(0, 70))
    assert seg[left_strip].sum() == 0
    assert ext[left_strip].sum() > 0


def test_rendered_snapshot_is_valid_jpeg(tmp_path) -> None:
    writer = TripwireCaptureWriter(_camera(tmp_path), None)
    writer.process([_capture()])
    name = os.listdir(tmp_path / "trespass")[0]
    image = cv2.imread(str(tmp_path / "trespass" / name))
    assert image is not None and image.shape[:2] == (120, 200)


def test_saved_crossing_notifies_ui_without_storing_event(tmp_path) -> None:
    """Each saved crossing pings the UI (live counter) and never fills the DB."""
    vis = MagicMock()
    writer = TripwireCaptureWriter(_camera(tmp_path), None, vis=vis)
    writer.process([_capture(direction="out")])
    # The lists of the Recordings page, then the pop-up
    changed, crossing = vis.dispatch_event.call_args_list
    assert changed.args[0] == "cam_synthetic/recordings/changed"
    assert changed.kwargs == {"store": False}
    args, kwargs = crossing
    assert args[0] == "cam_synthetic/tripwire/crossing"
    (saved,) = os.listdir(tmp_path / "trespass")
    payload = args[1].as_dict()
    seq = payload.pop("seq")
    assert payload == {
        "camera_identifier": "cam_synthetic",
        "direction": "out",
        "crossed_at": CROSSED_AT,
        # The live pop-up shows the very file Recordings lists.
        "snapshot_url": to_files_url("", str(tmp_path / "trespass" / saved)),
        "filename": saved,
    }
    assert saved == tripwire_snapshot_filename(CROSSED_AT, seq, "out")
    assert kwargs == {"store": False}


def test_notice_without_saved_snapshot_has_no_url(tmp_path) -> None:
    """No frame means no file, so the pop-up has nothing to show."""
    vis = MagicMock()
    writer = TripwireCaptureWriter(_camera(tmp_path), None, vis=vis)
    writer.process([_capture(direction="in", shared_frame=None)])
    payload = vis.dispatch_event.call_args.args[1].as_dict()
    assert payload["snapshot_url"] is None
    assert payload["filename"] is None
    assert payload["seq"] is None


def test_notice_failure_never_breaks_capture(tmp_path) -> None:
    vis = MagicMock()
    vis.dispatch_event.side_effect = RuntimeError("stream down")
    writer = TripwireCaptureWriter(_camera(tmp_path), None, vis=vis)
    writer.process([_capture()])
    assert len(os.listdir(tmp_path / "trespass")) == 1
    assert vis.dispatch_event.call_count == 2
