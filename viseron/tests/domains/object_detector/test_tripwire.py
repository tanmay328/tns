"""Unit tests for tripwire / people-counter helpers."""

from __future__ import annotations

import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from tns.components.nvr.const import OBJECT_DETECTOR
from tns.components.nvr.nvr import NVR
from tns.domains.object_detector import AbstractObjectDetector
from tns.domains.object_detector.detected_object import DetectedObject
from tns.domains.object_detector.tripwire import (
    PendingCrossingCapture,
    TripwireCrossEvent,
    TripwireTracker,
    build_tripwire_tracker,
    normalize_line,
)


def _person(x1: float, y1: float, x2: float, y2: float) -> DetectedObject:
    return DetectedObject("person", 0.9, x1, y1, x2, y2, (100, 100))


def test_normalize_line_valid() -> None:
    line = normalize_line([{"x": 0.1, "y": 0.5}, {"x": 0.9, "y": 0.5}])
    assert line == ((0.1, 0.5), (0.9, 0.5))


def test_normalize_line_invalid() -> None:
    assert normalize_line([]) is None
    assert normalize_line([{"x": 0.1, "y": 0.5}]) is None
    assert normalize_line([{"x": 0.5, "y": 0.5}, {"x": 0.5, "y": 0.5}]) is None


def test_build_tripwire_tracker_from_config() -> None:
    tracker = build_tripwire_tracker(
        {
            "tripwire": {
                "line": [{"x": 0.0, "y": 0.5}, {"x": 1.0, "y": 0.5}],
                "label": "person",
                "direction": "in",
                "trespass": {"enabled": True, "trigger_event_recording": True},
                "people_counter": {"enabled": True, "trigger_event_recording": True},
            }
        }
    )
    assert tracker is not None
    assert tracker.trespass_enabled is True
    assert tracker.people_counter_enabled is True
    assert tracker.direction == "in"


def test_crossing_sets_pending_triggers() -> None:
    tracker = TripwireTracker(
        line=((0.0, 0.5), (1.0, 0.5)),
        trespass_enabled=True,
        people_counter_enabled=True,
        debounce_sec=0.0,
    )
    # Start above the horizontal mid-line (relative coords)
    tracker.update([_person(0.4, 0.1, 0.6, 0.3)])
    # Cross below the mid-line
    tracker.update([_person(0.4, 0.7, 0.6, 0.9)])
    kinds = tracker.consume_pending_triggers()
    assert "trespass" in kinds
    assert "people_counter" in kinds
    assert tracker.people.in_count + tracker.people.out_count == 1
    assert tracker.last_trigger_objects


def test_iou_keeps_stable_track_ids() -> None:
    tracker = TripwireTracker(
        line=((0.0, 0.5), (1.0, 0.5)),
        trespass_enabled=True,
        debounce_sec=0.0,
    )
    tracker.update([_person(0.1, 0.1, 0.3, 0.3)])
    first_id = next(iter(tracker._tracks))  # noqa: SLF001
    tracker.update([_person(0.12, 0.12, 0.32, 0.32)])
    assert list(tracker._tracks.keys()) == [first_id]  # noqa: SLF001


def test_per_track_debounce_allows_two_people() -> None:
    tracker = TripwireTracker(
        line=((0.0, 0.5), (1.0, 0.5)),
        trespass_enabled=True,
        debounce_sec=1.5,
    )
    with patch(
        "tns.domains.object_detector.tripwire.time.time",
        return_value=100.0,
    ):
        tracker.update(
            [
                _person(0.1, 0.1, 0.25, 0.3),
                _person(0.7, 0.1, 0.85, 0.3),
            ]
        )
        events = tracker.update(
            [
                _person(0.1, 0.7, 0.25, 0.9),
                _person(0.7, 0.7, 0.85, 0.9),
            ]
        )
    assert len(events) == 2
    assert len(tracker.consume_pending_triggers()) >= 1


