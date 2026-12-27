"""Judge whether the video TNS saves is complete, and why it is not.

Pure logic: no I/O, no threads, and the clock is passed in. The camera domain feeds it
(``tns.domains.camera.stream_health``).

A camera can look connected and still lose half of its frames on a slow network. So the
saved frame rate is compared with the rate at which the camera really sends. Counting
saved frames alone can not tell that: many cameras lower their frame rate at night, a
connection that is too slow can lose frames just as evenly, and recordings that are
converted are filled up with copies of the last frame. The clock of the camera can. It
is part of every frame, however late the frame arrives.
"""

from __future__ import annotations

import itertools
import math
import statistics
from collections import deque
from dataclasses import dataclass, replace
from enum import Enum
from typing import TYPE_CHECKING, NamedTuple

from tns.helpers.network_path import PathState

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from tns.helpers.network_path import Path

# Seconds of recording that one judgement is based on.
WINDOW_SECONDS = 60.0
# Saved share of the expected frames below which video counts as being lost, and the
# share that is needed after that to call the recording complete again.
POOR_RATIO = 0.8
COMPLETE_RATIO = 0.9
# How long the loss must last before it is reported, and how long the recording must
# be fine again before the report is withdrawn.
POOR_AFTER_SECONDS = 60.0
RECOVERED_AFTER_SECONDS = 180.0
# A piece is normally finished every few seconds; long keyframe intervals stretch it.
SILENT_AFTER_SECONDS = 45.0
# A camera that sends more frames than usual must do so for this long to change what is
# usual. Frames that a slow connection held up arrive on top of the others until then.
HIGHER_RATE_AFTER_SECONDS = 600.0
# Pieces closer together than this are continuous.
GAP_TOLERANCE_SECONDS = 1.0
# An even frame rate varies less than this between pieces.
STEADY_VARIATION = 0.1
STEADY_MIN_PIECES = 5
# A piece shorter than this says little about the frame rate.
MIN_RATE_PIECE_SECONDS = 1.0

# A measurement answers a suspicion. It is repeated this often while that lasts.
REPEAT_MEASUREMENT_SECONDS = 600.0
RETRY_MEASUREMENT_SECONDS = 60.0
# When the stream can not be measured, a lower but even rate is believed to be the
# choice of the camera. One failure is not enough, go2rtc may just be restarting.
MAX_FAILED_MEASUREMENTS = 3
# Recordings whose frames can not be counted are sampled instead.
SAMPLE_SECONDS = 60.0
SAMPLE_VALID_SECONDS = 300.0
SAMPLES = 3
# Frames that waited in a buffer when a measurement began say nothing about the speed.
BUFFERED_SECONDS = 0.5
MIN_MEASURED_FRAMES = 4
MIN_PACED_FRAMES = 20
MAX_PLAUSIBLE_FPS = 250.0
PACED_MAX_SIZE_INFLUENCE = 0.5
# The camera clock jumps when a step is this much longer than usual.
JUMP_RATIO = 1.5
# Some cameras leave out every fifth frame, for example, to send 20 of 25 per second.
# Lost frames do not follow such a rhythm. It may take this many steps to repeat, and
# this share of the longer steps has to follow it.
MAX_RHYTHM_STEPS = 25
MIN_RHYTHM_REPEATS = 10
RHYTHM_SHARE = 0.7
SAME_STEP_RATIO = 0.1
# Frames that need this much longer to arrive than to be sent are held up on the way.
SLOW_ARRIVAL_RATIO = 1.25
# Share of a longer step that must be spent waiting to call it a pause of the camera.
WAITED_SHARE = 0.5
# When almost nothing gets through, the rest looks like a very slow camera. Cameras do
# slow down in the dark, but not below this share of their usual rate.
MIN_BELIEVABLE_SHARE = 0.2
# A camera clock that advances less than this per second of ours is wrong, or late.
CLOCK_IN_STEP = 0.9
# While buffers on the way fill up, a slow connection looks like a wrong camera clock.
# That ends after a minute or two, so this many looks in a row must agree.
WRONG_CLOCK_MEASUREMENTS = 4

