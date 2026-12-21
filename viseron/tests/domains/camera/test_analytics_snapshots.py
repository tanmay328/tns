"""Tests for annotated analytics HD snapshot writes."""

from __future__ import annotations

import datetime
import os
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, patch

import numpy as np

from tns.components.storage.models import Recordings, TriggerTypes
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
from tns.domains.camera.recorder import (
    AbstractRecorder,
    drain_thumbnail_futures,
    shutdown_thumbnail_executor,
)
from tns.domains.object_detector.detected_object import DetectedObject
from tns.helpers import _get_object_text
from tns.tns_types import SnapshotDomain

from tests.common import MockCamera

if TYPE_CHECKING:
    from collections.abc import Callable

    from sqlalchemy.orm import Session

    from tests.conftest import MockTNS


def test_person_label_format() -> None:
    obj = DetectedObject("person", 0.8, 0.1, 0.1, 0.4, 0.5, (100, 100))
    assert _get_object_text(obj) == "Person 80%"


def _make_recorder(camera: MagicMock) -> MagicMock:
    recorder = MagicMock()
    recorder._camera = camera
    recorder._logger = MagicMock()
    recorder._analytics_snapshot_domains = (
        AbstractRecorder._analytics_snapshot_domains.__get__(recorder, AbstractRecorder)
    )
    recorder._maybe_write_analytics_snapshots = (
        AbstractRecorder._maybe_write_analytics_snapshots.__get__(
            recorder, AbstractRecorder
        )
    )
    return recorder


def test_maybe_write_analytics_snapshots_annotates_and_fans_out() -> None:
    camera = MagicMock()
    camera.identifier = "cam1"
    camera._analytics_snapshot_kinds = ["trespass", "people_counter"]
    written: list[tuple[SnapshotDomain, str, tuple[int, int]]] = []

    def _write_snapshot(frame, domain, subfolder=None, filename=None):
        written.append((domain, filename, frame.shape[:2]))
        return f"/tmp/{domain.value}/{filename}"

    camera.write_snapshot.side_effect = _write_snapshot

    recorder = _make_recorder(camera)

    hd = np.zeros((720, 1280, 3), dtype=np.uint8)
    objects = [DetectedObject("person", 0.8, 0.2, 0.2, 0.5, 0.6, (640, 360))]
    start_time = datetime.datetime(2024, 1, 2, 15, 4, 5, tzinfo=datetime.timezone.utc)

    def _run_sync(fn, *args):
        fn(*args)
        return MagicMock()

    with (
        patch(
            "tns.domains.camera.recorder._submit_thumbnail_future",
            side_effect=_run_sync,
        ),
        patch("tns.domains.camera.recorder.draw_objects") as draw_mock,
    ):
        recorder._maybe_write_analytics_snapshots(
            recording_id=42,
            start_time=start_time,
            trigger_type=TriggerTypes.TRESPASS,
            hd_frame=hd,
            objects_in_fov=objects,
        )

    assert camera._analytics_snapshot_kinds == []
    draw_mock.assert_called_once()
    args, kwargs = draw_mock.call_args
    assert args[1] == objects
    assert kwargs.get("resolution") == (1280, 720) or (
        len(args) > 2 and args[2] == (1280, 720)
    )
    domains = {item[0] for item in written}
    assert SnapshotDomain.TRESPASS in domains
    assert SnapshotDomain.PEOPLE_COUNTER in domains
    assert all(item[1] == "42_15-04-05.jpg" for item in written)
    assert all(item[2] == (720, 1280) for item in written)
    # Must not touch Home latest snapshot helpers.
    assert not hasattr(camera, "cache_latest_snapshot") or not getattr(
        camera.cache_latest_snapshot, "called", False
    )