def test_feet_point_uses_bottom_center() -> None:
    """Center of box is above line; feet (y2) cross — should fire."""
    tracker = TripwireTracker(
        line=((0.0, 0.5), (1.0, 0.5)),
        trespass_enabled=True,
        debounce_sec=0.0,
    )
    # Feet above line
    tracker.update([_person(0.4, 0.1, 0.6, 0.4)])
    # Geometric center still above 0.5, but feet (y2=0.7) cross below
    events = tracker.update([_person(0.4, 0.2, 0.6, 0.7)])
    assert len(events) == 1


def test_direction_filter_blocks_disallowed_cross() -> None:
    # Horizontal L→R line: side = y - 0.5. Above→below is "out"; below→above is "in".
    tracker_out = TripwireTracker(
        line=((0.0, 0.5), (1.0, 0.5)),
        trespass_enabled=True,
        direction="out",
        debounce_sec=0.0,
    )
    tracker_out.update([_person(0.4, 0.1, 0.6, 0.3)])
    events_out = tracker_out.update([_person(0.4, 0.7, 0.6, 0.9)])
    assert len(events_out) == 1
    assert events_out[0].direction == "out"

    tracker_in_only = TripwireTracker(
        line=((0.0, 0.5), (1.0, 0.5)),
        trespass_enabled=True,
        direction="in",
        debounce_sec=0.0,
    )
    tracker_in_only.update([_person(0.4, 0.1, 0.6, 0.3)])
    events_blocked = tracker_in_only.update([_person(0.4, 0.7, 0.6, 0.9)])
    assert events_blocked == []

    tracker_in = TripwireTracker(
        line=((0.0, 0.5), (1.0, 0.5)),
        trespass_enabled=True,
        direction="in",
        debounce_sec=0.0,
    )
    tracker_in.update([_person(0.4, 0.7, 0.6, 0.9)])
    events_in = tracker_in.update([_person(0.4, 0.1, 0.6, 0.3)])
    assert len(events_in) == 1
    assert events_in[0].direction == "in"


def test_crossing_captures_and_retains_shared_frame() -> None:
    """Crossing stores the exact shared_frame and ignores later non-crossing frames."""
    tracker = TripwireTracker(
        line=((0.0, 0.5), (1.0, 0.5)),
        trespass_enabled=True,
        direction="both",
        debounce_sec=0.0,
    )
    frame_before = object()
    frame_cross = object()
    frame_after = object()

    assert tracker.last_trigger_shared_frame is None
    assert (
        tracker.update([_person(0.4, 0.1, 0.6, 0.3)], shared_frame=frame_before) == []
    )
    assert tracker.last_trigger_shared_frame is None

    events = tracker.update([_person(0.4, 0.7, 0.6, 0.9)], shared_frame=frame_cross)
    assert len(events) == 1
    assert tracker.last_trigger_shared_frame is frame_cross
    assert len(tracker.last_trigger_objects) == 1

    # Non-crossing frames afterwards keep the triggering frame intact until consumed.
    assert tracker.update([], shared_frame=frame_after) == []
    assert tracker.last_trigger_shared_frame is frame_cross