# CPU load at which a busy PC explains lost video better than the network does.
CPU_OVERLOAD_PERCENT = 90.0
# Share of the cameras on one path that must lose video before the path is suspected.
PATH_SHARE = 0.5


class Quality(str, Enum):
    """Quality of the recording of one camera."""

    UNKNOWN = "unknown"
    OK = "ok"
    POOR = "poor"


class Cause(str, Enum):
    """Most likely reason why video is being lost."""

    CAMERA = "camera"
    CAMERA_OR_NETWORK = "camera_or_network"
    HOST = "host"
    HOST_OR_NETWORK = "host_or_network"
    NETWORK = "network"
    WIFI_INTERRUPTED = "wifi_interrupted"
    # Several places are affected, but the network of this PC is fine
    BEHIND_ROUTER = "behind_router"
    CPU = "cpu"
    SAVING = "saving"


class Packet(NamedTuple):
    """One frame of a stream that is being measured."""

    arrived_at: float
    camera_clock: float
    size: int


@dataclass(frozen=True)
class Measurement:
    """What a short look at a stream showed.

    ``camera_fps`` is what the camera sends, None if too little arrived to tell, and
    ``arrival_fps`` is what gets here. ``paced_fps`` is set when the camera seems to
    send that much and to have a wrong clock.
    """

    camera_fps: float | None
    arrival_fps: float
    paced_fps: float | None = None


