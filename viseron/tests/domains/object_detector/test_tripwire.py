"""Unit tests for the tripwire tracker (synthetic detections only)."""

from __future__ import annotations

from queue import SimpleQueue
import time
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest

from tns.components.nvr.const import OBJECT_DETECTOR
from tns.components.nvr.nvr import NVR
from tns.components.storage.models import TriggerTypes
from tns.domains.object_detector import AbstractObjectDetector
from tns.domains.object_detector.detected_object import DetectedObject
from tns.domains.object_detector.scan_pace import ScanPace
from tns.domains.object_detector.tripwire import (
    DEFAULT_TRIPWIRE_JITTER_SENSITIVITY,
    LINE_MODE_EXTENDED,
    LINE_MODE_SEGMENT,
    TripwireCrossEvent,
    TripwireTracker,
    build_tripwire_tracker,
    effective_line,
    jitter_band_fraction,
    merge_trigger_directions,
    normalize_jitter_sensitivity,
    normalize_line,
    normalize_line_mode,
    resolve_cross_direction,
)
from tns.domains.object_detector.tripwire_capture import TripwireRecordingRequest

# Horizontal segment across the middle of the frame. Feet above it (y < 0.5)
# are on the negative side, below it on the positive side, so walking down
# is "out" and walking up is "in" (positive -> negative == in).
LINE = ((0.2, 0.5), (0.8, 0.5))
BOX_H = 0.2
BOX_W = 0.06
DT = 0.2


def _person(cx: float, feet_y: float, conf: float = 0.9) -> DetectedObject:
    return DetectedObject(
        "person",
        conf,
        cx - BOX_W / 2,
        feet_y - BOX_H,
        cx + BOX_W / 2,
        feet_y,
        (100, 100),
    )


def _frame(ts: float) -> SimpleNamespace:
    return SimpleNamespace(capture_time=ts, camera_identifier="cam")


def _tracker(**kwargs: Any) -> TripwireTracker:
    kwargs.setdefault("line", LINE)
    kwargs.setdefault("trespass_enabled", True)
    return TripwireTracker(**kwargs)


def _run(
    tracker: TripwireTracker, frames: list[list[DetectedObject]], t0: float = 100.0
):
    """Feed frames DT apart; return (events, captures, shared frames)."""
    events = []
    captures = []
    shared = []
    for idx, objects in enumerate(frames):
        sf = _frame(t0 + idx * DT)
        shared.append(sf)
        events.extend(tracker.update(objects, shared_frame=sf))
        captures.extend(tracker.consume_pending_crossings())
    return events, captures, shared


def _walk(cx: float, ys: list[float]) -> list[list[DetectedObject]]:
    return [[_person(cx, y)] for y in ys]


# --------------------------------------------------------------------------
# Helpers / config


def test_normalize_line_valid_and_invalid() -> None:
    assert normalize_line([{"x": 0.1, "y": 0.5}, {"x": 0.9, "y": 0.5}]) == (
        (0.1, 0.5),
        (0.9, 0.5),
    )
    assert normalize_line([]) is None
    assert normalize_line([{"x": 0.1, "y": 0.5}]) is None
    assert normalize_line([{"x": 0.5, "y": 0.5}, {"x": 0.5, "y": 0.5}]) is None


def test_build_tracker_defaults_and_new_settings() -> None:
    base = {
        "line": [{"x": 0.2, "y": 0.5}, {"x": 0.8, "y": 0.5}],
        "trespass": {"enabled": True},
    }
    tracker = build_tripwire_tracker({"tripwire": dict(base)})
    assert tracker is not None
    assert tracker.line_mode == LINE_MODE_SEGMENT
    assert tracker.jitter_sensitivity == DEFAULT_TRIPWIRE_JITTER_SENSITIVITY

    tuned = build_tripwire_tracker(
        {"tripwire": {**base, "line_mode": "extended", "jitter_sensitivity": 90}}
    )
    assert tuned is not None
    assert tuned.line_mode == LINE_MODE_EXTENDED
    assert tuned.jitter_sensitivity == 90

    junk = build_tripwire_tracker(
        {"tripwire": {**base, "line_mode": "bogus", "jitter_sensitivity": "x"}}
    )
    assert junk is not None
    assert junk.line_mode == LINE_MODE_SEGMENT
    assert junk.jitter_sensitivity == DEFAULT_TRIPWIRE_JITTER_SENSITIVITY


