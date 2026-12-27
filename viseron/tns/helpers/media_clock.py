"""Turn the clock of a recorder into the time of day.

A recorder knows how long its pieces are, but not exactly when the first picture came:
it counts from the moment it opened its first file. When a piece was finished tells how
far off that is. A piece that arrived late says nothing, so only the least delayed ones
count.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass
from typing import Final

# A single piece can seem to be off. Over a slow network it waits for the sound before
# it is finished, and when held up frames arrive in a burst, their clock runs ahead.
AGREEING_PIECES: Final = 3
AGREEING_SECONDS: Final = 15.0
# Correcting less than this would only make the times uneven.
WORTH_CORRECTING_SECONDS: Final = 0.5

# With the times of the camera, late video looks as if the clock was wrong. It takes
# much longer to be sure, but the small steady error of every clock can be followed.
CAMERA_AGREEING_SECONDS: Final = 60.0
CAMERA_FOLLOW_RATE: Final = 0.0005

# The clock of a camera is useless if it differs by more than this from that of the PC
_BAD_RATE: Final = 0.05
_RATE_SECONDS: Final = 60.0
_BAD_IN_A_ROW: Final = 3


@dataclass(frozen=True)
class _Sample:
    """When a piece was finished, and how far off that says the clock is."""

    finished: float
    error: float


def _forget_before(samples: deque[_Sample], now: float, seconds: float) -> None:
    """Keep only what is needed to look back so many seconds."""
    while len(samples) > AGREEING_PIECES and now - samples[1].finished >= seconds:
        samples.popleft()


def _agree(samples: deque[_Sample], now: float, seconds: float) -> bool:
    """Return if there are enough pieces to judge so many seconds."""
    return (
        len(samples) >= AGREEING_PIECES and now - samples[0].finished >= seconds
    )


class MediaClock:
    """The clock of one recorder. All times are in seconds since 1970."""

    def __init__(self, *, camera_times: bool = False) -> None:
        self.camera_times = camera_times
        self.error = 0.0
        self._recent: deque[_Sample] = deque()
        self._previous_length = 0.0
        self._rate_from: _Sample | None = None
        self._bad_rates = 0

    @property
    def is_unusable(self) -> bool:
        """Return if the camera counts its pictures at a wrong speed."""
        return self._bad_rates >= _BAD_IN_A_ROW

    def start_of(
        self,
        noted: float,
        length: float,
        finished: float | None,
        *,
        waited: float = math.inf,
    ) -> float:
        """Return when a piece started.

        ``noted`` is the start by the recorder, and ``finished`` when it closed the
        piece, None if nobody knows. ``waited`` is the longest time that the recorder
        can have waited for its first picture.
        """
        if finished is not None:
            is_first = not self._recent and self._previous_length == 0.0
            sample = _Sample(finished, finished - length - noted)
            self._recent.append(sample)
            if is_first:
                self.error = min(sample.error, waited)
            else:
                self._correct(sample)
                if self.camera_times:
                    self._follow(length)
                    self._check_rate(sample)
        self._previous_length = length
        return noted + self.error

    def _correct(self, sample: _Sample) -> None:
        """Correct the error if the last pieces agree that it is wrong."""
        if self.camera_times and sample.error < self.error:
            # Nothing arrives before it happened, so the clock was late until now
            self._put_back(sample.error)
        now = sample.finished
        late_seconds = (
            CAMERA_AGREEING_SECONDS if self.camera_times else AGREEING_SECONDS
        )
        _forget_before(self._recent, now, late_seconds)
        lowest = min(item.error for item in self._recent)
        if (
            _agree(self._recent, now, late_seconds)
            and lowest - self.error > WORTH_CORRECTING_SECONDS
        ):
            self.error = lowest
            return
        last = deque(self._recent)
        _forget_before(last, now, AGREEING_SECONDS)
        highest = max(item.error for item in last)
        if (
            _agree(last, now, AGREEING_SECONDS)
            and self.error - highest > WORTH_CORRECTING_SECONDS
        ):
            self._put_back(highest)

    def _put_back(self, error: float) -> None:
        """Put the clock back, but keep a piece behind the one before it."""
        self.error = max(error, self.error - self._previous_length / 2)

    def _follow(self, length: float) -> None:
        """Follow the least delayed piece so slowly that nobody sees it."""
        most = CAMERA_FOLLOW_RATE * length
        lowest = min(item.error for item in self._recent)
        self.error += min(max(lowest - self.error, -most), most)

    def _check_rate(self, sample: _Sample) -> None:
        """Compare how fast the camera counts with the clock of the PC."""
        lowest = min(self._recent, key=lambda item: item.error)
        if self._rate_from is None:
            if sample.finished - self._recent[0].finished >= AGREEING_SECONDS:
                self._rate_from = _Sample(sample.finished, lowest.error)
            return
        passed = sample.finished - self._rate_from.finished
        if passed < _RATE_SECONDS:
            return
        is_bad = abs(lowest.error - self._rate_from.error) / passed > _BAD_RATE
        self._bad_rates = self._bad_rates + 1 if is_bad else 0
        self._rate_from = _Sample(sample.finished, lowest.error)
