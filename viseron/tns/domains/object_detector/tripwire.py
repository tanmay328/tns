"""Tripwire line crossing and people-counter helpers for object detection."""

from __future__ import annotations

import logging
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from tns.domains.object_detector.detected_object import DetectedObject

LOGGER = logging.getLogger(__name__)

CONFIG_TRIPWIRE = "tripwire"
CONFIG_TRIPWIRE_ENABLED = "enabled"
CONFIG_TRIPWIRE_LINE = "line"
CONFIG_TRIPWIRE_LABEL = "label"
CONFIG_TRIPWIRE_DIRECTION = "direction"
CONFIG_TRIPWIRE_MIN_CONFIDENCE = "min_confidence"
CONFIG_TRESPASS = "trespass"
CONFIG_PEOPLE_COUNTER = "people_counter"
CONFIG_TRIGGER_EVENT_RECORDING = "trigger_event_recording"

DEFAULT_TRIPWIRE_LABEL = "person"
DEFAULT_TRIPWIRE_MIN_CONFIDENCE = 0.35
DEFAULT_CROSS_DEBOUNCE_SEC = 1.5
DEFAULT_TRIPWIRE_DIRECTION = "both"
DEFAULT_IOU_MATCH_THRESHOLD = 0.15
# Fallback association when IoU is low (common at ~1 FPS YOLO): max L2 distance
# between feet points in normalized coords.
DEFAULT_FEET_MATCH_DISTANCE = 0.65
DEFAULT_TRACK_MAX_MISSED = 5
MAX_PENDING_CROSSINGS = 32

# Ring buffer of recent YOLO scan frames per tripwire tracker. Used to pick the
# frame where the crossing person's feet were closest to the tripwire line so
# the saved IN / OUT snapshot shows the exact moment of stepping across. Each
# entry keeps only a reference to the SharedFrame + a lightweight {track_id ->
# (bbox, obj)} map, so steady-state memory is tiny (no decoded-frame copies).
DEFAULT_FRAME_BUFFER_SIZE = 16

# Loose settings auto-applied when people_counter is enabled so a sparse YOLO
# FPS never loses a crossing. See `TripwireTracker.apply_people_counter_mode`.
PEOPLE_COUNTER_TRACK_MAX_MISSED = 15
PEOPLE_COUNTER_FEET_MATCH_DISTANCE = 0.85
# When a track vanishes on side A and a brand-new track pops up on side B
# within this window, we infer a crossing (covers a YOLO frame fully missing
# the person while they're on the line).
INFERRED_CROSSING_WINDOW_SEC = 1.75
INFERRED_CROSSING_FEET_DISTANCE = 0.9

# Minimum perpendicular distance (normalized, 0-1) a track's feet must sit from
# the tripwire on BOTH the before- and after-frame for a sign flip to count as a
# real crossing. Kills phantom crossings from a stationary person whose feet
# bbox jitters a few pixels across the line at sparse YOLO FPS.
CROSS_MARGIN = 0.02

# Spatial-temporal de-duplication: once a crossing is registered at a feet
# point, any further crossing whose feet land within CROSS_DEDUP_RADIUS
# (normalized distance) of it within CROSS_DEDUP_WINDOW_SEC is suppressed,
# regardless of track_id or direction. Collapses the same physical pass that
# re-fires after a lost/re-acquired track or via the inferred-crossing path.
CROSS_DEDUP_WINDOW_SEC = 2.0
CROSS_DEDUP_RADIUS = 0.08

VALID_DIRECTIONS = frozenset({"both", "in", "out"})
VALID_CROSS_DIRECTIONS = frozenset({"in", "out", "both"})


def resolve_cross_direction(events: list[TripwireCrossEvent]) -> str | None:
    """Summarize crossing event direction(s) for a frame: in, out, both, or None."""
    dirs = {
        ev.direction
        for ev in events
        if isinstance(getattr(ev, "direction", None), str)
        and ev.direction in ("in", "out")
    }
    if not dirs:
        return None
    if len(dirs) == 1:
        return next(iter(dirs))
    return "both"