def test_consecutive_crossings_queue_distinct_shared_frames() -> None:
    """Two people crossing at different spots queue a capture per crossing,
    each carrying the frame where that person is on the crossing's destination
    side (the step-onto-that-side moment). The two spots are far apart, so the
    spatial de-dup does not collapse them."""
    tracker = TripwireTracker(
        line=((0.0, 0.5), (1.0, 0.5)),
        trespass_enabled=True,
        people_counter_enabled=True,
        direction="both",
        debounce_sec=0.0,
    )
    f0 = object()
    f1 = object()
    f2 = object()

    # p1 (left) steps from above (origin) to below (OUT destination) at f1.
    p1_top = _person(0.1, 0.1, 0.3, 0.3)
    p2_bot = _person(0.7, 0.7, 0.9, 0.9)
    p1_bot = _person(0.1, 0.7, 0.3, 0.9)
    p2_top_wait = _person(0.7, 0.7, 0.9, 0.9)
    # p2 (right) steps from below (origin) up to above (IN destination) at f2.
    p2_top = _person(0.7, 0.1, 0.9, 0.3)

    assert tracker.update([p1_top, p2_bot], shared_frame=f0) == []
    assert len(tracker.update([p1_bot, p2_top_wait], shared_frame=f1)) == 1
    assert len(tracker.update([p1_bot, p2_top], shared_frame=f2)) == 1

    queued = tracker.consume_pending_crossings()
    assert len(queued) == 2
    # p1 crossed OUT at f1 (its only destination/OUT-side frame).
    assert queued[0].shared_frame is f1
    assert queued[0].direction == "out"
    assert queued[0].kinds == ["trespass", "people_counter"]
    # p2 crossed IN at f2 (its only destination/IN-side frame).
    assert queued[1].shared_frame is f2
    assert queued[1].direction == "in"
    assert queued[1].objects == [p1_bot, p2_top]
    assert queued[1].kinds == ["trespass", "people_counter"]
    assert tracker.consume_pending_crossings() == []


def test_reverse_line_flips_direction_and_captures_both_directions() -> None:
    """Swapping line endpoints flips in<->out; simultaneous crossings yield both."""
    from tns.domains.object_detector.tripwire import (
        TripwireCrossEvent,
        merge_trigger_directions,
        resolve_cross_direction,
    )

    assert resolve_cross_direction([]) is None
    assert (
        resolve_cross_direction([TripwireCrossEvent("in", "person", 1.0)]) == "in"
    )
    assert (
        resolve_cross_direction([TripwireCrossEvent("out", "person", 1.0)]) == "out"
    )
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
    assert merge_trigger_directions("in", None) == "in"
    assert merge_trigger_directions("in", "in") == "in"
    assert merge_trigger_directions("in", "out") == "both"
    assert merge_trigger_directions("out", "in") == "both"
    assert merge_trigger_directions("both", "in") == "both"

    line_fwd = ((0.0, 0.5), (1.0, 0.5))
    line_rev = (line_fwd[1], line_fwd[0])
    t_fwd = TripwireTracker(line=line_fwd, debounce_sec=0.0)
    t_rev = TripwireTracker(line=line_rev, debounce_sec=0.0)

    top = _person(0.4, 0.1, 0.6, 0.3)
    bot = _person(0.4, 0.7, 0.6, 0.9)

    t_fwd.update([top])
    ev_fwd = t_fwd.update([bot])
    q_fwd = t_fwd.consume_pending_crossings()

    t_rev.update([top])
    ev_rev = t_rev.update([bot])
    q_rev = t_rev.consume_pending_crossings()

    assert len(ev_fwd) == 1
    assert len(ev_rev) == 1
    assert ev_fwd[0].direction != ev_rev[0].direction
    assert q_fwd[0].direction == ev_fwd[0].direction
    assert q_rev[0].direction == ev_rev[0].direction

    # Simultaneous opposite crossings on the same frame now queue a separate
    # capture per person so each IN / OUT gets its own exact-moment snapshot.
    t_both = TripwireTracker(line=line_fwd, debounce_sec=0.0)
    p1_top = _person(0.1, 0.1, 0.3, 0.3)
    p2_bot = _person(0.7, 0.7, 0.9, 0.9)
    p1_bot = _person(0.1, 0.7, 0.3, 0.9)
    p2_top = _person(0.7, 0.1, 0.9, 0.3)
    assert t_both.update([p1_top, p2_bot]) == []
    assert len(t_both.update([p1_bot, p2_top])) == 2
    q_both = t_both.consume_pending_crossings()
    assert len(q_both) == 2
    assert sorted(c.direction for c in q_both) == ["in", "out"]