def test_maybe_write_highlights_crosser_and_draws_tripwire_line() -> None:
    """With a tripwire crosser bbox + line, the snapshot draws the line and
    highlights only the crosser (IN/OUT) and fades the rest — never the plain
    all-boxes `draw_objects` render."""
    camera = MagicMock()
    camera.identifier = "cam1"
    camera._analytics_snapshot_kinds = ["trespass"]
    camera.write_snapshot.side_effect = lambda *a, **k: "/tmp/x.jpg"

    recorder = _make_recorder(camera)
    hd = np.zeros((720, 1280, 3), dtype=np.uint8)
    objects = [DetectedObject("person", 0.8, 0.2, 0.2, 0.5, 0.6, (640, 360))]
    start_time = datetime.datetime(2024, 1, 2, 15, 4, 5, tzinfo=datetime.timezone.utc)

    def _run_sync(fn, *args):
        fn(*args)
        return MagicMock()

    with (
        patch(
            "tns.domains.camera.recorder._submit_thumbnail_future",
            side_effect=_run_sync,
        ),
        patch("tns.domains.camera.recorder.draw_objects") as draw_objects_mock,
        patch("tns.domains.camera.recorder.draw_tripwire_line") as line_mock,
        patch("tns.domains.camera.recorder.draw_faded_objects") as faded_mock,
        patch("tns.domains.camera.recorder.draw_crossing_highlight") as hl_mock,
    ):
        recorder._maybe_write_analytics_snapshots(
            recording_id=7,
            start_time=start_time,
            trigger_type=TriggerTypes.TRESPASS,
            hd_frame=hd,
            objects_in_fov=objects,
            trigger_direction="in",
            tripwire_line=((0.1, 0.5), (0.9, 0.5)),
            crosser_bbox=(0.3, 0.3, 0.55, 0.75),
        )

    draw_objects_mock.assert_not_called()
    line_mock.assert_called_once()
    faded_mock.assert_called_once()
    hl_mock.assert_called_once()
    # The crosser direction is passed through to the highlight.
    assert hl_mock.call_args.args[2] == "in"


def test_maybe_write_ignores_invalid_tripwire_overlay() -> None:
    """A malformed crosser bbox falls back to the plain all-boxes render."""
    camera = MagicMock()
    camera.identifier = "cam1"
    camera._analytics_snapshot_kinds = ["trespass"]
    camera.write_snapshot.side_effect = lambda *a, **k: "/tmp/x.jpg"

    recorder = _make_recorder(camera)
    hd = np.zeros((720, 1280, 3), dtype=np.uint8)
    objects = [DetectedObject("person", 0.8, 0.2, 0.2, 0.5, 0.6, (640, 360))]

    def _run_sync(fn, *args):
        fn(*args)
        return MagicMock()

    with (
        patch(
            "tns.domains.camera.recorder._submit_thumbnail_future",
            side_effect=_run_sync,
        ),
        patch("tns.domains.camera.recorder.draw_objects") as draw_objects_mock,
        patch("tns.domains.camera.recorder.draw_crossing_highlight") as hl_mock,
    ):
        recorder._maybe_write_analytics_snapshots(
            recording_id=8,
            start_time=datetime.datetime(
                2024, 1, 2, 15, 4, 5, tzinfo=datetime.timezone.utc
            ),
            trigger_type=TriggerTypes.TRESPASS,
            hd_frame=hd,
            objects_in_fov=objects,
            crosser_bbox=(0.3, 0.3),  # too few values
        )

    draw_objects_mock.assert_called_once()
    hl_mock.assert_not_called()


def test_maybe_write_skips_non_analytics_triggers() -> None:
    camera = MagicMock()
    camera.identifier = "cam1"
    camera._analytics_snapshot_kinds = []
    recorder = _make_recorder(camera)

    recorder._maybe_write_analytics_snapshots(
        recording_id=1,
        start_time=datetime.datetime.now(tz=datetime.timezone.utc),
        trigger_type=TriggerTypes.MOTION,
        hd_frame=np.zeros((100, 100, 3), dtype=np.uint8),
        objects_in_fov=[],
    )
    camera.write_snapshot.assert_not_called()


class _ConcreteAnalyticsRecorder(AbstractRecorder):
    """Minimal AbstractRecorder subclass for analytics start() tests."""

    def __init__(
        self, vis: MockTNS, config: dict[str, Any], camera: MockCamera
    ) -> None:
        super().__init__(vis, "test", config, camera)

    def _start(self, recording, shared_frame, objects_in_fov) -> None:
        pass

    def _stop(self, recording) -> None:
        pass


