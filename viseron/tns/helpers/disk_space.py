"""Tell early when a drive with recordings gets full.

Pure logic without a clock or access to drives.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Final

GB: Final = 1024**3
# A share of the drive, but not hundreds of gigabytes on a large one
RESERVE_SHARE: Final = 0.05
MAX_RESERVE_BYTES: Final = 50 * GB
MIN_RESERVE_BYTES: Final = 2 * GB
FULL_BYTES: Final = GB
FULL_SHARE: Final = 0.01
# Enough again only well above the limit, or the alert would come and go
RECOVERED_FACTOR: Final = 1.1

SAMPLE_EVERY_SECONDS: Final = 60.0
SAMPLES_FOR_SECONDS: Final = 3600.0
# Retention deletes in steps, so a short look says nothing
RATE_AFTER_SECONDS: Final = 1800.0
SOON_HOURS: Final = 6.0


@dataclass(frozen=True)
class DiskState:
    """How full a drive is, and for how long the rest lasts."""

    free: int
    reserve: int
    low: bool
    full: bool
    hours_left: float | None


def reserve_of(total: int, wanted: int | None = None) -> int:
    """Return how much should stay free on a drive of this size."""
    if wanted is not None:
        # More than half of a drive would delete what was just recorded
        return min(wanted, total // 2)
    share = int(total * RESERVE_SHARE)
    return min(max(share, MIN_RESERVE_BYTES), MAX_RESERVE_BYTES, total // 2)


class DiskWatcher:
    """Follow the free space of one drive."""

    def __init__(self) -> None:
        self._samples: deque[tuple[float, int]] = deque()
        self._low = False
        self._full = False

    def forget_rate(self) -> None:
        """Start over, because files were deleted to make space."""
        self._samples.clear()

    def update(
        self, total: int, free: int, now: float, reserve: int | None = None
    ) -> DiskState:
        """Note the free space and judge it."""
        if not self._samples or now - self._samples[-1][0] >= SAMPLE_EVERY_SECONDS:
            self._samples.append((now, free))
        while now - self._samples[0][0] > SAMPLES_FOR_SECONDS:
            self._samples.popleft()
        wanted = reserve_of(total, reserve)
        full_below = min(FULL_BYTES, int(total * FULL_SHARE))
        hours_left = self._hours_left(free, now)
        soon = hours_left is not None and hours_left < SOON_HOURS
        factor = RECOVERED_FACTOR if self._low else 1.0
        self._low = free < wanted * factor or soon
        self._full = free < full_below * (2 if self._full else 1)
        return DiskState(free, wanted, self._low, self._full, hours_left)

    def _hours_left(self, free: int, now: float) -> float | None:
        """Return when the drive is full if it goes on like this."""
        if not self._samples:
            return None
        since, before = self._samples[0]
        if now - since < RATE_AFTER_SECONDS or free >= before:
            return None
        return free / (before - free) * (now - since) / 3600
