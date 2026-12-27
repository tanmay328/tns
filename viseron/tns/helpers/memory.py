"""Keep Python's memory clean-ups short.

No thread can run while Python looks for objects that nobody uses any more. A full
clean-up looks at every object, and most of them belong to loaded modules and stay
forever. Windows moves memory that is not used for a while out of the working set, so
the first look at it can take a second or more.
"""

from __future__ import annotations

import gc
import time

SLOW_CLEAN_UP_SECONDS = 0.1
# Objects that are left out but not used any more stay in memory until this many
# further times, or until a camera is unloaded
MAX_TIMES_LEFT_OUT = 10
_FULL_CLEAN_UP = 2


class CleanUpTimer:
    """Measure how long Python cleans up its memory. No thread can run meanwhile."""

    def __init__(self) -> None:
        self._seconds = 0.0
        self._started: float | None = None

    @property
    def seconds(self) -> float:
        """Return the time so far.

        A thread that waited can run before Python reports the end of a clean-up.
        """
        started = self._started
        running = 0.0 if started is None else time.perf_counter() - started
        return self._seconds + running

    def __call__(self, phase: str, info: dict[str, int]) -> None:
        """Take the time. Python calls this before and after."""
        if phase == "start":
            self._started = time.perf_counter()
        elif self._started is not None:
            took = time.perf_counter() - self._started
            self._seconds += took
            self._started = None
            self.finished(took, info)

    def finished(self, seconds: float, info: dict[str, int]) -> None:
        """Handle the end of a clean-up."""


class _LeaveOutLongLived(CleanUpTimer):
    """Leave out what survived a slow clean-up from the next ones."""

    def __init__(self) -> None:
        super().__init__()
        self._times = 0

    def finished(self, seconds: float, info: dict[str, int]) -> None:
        if info.get("generation") != _FULL_CLEAN_UP or seconds < SLOW_CLEAN_UP_SECONDS:
            return
        self._times += 1
        if self._times > MAX_TIMES_LEFT_OUT:
            self._times = 0
            gc.unfreeze()
        else:
            gc.freeze()


_LEAVE_OUT_LONG_LIVED = _LeaveOutLongLived()


def keep_clean_ups_short() -> None:
    """Leave out everything that is in memory now, and later what turns out to stay."""
    gc.collect()
    gc.freeze()
    if _LEAVE_OUT_LONG_LIVED not in gc.callbacks:
        gc.callbacks.append(_LEAVE_OUT_LONG_LIVED)


def look_at_everything_again() -> None:
    """Let the next full clean-up find what is not used any more."""
    gc.unfreeze()