def test_build_tripwire_tracker_min_confidence_default_and_clamp() -> None:
    """min_confidence defaults to 0.35 and clamps cleanly to [0.0, 1.0]."""
    base = {
        "tripwire": {
            "line": [{"x": 0.0, "y": 0.5}, {"x": 1.0, "y": 0.5}],
            "trespass": {"enabled": True},
        }
    }
    assert build_tripwire_tracker(base).min_confidence == 0.35

    low = {
        "tripwire": {
            **base["tripwire"],
            "min_confidence": -0.5,
        }
    }
    assert build_tripwire_tracker(low).min_confidence == 0.0

    high = {
        "tripwire": {
            **base["tripwire"],
            "min_confidence": 1.7,
        }
    }
    assert build_tripwire_tracker(high).min_confidence == 1.0

    custom = {
        "tripwire": {
            **base["tripwire"],
            "min_confidence": 0.42,
        }
    }
    assert build_tripwire_tracker(custom).min_confidence == 0.42


def test_tripwire_independent_of_label_confidence_and_motion() -> None:
    """Tripwire runs on raw objects >= tripwire.min_confidence without labels[]."""

    class _DummyOD(AbstractObjectDetector):
        def __init__(self) -> None:
            self._camera_identifier = "cam_indep"
            self._camera = SimpleNamespace(
                identifier="cam_indep",
                shared_frames=SimpleNamespace(get_decoded_frame_rgb=lambda _sf: None),
            )
            self._logger = MagicMock()
            self._mask = []
            self.object_filters = {}  # No labels[] configured at all!
            self._objects_in_fov = []
            self.zones = []
            self.tripwire = TripwireTracker(
                line=((0.0, 0.5), (1.0, 0.5)),
                label="person",
                min_confidence=0.35,
                trespass_enabled=True,
                people_counter_enabled=True,
                debounce_sec=0.0,
            )
            self.pending_crossing_captures = []
            self.pending_analytics_triggers = []
            self._preproc_fps = []
            self._inference_fps = []
            self._theoretical_max_fps = []
            self._last_frame_age_s = 0.0
            self._last_preproc_s = 0.0
            self._last_infer_s = 0.0
            self._last_post_s = 0.0
            self._last_store_s = 0.0
            self._scan_stage = "idle"
            self._scan_stage_started_at = time.monotonic()
            self._config = {"cameras": {"cam_indep": {"log_all_objects": False}}}
            self._vis = MagicMock()
            self._frame_seq = 0

        def preprocess(self, frame):
            return frame

        def return_objects(self, _frame):
            self._frame_seq += 1
            # Confidence 0.45 (< typical 0.75 label threshold) must still cross!
            if self._frame_seq == 1:
                return [DetectedObject("person", 0.45, 0.4, 0.1, 0.6, 0.3, (100, 100))]
            return [DetectedObject("person", 0.45, 0.4, 0.7, 0.6, 0.9, (100, 100))]

        def _insert_objects(self, _sf, _objs):
            return None

    od = _DummyOD()
    sf1 = SimpleNamespace(camera_identifier="cam_indep")
    sf2 = SimpleNamespace(camera_identifier="cam_indep")
    od._detect(sf1, time.time())  # noqa: SLF001
    od._detect(sf2, time.time())  # noqa: SLF001

    assert od.objects_in_fov == []
    assert len(od.pending_crossing_captures) == 1
    assert od.tripwire.people.in_count + od.tripwire.people.out_count == 1
    assert "trespass" in od.pending_analytics_triggers


