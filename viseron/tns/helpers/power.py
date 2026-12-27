"""Keep the PC awake while cameras record, and find out when it slept anyway.

No program can stop the sleep that a closed lid or the power button starts.
"""

from __future__ import annotations

import ctypes
import datetime
import logging
import re
import subprocess as sp
import sys
import time
from typing import Final, NamedTuple

LOGGER = logging.getLogger(__name__)

SLEPT_SECONDS: Final = 30.0
# TNS can still run for a moment after the event was written
_EVENT_BEFORE_SECONDS: Final = 60.0
_REASON: Final = "TNS is recording cameras"
_TIMEOUT_SECONDS: Final = 10
# Sleep and standby, each as the numbers of its first and its last event
_FALLS_ASLEEP: Final = frozenset({42, 506})
_WAKES_UP: Final = frozenset({107, 507})
_EVENT_RE = re.compile(
    r"<EventID[^>]*>(\d+)</EventID>.*?SystemTime=['\"](\d+-\d+-\d+T\d+:\d+:\d+)",
    re.DOTALL,
)


class Sleep(NamedTuple):
    """When the PC slept, in seconds since the epoch."""

    start: float
    end: float


class _ReasonContext(ctypes.Structure):
    """REASON_CONTEXT of Windows, with room for its larger variant."""

    _fields_ = (
        ("version", ctypes.c_ulong),
        ("flags", ctypes.c_ulong),
        ("reason", ctypes.c_wchar_p),
        ("unused", ctypes.c_void_p * 3),
    )


class KeepAwake:
    """Ask the system not to go to sleep by itself."""

    def __init__(self) -> None:
        self._held = False
        self._request: ctypes.c_void_p | None = None
        self._inhibitor: sp.Popen[bytes] | None = None

    @property
    def held(self) -> bool:
        """Return if the system was asked to stay awake."""
        return self._held

    def hold(self, wanted: bool) -> None:
        """Ask for it, or let the system sleep again."""
        if wanted == self._held:
            return
        self._held = wanted
        try:
            if sys.platform == "win32":
                self._hold_windows(wanted)
            elif sys.platform == "linux":
                self._hold_linux(wanted)
        except (OSError, AttributeError) as error:
            LOGGER.debug("Could not change if the PC stays awake: %s", error)

    def _hold_windows(self, wanted: bool) -> None:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
        if self._request is None:
            simple_string = 1
            context = _ReasonContext(0, simple_string, _REASON)
            kernel32.PowerCreateRequest.restype = ctypes.c_void_p
            handle = kernel32.PowerCreateRequest(ctypes.byref(context))
            if handle in (None, ctypes.c_void_p(-1).value):
                raise OSError("Windows refused the request")
            self._request = ctypes.c_void_p(handle)
        change = kernel32.PowerSetRequest if wanted else kernel32.PowerClearRequest
        system_required, execution_required = 1, 3
        # The second one is for PCs with modern standby
        for kind in (system_required, execution_required):
            if not change(self._request, kind) and kind == system_required:
                raise OSError("Windows refused to stay awake")

    def _hold_linux(self, wanted: bool) -> None:
        if self._inhibitor is not None:
            self._inhibitor.kill()
            self._inhibitor.communicate()
            self._inhibitor = None
        if wanted:
            # cat ends with TNS, however that ends, because its input is closed then
            self._inhibitor = sp.Popen(
                ["systemd-inhibit", "--what=idle:sleep", "--who=TNS"]
                + [f"--why={_REASON}", "--mode=block", "cat"],
                stdin=sp.PIPE,
                stdout=sp.DEVNULL,
                stderr=sp.DEVNULL,
            )


def _asleep_seconds() -> float:
    """Return how long the PC has slept since it was started."""
    if sys.platform == "win32":
        total, awake = ctypes.c_ulonglong(), ctypes.c_ulonglong()
        realtime = ctypes.WinDLL("api-ms-win-core-realtime-l1-1-1")
        realtime.QueryInterruptTime(ctypes.byref(total))
        ctypes.WinDLL("kernel32").QueryUnbiasedInterruptTime(ctypes.byref(awake))
        # Windows counts in steps of 100 nanoseconds
        return (total.value - awake.value) / 10_000_000
    if sys.platform == "linux":
        return time.clock_gettime(time.CLOCK_BOOTTIME) - time.monotonic()
    return 0.0


def _windows_events(start: float, end: float) -> list[tuple[int, float]]:
    """Return when Windows fell asleep and woke up, oldest first."""

    def text(at: float) -> str:
        moment = datetime.datetime.fromtimestamp(at, tz=datetime.timezone.utc)
        return moment.strftime("%Y-%m-%dT%H:%M:%S.000Z")

    numbers = " or ".join(
        f"EventID={number}" for number in sorted(_FALLS_ASLEEP | _WAKES_UP)
    )
    query = (
        "*[System[Provider[@Name='Microsoft-Windows-Kernel-Power'] and "
        f"({numbers}) and TimeCreated[@SystemTime>='{text(start)}' "
        f"and @SystemTime<='{text(end + 1)}']]]"
    )
    result = sp.run(
        ["wevtutil", "qe", "System", f"/q:{query}", "/rd:false", "/f:xml"],
        capture_output=True,
        check=True,
        text=True,
        errors="replace",
        timeout=_TIMEOUT_SECONDS,
        creationflags=getattr(sp, "CREATE_NO_WINDOW", 0),
    )
    return [
        (
            int(number),
            datetime.datetime.fromisoformat(f"{moment}+00:00").timestamp(),
        )
        for number, moment in _EVENT_RE.findall(result.stdout)
    ]


def _sleep_in(
    events: list[tuple[int, float]], start: float, end: float
) -> Sleep | None:
    """Return the sleep between two moments. It is one even with short breaks."""
    asleep_at: float | None = None
    first: float | None = None
    last = start
    seconds = 0.0
    for number, at in [*events, (min(_WAKES_UP), end)]:
        if number in _FALLS_ASLEEP:
            asleep_at = at if asleep_at is None else asleep_at
        elif asleep_at is not None and at <= start:
            asleep_at = None
        elif asleep_at is not None:
            first = asleep_at if first is None else first
            seconds += at - asleep_at
            last, asleep_at = at, None
    if first is None or seconds < SLEPT_SECONDS:
        return None
    return Sleep(first, last)


def sleep_between(start: float, end: float) -> Sleep | None:
    """Return if and when Windows slept, None if it did not or if nobody knows."""
    if sys.platform != "win32" or end - start < SLEPT_SECONDS:
        return None
    try:
        return _sleep_in(
            _windows_events(start - _EVENT_BEFORE_SECONDS, end), start, end
        )
    except (OSError, ValueError, sp.SubprocessError) as error:
        LOGGER.debug("Could not read when the PC slept: %s", error)
        return None


class SleepWatch:
    """Notice that the PC slept since the last look."""

    def __init__(self) -> None:
        self._looked_at = time.time()
        self._asleep = self._count()

    @staticmethod
    def _count() -> float:
        try:
            return _asleep_seconds()
        except (OSError, AttributeError):
            return 0.0

    def look(self) -> Sleep | None:
        """Return the sleep since the last look, if there was one."""
        before, self._looked_at = self._looked_at, time.time()
        counted, self._asleep = self._asleep, self._count()
        if self._looked_at - before < SLEPT_SECONDS:
            return None
        found = sleep_between(before, self._looked_at)
        if found is None and self._asleep - counted >= SLEPT_SECONDS:
            return Sleep(before, self._looked_at)
        return found