def test_build_tracker_inactive_without_features_or_line() -> None:
    assert build_tripwire_tracker({}) is None
    assert build_tripwire_tracker({"tripwire": {"line": []}}) is None
    assert (
        build_tripwire_tracker({"tripwire": {"trespass": {"enabled": True}}}) is None
    )


def test_normalizers_and_band() -> None:
    assert normalize_line_mode("EXTENDED") == LINE_MODE_EXTENDED
    assert normalize_line_mode(None) == LINE_MODE_SEGMENT
    assert normalize_jitter_sensitivity(0) == 1
    assert normalize_jitter_sensitivity(500) == 100
    assert normalize_jitter_sensitivity(True) == DEFAULT_TRIPWIRE_JITTER_SENSITIVITY
    assert (
        jitter_band_fraction(1)
        > jitter_band_fraction(50)
        > jitter_band_fraction(100)
    )


def test_direction_summaries() -> None:
    assert resolve_cross_direction([]) is None
    assert resolve_cross_direction([TripwireCrossEvent("in", "person", 1.0)]) == "in"
    assert (
        resolve_cross_direction(
            [
                TripwireCrossEvent("in", "person", 1.0),
                TripwireCrossEvent("out", "person", 1.0),
            ]
        )
        == "both"
    )
    assert merge_trigger_directions(None, "in") == "in"
    assert merge_trigger_directions("in", "out") == "both"
    assert merge_trigger_directions("out", None) == "out"


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        (((0.2, 0.5), (0.8, 0.5)), ((0.0, 0.5), (1.0, 0.5))),
        (((0.3, 0.2), (0.3, 0.6)), ((0.3, 0.0), (0.3, 1.0))),
        (((0.25, 0.25), (0.5, 0.5)), ((0.0, 0.0), (1.0, 1.0))),
    ],
)
def test_effective_line_extends_to_frame_edges(line, expected) -> None:
    ext = effective_line(line, LINE_MODE_EXTENDED)
    for got_pt, want_pt in zip(ext, expected, strict=True):
        assert got_pt == pytest.approx(want_pt)
    assert effective_line(line, LINE_MODE_SEGMENT) == line


# --------------------------------------------------------------------------
# Crossing geometry


def test_walk_down_is_out_and_up_is_in() -> None:
    tracker = _tracker(people_counter_enabled=True)
    events, _, _ = _run(tracker, _walk(0.5, [0.30, 0.38, 0.46, 0.54, 0.62]))
    assert [e.direction for e in events] == ["out"]
    assert tracker.people.out_count == 1

    tracker = _tracker()
    events, _, _ = _run(tracker, _walk(0.5, [0.70, 0.62, 0.54, 0.46, 0.38]))
    assert [e.direction for e in events] == ["in"]


def test_segment_mode_ignores_crossing_beyond_drawn_endpoint() -> None:
    """Walking past the line's imaginary extension never counts by default."""
    tracker = _tracker()
    events, _, _ = _run(tracker, _walk(0.92, [0.30, 0.38, 0.46, 0.54, 0.62]))
    assert events == []


def test_extended_mode_counts_crossing_beyond_drawn_endpoint() -> None:
    tracker = _tracker(line_mode=LINE_MODE_EXTENDED)
    events, captures, _ = _run(tracker, _walk(0.92, [0.30, 0.38, 0.46, 0.54, 0.62]))
    assert [e.direction for e in events] == ["out"]
    assert captures[0].line == LINE
    assert captures[0].line_mode == LINE_MODE_EXTENDED


def test_crossing_just_past_endpoint_within_tolerance_counts() -> None:
    tracker = _tracker()
    events, _, _ = _run(tracker, _walk(0.81, [0.30, 0.38, 0.46, 0.54, 0.62]))
    assert len(events) == 1