def merge_trigger_directions(
    existing: str | None, incoming: str | None
) -> str | None:
    """Merge recording-level crossing directions (in + out -> both)."""
    norm_existing = (
        existing.lower()
        if isinstance(existing, str) and existing.lower() in VALID_CROSS_DIRECTIONS
        else None
    )
    norm_incoming = (
        incoming.lower()
        if isinstance(incoming, str) and incoming.lower() in VALID_CROSS_DIRECTIONS
        else None
    )
    if norm_existing is None:
        return norm_incoming
    if norm_incoming is None or norm_existing == norm_incoming:
        return norm_existing
    return "both"


def _point_side(
    px: float, py: float, ax: float, ay: float, bx: float, by: float
) -> float:
    """Return signed side of point P relative to line AB (cross product)."""
    return (bx - ax) * (py - ay) - (by - ay) * (px - ax)


def _bbox_iou(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
) -> float:
    """IoU of two normalized boxes (x1, y1, x2, y2)."""
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


def normalize_line(
    raw_line: Any,
) -> tuple[tuple[float, float], tuple[float, float]] | None:
    """Parse a 2-point line of {x,y} dicts in 0–1 normalized coords."""
    if not isinstance(raw_line, (list, tuple)) or len(raw_line) < 2:
        return None
    pts: list[tuple[float, float]] = []
    for item in raw_line[:2]:
        if not isinstance(item, dict):
            return None
        try:
            x = float(item.get("x"))
            y = float(item.get("y"))
        except (TypeError, ValueError):
            return None
        pts.append((max(0.0, min(1.0, x)), max(0.0, min(1.0, y))))
    if pts[0] == pts[1]:
        return None
    return pts[0], pts[1]


@dataclass
class TripwireCrossEvent:
    """One detected crossing of the tripwire line."""

    direction: str  # "in" or "out"
    label: str
    timestamp: float
    track_id: int | None = None


@dataclass
class PendingCrossingCapture:
    """Per-frame analytics snapshot capture queued when people cross the line."""

    kinds: list[str]
    events: list[TripwireCrossEvent]
    objects: list[DetectedObject]
    shared_frame: Any
    timestamp: float
    trigger_recording: bool = True
    recording_kinds: list[str] = field(default_factory=list)
    direction: str | None = None
    # Tripwire line (normalized 0-1 endpoints) and the crossing track's bbox in
    # the chosen exact-moment frame, so the saved snapshot can draw the line and
    # highlight only the person who crossed.
    line: tuple[tuple[float, float], tuple[float, float]] | None = None
    crosser_bbox: tuple[float, float, float, float] | None = None


@dataclass
class PeopleCounterState:
    """Running people-counter totals for a camera tripwire."""

    in_count: int = 0
    out_count: int = 0

    @property
    def occupancy(self) -> int:
        return max(0, self.in_count - self.out_count)

    def as_dict(self) -> dict[str, int]:
        return {
            "in_count": self.in_count,
            "out_count": self.out_count,
            "occupancy": self.occupancy,
        }


@dataclass
class _TrackState:
    """Internal track state for IoU association."""

    track_id: int
    bbox: tuple[float, float, float, float]
    side: float | None = None
    missed: int = 0
    last_seen_ts: float = 0.0


@dataclass
class _FrameBufferEntry:
    """One past YOLO scan kept so we can rewind to the exact crossing frame."""

    timestamp: float
    shared_frame: Any
    objects: list[DetectedObject]
    # track_id -> (bbox, feet_cx, feet_cy, signed_side_vs_line)
    tracks: dict[int, tuple[tuple[float, float, float, float], float, float, float]]


@dataclass
class _GhostTrack:
    """Track that just disappeared; used to infer missed crossings."""

    track_id: int
    bbox: tuple[float, float, float, float]
    side: float
    last_seen_ts: float


