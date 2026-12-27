"""Tests for keeping the PC awake and for noticing that it slept."""

from __future__ import annotations

import subprocess as sp
import sys
import time
from unittest.mock import MagicMock

import pytest

from tns.helpers import power
from tns.helpers.power import KeepAwake, Sleep, SleepWatch

LID_CLOSED, LID_OPEN = 506, 507


@pytest.mark.parametrize(
    ("events", "expected"),
    [
        ([], None),
        ([(LID_CLOSED, 100), (LID_OPEN, 700)], Sleep(100, 700)),
        # Too short to matter
        ([(LID_CLOSED, 100), (LID_OPEN, 110)], None),
        # One sleep with a short break, told as one
        (
            [(LID_CLOSED, 100), (LID_OPEN, 200), (LID_CLOSED, 201), (LID_OPEN, 700)],
            Sleep(100, 700),
        ),
        # Woke up just now, that is not written down yet
        ([(42, 100)], Sleep(100, 900)),
        # TNS ran on for some seconds, and an earlier sleep was over by then
        (
            [(LID_CLOSED, 5), (LID_OPEN, 40), (LID_CLOSED, 46), (LID_OPEN, 700)],
            Sleep(46, 700),
        ),
        # The end of a sleep that somebody knows about already
        ([(107, 60), (LID_CLOSED, 300), (LID_OPEN, 400)], Sleep(300, 400)),
    ],
)
def test_sleep_in_events(
    events: list[tuple[int, float]], expected: Sleep | None
) -> None:
    """Windows writes down when it falls asleep and when it wakes up."""
    assert power._sleep_in(events, 50, 900) == expected


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_reads_the_real_events() -> None:
    """Whatever this PC did in the last days, the query itself has to work."""
    end = time.time()
    events = power._windows_events(end - 7 * 24 * 3600, end)
    assert all(end - 8 * 24 * 3600 < at < end + 60 for _number, at in events)
    assert [at for _, at in events] == sorted(at for _, at in events)


def test_nobody_knows(monkeypatch: pytest.MonkeyPatch) -> None:
    """A broken event log is no reason to fail."""
    monkeypatch.setattr(power.sys, "platform", "win32")
    for error in (OSError(), sp.TimeoutExpired("x", 1), ValueError()):
        monkeypatch.setattr(power, "_windows_events", MagicMock(side_effect=error))
        assert power.sleep_between(0, 600) is None


def test_sleep_watch(monkeypatch: pytest.MonkeyPatch) -> None:
    """The events tell it exactly, the clocks tell it roughly."""
    clock, asleep = [1000.0], [50.0]
    events: list[Sleep | None] = [None]
    monkeypatch.setattr(power.time, "time", lambda: clock[0])
    monkeypatch.setattr(power, "_asleep_seconds", lambda: asleep[0])
    monkeypatch.setattr(power, "sleep_between", lambda _start, _end: events[0])
    watch = SleepWatch()
    clock[0] += 3
    assert watch.look() is None
    # TNS was just busy
    clock[0] += 300
    assert watch.look() is None
    clock[0] += 600
    asleep[0] += 590
    assert watch.look() == Sleep(1303, 1903)
    assert watch.look() is None
    clock[0] += 600
    events[0] = Sleep(1910, 2400)
    assert watch.look() == Sleep(1910, 2400)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_windows_accepts_the_request() -> None:
    """Asking, letting go and asking again, on the real system."""
    kernel32 = MagicMock(wraps=power.ctypes.WinDLL("kernel32"))
    keep = KeepAwake()
    for wanted in (True, True, False, True, False):
        keep.hold(wanted)
        assert keep.held is wanted
    assert keep._request is not None
    assert kernel32.PowerSetRequest(keep._request, 1)
    assert kernel32.PowerClearRequest(keep._request, 1)
    kernel32.CloseHandle(keep._request)


def test_linux_lets_go(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nothing is left behind, and a missing program changes nothing."""
    monkeypatch.setattr(power.sys, "platform", "linux")
    started = MagicMock()
    monkeypatch.setattr(power.sp, "Popen", started)
    keep = KeepAwake()
    keep.hold(True)
    assert started.call_args.args[0][0] == "systemd-inhibit"
    keep.hold(False)
    started.return_value.kill.assert_called_once()
    started.side_effect = FileNotFoundError
    keep.hold(True)
