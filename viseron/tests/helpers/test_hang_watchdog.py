"""Event-loop hang watchdog writes one thread dump per stall."""

from __future__ import annotations

import asyncio
import os
import time

import pytest

from tns.helpers.hang_watchdog import (
    DEFAULT_HANG_WATCHDOG_SEC,
    ENV_HANG_WATCHDOG_SEC,
    HangWatchdog,
    hang_watchdog_seconds,
    write_hang_dump,
)


@pytest.fixture
def idle_loop():
    """An event loop that is never run, i.e. permanently unresponsive."""
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


def test_dumps_once_per_stall_and_rearms_after_recovery(idle_loop, tmp_path) -> None:
    """A stalled loop yields exactly one dump until it answers again."""
    watchdog = HangWatchdog(idle_loop, str(tmp_path), stall_seconds=0.5)
    assert watchdog.check() is None
    time.sleep(0.7)
    first = watchdog.check()
    assert first is not None
    assert watchdog.check() is None

    with open(first, encoding="utf-8") as handle:
        text = handle.read()
    assert "event loop unresponsive" in text
    assert "test_hang_watchdog.py" in text

    idle_loop.run_until_complete(asyncio.sleep(0))
    assert watchdog.check() is None
    time.sleep(0.7)
    second = watchdog.check()
    assert second is not None
    assert second != first


def test_responsive_loop_never_dumps(tmp_path) -> None:
    """A loop that keeps answering pings produces no dump."""
    loop = asyncio.new_event_loop()
    try:
        watchdog = HangWatchdog(loop, str(tmp_path), stall_seconds=0.05)
        for _ in range(5):
            watchdog.check()
            loop.run_until_complete(asyncio.sleep(0.02))
        assert watchdog.dump_paths == []
        assert not os.listdir(tmp_path)
    finally:
        loop.close()


def test_disabled_and_closed_loop(idle_loop, tmp_path) -> None:
    """Budget 0 disables the thread; a closed loop stops the watchdog."""
    assert HangWatchdog(idle_loop, str(tmp_path), stall_seconds=0).start() is False
    watchdog = HangWatchdog(idle_loop, str(tmp_path), stall_seconds=0.01)
    idle_loop.close()
    time.sleep(0.02)
    assert watchdog.check() is None
    assert watchdog.dump_paths == []


def test_thread_writes_dump_for_stalled_loop(idle_loop, tmp_path) -> None:
    """The background thread produces the dump without any caller help."""
    watchdog = HangWatchdog(
        idle_loop, str(tmp_path), stall_seconds=0.1, poll_seconds=0.02
    )
    assert watchdog.start() is True
    try:
        deadline = time.monotonic() + 3
        while not watchdog.dump_paths and time.monotonic() < deadline:
            time.sleep(0.02)
    finally:
        watchdog.stop()
    assert len(watchdog.dump_paths) == 1


def test_old_dumps_are_pruned(tmp_path) -> None:
    """Only the newest dumps are kept."""
    for _ in range(4):
        write_hang_dump(str(tmp_path), 1.0, keep=2)
    assert len([n for n in os.listdir(tmp_path) if n.startswith("hang-")]) == 2


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, DEFAULT_HANG_WATCHDOG_SEC),
        ("", DEFAULT_HANG_WATCHDOG_SEC),
        ("30", 30.0),
        ("0", 0.0),
        ("-4", 0.0),
        ("soon", DEFAULT_HANG_WATCHDOG_SEC),
    ],
)
def test_env_budget(monkeypatch: pytest.MonkeyPatch, raw, expected) -> None:
    """The stall budget comes from the environment with safe fallbacks."""
    if raw is None:
        monkeypatch.delenv(ENV_HANG_WATCHDOG_SEC, raising=False)
    else:
        monkeypatch.setenv(ENV_HANG_WATCHDOG_SEC, raw)
    assert hang_watchdog_seconds() == expected