def test_nvr_drains_tripwire_crossings_when_scan_error_or_off_schedule() -> None:
    """NVR drains tripwire_events even with scan_error=True or schedule off."""
    nvr = object.__new__(NVR)
    nvr._logger = MagicMock()  # noqa: SLF001
    nvr._camera = SimpleNamespace(  # noqa: SLF001
        identifier="cam_indep",
        is_recording=False,
        pending_analytics_triggers=[],
        recorder=SimpleNamespace(_storage=SimpleNamespace(get_session=MagicMock())),
    )
    nvr._frame_scanners = {  # noqa: SLF001
        OBJECT_DETECTOR: SimpleNamespace(scan=True, scan_error=True)
    }
    capture = PendingCrossingCapture(
        kinds=["trespass", "people_counter"],
        events=[TripwireCrossEvent("in", "person", 1000.0)],
        objects=[],
        shared_frame=object(),
        timestamp=1000.0,
        trigger_recording=True,
        recording_kinds=["trespass", "people_counter"],
        direction="in",
    )
    nvr._object_detector = SimpleNamespace(  # noqa: SLF001
        pending_crossing_captures=[capture],
        pending_analytics_triggers=["trespass", "people_counter"],
        tripwire=None,
        objects_in_fov=[],
        zones=[],
        object_filters={},
    )
    nvr._event_recording_scheduled = lambda: False  # noqa: SLF001
    nvr._request_start_recorder = MagicMock()  # noqa: SLF001

    with patch("tns.domains.camera.recorder.record_tripwire_events") as mock_rec:
        nvr.process_object_event(shared_frame=None)

    assert nvr._object_detector.pending_crossing_captures == []  # noqa: SLF001
    mock_rec.assert_called_once()
    nvr._request_start_recorder.assert_not_called()  # noqa: SLF001


def test_people_counter_mode_loosens_tracker_defaults() -> None:
    """Enabling people_counter auto-loosens association so sparse FPS still counts."""
    from tns.domains.object_detector.tripwire import (
        DEFAULT_FEET_MATCH_DISTANCE,
        DEFAULT_TRACK_MAX_MISSED,
        PEOPLE_COUNTER_FEET_MATCH_DISTANCE,
        PEOPLE_COUNTER_TRACK_MAX_MISSED,
    )

    strict = TripwireTracker(
        line=((0.0, 0.5), (1.0, 0.5)),
        people_counter_enabled=False,
    )
    assert strict.max_missed == DEFAULT_TRACK_MAX_MISSED
    assert strict.feet_match_distance == DEFAULT_FEET_MATCH_DISTANCE

    loose = TripwireTracker(
        line=((0.0, 0.5), (1.0, 0.5)),
        people_counter_enabled=True,
    )
    assert loose.max_missed == PEOPLE_COUNTER_TRACK_MAX_MISSED
    assert loose.feet_match_distance == PEOPLE_COUNTER_FEET_MATCH_DISTANCE


def test_exact_crossing_frame_picked_on_destination_side() -> None:
    """The saved snapshot shows the crosser on the crossing's destination side
    (so an OUT snapshot visibly shows the person on the OUT side), not the
    ambiguous on-the-line moment. Among buffered + current scans, only frames
    whose feet are on the destination side are eligible; the current cross
    frame (below the line, OUT side) wins over buffered approach frames that
    are still on the origin side."""
    tracker = TripwireTracker(
        line=((0.0, 0.5), (1.0, 0.5)),
        trespass_enabled=True,
        people_counter_enabled=True,
        direction="both",
        debounce_sec=0.0,
    )
    f_approach = object()  # feet y=0.48, side=-0.02 — origin (above) side
    f_above = object()  # feet y=0.30, side=-0.20 — origin side
    f_below = object()  # feet y=0.90, side=+0.40 — destination (OUT) side

    p_above = _person(0.4, 0.1, 0.6, 0.3)
    p_approach = _person(0.4, 0.28, 0.6, 0.48)
    p_below = _person(0.4, 0.7, 0.6, 0.9)

    assert tracker.update([p_above], shared_frame=f_above) == []
    assert tracker.update([p_approach], shared_frame=f_approach) == []
    events = tracker.update([p_below], shared_frame=f_below)
    assert len(events) == 1

    queued = tracker.consume_pending_crossings()
    assert len(queued) == 1
    # The only destination-side (OUT) frame is the current below-line scan.
    assert queued[0].shared_frame is f_below
    assert queued[0].direction == "out"
    # Capture carries the tripwire line + the crosser's bbox for the snapshot.
    assert queued[0].line == ((0.0, 0.5), (1.0, 0.5))
    assert queued[0].crosser_bbox == (0.4, 0.7, 0.6, 0.9)