@dataclass
class TripwireTracker:
    """Track object feet-points across frames and detect line crossings."""

    line: tuple[tuple[float, float], tuple[float, float]]
    label: str = DEFAULT_TRIPWIRE_LABEL
    trespass_enabled: bool = True
    people_counter_enabled: bool = False
    trespass_trigger_recording: bool = True
    people_counter_trigger_recording: bool = True
    direction: str = DEFAULT_TRIPWIRE_DIRECTION
    min_confidence: float = DEFAULT_TRIPWIRE_MIN_CONFIDENCE
    debounce_sec: float = DEFAULT_CROSS_DEBOUNCE_SEC
    iou_threshold: float = DEFAULT_IOU_MATCH_THRESHOLD
    feet_match_distance: float = DEFAULT_FEET_MATCH_DISTANCE
    max_missed: int = DEFAULT_TRACK_MAX_MISSED
    frame_buffer_size: int = DEFAULT_FRAME_BUFFER_SIZE
    _tracks: dict[int, _TrackState] = field(default_factory=dict)
    _next_track_id: int = 1
    _last_cross_ts: dict[int, float] = field(default_factory=dict)
    people: PeopleCounterState = field(default_factory=PeopleCounterState)
    pending_trespass: bool = False
    pending_people_counter: bool = False
    last_cross: TripwireCrossEvent | None = None
    # Objects and frame captured on the last crossing that produced a pending trigger.
    last_trigger_objects: list[DetectedObject] = field(default_factory=list)
    last_trigger_shared_frame: Any = None
    pending_crossings: list[PendingCrossingCapture] = field(default_factory=list)
    # Short rolling history of past YOLO scan frames for exact-moment snapshot pick.
    _frame_buffer: deque[_FrameBufferEntry] = field(default_factory=deque)
    # Tracks that just dropped out — used to infer a crossing we visually missed.
    _ghost_tracks: list[_GhostTrack] = field(default_factory=list)
    # Normalized tripwire length, for converting signed cross-products to a
    # perpendicular distance (set in __post_init__).
    _line_len: float = 1.0
    # Recent accepted crossings (feet_x, feet_y, timestamp, direction) for
    # spatial-temporal de-duplication across track-id churn.
    _recent_crossings: list[tuple[float, float, float, str]] = field(
        default_factory=list
    )

    def __post_init__(self) -> None:
        """Apply people-counter defaults and rebind the frame buffer."""
        (ax, ay), (bx, by) = self.line
        length = ((bx - ax) ** 2 + (by - ay) ** 2) ** 0.5
        self._line_len = length if length > 0 else 1.0
        if self.people_counter_enabled:
            self.apply_people_counter_mode()
        # Rebind the frame buffer with a bounded maxlen now that we know the size.
        max_size = max(1, int(self.frame_buffer_size))
        needs_rebind = (
            not isinstance(self._frame_buffer, deque)
            or self._frame_buffer.maxlen != max_size
        )
        if needs_rebind:
            self._frame_buffer = deque(maxlen=max_size)

    def apply_people_counter_mode(self) -> None:
        """Loosen tracker heuristics so no tripwire crossing is missed.

        Called when ``people_counter`` is enabled so even a sparse YOLO FPS
        (1-2 scans/sec) still catches every IN / OUT crossing.
        """
        self.max_missed = max(self.max_missed, PEOPLE_COUNTER_TRACK_MAX_MISSED)
        self.feet_match_distance = max(
            self.feet_match_distance, PEOPLE_COUNTER_FEET_MATCH_DISTANCE
        )

    def _direction_allowed(self, direction: str) -> bool:
        mode = (self.direction or DEFAULT_TRIPWIRE_DIRECTION).lower()
        if mode not in VALID_DIRECTIONS:
            mode = DEFAULT_TRIPWIRE_DIRECTION
        if mode == "both":
            return True
        return direction == mode

    @staticmethod
    def _feet(bbox: tuple[float, float, float, float]) -> tuple[float, float]:
        x1, _y1, x2, y2 = bbox
        return ((x1 + x2) / 2.0, y2)

    def _assign_track_ids(
        self, detections: list[tuple[DetectedObject, tuple[float, float, float, float]]]
    ) -> list[tuple[DetectedObject, tuple[float, float, float, float], int]]:
        """Greedy IoU match, then feet-distance fallback (helps sparse YOLO FPS)."""
        track_ids = list(self._tracks.keys())
        unmatched_tracks = set(track_ids)
        assigned: list[tuple[DetectedObject, tuple[float, float, float, float], int]] = (
            []
        )
        used_det: set[int] = set()

        pairs: list[tuple[float, int, int]] = []
        for ti, tid in enumerate(track_ids):
            tb = self._tracks[tid].bbox
            for di, (_obj, bbox) in enumerate(detections):
                iou = _bbox_iou(tb, bbox)
                if iou >= self.iou_threshold:
                    pairs.append((iou, ti, di))
        pairs.sort(reverse=True)

        track_used: set[int] = set()
        for _iou, ti, di in pairs:
            if ti in track_used or di in used_det:
                continue
            tid = track_ids[ti]
            track_used.add(ti)
            used_det.add(di)
            unmatched_tracks.discard(tid)
            obj, bbox = detections[di]
            assigned.append((obj, bbox, tid))

        # Distance fallback for remaining (IoU often fails at 1 FPS across a line).
        dist_pairs: list[tuple[float, int, int]] = []
        for ti, tid in enumerate(track_ids):
            if ti in track_used:
                continue
            t_feet = self._feet(self._tracks[tid].bbox)
            for di, (_obj, bbox) in enumerate(detections):
                if di in used_det:
                    continue
                dx = t_feet[0] - self._feet(bbox)[0]
                dy = t_feet[1] - self._feet(bbox)[1]
                dist = (dx * dx + dy * dy) ** 0.5
                if dist <= self.feet_match_distance:
                    dist_pairs.append((dist, ti, di))
        dist_pairs.sort()
        for _dist, ti, di in dist_pairs:
            if ti in track_used or di in used_det:
                continue
            tid = track_ids[ti]
            track_used.add(ti)
            used_det.add(di)
            unmatched_tracks.discard(tid)
            obj, bbox = detections[di]
            assigned.append((obj, bbox, tid))

        # Greedy nearest leftover pairing (covers multi-person sparse-FPS jumps).
        leftover_tracks = [
            ti for ti, _tid in enumerate(track_ids) if ti not in track_used
        ]
        leftover_dets = [di for di in range(len(detections)) if di not in used_det]
        if leftover_tracks and leftover_dets:
            leftover_pairs: list[tuple[float, int, int]] = []
            for ti in leftover_tracks:
                t_feet = self._feet(self._tracks[track_ids[ti]].bbox)
                for di in leftover_dets:
                    d_feet = self._feet(detections[di][1])
                    dx = t_feet[0] - d_feet[0]
                    dy = t_feet[1] - d_feet[1]
                    leftover_pairs.append(((dx * dx + dy * dy) ** 0.5, ti, di))
            leftover_pairs.sort()
            for _dist, ti, di in leftover_pairs:
                if ti in track_used or di in used_det:
                    continue
                tid = track_ids[ti]
                track_used.add(ti)
                used_det.add(di)
                unmatched_tracks.discard(tid)
                obj, bbox = detections[di]
                assigned.append((obj, bbox, tid))

        for di, (obj, bbox) in enumerate(detections):
            if di in used_det:
                continue
            tid = self._next_track_id
            self._next_track_id += 1
            assigned.append((obj, bbox, tid))

        for tid in unmatched_tracks:
            st = self._tracks[tid]
            st.missed += 1
            if st.missed > self.max_missed:
                # Promote to a ghost track so an inferred crossing can still
                # be recovered if a brand-new track pops up on the far side.
                if st.side is not None:
                    self._ghost_tracks.append(
                        _GhostTrack(
                            track_id=tid,
                            bbox=st.bbox,
                            side=st.side,
                            last_seen_ts=st.last_seen_ts or time.time(),
                        )
                    )
                del self._tracks[tid]
                self._last_cross_ts.pop(tid, None)

        return assigned

    def _register_crossing(
        self, feet: tuple[float, float], now: float, direction: str
    ) -> bool:
        """Record an accepted crossing; return False if it duplicates a recent one.

        Suppresses a second crossing whose feet land within
        ``CROSS_DEDUP_RADIUS`` of an already-registered one inside
        ``CROSS_DEDUP_WINDOW_SEC`` — regardless of ``track_id`` or direction —
        so one physical pass yields one event even when the track id churns or
        the inferred-crossing path double-fires.
        """
        fx, fy = feet
        self._recent_crossings = [
            rc
            for rc in self._recent_crossings
            if now - rc[2] <= CROSS_DEDUP_WINDOW_SEC
        ]
        for rc_x, rc_y, _rc_ts, _rc_dir in self._recent_crossings:
            dx = fx - rc_x
            dy = fy - rc_y
            if (dx * dx + dy * dy) ** 0.5 <= CROSS_DEDUP_RADIUS:
                return False
        self._recent_crossings.append((fx, fy, now, direction))
        return True

    def _pick_exact_crossing(
        self,
        track_id: int,
        bbox_now: tuple[float, float, float, float],
        side_now: float,
        shared_frame_now: Any,
        objects_now: list[DetectedObject],
        direction: str,
    ) -> tuple[Any, list[DetectedObject], tuple[float, float, float, float]]:
        """Pick the exact-moment frame + crossing bbox for this track.

        Looks back at buffered YOLO scans plus the current frame. Prefers a
        frame where the track's feet are already on the crossing's *destination*
        side (``in`` -> negative side, ``out`` -> positive side) so the saved
        snapshot visibly shows the person stepped onto that side rather than the
        ambiguous on-the-line moment; among candidates on that side, the one
        closest to the line wins. Falls back to the smallest ``|signed_side|``
        overall, then to the current frame. Also returns the crosser's bbox from
        the chosen frame so the snapshot can highlight only that person.
        """
        dest_sign = -1.0 if direction == "in" else (1.0 if direction == "out" else 0.0)

        best_shared = shared_frame_now
        best_objects = objects_now
        best_bbox = bbox_now
        best_abs = abs(side_now)
        best_on_dest = dest_sign != 0.0 and side_now * dest_sign > 0

        for entry in self._frame_buffer:
            track_info = entry.tracks.get(track_id)
            if track_info is None:
                continue
            bbox_prev, _cx, _cy, side_prev = track_info
            abs_prev = abs(side_prev)
            on_dest = dest_sign != 0.0 and side_prev * dest_sign > 0
            if on_dest and not best_on_dest:
                better = True
            elif on_dest == best_on_dest and abs_prev < best_abs:
                better = True
            else:
                better = False
            if better:
                best_shared = entry.shared_frame
                best_objects = entry.objects
                best_bbox = bbox_prev
                best_abs = abs_prev
                best_on_dest = on_dest
        return best_shared, best_objects, best_bbox

    def _infer_missed_crossings(
        self,
        now: float,
        new_track_detections: list[
            tuple[DetectedObject, tuple[float, float, float, float], int]
        ],
    ) -> list[tuple[int, str, DetectedObject, tuple[float, float, float, float]]]:
        """Recover crossings YOLO completely missed on the tripwire line.

        Pair recently-vanished ghost tracks on side A with brand-new tracks
        on side B. ``new_track_detections`` is the subset of ``assigned``
        detections whose ``track_id`` did NOT exist before this frame -
        those are the only ones that can represent the far-side half of a
        missed crossing. Returns (track_id, direction, obj, bbox) tuples.
        """
        if not self._ghost_tracks or not new_track_detections:
            return []
        (ax, ay), (bx, by) = self.line
        inferred: list[
            tuple[int, str, DetectedObject, tuple[float, float, float, float]]
        ] = []
        # Garbage-collect stale ghosts.
        self._ghost_tracks = [
            g
            for g in self._ghost_tracks
            if now - g.last_seen_ts <= INFERRED_CROSSING_WINDOW_SEC
        ]
        if not self._ghost_tracks:
            return []

        used_ghost: set[int] = set()
        for obj, bbox, track_id in new_track_detections:
            x1, _y1, x2, y2 = bbox
            fx_new, fy_new = (x1 + x2) / 2.0, y2
            side_new = _point_side(fx_new, fy_new, ax, ay, bx, by)
            if side_new == 0:
                continue
            best_match: _GhostTrack | None = None
            best_dist = INFERRED_CROSSING_FEET_DISTANCE
            for ghost in self._ghost_tracks:
                if id(ghost) in used_ghost:
                    continue
                if (ghost.side > 0) == (side_new > 0):
                    continue  # same side: not a crossing
                gx1, _gy1, gx2, gy2 = ghost.bbox
                fx_old, fy_old = (gx1 + gx2) / 2.0, gy2
                dx, dy = fx_new - fx_old, fy_new - fy_old
                dist = (dx * dx + dy * dy) ** 0.5
                if dist <= best_dist:
                    best_dist = dist
                    best_match = ghost
            if best_match is None:
                continue
            used_ghost.add(id(best_match))
            direction = "in" if best_match.side > 0 and side_new < 0 else "out"
            if not self._direction_allowed(direction):
                continue
            last_ts = self._last_cross_ts.get(track_id, 0.0)
            if now - last_ts < self.debounce_sec:
                continue
            inferred.append((track_id, direction, obj, bbox))

        # Drop ghosts we consumed.
        self._ghost_tracks = [
            g for g in self._ghost_tracks if id(g) not in used_ghost
        ]
        return inferred

    def update(
        self,
        objects: list[DetectedObject],
        *,
        shared_frame: Any = None,
    ) -> list[TripwireCrossEvent]:
        """Update tracker from FOV objects; return new cross events this frame."""
        (ax, ay), (bx, by) = self.line
        now = time.time()
        events: list[TripwireCrossEvent] = []

        detections: list[
            tuple[DetectedObject, tuple[float, float, float, float]]
        ] = []
        for obj in objects:
            if obj.label != self.label:
                continue
            try:
                x1 = float(obj.rel_x1)
                y1 = float(obj.rel_y1)
                x2 = float(obj.rel_x2)
                y2 = float(obj.rel_y2)
            except Exception:  # noqa: BLE001
                continue
            detections.append((obj, (x1, y1, x2, y2)))

        pre_existing_track_ids = set(self._tracks.keys())
        assigned = self._assign_track_ids(detections)
        seen: set[int] = set()
        frame_cross_events: list[TripwireCrossEvent] = []
        # Each crossing may pick a different "exact" frame from the ring buffer,
        # so we queue a PendingCrossingCapture PER crossing rather than per frame.
        per_cross_captures: list[PendingCrossingCapture] = []
        triggered_this_frame = False

        # Record this-frame side for every assigned track (used later to update
        # _TrackState) and compute crossings.
        frame_track_info: dict[
            int, tuple[tuple[float, float, float, float], float, float, float]
        ] = {}

        for obj, bbox, track_id in assigned:
            x1, y1, x2, y2 = bbox
            # Feet point: bottom-center of the box (more reliable for floor lines).
            cx = (x1 + x2) / 2.0
            cy = y2
            side = _point_side(cx, cy, ax, ay, bx, by)
            seen.add(track_id)
            frame_track_info[track_id] = (bbox, cx, cy, side)

            prev_state = self._tracks.get(track_id)
            prev_side = prev_state.side if prev_state is not None else None
            self._tracks[track_id] = _TrackState(
                track_id=track_id,
                bbox=bbox,
                side=side,
                missed=0,
                last_seen_ts=now,
            )

            if prev_side is None or side == 0 or prev_side == 0:
                continue
            if (prev_side > 0) == (side > 0):
                continue

            # Perpendicular-margin gate: require the feet to sit clearly off the
            # line on BOTH frames, so a stationary person whose bbox jitters a
            # few pixels across the line never registers a phantom crossing.
            if (
                abs(prev_side) / self._line_len < CROSS_MARGIN
                or abs(side) / self._line_len < CROSS_MARGIN
            ):
                continue

            last_ts = self._last_cross_ts.get(track_id, 0.0)
            if now - last_ts < self.debounce_sec:
                continue

            direction = "in" if prev_side > 0 and side < 0 else "out"
            if not self._direction_allowed(direction):
                continue

            # Collapse the same physical pass (track-id churn / inferred double).
            if not self._register_crossing((cx, cy), now, direction):
                continue

            cross = TripwireCrossEvent(
                direction=direction,
                label=obj.label,
                timestamp=now,
                track_id=track_id,
            )
            events.append(cross)
            frame_cross_events.append(cross)
            self._last_cross_ts[track_id] = now
            self.last_cross = cross

            # Record people-counter + trespass state per crossing.
            (
                capture_kinds,
                recording_kinds,
                trig_rec,
            ) = self._apply_crossing_side_effects(direction)
            if trig_rec:
                triggered_this_frame = True

            # Exact-crossing frame: prefer the buffered/current frame where the
            # crosser is on the destination side and nearest the line.
            exact_shared, exact_objects, exact_bbox = self._pick_exact_crossing(
                track_id=track_id,
                bbox_now=bbox,
                side_now=side,
                shared_frame_now=shared_frame,
                objects_now=list(objects),
                direction=direction,
            )
            per_cross_captures.append(
                PendingCrossingCapture(
                    kinds=capture_kinds,
                    events=[cross],
                    objects=exact_objects,
                    shared_frame=exact_shared,
                    timestamp=now,
                    trigger_recording=trig_rec,
                    recording_kinds=recording_kinds,
                    direction=direction,
                    line=self.line,
                    crosser_bbox=exact_bbox,
                )
            )

        # Inferred (missed-by-YOLO) crossings: ghost track on side A + brand-new
        # track on side B within ~1.75s, with feet points reasonably close.
        new_track_detections = [
            (obj, bbox, track_id)
            for obj, bbox, track_id in assigned
            if track_id not in pre_existing_track_ids
        ]
        for track_id, direction, obj, cross_bbox in self._infer_missed_crossings(
            now, new_track_detections
        ):
            ix1, _iy1, ix2, iy2 = cross_bbox
            # Collapse against any crossing already registered at this spot.
            if not self._register_crossing(
                ((ix1 + ix2) / 2.0, iy2), now, direction
            ):
                continue
            cross = TripwireCrossEvent(
                direction=direction,
                label=obj.label,
                timestamp=now,
                track_id=track_id,
            )
            events.append(cross)
            frame_cross_events.append(cross)
            self._last_cross_ts[track_id] = now
            self.last_cross = cross
            (
                capture_kinds,
                recording_kinds,
                trig_rec,
            ) = self._apply_crossing_side_effects(direction)
            if trig_rec:
                triggered_this_frame = True
            per_cross_captures.append(
                PendingCrossingCapture(
                    kinds=capture_kinds,
                    events=[cross],
                    objects=list(objects),
                    shared_frame=shared_frame,
                    timestamp=now,
                    trigger_recording=trig_rec,
                    recording_kinds=recording_kinds,
                    direction=direction,
                    line=self.line,
                    crosser_bbox=cross_bbox,
                )
            )

        if triggered_this_frame and frame_cross_events:
            self.last_trigger_objects = list(objects)
            self.last_trigger_shared_frame = shared_frame

        if per_cross_captures:
            self.pending_crossings.extend(per_cross_captures)
            if len(self.pending_crossings) > MAX_PENDING_CROSSINGS:
                self.pending_crossings = self.pending_crossings[-MAX_PENDING_CROSSINGS:]

        # Append this frame to the ring buffer AFTER processing so the buffer
        # only holds past frames at crossing-decision time.
        if shared_frame is not None:
            self._frame_buffer.append(
                _FrameBufferEntry(
                    timestamp=now,
                    shared_frame=shared_frame,
                    objects=list(objects),
                    tracks=frame_track_info,
                )
            )

        return events

    def _apply_crossing_side_effects(
        self, direction: str
    ) -> tuple[list[str], list[str], bool]:
        """Update counters + pending flags for one crossing; return UI payload.

        Returns (capture_kinds, recording_kinds, trigger_recording).
        """
        capture_kinds: list[str] = []
        recording_kinds: list[str] = []
        trig_rec = False
        if self.people_counter_enabled:
            if direction == "in":
                self.people.in_count += 1
            else:
                self.people.out_count += 1
            capture_kinds.append("people_counter")
            if self.people_counter_trigger_recording:
                self.pending_people_counter = True
                trig_rec = True
                recording_kinds.append("people_counter")
        if self.trespass_enabled:
            if "trespass" not in capture_kinds:
                capture_kinds.insert(0, "trespass")
            if self.trespass_trigger_recording:
                self.pending_trespass = True
                trig_rec = True
                # Trespass precedes people_counter as primary trigger type.
                recording_kinds.insert(0, "trespass")
        return capture_kinds, recording_kinds, trig_rec

    def consume_pending_crossings(self) -> list[PendingCrossingCapture]:
        """Return and clear all queued crossing captures (and trigger flags)."""
        crossings = list(self.pending_crossings)
        self.pending_crossings.clear()
        self.pending_trespass = False
        self.pending_people_counter = False
        return crossings

    def consume_pending_triggers(self) -> list[str]:
        """Return and clear pending recording trigger kinds."""
        kinds: list[str] = []
        if self.pending_trespass:
            kinds.append("trespass")
            self.pending_trespass = False
        if self.pending_people_counter:
            kinds.append("people_counter")
            self.pending_people_counter = False
        return kinds


