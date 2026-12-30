"""Tests for restarting long-running subprocesses."""

import itertools
import subprocess as sp
import sys
import threading
from unittest.mock import MagicMock, patch

import pytest

from tns.watchdog import subprocess_watchdog
from tns.watchdog.subprocess_watchdog import RestartablePopen, SubprocessWatchDog


class _FakeProcess:
    """A subprocess that ends when told to."""

    def __init__(self, command, **_kwargs) -> None:
        self.command = command
        self.exit_code = None
        self.pid = 1
        self.terminated = False
        self.listens = True
        self.received = None

    def poll(self):
        """Return the exit code."""
        return self.exit_code

    def terminate(self) -> None:
        """End the process."""
        self.terminated = True
        self.exit_code = 0

    def communicate(self, data=None, timeout=None):
        """End when asked to, unless the process does not listen."""
        self.received = self.received or data
        if data and not self.listens:
            raise sp.TimeoutExpired("x", timeout)
        self.exit_code = 0
        return b"", b""


@pytest.fixture(name="env")
def env_fixture():
    """Return a watchdog with a fake clock, and a list of all started processes."""
    items, started = SubprocessWatchDog.registered_items, SubprocessWatchDog.started
    processes = []
    now = [1000.0]

    def popen(*args, **kwargs):
        process = _FakeProcess(*args, **kwargs)
        processes.append(process)
        return process

    with (
        patch.object(subprocess_watchdog.sp, "Popen", popen),
        patch.object(subprocess_watchdog, "utcnow") as utcnow,
    ):
        utcnow.return_value.timestamp.side_effect = lambda: now[0]
        yield SubprocessWatchDog(MagicMock()), processes, now
    SubprocessWatchDog.registered_items = items
    SubprocessWatchDog.started = started


def _tick(watchdog, now, seconds):
    for _ in range(seconds):
        now[0] += 1
        watchdog.quick_watchdog()


def test_quick_restart_within_seconds(env):
    """A recorder that ran for a while is started again almost at once."""
    watchdog, processes, now = env
    RestartablePopen(["x"], name="cam.segments", quick_restart=True)
    _tick(watchdog, now, 100)
    assert len(processes) == 1
    processes[0].exit_code = 1
    _tick(watchdog, now, 3)
    assert len(processes) == 2
    _tick(watchdog, now, 20)
    assert len(processes) == 2


def test_owner_hears_how_long_it_had_worked(env):
    """Only after it runs again, and not when it could not be started."""
    watchdog, processes, now = env
    heard = []
    process = RestartablePopen(
        ["x"], name="cam.segments", quick_restart=True, on_restart=heard.append
    )
    now[0] += 100
    processes[0].exit_code = 1
    real_start = process.start
    process.start = MagicMock(side_effect=OSError("busy"))
    _tick(watchdog, now, 2)
    assert not heard
    process.start = real_start
    _tick(watchdog, now, 5)
    assert len(heard) == 1
    # Asked for by the owner, so there is nothing to tell
    process.restart_with(["new"], b"q")
    _tick(watchdog, now, 5)
    assert len(heard) == 1


def test_owner_hears_the_time_of_the_last_run(env):
    """A recorder that ends at once did not work at all."""
    watchdog, processes, now = env
    heard = []
    RestartablePopen(
        ["x"], name="cam.segments", quick_restart=True, on_restart=heard.append
    )
    _tick(watchdog, now, 100)
    processes[0].exit_code = 1
    _tick(watchdog, now, 3)
    processes[1].exit_code = 1
    _tick(watchdog, now, 5)
    assert heard[0] == pytest.approx(100, abs=2)
    assert heard[1] < 5


def test_quick_restart_backs_off(env):
    """A camera that stays away is tried ever less often, up to every 30 seconds."""
    watchdog, processes, now = env
    RestartablePopen(["x"], name="cam.segments", quick_restart=True)
    starts = []
    for _ in range(300):
        processes[-1].exit_code = 1
        before = len(processes)
        _tick(watchdog, now, 1)
        if len(processes) > before:
            starts.append(now[0])
    pauses = [later - earlier for earlier, later in itertools.pairwise(starts)]
    assert pauses == sorted(pauses)
    assert 30 <= pauses[-1] <= 32
    # It works again for a while, so the next restart is quick
    _tick(watchdog, now, 100)
    count = len(processes)
    processes[-1].exit_code = 1
    _tick(watchdog, now, 3)
    assert len(processes) == count + 1


def test_other_processes_keep_their_grace_period(env):
    """Only processes that ask for it are restarted quickly."""
    watchdog, processes, now = env
    RestartablePopen(["x"], name="other")
    processes[0].exit_code = 1
    _tick(watchdog, now, 10)
    watchdog.watchdog()
    assert len(processes) == 1
    now[0] += 20
    watchdog.watchdog()
    assert len(processes) == 2