def test_start_uses_shared_frame_for_analytics_snapshots_not_mainstream_still(
    vis: MockTNS,
    get_db_session: Callable[[], Session],
    tmp_path,
) -> None:
    """start() draws YOLO boxes on shared_frame for both thumbnail and analytics."""
    cam = MockCamera(identifier="cam_analytics_opt_a")
    cam.thumbnails_folder = os.path.join(str(tmp_path), "thumbnails")
    cam.event_clips_folder = os.path.join(str(tmp_path), "event_clips")
    cam.segments_folder = os.path.join(str(tmp_path), "segments")
    cam.temp_segments_folder = os.path.join(str(tmp_path), "temp_segments")

    analyzed_frame = np.full((288, 352, 3), 50, dtype=np.uint8)
    cam.shared_frames = MagicMock()
    cam.shared_frames.get_decoded_frame_rgb.return_value = analyzed_frame
    cam.grab_mainstream_still = MagicMock(
        return_value=np.full((1080, 1920, 3), 210, dtype=np.uint8)
    )
    cam._analytics_snapshot_kinds = ["people_counter"]

    written: list[tuple[SnapshotDomain, np.ndarray]] = []
    def _write_analytics_snapshot(frame, domain, **_kwargs):
        written.append((domain, frame.copy()))
        return "/tmp/snap.jpg"

    cam.write_snapshot = MagicMock(side_effect=_write_analytics_snapshot)
    vis.data["storage"].get_session = get_db_session

    cfg = {
        CONFIG_RECORDER: {
            CONFIG_LOOKBACK: 5,
            CONFIG_IDLE_TIMEOUT: 10,
            CONFIG_MAX_RECORDING_TIME: 300,
            CONFIG_FILENAME_PATTERN: "%H-%M-%S",
            CONFIG_CREATE_EVENT_CLIP: False,
            CONFIG_THUMBNAIL: {CONFIG_SAVE_TO_DISK: True},
        }
    }
    recorder = _ConcreteAnalyticsRecorder(vis, cfg, cam)
    detected = [DetectedObject("person", 0.88, 0.2, 0.2, 0.6, 0.7, (352, 288))]

    try:
        recording = recorder.start(
            MagicMock(), detected, TriggerTypes.PEOPLE_COUNTER
        )
        drain_thumbnail_futures(timeout=5.0)
    finally:
        shutdown_thumbnail_executor(wait=True)

    cam.grab_mainstream_still.assert_not_called()
    assert recording.thumbnail is not None
    assert recording.thumbnail.shape == (288, 352, 3)
    assert len(written) == 1
    assert written[0][0] == SnapshotDomain.PEOPLE_COUNTER
    assert written[0][1].shape == (288, 352, 3)
    # Boxes were drawn onto the 352x288 analyzed frame (mean shifted from 50).
    assert not np.array_equal(written[0][1], analyzed_frame)
    # Original analyzed_frame array was not mutated by thumbnail creation.
    assert np.all(analyzed_frame == 50)


def test_initial_trigger_type_preserved_across_promotion(
    vis: MockTNS,
    get_db_session: Callable[[], Session],
    tmp_path,
) -> None:
    """Promoting an OBJECT clip to TRESPASS preserves initial_trigger_type."""
    cam = MockCamera(identifier="cam_initial_trigger_test")
    cam.thumbnails_folder = os.path.join(str(tmp_path), "thumbnails")
    cam.event_clips_folder = os.path.join(str(tmp_path), "event_clips")
    cam.segments_folder = os.path.join(str(tmp_path), "segments")
    cam.temp_segments_folder = os.path.join(str(tmp_path), "temp_segments")

    frame = np.full((288, 352, 3), 40, dtype=np.uint8)
    cam.shared_frames = MagicMock()
    cam.shared_frames.get_decoded_frame_rgb.return_value = frame
    cam.write_snapshot = MagicMock(return_value="/tmp/trespass.jpg")
    vis.data["storage"].get_session = get_db_session

    cfg = {
        CONFIG_RECORDER: {
            CONFIG_LOOKBACK: 5,
            CONFIG_IDLE_TIMEOUT: 10,
            CONFIG_MAX_RECORDING_TIME: 300,
            CONFIG_FILENAME_PATTERN: "%H-%M-%S",
            CONFIG_CREATE_EVENT_CLIP: False,
            CONFIG_THUMBNAIL: {CONFIG_SAVE_TO_DISK: True},
        }
    }
    recorder = _ConcreteAnalyticsRecorder(vis, cfg, cam)
    detected = [DetectedObject("person", 0.9, 0.2, 0.2, 0.5, 0.8, (352, 288))]

    try:
        rec = recorder.start(MagicMock(), detected, TriggerTypes.OBJECT)
        assert rec.trigger_type == TriggerTypes.OBJECT
        assert rec.initial_trigger_type == TriggerTypes.OBJECT

        promoted = recorder.promote_active_recording_analytics(
            trigger_type=TriggerTypes.TRESPASS,
            shared_frame=MagicMock(),
            objects_in_fov=detected,
            snapshot_kinds=["trespass"],
        )
        assert promoted is True
        drain_thumbnail_futures(timeout=5.0)
    finally:
        shutdown_thumbnail_executor(wait=True)

    assert rec.trigger_type == TriggerTypes.TRESPASS
    assert rec.initial_trigger_type == TriggerTypes.OBJECT

    with get_db_session() as session:
        row = session.get(Recordings, rec.id)
        assert row is not None
        assert row.trigger_type == TriggerTypes.TRESPASS
        assert row.initial_trigger_type == TriggerTypes.OBJECT

    by_date = recorder.get_recordings(datetime.timedelta(0))
    serialized = next(iter(next(iter(by_date.values())).values()))
    assert serialized["trigger_type"] == TriggerTypes.TRESPASS
    assert serialized["initial_trigger_type"] == TriggerTypes.OBJECT
