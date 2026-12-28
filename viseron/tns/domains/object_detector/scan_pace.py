"""Measure how many pictures per second detection really looks at."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Final

# People are lost between two pictures below this, so crossings are missed. Known from
# an hour of a busy door: 98 % were found with 5 and with 3, and 75 % with 2 a second.
MIN_COUNTING_FPS: Final = 5.0
# Just below is a matter of rounding, not of a slow PC
_TOLERANCE: Final = 0.8
# Detection that only looks when something moves pauses for longer than that
_PAUSE_SECONDS: Final = 2.0
_MEASURED_SECONDS: Final = 30.0
_FALLS_BEHIND: Final = 0.5


@dataclass(frozen=True)
class SlowDetection:
    """Detection that looks at fewer pictures than it should."""

    fps: float
    wanted_fps: float
    # A line is watched, so people are counted wrong
    counts: bool


class ScanPace:
    """The pace of one camera over the last 30 seconds in which it was looking."""

    def __init__(self) -> None:
        self._gaps: deque[float] = deque()
        self._total = 0.0
        self._last: float | None = None

    def looked(self, at: float) -> None:
        """Note that a picture of this moment was looked at."""
        last, self._last = self._last, at
        if last is None or not 0.0 < at - last <= _PAUSE_SECONDS:
            return
        self._gaps.append(at - last)
        self._total += at - last
        while self._total - self._gaps[0] >= _MEASURED_SECONDS:
            self._total -= self._gaps.popleft()

    @property
    def fps(self) -> float | None:
        """Pictures per second, or None before there is enough to tell."""
        if self._total < _MEASURED_SECONDS * _TOLERANCE:
            return None
        return len(self._gaps) / self._total

    def judge(self, wanted_fps: float, *, counts: bool) -> SlowDetection | None:
        """Return what is wrong, or None if it is fast enough."""
        fps = self.fps
        if fps is None:
            return None
        too_slow_to_count = counts and fps < MIN_COUNTING_FPS * _TOLERANCE
        if too_slow_to_count or fps < wanted_fps * _FALLS_BEHIND:
            return SlowDetection(round(fps, 1), wanted_fps, counts)
        return None
