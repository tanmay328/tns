"""Tripwire line crossing and people counting for object detection.

Works the way commercial line-crossing analytics do:

* A multi-object tracker follows each person's feet (bottom-centre of the box)
  with constant-velocity prediction, Hungarian assignment inside a
  scale-aware gate, a ByteTrack-style second pass that lets low-confidence
  detections keep an existing track alive, tentative->confirmed tracks and a
  short lost-track TTL. The boxes of a person have to overlap from one picture to
  the next, also after a pause of detection, so an identity does not jump to
  somebody else.
* A crossing is counted only when a track's movement segment physically
  intersects the configured line: the drawn segment (default) or, if the user
  chose it, the line extended edge to edge of the frame. Hysteresis around the
  line (user-tunable jitter sensitivity) stops feet jitter from counting, and the
  person has to be seen twice behind it. Both sides are compared by boxes of about
  the same height, because the feet of somebody half hidden are not where the box ends.
* Each crossing carries the frame and box of *that track's own* observation
  nearest the line plus an interpolated crossing time, so the snapshot always
  shows the person who crossed, at the moment they crossed.

Each tracker is owned by one camera's object-detector thread; nothing here is
shared between cameras.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import logging
import math
import time
from typing import Any

from tns.domains.object_detector.detected_object import DetectedObject

LOGGER = logging.getLogger(__name__)

CONFIG_TRIPWIRE = "tripwire"
CONFIG_TRIPWIRE_ENABLED = "enabled"
CONFIG_TRIPWIRE_LINE = "line"
CONFIG_TRIPWIRE_LABEL = "label"
CONFIG_TRIPWIRE_DIRECTION = "direction"
CONFIG_TRIPWIRE_MIN_CONFIDENCE = "min_confidence"
CONFIG_TRIPWIRE_LINE_MODE = "line_mode"
CONFIG_TRIPWIRE_JITTER_SENSITIVITY = "jitter_sensitivity"
CONFIG_TRESPASS = "trespass"
CONFIG_PEOPLE_COUNTER = "people_counter"
CONFIG_TRIGGER_EVENT_RECORDING = "trigger_event_recording"

DEFAULT_TRIPWIRE_LABEL = "person"
DEFAULT_TRIPWIRE_MIN_CONFIDENCE = 0.35
DEFAULT_TRIPWIRE_DIRECTION = "both"

LINE_MODE_SEGMENT = "segment"
LINE_MODE_EXTENDED = "extended"
VALID_LINE_MODES = frozenset({LINE_MODE_SEGMENT, LINE_MODE_EXTENDED})
DEFAULT_TRIPWIRE_LINE_MODE = LINE_MODE_SEGMENT

MIN_JITTER_SENSITIVITY = 1
MAX_JITTER_SENSITIVITY = 100
DEFAULT_TRIPWIRE_JITTER_SENSITIVITY = 50

# Hysteresis band half-width as a fraction of the person's box height:
# sensitivity 1 -> 0.12 (ignores swaying on the line), 100 -> 0.02 (catches
# brief/fast crossings). Scale-relative so near and far people behave alike.
_JITTER_BAND_AT_MIN = 0.12
_JITTER_BAND_SPAN = 0.10
_JITTER_BAND_FLOOR = 0.005

# Feet may pass this fraction of the line length beyond either drawn endpoint
# and still count (absorbs box noise at the tips of a segment line).
ENDPOINT_TOLERANCE = 0.03

# Tracker tuning. Distances are normalized frame units; speeds/gates scale
# with the person's box height so perspective (near = big, far = small) is
# handled without per-camera calibration.
TRACK_CONFIRM_HITS = 2
MAX_SPEED_BODY_HEIGHTS_PER_SEC = 2.5
GATE_BASE_BODY_HEIGHTS = 0.5
# Who is not seen for longer is a new person, and nothing is counted in between
TRACK_LOST_TTL_SEC = 1.5
# Seen this often behind the line before it counts, so one wrong box is not enough
CROSS_CONFIRM_HITS = 2
MAX_HEIGHT_RATIO = 2.0
# From one picture to the next, at least this share of the smaller box is shared. Two
# people next to each other do not reach that, one person who walks does.
MIN_OVERLAP = 0.5
LOW_CONFIDENCE_RATIO = 0.5
LOW_CONFIDENCE_FLOOR = 0.1
_FILTER_ALPHA = 0.6
_FILTER_BETA = 0.3
# Pictures arrive in bunches, some only milliseconds apart. A speed calculated from that
# is absurd, and the person is expected somewhere else and lost.
LEAST_STEP_SEC = 0.1
# A crossing counts only between two boxes of about the same height. A box that is
# suddenly much shorter ends where somebody or something is in front of the person,
# or it is somebody else, so its lower edge says nothing about the feet.
SAME_HEIGHT_RATIO = 0.8
# One track never counts twice within this window (stops jitter double counts).
TRACK_RECROSS_COOLDOWN_SEC = 1.0
_MIN_BOX_HEIGHT = 0.02
_INFEASIBLE = 1e6
_EPS = 1e-12

# Safety bound only; crossings are drained every frame by the detector thread.
MAX_PENDING_CROSSINGS = 256

VALID_DIRECTIONS = frozenset({"both", "in", "out"})
VALID_CROSS_DIRECTIONS = frozenset({"in", "out", "both"})

_LINE_POINTS = 2

Point = tuple[float, float]
Line = tuple[Point, Point]
BBox = tuple[float, float, float, float]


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


def normalize_line(raw_line: Any) -> Line | None:
    """Parse a 2-point line of {x,y} dicts in 0-1 normalized coords."""
    if not isinstance(raw_line, (list, tuple)) or len(raw_line) < _LINE_POINTS:
        return None
    pts: list[Point] = []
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


def normalize_line_mode(raw: Any) -> str:
    """Return a valid line mode, defaulting to the drawn segment."""
    mode = str(raw).strip().lower() if isinstance(raw, str) else ""
    return mode if mode in VALID_LINE_MODES else DEFAULT_TRIPWIRE_LINE_MODE


def normalize_jitter_sensitivity(raw: Any) -> int:
    """Return an int sensitivity in [1, 100], defaulting to 50."""
    if isinstance(raw, bool):
        return DEFAULT_TRIPWIRE_JITTER_SENSITIVITY
    try:
        value = round(float(raw))
    except (TypeError, ValueError):
        return DEFAULT_TRIPWIRE_JITTER_SENSITIVITY
    return max(MIN_JITTER_SENSITIVITY, min(MAX_JITTER_SENSITIVITY, value))


def jitter_band_fraction(sensitivity: int) -> float:
    """Hysteresis half-width as a fraction of box height for a sensitivity."""
    s = normalize_jitter_sensitivity(sensitivity)
    return _JITTER_BAND_AT_MIN - _JITTER_BAND_SPAN * (s / MAX_JITTER_SENSITIVITY)


def effective_line(line: Line, mode: str) -> Line:
    """Return the line geometry actually used for detection and drawing.

    ``segment`` is the drawn line itself. ``extended`` is the same line carried
    to the frame edges (clipped to the 0-1 box), so it is still a finite
    segment that renderers can draw exactly as it is detected.
    """
    if normalize_line_mode(mode) != LINE_MODE_EXTENDED:
        return line
    (ax, ay), (bx, by) = line
    dx, dy = bx - ax, by - ay
    t_lo, t_hi = -math.inf, math.inf
    for p, d in ((ax, dx), (ay, dy)):
        if abs(d) < _EPS:
            if not 0.0 <= p <= 1.0:
                return line
            continue
        t0, t1 = (0.0 - p) / d, (1.0 - p) / d
        if t0 > t1:
            t0, t1 = t1, t0
        t_lo, t_hi = max(t_lo, t0), min(t_hi, t1)
    if not math.isfinite(t_lo) or not math.isfinite(t_hi) or t_lo >= t_hi:
        return line

    def _clamp(v: float) -> float:
        return max(0.0, min(1.0, v))

    return (
        (_clamp(ax + t_lo * dx), _clamp(ay + t_lo * dy)),
        (_clamp(ax + t_hi * dx), _clamp(ay + t_hi * dy)),
    )


def _cross(ax: float, ay: float, bx: float, by: float, px: float, py: float) -> float:
    return (bx - ax) * (py - ay) - (by - ay) * (px - ax)


def _signed_distance(line: Line, point: Point) -> float:
    """Perpendicular signed distance of point from the line (normalized units).

    Positive/negative sides match the IN/OUT arrows drawn in the UI: moving
    from the positive to the negative side is ``in``.
    """
    (ax, ay), (bx, by) = line
    length = math.hypot(bx - ax, by - ay) or 1.0
    return _cross(ax, ay, bx, by, point[0], point[1]) / length


def _segment_hits_line(p: Point, q: Point, line: Line, tolerance: float) -> bool:
    """True if movement p->q crosses the line within its (tolerant) endpoints."""
    (ax, ay), (bx, by) = line
    dx, dy = bx - ax, by - ay
    length = math.hypot(dx, dy)
    if length <= 0:
        return False
    d_p = _cross(ax, ay, bx, by, p[0], p[1])
    d_q = _cross(ax, ay, bx, by, q[0], q[1])
    if d_p == d_q or d_p * d_q > 0:
        return False
    frac = d_p / (d_p - d_q)
    ix = p[0] + (q[0] - p[0]) * frac
    iy = p[1] + (q[1] - p[1]) * frac
    along = ((ix - ax) * dx + (iy - ay) * dy) / (length * length)
    return -tolerance <= along <= 1.0 + tolerance


def _bbox_iou(a: BBox, b: BBox) -> float:
    """IoU of two normalized boxes (x1, y1, x2, y2)."""
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    iw = max(0.0, min(ax2, bx2) - max(ax1, bx1))
    ih = max(0.0, min(ay2, by2) - max(ay1, by1))
    inter = iw * ih
    if inter <= 0:
        return 0.0
    union = (
        max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
        + max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
        - inter
    )
    return inter / union if union > 0 else 0.0


def _overlap(a: BBox, b: BBox) -> float:
    """Return the shared part of two boxes, as a share of the smaller one."""
    width = min(a[2], b[2]) - max(a[0], b[0])
    height = min(a[3], b[3]) - max(a[1], b[1])
    if width <= 0 or height <= 0:
        return 0.0
    smaller = min((x[2] - x[0]) * (x[3] - x[1]) for x in (a, b))
    return width * height / smaller if smaller > 0 else 0.0


def _feet(bbox: BBox) -> Point:
    x1, _y1, x2, y2 = bbox
    return ((x1 + x2) / 2.0, y2)


def _height(bbox: BBox) -> float:
    return max(_MIN_BOX_HEIGHT, bbox[3] - bbox[1])


def _assign(cost: list[list[float]]) -> list[tuple[int, int]]:
    """Minimum-cost assignment ignoring infeasible pairs (Hungarian if available)."""
    if not cost or not cost[0]:
        return []
    try:
        import numpy as np  # noqa: PLC0415
        from scipy.optimize import linear_sum_assignment  # noqa: PLC0415
    except ImportError:
        pairs = sorted(
            (c, r, k)
            for r, row in enumerate(cost)
            for k, c in enumerate(row)
            if c < _INFEASIBLE
        )
        used_r: set[int] = set()
        used_k: set[int] = set()
        out: list[tuple[int, int]] = []
        for _c, r, k in pairs:
            if r not in used_r and k not in used_k:
                used_r.add(r)
                used_k.add(k)
                out.append((r, k))
        return out
    rows, cols = linear_sum_assignment(np.asarray(cost, dtype=float))
    return [
        (int(r), int(k))
        for r, k in zip(rows, cols, strict=False)
        if cost[r][k] < _INFEASIBLE
    ]


@dataclass
class TripwireCrossEvent:
    """One detected crossing of the tripwire line."""

    direction: str  # "in" or "out"
    label: str
    timestamp: float
    track_id: int | None = None


@dataclass
class PendingCrossingCapture:
    """One crossing, with everything needed to save its proof snapshot.

    ``shared_frame``/``crosser_bbox`` come from the crossing track's own
    observation nearest the line; ``timestamp`` is the interpolated moment
    the feet crossed. ``co_crossers`` lists other people crossing in the same
    frame (bbox, direction) so the snapshot can mark them distinctly.
    """

    kinds: list[str]
    events: list[TripwireCrossEvent]
    objects: list[DetectedObject]
    shared_frame: Any
    timestamp: float
    trigger_recording: bool = True
    recording_kinds: list[str] = field(default_factory=list)
    direction: str | None = None
    line: Line | None = None
    crosser_bbox: BBox | None = None
    line_mode: str = DEFAULT_TRIPWIRE_LINE_MODE
    co_crossers: list[tuple[BBox, str]] = field(default_factory=list)


@dataclass
class PeopleCounterState:
    """Running people-counter totals for a camera tripwire."""

    in_count: int = 0
    out_count: int = 0

    @property
    def occupancy(self) -> int:
        """People currently inside (never negative)."""
        return max(0, self.in_count - self.out_count)

    def as_dict(self) -> dict[str, int]:
        """Return totals for API payloads."""
        return {
            "in_count": self.in_count,
            "out_count": self.out_count,
            "occupancy": self.occupancy,
        }


@dataclass
class _Observation:
    """One detection of a track in one frame."""

    ts: float
    bbox: BBox
    feet: Point
    shared_frame: Any
    frame_objects: list[DetectedObject]


@dataclass
class _Crossing:
    """The way of one person over the line."""

    direction: str
    crossed_at: float
    # The observation that shows it best
    observation: _Observation
    hits: int = 1


@dataclass
class _Track:
    track_id: int
    label: str
    obs: _Observation
    prev_obs: _Observation | None = None
    pos: Point = (0.0, 0.0)
    vel: Point = (0.0, 0.0)
    hits: int = 1
    missed: int = 0
    confirmed: bool = False
    side: int = 0
    anchor: Point | None = None
    anchor_ts: float = 0.0
    # Of the last box that was not cut short
    full_height: float = 0.0
    cut_short_since: float | None = None
    last_cross_ts: float | None = None
    # On the way over the line, but not seen behind it often enough yet
    unconfirmed: _Crossing | None = None

    @property
    def last_seen(self) -> float:
        return self.obs.ts

    def predict(self, now: float) -> Point:
        dt = max(0.0, now - self.obs.ts)
        return (self.pos[0] + self.vel[0] * dt, self.pos[1] + self.vel[1] * dt)

    def predicted_bbox(self, now: float) -> BBox:
        px, py = self.predict(now)
        fx, fy = self.obs.feet
        ox, oy = px - fx, py - fy
        x1, y1, x2, y2 = self.obs.bbox
        return (x1 + ox, y1 + oy, x2 + ox, y2 + oy)


@dataclass
class TripwireTracker:
    """Track people across frames and detect tripwire crossings."""

    line: Line
    label: str = DEFAULT_TRIPWIRE_LABEL
    trespass_enabled: bool = True
    people_counter_enabled: bool = False
    trespass_trigger_recording: bool = True
    people_counter_trigger_recording: bool = True
    direction: str = DEFAULT_TRIPWIRE_DIRECTION
    min_confidence: float = DEFAULT_TRIPWIRE_MIN_CONFIDENCE
    line_mode: str = DEFAULT_TRIPWIRE_LINE_MODE
    jitter_sensitivity: int = DEFAULT_TRIPWIRE_JITTER_SENSITIVITY
    people: PeopleCounterState = field(default_factory=PeopleCounterState)
    last_cross: TripwireCrossEvent | None = None
    pending_crossings: list[PendingCrossingCapture] = field(default_factory=list)
    _tracks: dict[int, _Track] = field(default_factory=dict)
    _next_track_id: int = 1
    _detect_line: Line = ((0.0, 0.0), (1.0, 1.0))

    def __post_init__(self) -> None:
        """Normalize settings and resolve the detection line geometry."""
        self.line_mode = normalize_line_mode(self.line_mode)
        self.jitter_sensitivity = normalize_jitter_sensitivity(
            self.jitter_sensitivity
        )
        self._detect_line = effective_line(self.line, self.line_mode)

    @property
    def detection_line(self) -> Line:
        """The line geometry crossings are measured against (and drawn)."""
        return self._detect_line

    @property
    def low_confidence(self) -> float:
        """Lowest confidence that may still extend an existing track."""
        return max(LOW_CONFIDENCE_FLOOR, self.min_confidence * LOW_CONFIDENCE_RATIO)

    def track_count(self) -> int:
        """Number of live tracks (tentative + confirmed)."""
        return len(self._tracks)

    def _direction_allowed(self, direction: str) -> bool:
        mode = (self.direction or DEFAULT_TRIPWIRE_DIRECTION).lower()
        if mode not in VALID_DIRECTIONS or mode == "both":
            return True
        return direction == mode

    def _band(self, bbox: BBox) -> float:
        return max(
            _JITTER_BAND_FLOOR,
            jitter_band_fraction(self.jitter_sensitivity) * _height(bbox),
        )

    def _pair_cost(self, track: _Track, bbox: BBox, now: float) -> float:
        h_det, h_trk = _height(bbox), _height(track.obs.bbox)
        if max(h_det, h_trk) / min(h_det, h_trk) > MAX_HEIGHT_RATIO:
            return _INFEASIBLE
        dt = max(0.0, now - track.last_seen)
        scale = max(h_det, h_trk)
        gate = scale * (MAX_SPEED_BODY_HEIGHTS_PER_SEC * dt + GATE_BASE_BODY_HEIGHTS)
        px, py = track.predict(now)
        fx, fy = _feet(bbox)
        dist = math.hypot(fx - px, fy - py)
        if dist > gate:
            return _INFEASIBLE
        expected = track.predicted_bbox(now)
        if _overlap(expected, bbox) < MIN_OVERLAP:
            return _INFEASIBLE
        return 0.5 * (1.0 - _bbox_iou(expected, bbox)) + 0.5 * (dist / gate)

    def _match(
        self, track_ids: list[int], dets: list[tuple[DetectedObject, BBox]], now: float
    ) -> tuple[list[tuple[int, int]], list[int], list[int]]:
        cost = [
            [self._pair_cost(self._tracks[tid], bbox, now) for _obj, bbox in dets]
            for tid in track_ids
        ]
        matches = [(track_ids[r], k) for r, k in _assign(cost)]
        matched_t = {tid for tid, _k in matches}
        matched_d = {k for _tid, k in matches}
        return (
            matches,
            [tid for tid in track_ids if tid not in matched_t],
            [k for k in range(len(dets)) if k not in matched_d],
        )

    def _update_track(self, track: _Track, obs: _Observation) -> None:
        dt = max(LEAST_STEP_SEC, obs.ts - track.last_seen)
        px, py = track.predict(obs.ts)
        rx, ry = obs.feet[0] - px, obs.feet[1] - py
        vx = track.vel[0] + (_FILTER_BETA / dt) * rx
        vy = track.vel[1] + (_FILTER_BETA / dt) * ry
        v_max = MAX_SPEED_BODY_HEIGHTS_PER_SEC * _height(obs.bbox)
        speed = math.hypot(vx, vy)
        if speed > v_max > 0:
            vx, vy = vx * v_max / speed, vy * v_max / speed
        track.pos = (px + _FILTER_ALPHA * rx, py + _FILTER_ALPHA * ry)
        track.vel = (vx, vy)
        track.prev_obs = track.obs
        track.obs = obs
        track.hits += 1
        track.missed = 0
        if track.hits >= TRACK_CONFIRM_HITS:
            track.confirmed = True

    def _new_track(self, obj: DetectedObject, obs: _Observation) -> _Track:
        track = _Track(
            track_id=self._next_track_id,
            label=str(getattr(obj, "label", self.label)),
            obs=obs,
            pos=obs.feet,
        )
        self._next_track_id += 1
        self._tracks[track.track_id] = track
        self._evaluate_crossing(track)
        return track

    @staticmethod
    def _least_ratio(track: _Track) -> float:
        """Return how different the heights may be; who walks towards a camera grows."""
        unseen = track.obs.ts - track.prev_obs.ts if track.prev_obs else 0.0
        return SAME_HEIGHT_RATIO ** (1.0 + max(0.0, unseen))

    def _is_cut_short(self, track: _Track, height: float) -> bool:
        """Return if the feet are hidden, or if this is somebody else for a moment."""
        now = track.obs.ts
        if height >= self._least_ratio(track) * track.full_height:
            track.cut_short_since = None
            return False
        if track.cut_short_since is None:
            track.cut_short_since = now
        return now - track.cut_short_since <= TRACK_LOST_TTL_SEC

    def _evaluate_crossing(self, track: _Track) -> _Crossing | None:
        """Advance the track's side state; return a crossing once it is confirmed."""
        height = _height(track.obs.bbox)
        line = self._detect_line
        feet = track.obs.feet
        dist = _signed_distance(line, feet)
        band = self._band(track.obs.bbox)
        side_now = 0 if abs(dist) <= band else (1 if dist > 0 else -1)
        if self._is_cut_short(track, height):
            return None
        same_height = (
            track.cut_short_since is None
            and height * self._least_ratio(track) <= track.full_height
        )
        track.full_height = height
        if not same_height:
            # Where this person was before is not known
            track.side, track.unconfirmed = 0, None
        if side_now == 0:
            return None
        now = track.obs.ts
        if track.side == 0 or track.anchor is None:
            track.side, track.anchor, track.anchor_ts = side_now, feet, now
            return None
        if side_now == track.side:
            track.anchor, track.anchor_ts = feet, now
            return self._confirm(track)

        anchor, anchor_ts = track.anchor, track.anchor_ts
        track.side, track.anchor, track.anchor_ts = side_now, feet, now
        turned_back = track.unconfirmed is not None
        track.unconfirmed = None
        if (
            turned_back
            or not track.confirmed
            or not _segment_hits_line(anchor, feet, line, ENDPOINT_TOLERANCE)
            or (
                track.last_cross_ts is not None
                and now - track.last_cross_ts < TRACK_RECROSS_COOLDOWN_SEC
            )
        ):
            return None
        d_from = _signed_distance(line, anchor)
        frac = d_from / (d_from - dist) if d_from != dist else 1.0
        track.unconfirmed = _Crossing(
            direction="in" if side_now < 0 else "out",
            crossed_at=anchor_ts + (now - anchor_ts) * max(0.0, min(1.0, frac)),
            observation=self._exact_observation(track),
        )
        return None

    @staticmethod
    def _confirm(track: _Track) -> _Crossing | None:
        """Return the crossing when the person was seen behind the line often enough."""
        crossing = track.unconfirmed
        if crossing is None:
            return None
        crossing.hits += 1
        if crossing.hits < CROSS_CONFIRM_HITS:
            return None
        track.unconfirmed = None
        track.last_cross_ts = crossing.crossed_at
        return crossing

    def _exact_observation(self, track: _Track) -> _Observation:
        """The track's own observation (previous or current) nearest the line."""
        cur = track.obs
        prev = track.prev_obs
        if prev is None or prev.shared_frame is None:
            return cur
        d_prev = abs(_signed_distance(self._detect_line, prev.feet))
        d_cur = abs(_signed_distance(self._detect_line, cur.feet))
        return prev if d_prev < d_cur else cur

    def update(
        self,
        objects: list[DetectedObject],
        *,
        shared_frame: Any = None,
    ) -> list[TripwireCrossEvent]:
        """Feed one frame's detections; return the crossings it completed."""
        try:
            now = float(getattr(shared_frame, "capture_time", None) or time.time())
        except (TypeError, ValueError):
            now = time.time()

        high: list[tuple[DetectedObject, BBox]] = []
        low: list[tuple[DetectedObject, BBox]] = []
        for obj in objects:
            if str(getattr(obj, "label", "")).lower() != self.label.lower():
                continue
            try:
                bbox = (
                    float(obj.rel_x1),
                    float(obj.rel_y1),
                    float(obj.rel_x2),
                    float(obj.rel_y2),
                )
                conf = float(getattr(obj, "confidence", 1.0))
            except (TypeError, ValueError, AttributeError):
                continue
            if bbox[2] <= bbox[0] or bbox[3] <= bbox[1]:
                continue
            if conf >= self.min_confidence:
                high.append((obj, bbox))
            elif conf >= self.low_confidence:
                low.append((obj, bbox))

        frame_objects = [obj for obj, _bbox in high]

        def _obs(bbox: BBox) -> _Observation:
            return _Observation(
                ts=now,
                bbox=bbox,
                feet=_feet(bbox),
                shared_frame=shared_frame,
                frame_objects=frame_objects,
            )

        all_ids = list(self._tracks)
        matches, rest_ids, new_high = self._match(all_ids, high, now)
        updated: list[_Track] = []
        for tid, k in matches:
            self._update_track(self._tracks[tid], _obs(high[k][1]))
            updated.append(self._tracks[tid])

        confirmed_rest = [tid for tid in rest_ids if self._tracks[tid].confirmed]
        low_matches, _unused, _low_left = self._match(confirmed_rest, low, now)
        for tid, k in low_matches:
            self._update_track(self._tracks[tid], _obs(low[k][1]))
            updated.append(self._tracks[tid])
        matched_ids = {t.track_id for t in updated}

        for tid in rest_ids:
            if tid in matched_ids:
                continue
            track = self._tracks[tid]
            track.missed += 1
            if not track.confirmed or now - track.last_seen > TRACK_LOST_TTL_SEC:
                del self._tracks[tid]

        for k in new_high:
            self._new_track(high[k][0], _obs(high[k][1]))

        crossings: list[tuple[_Track, _Crossing]] = []
        for track in updated:
            crossing = self._evaluate_crossing(track)
            if crossing and self._direction_allowed(crossing.direction):
                crossings.append((track, crossing))

        return self._emit(crossings)

    def _emit(
        self, crossings: list[tuple[_Track, _Crossing]]
    ) -> list[TripwireCrossEvent]:
        events: list[TripwireCrossEvent] = []
        captures: list[PendingCrossingCapture] = []
        for track, crossing in crossings:
            direction, exact = crossing.direction, crossing.observation
            event = TripwireCrossEvent(
                direction=direction,
                label=track.label,
                timestamp=crossing.crossed_at,
                track_id=track.track_id,
            )
            events.append(event)
            self.last_cross = event
            kinds, recording_kinds = self._apply_counters(direction)
            captures.append(
                PendingCrossingCapture(
                    kinds=kinds,
                    events=[event],
                    objects=list(exact.frame_objects),
                    shared_frame=exact.shared_frame,
                    timestamp=crossing.crossed_at,
                    trigger_recording=bool(recording_kinds),
                    recording_kinds=recording_kinds,
                    direction=direction,
                    line=self.line,
                    crosser_bbox=exact.bbox,
                    line_mode=self.line_mode,
                )
            )

        for capture in captures:
            capture.co_crossers = [
                (other.crosser_bbox, other.direction or "")
                for other in captures
                if other is not capture
                and other.shared_frame is capture.shared_frame
                and other.crosser_bbox is not None
            ]

        if captures:
            self.pending_crossings.extend(captures)
            overflow = len(self.pending_crossings) - MAX_PENDING_CROSSINGS
            if overflow > 0:
                LOGGER.warning(
                    "Tripwire crossing queue overflow; dropping %d oldest", overflow
                )
                del self.pending_crossings[:overflow]
        return events

    def _apply_counters(self, direction: str) -> tuple[list[str], list[str]]:
        """Count one crossing; return (snapshot kinds, recording kinds)."""
        kinds: list[str] = []
        recording_kinds: list[str] = []
        if self.trespass_enabled:
            kinds.append("trespass")
            if self.trespass_trigger_recording:
                recording_kinds.append("trespass")
        if self.people_counter_enabled:
            if direction == "in":
                self.people.in_count += 1
            else:
                self.people.out_count += 1
            kinds.append("people_counter")
            if self.people_counter_trigger_recording:
                recording_kinds.append("people_counter")
        return kinds, recording_kinds

    def consume_pending_crossings(self) -> list[PendingCrossingCapture]:
        """Return and clear queued crossing captures (detector thread only)."""
        crossings = self.pending_crossings
        self.pending_crossings = []
        return crossings