def test_inferred_crossing_recovers_when_yolo_misses_on_line() -> None:
    """A ghost track on side A + brand-new track on side B shortly after
    counts as an inferred crossing even when YOLO never saw the person
    while they were on the line."""
    tracker = TripwireTracker(
        line=((0.0, 0.5), (1.0, 0.5)),
        trespass_enabled=True,
        people_counter_enabled=True,
        direction="both",
        debounce_sec=0.0,
        max_missed=1,  # promote to ghost after one missed scan
    )
    f0 = object()
    f1 = object()  # YOLO loses the person while they're on the line
    f2 = object()

    p_above = _person(0.4, 0.1, 0.6, 0.3)
    p_below = _person(0.4, 0.7, 0.6, 0.9)

    assert tracker.update([p_above], shared_frame=f0) == []
    # YOLO sees nothing on the line — just once, enough to promote p_above to
    # a ghost track (max_missed=1).
    assert tracker.update([], shared_frame=f1) == []
    assert tracker.update([], shared_frame=f1) == []
    # A brand-new track appears on the OTHER side within the inference window.
    events = tracker.update([p_below], shared_frame=f2)
    assert len(events) == 1
    assert events[0].direction == "out"
    assert tracker.people.out_count == 1
    assert tracker.people.in_count == 0


def test_jitter_within_margin_emits_no_crossing() -> None:
    """A stationary person whose feet bbox jitters a couple of pixels across the
    line (|perp| < CROSS_MARGIN on both frames) must never register a phantom
    crossing — this is the main source of 'snapshots where nobody crossed'."""
    tracker = TripwireTracker(
        line=((0.0, 0.5), (1.0, 0.5)),
        trespass_enabled=True,
        people_counter_enabled=True,
        direction="both",
        debounce_sec=0.0,
    )
    # Feet point = bottom-center. y oscillates ~0.005 around the line.
    above = _person(0.45, 0.30, 0.55, 0.495)  # feet y=0.495, side=-0.005
    below = _person(0.45, 0.30, 0.55, 0.505)  # feet y=0.505, side=+0.005
    for p in (above, below, above, below, above):
        assert tracker.update([p], shared_frame=object()) == []
    assert tracker.people.in_count == 0
    assert tracker.people.out_count == 0
    assert tracker.consume_pending_crossings() == []


def test_dedup_collapses_rapid_recrossings_at_same_spot() -> None:
    """Rapid back-and-forth sign flips near one spot (track churn / jitter just
    beyond the margin) collapse to a single crossing via spatial-temporal
    de-dup, instead of one duplicate snapshot per flip."""
    tracker = TripwireTracker(
        line=((0.0, 0.5), (1.0, 0.5)),
        trespass_enabled=True,
        people_counter_enabled=True,
        direction="both",
        debounce_sec=0.0,
    )
    above = _person(0.45, 0.30, 0.55, 0.47)  # feet y=0.47, side=-0.03
    below = _person(0.45, 0.40, 0.55, 0.53)  # feet y=0.53, side=+0.03

    # Without de-dup this sequence would emit 3 crossings (OUT, IN, OUT); the
    # crossing feet (0.5, 0.47) and (0.5, 0.53) are only 0.06 apart (< radius).
    assert tracker.update([above], shared_frame=object()) == []
    ev1 = tracker.update([below], shared_frame=object())  # OUT, registered
    assert len(ev1) == 1
    assert tracker.update([above], shared_frame=object()) == []  # deduped
    assert tracker.update([below], shared_frame=object()) == []  # deduped

    assert tracker.people.out_count == 1
    assert tracker.people.in_count == 0