def build_tripwire_tracker(camera_cfg: dict[str, Any]) -> TripwireTracker | None:
    """Build a TripwireTracker from YOLO camera config tripwire block.

    Expected shape written by recording_config::

        tripwire:
          line: [{x: 0.2, y: 0.5}, {x: 0.8, y: 0.5}]
          label: person
          direction: both
          trespass:
            enabled: true
            trigger_event_recording: true
          people_counter:
            enabled: true
            trigger_event_recording: true
    """
    trip = camera_cfg.get(CONFIG_TRIPWIRE)
    if not isinstance(trip, dict):
        return None

    trespass_cfg = trip.get(CONFIG_TRESPASS)
    people_cfg = trip.get(CONFIG_PEOPLE_COUNTER)
    if not isinstance(trespass_cfg, dict):
        trespass_cfg = {}
    if not isinstance(people_cfg, dict):
        people_cfg = {}

    trespass_enabled = bool(trespass_cfg.get(CONFIG_TRIPWIRE_ENABLED, False))
    people_enabled = bool(people_cfg.get(CONFIG_TRIPWIRE_ENABLED, False))
    if not trespass_enabled and not people_enabled:
        return None

    line = normalize_line(trip.get(CONFIG_TRIPWIRE_LINE))
    if line is None:
        LOGGER.debug("Tripwire enabled but line missing/invalid; tracker inactive")
        return None

    label = str(trip.get(CONFIG_TRIPWIRE_LABEL) or DEFAULT_TRIPWIRE_LABEL)
    direction = str(
        trip.get(CONFIG_TRIPWIRE_DIRECTION) or DEFAULT_TRIPWIRE_DIRECTION
    ).lower()
    if direction not in VALID_DIRECTIONS:
        direction = DEFAULT_TRIPWIRE_DIRECTION

    raw_min_conf = trip.get(CONFIG_TRIPWIRE_MIN_CONFIDENCE)
    try:
        min_confidence = (
            float(raw_min_conf)
            if raw_min_conf is not None and not isinstance(raw_min_conf, bool)
            else DEFAULT_TRIPWIRE_MIN_CONFIDENCE
        )
    except (TypeError, ValueError):
        min_confidence = DEFAULT_TRIPWIRE_MIN_CONFIDENCE
    min_confidence = max(0.0, min(1.0, min_confidence))

    return TripwireTracker(
        line=line,
        label=label,
        direction=direction,
        min_confidence=min_confidence,
        trespass_enabled=trespass_enabled,
        people_counter_enabled=people_enabled,
        trespass_trigger_recording=bool(
            trespass_cfg.get(CONFIG_TRIGGER_EVENT_RECORDING, True)
        ),
        people_counter_trigger_recording=bool(
            people_cfg.get(CONFIG_TRIGGER_EVENT_RECORDING, True)
        ),
    )