def test_person_hovering_on_line_is_ignored_at_default_sensitivity() -> None:
    sway = [0.49, 0.51] * 8
    events, _, _ = _run(_tracker(), _walk(0.5, [0.40, *sway]))
    assert events == []


def test_jitter_sensitivity_controls_hysteresis() -> None:
    # Band at BOX_H=0.2: s=1 -> ~0.024, s=100 -> ~0.004; a +/-0.015 sway
    # sits inside the first and outside the second.
    sway = [0.515, 0.515, 0.485, 0.485] * 5
    low, _, _ = _run(_tracker(jitter_sensitivity=1), _walk(0.5, [0.40, *sway]))
    high, _, _ = _run(_tracker(jitter_sensitivity=100), _walk(0.5, [0.40, *sway]))
    assert low == []
    assert len(high) > 1


def test_standing_still_off_the_line_never_counts() -> None:
    events, _, _ = _run(_tracker(), _walk(0.5, [0.30] * 10))
    assert events == []


def _box(cx: float, top: float, feet_y: float, conf: float = 0.9) -> DetectedObject:
    return DetectedObject(
        "person", conf, cx - BOX_W / 2, top, cx + BOX_W / 2, feet_y, (100, 100)
    )


def test_feet_hidden_by_passer_by_does_not_double_count() -> None:
    """Legs covered right after crossing: the short box must not re-arm + recount."""
    frames = [
        [_box(0.5, 0.20, 0.40)],
        [_box(0.5, 0.26, 0.46)],
        [_box(0.5, 0.34, 0.54)],  # crossed: OUT
        [_box(0.5, 0.32, 0.46)],  # legs hidden: box cut short, "feet" jump back
        [_box(0.5, 0.34, 0.48)],
        [_box(0.5, 0.40, 0.60)],  # visible again, further on
        [_box(0.5, 0.44, 0.64)],
    ]
    events, _, _ = _run(_tracker(), frames)
    assert [e.direction for e in events] == ["out"]


def test_track_born_on_cut_off_box_does_not_count_when_legs_appear() -> None:
    """Upper body only (legs behind someone) then full box: not a crossing."""
    frames = [
        [_box(0.5, 0.30, 0.46)],  # legs hidden: short box, feet above the line
        [_box(0.5, 0.31, 0.47)],
        [_box(0.5, 0.31, 0.47)],
        [_box(0.5, 0.32, 0.56)],  # legs visible: taller box, feet below
        [_box(0.5, 0.33, 0.57)],
    ]
    events, _, _ = _run(_tracker(), frames)
    assert events == []


def test_lost_cut_off_track_jumping_to_full_body_does_not_count() -> None:
    """A lost upper-body-only track re-matched to a full-body box across the line."""
    frames = [
        [_box(0.5, 0.36, 0.46)],
        [_box(0.5, 0.36, 0.46)],
        [_box(0.5, 0.36, 0.46)],
        [],
        [],
        [_box(0.5, 0.38, 0.56)],
        [_box(0.5, 0.39, 0.57)],
    ]
    events, _, _ = _run(_tracker(), frames)
    assert events == []


def test_person_walking_toward_camera_still_counts() -> None:
    """Steady growth from perspective is not mistaken for revealed feet."""
    frames = []
    for i in range(8):
        h = 0.18 + 0.01 * i
        feet = 0.40 + 0.03 * i
        frames.append([_box(0.5, feet - h, feet)])
    events, _, _ = _run(_tracker(), frames)
    assert [e.direction for e in events] == ["out"]


def test_one_track_never_counts_twice_within_cooldown() -> None:
    """Across and back within 1 s counts once; a later return counts."""
    tracker = _tracker(jitter_sensitivity=100)
    ys = [0.40, 0.46, 0.54, 0.55, 0.46, 0.45]
    events, _, _ = _run(tracker, _walk(0.5, ys))
    assert [e.direction for e in events] == ["out"]

    later = [0.40, 0.40, 0.40, 0.46, 0.54, 0.55]
    more, _, _ = _run(tracker, _walk(0.5, later), t0=100.0 + DT * len(ys) + 1.0)
    assert [e.direction for e in more] == ["out"]


