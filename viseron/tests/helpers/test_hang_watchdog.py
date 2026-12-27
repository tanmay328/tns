"""Event-loop hang watchdog writes one thread dump per stall."""

from __future__ import annotations

import asyncio
import gc
import logging
import os
import subprocess as sp
import sys
import threading
import time

import pytest

from tns.helpers import hang_watchdog
from tns.helpers.hang_watchdog import (
    DEFAULT_HANG_WATCHDOG_SEC,
    ENV_HANG_WATCHDOG_SEC,
    SHORT_STALL_FILE_NAME,
    HangWatchdog,
    ThreadTimes,
    Usage,
    describe_threads,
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


def test_dump_lists_more_than_100_threads(tmp_path) -> None:
    """The event loop is listed first, however many threads there are."""
    release = threading.Event()
    threads = [
        threading.Thread(target=release.wait, name=f"filler_{index}")
        for index in range(130)
    ]
    for thread in threads:
        thread.start()
    try:
        path = write_hang_dump(str(tmp_path), 1.0, loop_thread=threads[0].ident)
    finally:
        release.set()
        for thread in threads:
            thread.join()
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    assert all(f"filler_{index}" in text for index in range(130))
    assert text.index("EVENT LOOP") < text.index("filler_1")


def test_thread_that_holds_the_log_lock_is_named() -> None:
    """A log handler that is stuck while writing can be told from its victims."""
    entered, release = threading.Event(), threading.Event()

    class StuckHandler(logging.Handler):
        """Handler whose output does not accept anything."""

        def emit(self, record: logging.LogRecord) -> None:
            entered.set()
            release.wait(5)

    logger = logging.getLogger("tests.stuck")
    handler = StuckHandler()
    logger.addHandler(handler)
    thread = threading.Thread(target=logger.error, args=("x",), name="culprit")
    thread.start()
    try:
        assert entered.wait(5)
        text = describe_threads(None, only_suspects=True)
    finally:
        release.set()
        thread.join()
        logger.removeHandler(handler)
    assert "culprit | HOLDS LOG LOCK of StuckHandler" in text
    assert "emit" in text


def test_short_stall_is_recorded(tmp_path, monkeypatch) -> None:
    """A stall far below the dump budget leaves a note on what was running."""
    monkeypatch.setattr(hang_watchdog, "SHORT_STALL_SECONDS", 0.2)
    loop = asyncio.new_event_loop()
    watchdog = HangWatchdog(loop, str(tmp_path), stall_seconds=30, poll_seconds=0.02)

    def slow_step() -> None:
        time.sleep(0.6)

    async def run() -> None:
        await asyncio.sleep(0.2)
        slow_step()
        await asyncio.sleep(0.2)

    watchdog.start()
    try:
        loop.run_until_complete(run())
    finally:
        watchdog.stop()
        loop.close()
    assert watchdog.short_stalls == 1
    assert watchdog.dump_paths == []
    text = (tmp_path / SHORT_STALL_FILE_NAME).read_text(encoding="utf-8")
    assert "paused for 0." in text
    assert "slow_step" in text


@pytest.fixture(scope="module", name="standstills")
def standstills_fixture(tmp_path_factory) -> dict[tuple[str, bool], str]:
    """Reports about standstills, by what the culprit did and if they were long."""
    folder = os.path.dirname(os.path.abspath(__file__))
    running = {}
    for culprit, threads in (("waits", 0), ("counts", 120)):
        for is_long in (False, True):
            reports = tmp_path_factory.mktemp("standstill")
            command = [sys.executable, os.path.join(folder, "standstill.py")]
            command += [hang_watchdog.__file__, str(reports)]
            command += ["0.8" if is_long else "60", culprit, str(threads)]
            running[culprit, is_long] = (reports, sp.Popen(command))
    texts = {}
    for (culprit, is_long), (reports, process) in running.items():
        assert process.wait(60) == 0
        # On a busy PC, there can be another short pause before
        texts[culprit, is_long] = "".join(
            path.read_text(encoding="utf-8")
            for path in reports.glob("hang-*.txt" if is_long else SHORT_STALL_FILE_NAME)
        )
    return texts


@pytest.mark.parametrize("is_long", [False, True])
@pytest.mark.parametrize("culprit", ["waits", "counts"])
def test_standstill_of_the_whole_process(
    standstills, culprit: str, is_long: bool
) -> None:
    """The culprit is recorded although no Python code can run meanwhile."""
    during, _, after = standstills[culprit, is_long].partition("Stacks after it was")
    assert "All of TNS stood still" in during
    assert "free memory" in during
    if culprit == "waits":
        assert "_block_all_python_threads" in during
        assert "was busy" not in during
    else:
        # The native thread stops after 100 threads, and begins with the newest
        assert "_count_without_a_break" not in during
        assert "The older threads are missing here" in during
        assert "The thread the_culprit was busy for" in during
        assert "the_culprit | WAS BUSY" in after
    assert "EVENT LOOP" in after


def test_threads_that_were_busy(monkeypatch) -> None:
    """Only CPU time since the last note counts, also if a number is used again."""
    used = {1: ("old", 100.0), 2: ("steady", 5.0), 3: ("ended", 50.0)}
    monkeypatch.setattr(
        ThreadTimes, "_read", lambda _self: [(i, *used[i]) for i in used]
    )
    times = ThreadTimes()
    times.note()
    used.update({1: ("old", 112.0), 2: ("steady", 5.5), 3: ("new", 9.0)})
    used[4] = ("newer", 7.0)
    # Not that often
    times.note()
    assert times.busy(6) == {1: ("old", 12.0), 3: ("new", 9.0), 4: ("newer", 7.0)}


def test_slow_rounds_leave_no_old_stacks(tmp_path, monkeypatch) -> None:
    """Stacks that belong to no standstill are not mixed up with a later one."""
    monkeypatch.setattr(hang_watchdog, "NATIVE_STACKS_SECONDS", 0.1)
    written = []
    take = hang_watchdog.NativeStacks.take

    def _take(stacks) -> str:
        written.append(take(stacks))
        return written[-1]

    monkeypatch.setattr(hang_watchdog.NativeStacks, "take", _take)
    loop = asyncio.new_event_loop()
    runner = threading.Thread(target=loop.run_forever)
    runner.start()
    watchdog = HangWatchdog(loop, str(tmp_path), stall_seconds=60, poll_seconds=0.4)
    watchdog.start()
    time.sleep(1.5)
    watchdog.stop()
    loop.call_soon_threadsafe(loop.stop)
    runner.join()
    loop.close()
    assert len(written) >= 2
    assert [stacks.count("Timeout (") for stacks in written] == [1] * len(written)
    assert not list(tmp_path.iterdir())


def test_usage_tells_the_reasons_apart(monkeypatch) -> None:
    """Computing, waiting and standby look different."""
    monkeypatch.setattr(hang_watchdog.psutil, "cpu_count", lambda: 4)
    before = Usage(100.0, 10.0, 200.0, 400.0, 1000, 1.0)
    after = Usage(110.0, 19.5, 210.0, 440.0, 1500, 4.5)
    text = after.describe_since(before)
    assert "used 9.5s of CPU time and cleaned up its memory for 3.5s" in text
    assert "25% busy" in text
    assert "Page faults: 500" in text
    assert not after.was_asleep_since(before)
    assert after._replace(at=4000.0).was_asleep_since(before)
    assert "Page faults" not in after._replace(page_faults=None).describe_since(before)


def test_stop_while_it_starts(
    idle_loop, tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another thread can stop it before its own thread runs."""
    watchdog = HangWatchdog(idle_loop, str(tmp_path), 60.0, poll_seconds=0.05)
    start = threading.Thread.start

    def stop_first(thread: threading.Thread) -> None:
        watchdog.stop()
        start(thread)

    monkeypatch.setattr(threading.Thread, "start", stop_first)
    assert watchdog.start()
    monkeypatch.undo()
    watchdog.stop()
    assert watchdog._thread is not None
    assert not watchdog._thread.is_alive()


def test_memory_clean_ups_are_measured(idle_loop, tmp_path) -> None:
    """Python stops all threads for them, longer the more there is in memory."""
    watchdog = HangWatchdog(idle_loop, str(tmp_path), 60.0, poll_seconds=0.05)
    assert watchdog.start()
    try:
        time.sleep(0.2)
        before = Usage.now()
        gc.collect()
        assert Usage.now().clean_ups > before.clean_ups
    finally:
        watchdog.stop()
    stopped = Usage.now()
    gc.collect()
    assert Usage.now().clean_ups == stopped.clean_ups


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