def _rhythm_rate(steps: Sequence[float], longest_regular: float) -> float | None:
    """Return the frame rate of a camera that leaves out frames in a fixed rhythm.

    Then most of the longer steps have another one the same number of frames later. A
    frame that really got lost only disturbs that around it.
    """
    for length in range(2, min(MAX_RHYTHM_STEPS, len(steps) // 3) + 1):
        either = 0
        repeated: list[float] = []
        for index in range(len(steps) - length):
            step, later = steps[index], steps[index + length]
            if max(step, later) <= longest_regular:
                continue
            either += 1
            if min(step, later) > longest_regular and (
                abs(step - later) <= SAME_STEP_RATIO * step
            ):
                repeated.append(sum(steps[index : index + length]))
        if len(repeated) >= max(MIN_RHYTHM_REPEATS, RHYTHM_SHARE * either):
            return length / statistics.median(repeated)
    return None


def _lost_frame_rate(packets: Sequence[Packet]) -> float | None:
    """Return the frame rate of a camera whose frames get lost, None if none are.

    ``packets`` are in the order of the camera clock. That clock jumps ahead when frames
    are missing, and there are two explanations. The camera made a pause: then the next
    frame took that much longer to arrive, and all others came as quickly as they were
    sent. Or the connection is too slow: then every frame takes too long, no matter how
    far the clock moved, and the missing ones were thrown away for that.
    A camera can also leave out frames in a fixed rhythm, which is its own frame rate.
    """
    pairs = list(itertools.pairwise(packets))
    steps = [later.camera_clock - earlier.camera_clock for earlier, later in pairs]
    gaps = [later.arrived_at - earlier.arrived_at for earlier, later in pairs]
    # Even with heavy loss some frames follow each other directly
    longest_regular = JUMP_RATIO * sorted(steps)[len(steps) // 5]
    if max(steps) <= longest_regular:
        return None
    if rhythm := _rhythm_rate(steps, longest_regular):
        return rhythm

    regular = [step for step in steps if step <= longest_regular]
    arrived_in = sum(
        gap for step, gap in zip(steps, gaps, strict=True) if step <= longest_regular
    )
    # 1 means that a longer step also took longer to arrive, 0 that it did not matter
    waited = statistics.linear_regression(steps, gaps).slope
    if arrived_in <= sum(regular) * SLOW_ARRIVAL_RATIO and waited > WAITED_SHARE:
        return None
    return 1 / statistics.median(regular)


def _is_paced_by_camera(packets: Sequence[Packet]) -> bool:
    """Return if frames arrive the way a camera sends them, at even intervals.

    On a full connection a large frame takes longer than a small one, and after an
    interruption many arrive at once.
    """
    gaps = [
        later.arrived_at - earlier.arrived_at
        for earlier, later in itertools.pairwise(packets)
    ]
    if len(gaps) < MIN_PACED_FRAMES:
        return False
    mean_gap = statistics.fmean(gaps)
    if mean_gap <= 0 or statistics.median(gaps) < mean_gap / 2:
        return False

    sizes = [packet.size for packet in packets[1:]]
    spread = statistics.pstdev(sizes)
    if not spread:
        return False
    slope, intercept = statistics.linear_regression(sizes, gaps)
    noise = statistics.pstdev(
        gap - intercept - slope * size for gap, size in zip(gaps, sizes, strict=True)
    )
    uncertainty = noise / (spread * math.sqrt(len(gaps)))
    # 1 means that the time per frame is all down to its size, 0 that size is irrelevant
    influence = (slope + 2 * uncertainty) * statistics.fmean(sizes) / mean_gap
    return influence < PACED_MAX_SIZE_INFLUENCE


def measure_rates(
    packets: Sequence[Packet], listened_until: float
) -> Measurement | None:
    """Work out the frame rates from the frames that arrived until a point in time."""
    if not packets:
        return None
    start = packets[0].arrived_at + BUFFERED_SECONDS
    if listened_until <= start:
        return None
    live = [packet for packet in packets if packet.arrived_at > start]
    arrival_fps = len(live) / (listened_until - start)

    by_clock = sorted(
        {packet.camera_clock: packet for packet in reversed(live)}.values(),
        key=lambda packet: packet.camera_clock,
    )
    if len(by_clock) <= MIN_MEASURED_FRAMES:
        return Measurement(None, arrival_fps)
    if camera_fps := _lost_frame_rate(by_clock):
        return Measurement(camera_fps, arrival_fps)

    clock_seconds = by_clock[-1].camera_clock - by_clock[0].camera_clock
    camera_fps = (len(by_clock) - 1) / clock_seconds
    if camera_fps > MAX_PLAUSIBLE_FPS:
        return Measurement(None, arrival_fps)
    # A clock that is slower than ours is wrong, or the delay is growing. A buffer that
    # fills up looks the same for a while, so whoever knows more has to decide.
    seconds = live[-1].arrived_at - live[0].arrived_at
    paced = clock_seconds < CLOCK_IN_STEP * seconds and _is_paced_by_camera(live)
    return Measurement(camera_fps, arrival_fps, arrival_fps if paced else None)


@dataclass(frozen=True)
class _Piece:
    start: float
    duration: float
    frames: int | None
    saved_at: float

    @property
    def end(self) -> float:
        return self.start + self.duration


@dataclass(frozen=True)
class QualitySnapshot:
    """Latest judgement of one camera."""

    quality: Quality = Quality.UNKNOWN
    saved_fps: float | None = None
    expected_fps: float | None = None
    since: float | None = None
    # The video arrives, but nothing is saved
    saving_fails: bool = False


@dataclass(frozen=True)
class CameraQuality:
    """What the diagnosis needs to know about one camera."""

    identifier: str
    host: str | None
    quality: Quality
    saving_fails: bool = False


@dataclass(frozen=True)
class Diagnosis:
    """Cameras that lose video and the most likely reason."""

    cause: Cause
    cameras: tuple[str, ...]
    hosts: tuple[str, ...]
    # Those of the cameras whose video arrives but is not saved
    not_saved: tuple[str, ...] = ()


class CameraQualityTracker:
    """Follow the recorded pieces of one camera and judge if video is missing."""

    def __init__(self, started_at: float) -> None:
        self._started_at = started_at
        self._pieces: deque[_Piece] = deque()
        self._reconnects: deque[float] = deque()
        self._samples: deque[tuple[float, Measurement]] = deque(maxlen=SAMPLES)
        self._answered_at: float | None = None
        self._wrong_clock_measurements = 0
        self._failed_measurements = 0
        self._usual_fps: float | None = None
        self._best_steady_fps = 0.0
        self._suspicious_since: float | None = None
        self._higher_since: float | None = None
        self._bad_since: float | None = None
        self._good_since: float | None = None
        self._snapshot = QualitySnapshot()
        self.measured_at: float | None = None

    def add_piece(
        self, start: float, duration: float, frames: int | None, now: float
    ) -> None:
        """Add a saved piece.

        ``frames`` is None when the frames could not be counted, or when the number
        says nothing because the recording is converted.
        """
        if duration <= 0:
            return
        self._pieces.append(_Piece(start, duration, frames, now))
        newest_end = self._pieces[-1].end
        while (
            len(self._pieces) > 1 and self._pieces[0].end < newest_end - WINDOW_SECONDS
        ):
            self._pieces.popleft()

    def add_reconnect(self, now: float) -> None:
        """Note that the connection to the camera was lost and made again."""
        self._reconnects.append(now)
        self._wrong_clock_measurements = 0

    def add_measurement(self, measurement: Measurement | None, now: float) -> None:
        """Add the answer to ``wants_measurement``, None when measuring failed."""
        self.measured_at = now
        if measurement is None:
            self._failed_measurements += 1
            return
        self._failed_measurements = 0
        self._answered_at = now
        self._samples.append((now, measurement))
        camera_fps = measurement.camera_fps
        if camera_fps is None or (
            self._usual_fps is not None
            and camera_fps < self._usual_fps * MIN_BELIEVABLE_SHARE
        ):
            return
        self._usual_fps = camera_fps
        # The clock is not wrong if the camera has already managed more than that
        paced = measurement.paced_fps
        if paced is None or self._best_steady_fps * POOR_RATIO >= paced:
            self._wrong_clock_measurements = 0
            return
        self._wrong_clock_measurements += 1
        if not self._may_have_wrong_clock:
            self._usual_fps = paced

    def wants_measurement(self, now: float) -> bool:
        """Return if the stream itself should be looked at to judge the recording."""
        repeat = REPEAT_MEASUREMENT_SECONDS
        if self.is_silent(now):
            since = self._last_saved_at
        elif self._pieces and not self._is_counted:
            since = self._started_at
            repeat = SAMPLE_SECONDS
        elif self._suspicious_since is not None:
            since = self._suspicious_since
            if self._may_have_wrong_clock:
                repeat = RETRY_MEASUREMENT_SECONDS
            elif self._failed_measurements:
                repeat = min(
                    repeat, RETRY_MEASUREMENT_SECONDS * self._failed_measurements
                )
        else:
            return False
        return (
            self.measured_at is None
            or self.measured_at < since
            or now - self.measured_at >= repeat
        )

    @property
    def _may_have_wrong_clock(self) -> bool:
        return 0 < self._wrong_clock_measurements < WRONG_CLOCK_MEASUREMENTS

    @property
    def _last_saved_at(self) -> float:
        return self._pieces[-1].saved_at if self._pieces else self._started_at

    @property
    def _is_counted(self) -> bool:
        return all(piece.frames is not None for piece in self._pieces)

    def is_silent(self, now: float) -> bool:
        """Return if nothing has been saved for longer than a piece can take."""
        return now - self._last_saved_at > SILENT_AFTER_SECONDS

    def _span(self) -> tuple[float, float]:
        """Return the seconds the pieces cover and the seconds missing in between."""
        covered = sum(piece.duration for piece in self._pieces)
        missing = sum(
            gap
            for earlier, later in itertools.pairwise(self._pieces)
            if (gap := later.start - earlier.end) > GAP_TOLERANCE_SECONDS
        )
        return covered, missing

    def _saved_rate(self, covered: float, missing: float, now: float) -> float | None:
        """Return how many frames per second of the camera reach the recording."""
        if not self._pieces:
            return None
        if self._is_counted:
            frames = sum(piece.frames or 0 for piece in self._pieces)
            return frames / (covered + missing)
        arrival = [
            sample.arrival_fps
            for measured_at, sample in self._samples
            if now - measured_at <= SAMPLE_VALID_SECONDS
        ]
        if not arrival:
            return None
        return statistics.fmean(arrival) * covered / (covered + missing)

    def _is_steady(self, missing: float, now: float) -> bool:
        if missing > 0 or any(
            now - reconnect < WINDOW_SECONDS for reconnect in self._reconnects
        ):
            return False
        rates = [
            piece.frames / piece.duration
            for piece in self._pieces
            if piece.frames and piece.duration >= MIN_RATE_PIECE_SECONDS
        ]
        if len(rates) < STEADY_MIN_PIECES:
            return False
        mean = statistics.fmean(rates)
        return mean > 0 and statistics.pstdev(rates) / mean < STEADY_VARIATION

    def _is_losing_video(
        self,
        saved: float | None,
        seconds: float,
        steady: bool,
        share: float,
        now: float,
    ) -> bool | None:
        """Return if video is being lost, or None when that can not be told yet.

        ``share`` is how much of the video must be saved to be satisfied.
        """
        if saved is None or seconds < WINDOW_SECONDS / 2:
            return None
        usual = self._usual_fps
        if steady:
            self._best_steady_fps = max(self._best_steady_fps, saved)
        if usual is not None and saved >= usual * share:
            self._suspicious_since = None
            if not steady or saved <= usual:
                self._higher_since = None
            elif self._higher_since is None:
                self._higher_since = now
            elif now - self._higher_since >= HIGHER_RATE_AFTER_SECONDS:
                self._usual_fps = saved
            return False
        self._higher_since = None

        # Fewer frames than usual. Measuring the stream tells whose choice that is and
        # corrects what is usual.
        if self._suspicious_since is None:
            self._suspicious_since = now
            self._failed_measurements = 0
            self._wrong_clock_measurements = 0
        if self._may_have_wrong_clock:
            return None
        if (
            self._answered_at is not None
            and self._answered_at >= self._suspicious_since
        ) or not steady:
            return None if usual is None else True
        if self._failed_measurements >= MAX_FAILED_MEASUREMENTS:
            self._suspicious_since = None
            self._usual_fps = saved
            return False
        return None

    def evaluate(
        self, announced_fps: float | None, now: float, *, strict: bool = False
    ) -> QualitySnapshot:
        """Judge the recording. ``announced_fps`` is the rate the camera claims.

        ``strict`` counts smaller losses too. It is meant for a connection that is known
        to be at its limit.
        """
        while self._reconnects and now - self._reconnects[0] >= WINDOW_SECONDS:
            self._reconnects.popleft()
        if self._usual_fps is None:
            self._usual_fps = announced_fps

        saving_fails = False
        if self.is_silent(now):
            saved: float | None = 0.0
            losing: bool | None = True
            # A few frames can arrive on a slow connection without making up a piece
            enough = (self._usual_fps or 0.0) * POOR_RATIO
            saving_fails = any(
                measured_at >= self._last_saved_at
                and sample.arrival_fps > 0
                and sample.arrival_fps >= enough
                for measured_at, sample in self._samples
            )
        else:
            covered, missing = self._span()
            saved = self._saved_rate(covered, missing, now)
            strict = strict or self._snapshot.quality is Quality.POOR
            losing = self._is_losing_video(
                saved,
                covered + missing,
                self._is_steady(missing, now),
                COMPLETE_RATIO if strict else POOR_RATIO,
                now,
            )

        quality, since = self._decide(losing, now)
        self._snapshot = QualitySnapshot(
            quality, saved, self._usual_fps, since, saving_fails
        )
        return self._snapshot

    def _decide(self, losing: bool | None, now: float) -> tuple[Quality, float | None]:
        """Follow the judgement only once it has lasted for a while."""
        quality = before = self._snapshot.quality
        if losing is None:
            self._bad_since = None
            self._good_since = None
        elif losing:
            self._good_since = None
            if self._bad_since is None:
                self._bad_since = now
            if now - self._bad_since >= POOR_AFTER_SECONDS:
                quality = Quality.POOR
        else:
            self._bad_since = None
            if self._good_since is None:
                self._good_since = now
            if (
                before is not Quality.POOR
                or now - self._good_since >= RECOVERED_AFTER_SECONDS
            ):
                quality = Quality.OK
        return quality, now if quality is not before else self._snapshot.since

    def snapshot(self) -> QualitySnapshot:
        """Return the latest judgement."""
        return self._snapshot

    @property
    def reconnects(self) -> bool:
        """Return if the connection to the camera broke during the last minute."""
        return bool(self._reconnects)

    def evidence(self, identifier: str, host: str | None, now: float) -> CameraQuality:
        """Return what this camera tells about the reason for lost video.

        Cameras are not judged at the same moment. One only proves that its connection
        is fine after that has been true for a while.
        """
        latest = self._snapshot
        quality = latest.quality
        if quality is Quality.OK and (
            self._good_since is None
            or now - max(self._good_since, latest.since or 0.0) < POOR_AFTER_SECONDS
        ):
            quality = Quality.UNKNOWN
        return CameraQuality(identifier, host, quality, latest.saving_fails)


def diagnose(
    cameras: Iterable[CameraQuality], cpu_percent: float | None = None
) -> Diagnosis | None:
    """Return the most likely reason for the lost video, or None if all is well.

    Cameras are grouped by the host TNS connects to. All channels of a recorder share
    one host and a directly connected camera has its own, so both need no special
    handling. When the evidence fits two explanations, both are named.
    """
    judged = [camera for camera in cameras if camera.quality is not Quality.UNKNOWN]
    poor = [camera for camera in judged if camera.quality is Quality.POOR]
    if not poor:
        return None

    hosts: dict[str, list[CameraQuality]] = {}
    for camera in judged:
        hosts.setdefault(camera.host or camera.identifier, []).append(camera)
    poor_hosts = {
        host: members
        for host, members in hosts.items()
        if sum(member.quality is Quality.POOR for member in members)
        >= max(1, len(members) * PATH_SHARE)
    }
    healthy_hosts = [
        host
        for host, members in hosts.items()
        if all(member.quality is Quality.OK for member in members)
    ]

    not_saved = tuple(sorted(cam.identifier for cam in poor if cam.saving_fails))

    def result(cause: Cause, names: Iterable[str]) -> Diagnosis:
        return Diagnosis(
            cause,
            tuple(sorted(camera.identifier for camera in poor)),
            tuple(sorted(names)),
            not_saved,
        )

    if len(not_saved) >= len(poor) * PATH_SHARE:
        return result(Cause.SAVING, ())
    if cpu_percent is not None and cpu_percent >= CPU_OVERLOAD_PERCENT:
        return result(Cause.CPU, ())
    if len(poor_hosts) > 1 and len(poor_hosts) >= len(hosts) * PATH_SHARE:
        return result(Cause.NETWORK, poor_hosts)
    if len(poor_hosts) == 1:
        host, members = next(iter(poor_hosts.items()))
        shared = len(members) > 1
        if healthy_hosts:
            return result(Cause.HOST if shared else Cause.CAMERA, (host,))
        return result(
            Cause.HOST_OR_NETWORK if shared else Cause.CAMERA_OR_NETWORK, (host,)
        )
    return result(Cause.CAMERA, {camera.host or camera.identifier for camera in poor})


# For these the network of this PC is one of several explanations
UNSURE_OF_NETWORK = frozenset(
    {Cause.CAMERA_OR_NETWORK, Cause.HOST_OR_NETWORK, Cause.NETWORK}
)
_NOT_THIS_PC = {
    Cause.CAMERA_OR_NETWORK: Cause.CAMERA,
    Cause.HOST_OR_NETWORK: Cause.HOST,
    Cause.NETWORK: Cause.BEHIND_ROUTER,
}


def with_path(diagnosis: Diagnosis | None, path: Path | None) -> Diagnosis | None:
    """Name the reason more precisely once the network of this PC was looked at."""
    if diagnosis is None or path is None or diagnosis.cause not in UNSURE_OF_NETWORK:
        return diagnosis
    if path.state is PathState.FINE:
        return replace(diagnosis, cause=_NOT_THIS_PC[diagnosis.cause])
    if path.state is PathState.INTERRUPTED and path.is_wifi:
        return replace(diagnosis, cause=Cause.WIFI_INTERRUPTED)
    if path.state in (PathState.SLOW, PathState.INTERRUPTED):
        return replace(diagnosis, cause=Cause.NETWORK)
    return diagnosis