def build_tripwire_tracker(camera_cfg: dict[str, Any]) -> TripwireTracker | None:
    """Build a TripwireTracker from a YOLO camera config ``tripwire`` block.

    Expected shape written by recording_config::

        tripwire:
          line: [{x: 0.2, y: 0.5}, {x: 0.8, y: 0.5}]
          label: person
          direction: both
          line_mode: segment        # or "extended"
          jitter_sensitivity: 50    # 1-100
          trespass: {enabled: true, trigger_event_recording: true}
          people_counter: {enabled: true, trigger_event_recording: true}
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
        line_mode=normalize_line_mode(trip.get(CONFIG_TRIPWIRE_LINE_MODE)),
        jitter_sensitivity=normalize_jitter_sensitivity(
            trip.get(
                CONFIG_TRIPWIRE_JITTER_SENSITIVITY,
                DEFAULT_TRIPWIRE_JITTER_SENSITIVITY,
            )
        ),
        trespass_enabled=trespass_enabled,
        people_counter_enabled=people_enabled,
        trespass_trigger_recording=bool(
            trespass_cfg.get(CONFIG_TRIGGER_EVENT_RECORDING, True)
        ),
        people_counter_trigger_recording=bool(
            people_cfg.get(CONFIG_TRIGGER_EVENT_RECORDING, True)
        ),
    )