# --------------------------------------------------------------------------
# Identity / association


def test_far_apart_new_person_does_not_inherit_vanished_track() -> None:
    """A person leaving above the line must not be 're-found' as someone far below."""
    frames = [
        [_person(0.3, 0.30)],
        [_person(0.3, 0.32)],
        [_person(0.75, 0.85)],
        [_person(0.75, 0.86)],
    ]
    events, _, _ = _run(_tracker(), frames)
    assert events == []


@pytest.mark.parametrize("pause", [0.2, 1.0, 1.4, 5.0])
def test_walker_at_the_line_never_becomes_somebody_at_a_desk(pause) -> None:
    """Detection was slow for a moment, 28 December 2026, 16:16:41 and 16:26:23.

    Somebody walks at the line, somebody else sits far to the right of it. Then only the
    one who sits is found. That was taken for a jump over the line.
    """
    line = ((0.366, 0.526), (0.085, 0.721))
    walker = [(0.20, 0.12 + step, 0.27, 0.50 + step) for step in (0.0, 0.02, 0.04)]
    sitting = (0.64, 0.44, 0.75, 0.73)

    def found(*boxes):
        return [DetectedObject("person", 0.8, *box, (100, 100)) for box in boxes]

    tracker = _tracker(line=line)
    ts, events = 100.0, []
    for boxes in [[box] for box in walker] + [[sitting]] * 4:
        ts += pause if boxes == [sitting] else 0.2
        events += tracker.update(found(*boxes), shared_frame=_frame(ts))
    assert events == []


def test_who_is_hidden_on_the_line_counts_when_seen_on_both_sides() -> None:
    """Somebody walks in front just as this person crosses, 28 December 2026."""
    frames = [
        [_box(0.5, 0.20, 0.42)],
        [_box(0.5, 0.23, 0.45)],
        [_box(0.5, 0.26, 0.36)],  # only the upper body is seen
        [_box(0.5, 0.29, 0.39)],
        [_box(0.5, 0.32, 0.55)],
        [_box(0.5, 0.35, 0.58)],
    ]
    events, _, _ = _run(_tracker(), frames)
    assert [e.direction for e in events] == ["out"]


def test_somebody_smaller_next_to_the_line_is_not_the_one_who_walked() -> None:
    """A walker is lost, and the box of somebody further back takes their place."""
    frames = [
        [_box(0.50, 0.34, 0.60)],
        [_box(0.50, 0.32, 0.58)],
        [_box(0.49, 0.28, 0.45)],
        [_box(0.49, 0.28, 0.45)],
        [_box(0.49, 0.28, 0.45)],
    ]
    events, _, _ = _run(_tracker(), frames)
    assert events == []


@pytest.mark.parametrize(
    ("speed", "rate"),
    [(0.5, 3), (1.0, 3), (0.5, 5), (1.0, 5), (2.0, 5), (1.0, 10), (2.0, 10)],
)
def test_slow_and_fast_walkers_count_at_every_rate(speed, rate) -> None:
    """The speed is in body heights a second: strolling, walking and running."""
    tracker, events, feet, ts = _tracker(), [], 0.38, 100.0
    while feet < 0.95:
        events += tracker.update([_person(0.5, feet)], shared_frame=_frame(ts))
        ts += 1 / rate
        feet += speed * BOX_H / rate
    assert [e.direction for e in events] == ["out"]