def test_quick_process_is_left_to_the_quick_watchdog(env):
    """Two watchdogs must not both restart the same process."""
    watchdog, processes, now = env
    RestartablePopen(["x"], name="cam.segments", quick_restart=True)
    processes[0].exit_code = 1
    now[0] += 100
    watchdog.watchdog()
    assert len(processes) == 1


def test_terminated_process_is_never_started_again(env):
    """The restart loses against a stop that happens at the same time."""
    _watchdog, processes, _now = env
    process = RestartablePopen(["x"], name="cam.segments", quick_restart=True)
    process.terminate()
    process.restart()
    assert len(processes) == 1
    assert process not in SubprocessWatchDog.registered_items


def test_stop_during_restart_leaves_no_copy(env):
    """A stop that arrives in the middle of a restart ends the new copy too."""
    _watchdog, processes, _now = env
    process = RestartablePopen(["x"], name="cam.segments", quick_restart=True)
    entered, leave = threading.Event(), threading.Event()

    def communicate(timeout=None):
        assert timeout
        entered.set()
        leave.wait(5)
        return b"", b""

    processes[0].communicate = communicate
    restart = threading.Thread(target=process.restart)
    restart.start()
    assert entered.wait(5)
    stop = threading.Thread(target=process.terminate)
    stop.start()
    leave.set()
    restart.join(5)
    stop.join(5)
    assert all(item.exit_code is not None for item in processes)


def test_failed_start_is_tried_again(env):
    """An executable that is missing for a moment does not end the recording."""
    watchdog, processes, now = env
    process = RestartablePopen(["x"], name="cam.segments", quick_restart=True)
    processes[0].exit_code = 1
    real_start = process.start
    process.start = MagicMock(side_effect=[OSError("busy"), None])
    _tick(watchdog, now, 3)
    assert process.start.call_count == 1
    process.start = real_start
    _tick(watchdog, now, 5)
    assert len(processes) == 2


def test_restart_with_another_command(env):
    """The process ends by itself, and the new command is used from then on."""
    watchdog, processes, now = env
    process = RestartablePopen(["old"], name="cam.segments", quick_restart=True)
    process.restart_with(["new"], b"q")
    assert processes[0].received == b"q"
    assert [item.command for item in processes] == [["old"], ["new"]]
    _tick(watchdog, now, 100)
    assert len(processes) == 2
    processes[1].exit_code = 1
    _tick(watchdog, now, 3)
    assert [item.command for item in processes] == [["old"], ["new"], ["new"]]


def test_process_that_does_not_listen_is_terminated(env):
    """There is never more than one copy running."""
    _watchdog, processes, _now = env
    process = RestartablePopen(["old"], name="cam.segments", quick_restart=True)
    processes[0].listens = False
    process.restart_with(["new"], b"q")
    assert processes[0].terminated
    assert processes[0].exit_code is not None
    assert processes[1].command == ["new"]


def test_terminated_process_gets_no_other_command(env):
    """A camera that was removed in the meantime does not record again."""
    _watchdog, processes, _now = env
    process = RestartablePopen(["old"], name="cam.segments", quick_restart=True)
    process.terminate()
    process.restart_with(["new"], b"q")
    assert len(processes) == 1


def test_other_command_that_can_not_start_is_tried_again(env):
    """The recording goes on as soon as the command works."""
    watchdog, processes, now = env
    process = RestartablePopen(["old"], name="cam.segments", quick_restart=True)
    real_start = process.start
    process.start = MagicMock(side_effect=OSError("busy"))
    process.restart_with(["new"], b"q")
    assert len(processes) == 1
    process.start = real_start
    _tick(watchdog, now, 5)
    assert [item.command for item in processes] == [["old"], ["new"]]


def test_real_process():
    """A real process is replaced by exactly one new process."""
    items, started = SubprocessWatchDog.registered_items, SubprocessWatchDog.started
    watchdog = SubprocessWatchDog(MagicMock())
    process = RestartablePopen(
        [sys.executable, "-c", "import time; time.sleep(60)"],
        name="real",
        quick_restart=True,
        stdout=sp.PIPE,
        start_new_session=False,
    )
    try:
        first = process.subprocess
        first.kill()
        first.wait(10)
        with patch.object(subprocess_watchdog, "QUICK_RESTART_DELAYS", (0,)):
            watchdog.quick_watchdog()
            watchdog.quick_watchdog()
        assert process.subprocess is not first
        assert process.poll() is None
    finally:
        process.terminate()
        process.wait(10)
        SubprocessWatchDog.registered_items = items
        SubprocessWatchDog.started = started