@pytest.mark.parametrize(("rate", "bunch"), [(5, 2), (10, 2), (10, 3), (25, 5)])
def test_pictures_that_arrive_in_bunches_do_not_lose_anybody(rate, bunch) -> None:
    """The network hands on two pictures at once, 29 December 2026, 10:35:02."""
    tracker, events = _tracker(), []
    sway = [0.0, 0.01, -0.01, 0.005]
    for number in range(rate * 3):
        feet = 0.38 + BOX_H * number / rate + sway[number % 4]
        arrived = 100.0 + (number // bunch) * bunch / rate + (number % bunch) * 0.002
        events += tracker.update([_person(0.5, feet)], shared_frame=_frame(arrived))
    assert [e.direction for e in events] == ["out"]
    assert tracker.track_count() == 1


def test_one_wrong_box_behind_the_line_does_not_count() -> None:
    """The next picture shows that nobody went there."""
    events, _, _ = _run(_tracker(), _walk(0.5, [0.44, 0.45, 0.55, 0.45, 0.44, 0.45]))
    assert events == []


def test_many_people_crossing_same_frame_each_counted_with_own_direction() -> None:
    """N simultaneous crossers in mixed directions -> N events, right IN/OUT each."""
    xs = [0.25, 0.37, 0.49, 0.61, 0.73]
    downs = {0.25, 0.49, 0.73}  # walking down = out
    steps = [0.38, 0.44, 0.50, 0.56, 0.62]
    frames = []
    for step in range(len(steps)):
        frame = []
        for x in xs:
            y = steps[step] if x in downs else 1.0 - steps[step]
            frame.append(_person(x, y))
        frames.append(frame)

    tracker = _tracker(people_counter_enabled=True)
    events, captures, _ = _run(tracker, frames)

    assert len(events) == 5
    assert sorted(e.direction for e in events) == ["in", "in", "out", "out", "out"]
    assert tracker.people.in_count == 2
    assert tracker.people.out_count == 3
    for capture in captures:
        cx = (capture.crosser_bbox[0] + capture.crosser_bbox[2]) / 2
        expected = "out" if any(abs(cx - x) < 1e-6 for x in downs) else "in"
        assert capture.direction == expected
        assert len(capture.co_crossers) == 4
        assert all(
            bbox != capture.crosser_bbox for bbox, _direction in capture.co_crossers
        )


def test_one_frame_dropout_on_the_line_still_counts() -> None:
    frames = [
        [_person(0.5, 0.42)],
        [_person(0.5, 0.46)],
        [],
        [_person(0.5, 0.54)],
        [_person(0.5, 0.58)],
    ]
    events, captures, shared = _run(_tracker(), frames)
    assert [e.direction for e in events] == ["out"]
    assert shared[1].capture_time < captures[0].timestamp < shared[3].capture_time


def test_low_confidence_detection_extends_track_but_never_starts_one() -> None:
    tracker = _tracker(min_confidence=0.5)
    frames = [
        [_person(0.5, 0.42)],
        [_person(0.5, 0.47)],
        [_person(0.5, 0.53, conf=0.3)],
        [_person(0.5, 0.58, conf=0.3)],
    ]
    events, _, _ = _run(tracker, frames)
    assert len(events) == 1

    lonely = _tracker(min_confidence=0.5)
    _run(lonely, [[_person(0.5, 0.36, conf=0.3)], [_person(0.5, 0.58, conf=0.3)]])
    assert lonely.track_count() == 0


def test_zero_one_and_many_tracks() -> None:
    tracker = _tracker()
    assert tracker.update([], shared_frame=_frame(1.0)) == []
    tracker.update([_person(0.5, 0.3)], shared_frame=_frame(1.2))
    assert tracker.track_count() == 1
    tracker.update(
        [_person(x, 0.3) for x in (0.1, 0.3, 0.5, 0.7, 0.9)],
        shared_frame=_frame(1.4),
    )
    assert tracker.track_count() == 5


# --------------------------------------------------------------------------
# Snapshot evidence


def test_capture_uses_crossers_own_frame_box_and_interpolated_time() -> None:
    tracker = _tracker(trespass_enabled=True, people_counter_enabled=True)
    frames = [
        [_person(0.5, 0.42), _person(0.1, 0.9)],
        [_person(0.5, 0.47), _person(0.1, 0.9)],
        [_person(0.5, 0.53), _person(0.1, 0.9)],
        [_person(0.5, 0.58), _person(0.1, 0.9)],
    ]
    _events, captures, shared = _run(tracker, frames)
    assert len(captures) == 1
    capture = captures[0]
    assert capture.timestamp == pytest.approx(shared[1].capture_time + DT / 2)
    assert capture.shared_frame in (shared[1], shared[2])
    crosser_cx = (capture.crosser_bbox[0] + capture.crosser_bbox[2]) / 2
    assert crosser_cx == pytest.approx(0.5)
    assert capture.kinds == ["trespass", "people_counter"]
    assert capture.recording_kinds == ["trespass", "people_counter"]
    assert capture.trigger_recording is True
    assert capture.events[0].timestamp == capture.timestamp
    assert len(capture.objects) == 2


def test_recording_trigger_off_still_reports_crossing() -> None:
    tracker = _tracker(trespass_trigger_recording=False)
    _events, captures, _ = _run(tracker, _walk(0.5, [0.42, 0.47, 0.53, 0.58]))
    assert len(captures) == 1
    assert captures[0].trigger_recording is False
    assert captures[0].recording_kinds == []
    assert captures[0].kinds == ["trespass"]


def test_direction_filter_blocks_disallowed_direction() -> None:
    tracker = _tracker(direction="in")
    events, _, _ = _run(tracker, _walk(0.5, [0.42, 0.47, 0.53, 0.58]))
    assert events == []
    events, _, _ = _run(tracker, _walk(0.5, [0.58, 0.53, 0.47, 0.42]), t0=200.0)
    assert [e.direction for e in events] == ["in"]


def test_reverse_line_swaps_in_and_out() -> None:
    reversed_line = (LINE[1], LINE[0])
    events, _, _ = _run(
        _tracker(line=reversed_line), _walk(0.5, [0.42, 0.47, 0.53, 0.58])
    )
    assert [e.direction for e in events] == ["in"]


# --------------------------------------------------------------------------
# Object detector + NVR integration


class _DummyOD(AbstractObjectDetector):
    """Minimal detector driving _detect with scripted detections."""

    def __init__(self, frames: list[list[DetectedObject]]) -> None:  # noqa: D107
        self._camera_identifier = "cam_tw"
        self._camera = SimpleNamespace(identifier="cam_tw")
        self._logger = MagicMock()
        self._mask = []
        self.object_filters = {}
        self._objects_in_fov = []
        self.zones = []
        self.tripwire = TripwireTracker(
            line=LINE, min_confidence=0.35, people_counter_enabled=True
        )
        self.tripwire_recording_requests = SimpleQueue()
        self._tripwire_capture = MagicMock()
        self._tripwire_capture.process.side_effect = lambda captures: [
            TripwireRecordingRequest(
                kinds=c.recording_kinds, direction=c.direction, timestamp=c.timestamp
            )
            for c in captures
        ]
        self._preproc_fps = []
        self._inference_fps = []
        self._theoretical_max_fps = []
        self._pace = ScanPace()
        self._last_frame_age_s = 0.0
        self._last_preproc_s = 0.0
        self._last_infer_s = 0.0
        self._last_post_s = 0.0
        self._last_store_s = 0.0
        self._scan_stage = "idle"
        self._scan_stage_started_at = time.monotonic()
        self._config = {"cameras": {"cam_tw": {"log_all_objects": False}}}
        self._vis = MagicMock()
        self._frames = list(frames)
        self._camera.shared_frames = SimpleNamespace(
            get_decoded_frame_rgb=lambda _sf: None
        )

    def preprocess(self, frame):
        return frame

    def return_objects(self, _frame):
        return self._frames.pop(0)

    def _insert_objects(self, _sf, _objs):
        return None


def test_detector_tripwire_ignores_label_settings_and_queues_requests() -> None:
    """Tripwire runs on raw detections below labels[] confidence, hands off to NVR."""
    od = _DummyOD([[_person(0.5, y, conf=0.45)] for y in (0.42, 0.47, 0.53, 0.58)])
    for idx in range(4):
        od._detect(_frame(100.0 + idx * DT), time.time())  # noqa: SLF001

    assert od.objects_in_fov == []
    assert od.tripwire.people.out_count == 1
    od._tripwire_capture.process.assert_called_once()  # noqa: SLF001
    request = od.tripwire_recording_requests.get_nowait()
    assert request.kinds == ["trespass", "people_counter"]
    assert request.direction == "out"


def _nvr(*, is_recording: bool, scheduled: bool, requests: list[Any]) -> NVR:
    nvr = object.__new__(NVR)
    nvr._logger = MagicMock()  # noqa: SLF001
    nvr._camera = SimpleNamespace(  # noqa: SLF001
        identifier="cam_tw",
        is_recording=is_recording,
        pending_analytics_triggers=[],
        recorder=SimpleNamespace(promote_active_recording_analytics=MagicMock()),
    )
    nvr._frame_scanners = {  # noqa: SLF001
        OBJECT_DETECTOR: SimpleNamespace(scan=True, scan_error=False)
    }
    queue: SimpleQueue = SimpleQueue()
    for request in requests:
        queue.put(request)
    nvr._object_detector = SimpleNamespace(  # noqa: SLF001
        tripwire_recording_requests=queue,
        tripwire=object(),
        objects_in_fov=[],
        zones=[],
        object_filters={},
    )
    nvr._event_recording_scheduled = lambda: scheduled  # noqa: SLF001
    nvr._request_start_recorder = MagicMock()  # noqa: SLF001
    nvr._start_recorder = False  # noqa: SLF001
    nvr._trigger_type = None  # noqa: SLF001
    nvr._stop_recorder_at = "pending"  # noqa: SLF001
    nvr._seconds_left = 5  # noqa: SLF001
    nvr._analytics_snapshot_kinds = []  # noqa: SLF001
    nvr._analytics_trigger_direction = None  # noqa: SLF001
    nvr._analytics_trigger_objects = []  # noqa: SLF001
    nvr._analytics_trigger_frame = None  # noqa: SLF001
    return nvr


def _request(
    direction: str, kinds: list[str] | None = None
) -> TripwireRecordingRequest:
    return TripwireRecordingRequest(
        kinds=kinds or ["trespass"], direction=direction, timestamp=1.0
    )


def test_nvr_drains_requests_off_schedule_without_recording() -> None:
    nvr = _nvr(is_recording=False, scheduled=False, requests=[_request("in")])
    nvr.process_object_event(shared_frame=None)
    assert nvr._object_detector.tripwire_recording_requests.empty()  # noqa: SLF001
    nvr._request_start_recorder.assert_not_called()  # noqa: SLF001


def test_nvr_starts_one_clip_for_several_crossings() -> None:
    nvr = _nvr(
        is_recording=False,
        scheduled=True,
        requests=[_request("in"), _request("out", ["people_counter"])],
    )
    nvr.process_object_event(shared_frame=None)
    nvr._request_start_recorder.assert_called_once()  # noqa: SLF001
    assert nvr._trigger_type == TriggerTypes.TRESPASS  # noqa: SLF001
    assert nvr._analytics_trigger_direction == "both"  # noqa: SLF001
    assert nvr._analytics_snapshot_kinds == []  # noqa: SLF001


def test_nvr_merges_into_pending_start_instead_of_overwriting() -> None:
    nvr = _nvr(is_recording=False, scheduled=True, requests=[_request("in")])
    nvr._start_recorder = True  # noqa: SLF001
    nvr._trigger_type = TriggerTypes.PEOPLE_COUNTER  # noqa: SLF001
    nvr._analytics_trigger_direction = "out"  # noqa: SLF001
    nvr.process_object_event(shared_frame=None)
    nvr._request_start_recorder.assert_not_called()  # noqa: SLF001
    assert nvr._trigger_type == TriggerTypes.TRESPASS  # noqa: SLF001
    assert nvr._analytics_trigger_direction == "both"  # noqa: SLF001


def test_nvr_extends_active_recording() -> None:
    nvr = _nvr(is_recording=True, scheduled=True, requests=[_request("out")])
    nvr.process_object_event(shared_frame=None)
    promoter = nvr._camera.recorder.promote_active_recording_analytics  # noqa: SLF001
    promoter.assert_called_once()
    assert promoter.call_args.kwargs["trigger_type"] == TriggerTypes.TRESPASS
    assert promoter.call_args.kwargs["trigger_direction"] == "out"
    assert promoter.call_args.kwargs["shared_frame"] is None
    assert nvr._stop_recorder_at is None  # noqa: SLF001
