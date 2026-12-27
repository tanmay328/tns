"""Event-loop stall watchdog that writes all-thread stack dumps to disk.

A frozen server (every thread parked on one lock) logs nothing and answers
nothing, so the only useful evidence is a stack dump taken while it is stuck.
The watchdog pings the asyncio loop from its own thread; when a ping goes
unanswered for the stall budget it writes the stack of every thread to
``<config>/hang_dumps``, starting with the event loop and the threads that hold a
logging lock. Shorter stalls are appended to ``short-stalls.txt`` there. It never logs
before the evidence is on disk, because the logging lock may be the one that is stuck.

Sometimes nothing in the process can run, not even the watchdog. Stacks taken afterwards
only show threads that have just woken up. ``faulthandler`` therefore writes them from
a native thread as soon as the watchdog stops reporting that it is alive. It stops after
100 threads, so the CPU time of the threads is noted too: the busy one is the culprit.
"""

from __future__ import annotations

import asyncio
import ctypes
import datetime
import faulthandler
import gc
import logging
import os
import re
import sys
import threading
import time
from typing import TYPE_CHECKING, NamedTuple, TextIO

import psutil

from tns.helpers.memory import CleanUpTimer
from tns.helpers.power import sleep_between

if TYPE_CHECKING:
    from collections.abc import Collection, Iterator
    from types import FrameType

LOGGER = logging.getLogger(__name__)

ENV_HANG_WATCHDOG_SEC = "TNS_HANG_WATCHDOG_SEC"
DEFAULT_HANG_WATCHDOG_SEC = 15.0
HANG_DUMP_DIR_NAME = "hang_dumps"
MAX_HANG_DUMPS = 5
SHORT_STALL_FILE_NAME = "short-stalls.txt"
# Live video that is relayed through the event loop visibly stutters from here on.
SHORT_STALL_SECONDS = 1.0
MAX_SHORT_STALL_FILE_BYTES = 512 * 1024
STALL_REPORT_SECONDS = 600.0
# Only a thread that blocks all others takes this long, so their stacks do not change
# while the native thread reads them.
NATIVE_STACKS_SECONDS = 5.0
NATIVE_STACKS_FILE_NAME = "standstill.tmp"
# Reading the CPU time of a few hundred threads takes some milliseconds.
THREAD_TIMES_SECONDS = 10.0
_LOCK_OWNER_RE = re.compile(r"owner=(\d+)")


def hang_watchdog_seconds() -> float:
    """Return the stall budget from the environment; 0 disables the watchdog."""
    raw = os.environ.get(ENV_HANG_WATCHDOG_SEC)
    if raw is None or not raw.strip():
        return DEFAULT_HANG_WATCHDOG_SEC
    try:
        value = float(raw)
    except ValueError:
        LOGGER.warning(
            "Invalid %s=%r; using %.0fs",
            ENV_HANG_WATCHDOG_SEC,
            raw,
            DEFAULT_HANG_WATCHDOG_SEC,
        )
        return DEFAULT_HANG_WATCHDOG_SEC
    return max(0.0, value)


def _prune_dumps(dump_dir: str, keep: int) -> None:
    try:
        with os.scandir(dump_dir) as entries:
            dumps = sorted(
                entry.name
                for entry in entries
                if entry.name.startswith("hang-") and entry.name.endswith(".txt")
            )
    except OSError:
        return
    for name in dumps[: max(0, len(dumps) - keep)]:
        try:
            os.remove(os.path.join(dump_dir, name))
        except OSError:
            pass


def _format_stack(frame: FrameType | None, limit: int = 60) -> str:
    """Format a stack, innermost call first, without reading any source file."""
    lines = []
    while frame is not None and len(lines) < limit:
        code = frame.f_code
        lines.append(
            f'  File "{code.co_filename}", line {frame.f_lineno} in {code.co_name}'
        )
        frame = frame.f_back
    return "\n".join(lines)


def _logging_handlers() -> Iterator[logging.Handler]:
    loggers = [logging.getLogger(), *logging.Logger.manager.loggerDict.values()]
    seen: set[int] = set()
    for logger in loggers:
        for handler in getattr(logger, "handlers", ()):
            if id(handler) not in seen:
                seen.add(id(handler))
                yield handler


def _logging_lock_owners() -> dict[int, str]:
    """Return the threads that hold the lock of a log handler right now."""
    owners: dict[int, str] = {}
    try:
        for handler in _logging_handlers():
            match = _LOCK_OWNER_RE.search(repr(handler.lock))
            if match and int(match[1]):
                owners[int(match[1])] = type(handler).__name__
    except RuntimeError:
        # A logger was created meanwhile
        pass
    return owners


def describe_threads(
    loop_thread: int | None,
    *,
    only_suspects: bool = False,
    busy: Collection[int] = (),
) -> str:
    """Describe what the threads do, with the likely culprits first.

    ``faulthandler`` stops after 100 threads, which can leave out the ones that matter.
    """
    owners = _logging_lock_owners()
    names = {thread.ident: thread.name for thread in threading.enumerate()}
    suspects: list[str] = []
    others: list[str] = []
    for ident, frame in sys._current_frames().items():  # noqa: SLF001
        roles = []
        if ident == loop_thread:
            roles.append("EVENT LOOP")
        if ident in owners:
            roles.append(f"HOLDS LOG LOCK of {owners[ident]}")
        if ident in busy:
            roles.append("WAS BUSY")
        if only_suspects and not roles:
            continue
        title = f"Thread {ident} {names.get(ident, '?')}"
        entry = " | ".join([title, *roles]) + "\n" + _format_stack(frame)
        (suspects if roles else others).append(entry)
    return "\n\n".join([*suspects, *others]) + "\n"


_CLEAN_UPS = CleanUpTimer()


class Usage(NamedTuple):
    """Load of this process and of the PC at one moment."""

    at: float
    process_cpu: float
    busy_cpu: float
    total_cpu: float
    page_faults: int | None
    clean_ups: float = 0.0

    @classmethod
    def now(cls) -> Usage:
        """Read the current figures."""
        cpu = psutil.cpu_times()
        faults = getattr(psutil.Process().memory_info(), "num_page_faults", None)
        idle = cpu.idle + getattr(cpu, "iowait", 0.0)
        total = sum(cpu)
        return cls(
            time.monotonic(),
            time.process_time(),
            total - idle,
            total,
            faults,
            _CLEAN_UPS.seconds,
        )

    def was_asleep_since(self, before: Usage) -> bool:
        """Return if the PC was in standby, when its processors do not count time."""
        counted = (self.total_cpu - before.total_cpu) / (psutil.cpu_count() or 1)
        return counted < (self.at - before.at) / 2

    def describe_since(self, before: Usage) -> str:
        """Describe the time between two moments, to tell possible reasons apart."""
        total = self.total_cpu - before.total_cpu
        busy = 100 * (self.busy_cpu - before.busy_cpu) / total if total > 0 else 0
        text = (
            f"TNS used {self.process_cpu - before.process_cpu:.1f}s of CPU time and "
            f"cleaned up its memory for {self.clean_ups - before.clean_ups:.1f}s. The "
            f"PC was {busy:.0f}% busy and has "
            f"{psutil.virtual_memory().available / 1e6:.0f} MB of free memory."
        )
        if self.page_faults is not None and before.page_faults is not None:
            text += f" Page faults: {self.page_faults - before.page_faults}."
        return text


if sys.platform == "win32":
    _KERNEL32 = ctypes.WinDLL("kernel32")
    _KERNEL32.OpenThread.restype = ctypes.c_void_p


def _cpu_seconds(thread: threading.Thread) -> float | None:
    """Return the CPU time that a thread has used, None if nobody knows."""
    if thread.ident is None or thread.native_id is None:
        return None
    if sys.platform != "win32":
        try:
            return time.clock_gettime(time.pthread_getcpuclockid(thread.ident))
        except OSError:
            return None
    query_limited_information = 0x0800
    handle = ctypes.c_void_p(
        _KERNEL32.OpenThread(query_limited_information, False, thread.native_id)
    )
    if not handle:
        return None
    times = [ctypes.c_ulonglong() for _ in range(4)]
    known = _KERNEL32.GetThreadTimes(handle, *(ctypes.byref(time_) for time_ in times))
    _KERNEL32.CloseHandle(handle)
    _created, _exited, kernel, user = times
    # Windows counts in steps of 100 nanoseconds
    return (kernel.value + user.value) / 10_000_000 if known else None


class ThreadTimes:
    """Find the threads that were busy while nothing else could run."""

    def __init__(self) -> None:
        self._noted: dict[int, float] = {}
        self._noted_at: float | None = None

    def note(self) -> None:
        """Note the CPU time of all threads every now and then."""
        now = time.monotonic()
        if self._noted_at is None or now - self._noted_at >= THREAD_TIMES_SECONDS:
            self._noted = {ident: used for ident, _name, used in self._read()}
            self._noted_at = now

    def busy(self, seconds: float) -> dict[int, tuple[str, float]]:
        """Return the threads that have used at least so much CPU time since then."""
        found = {}
        for ident, name, used in self._read():
            before = self._noted.get(ident, 0.0)
            # The number of a thread that ended is given to a new one
            since = used - before if used >= before else used
            if since >= seconds:
                found[ident] = (name, since)
        return found

    @staticmethod
    def _read() -> Iterator[tuple[int, str, float]]:
        for thread in threading.enumerate():
            used = _cpu_seconds(thread)
            if thread.ident is not None and used is not None:
                yield thread.ident, thread.name, used


class NativeStacks:
    """Write the stacks of all threads when no Python code can run any more."""

    def __init__(self, dump_dir: str) -> None:
        self._path = os.path.join(dump_dir, NATIVE_STACKS_FILE_NAME)
        self._file: TextIO | None = None

    def alive(self) -> None:
        """Report that Python code runs. The stacks are written when this stops."""
        try:
            if self._file is None:
                os.makedirs(os.path.dirname(self._path), exist_ok=True)
                self._file = open(self._path, "w+", encoding="utf-8")  # noqa: SIM115
            faulthandler.dump_traceback_later(NATIVE_STACKS_SECONDS, file=self._file)
        except (OSError, RuntimeError, ValueError):
            pass

    def take(self) -> str:
        """Return the stacks that were written and forget them."""
        if self._file is None:
            return ""
        try:
            if not os.fstat(self._file.fileno()).st_size:
                return ""
            self._file.seek(0)
            stacks = self._file.read()
            self._file.seek(0)
            self._file.truncate()
        except (OSError, ValueError):
            return ""
        if stacks.rstrip().endswith("\n..."):
            stacks += "The older threads are missing here.\n"
        return stacks

    def close(self) -> None:
        """Stop watching."""
        faulthandler.cancel_dump_traceback_later()
        if self._file is not None:
            self._file.close()
            self._file = None
            try:
                os.remove(self._path)
            except OSError:
                pass


def write_hang_dump(
    dump_dir: str,
    stalled_for: float,
    keep: int = MAX_HANG_DUMPS,
    loop_thread: int | None = None,
    evidence: str = "",
    busy: Collection[int] = (),
) -> str:
    """Write every thread's stack to a new file in dump_dir and return its path."""
    os.makedirs(dump_dir, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    path = os.path.join(dump_dir, f"hang-{stamp}.txt")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(
            f"TNS event loop unresponsive for {stalled_for:.1f}s "
            f"at {datetime.datetime.now().isoformat()}\n\n"
        )
        if evidence:
            handle.write(f"{evidence}\n\nStacks after it was over:\n\n")
        handle.flush()
        try:
            handle.write(describe_threads(loop_thread, busy=busy))
        except Exception:  # pylint: disable=broad-except
            handle.flush()
            faulthandler.dump_traceback(file=handle, all_threads=True)
    _prune_dumps(dump_dir, keep)
    return path


class HangWatchdog:
    """Dump all thread stacks once per stall of an asyncio event loop."""

    def __init__(
        self,
        loop: asyncio.AbstractEventLoop,
        dump_dir: str,
        stall_seconds: float,
        *,
        poll_seconds: float | None = None,
        keep: int = MAX_HANG_DUMPS,
    ) -> None:
        self._loop = loop
        self._dump_dir = dump_dir
        self._stall_seconds = stall_seconds
        self._poll_seconds = (
            poll_seconds
            if poll_seconds is not None
            else max(0.05, min(0.5, stall_seconds / 3))
        )
        self._keep = keep
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_pong = time.monotonic()
        self._ping_sent = self._last_pong
        self._ping_pending = False
        self._dumped_this_stall = False
        self._loop_thread: int | None = None
        self._stall_evidence: str | None = None
        self._stalls: list[float] = []
        self._last_report = self._last_pong
        self._reported = False
        self.dump_paths: list[str] = []
        self.short_stalls = 0

    def start(self) -> bool:
        """Start the watchdog thread; return False when disabled or running."""
        if self._stall_seconds <= 0 or self._thread is not None:
            return False
        self._last_pong = time.monotonic()
        thread = threading.Thread(
            target=self._run, name="tns_hang_watchdog", daemon=True
        )
        thread.start()
        # Only now, because another thread may stop it at any moment and wait for it
        self._thread = thread
        return True

    def stop(self) -> None:
        """Stop the watchdog thread."""
        self._stop.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=self._poll_seconds + 1)
        # Reading the stacks while the interpreter shuts down would crash it
        faulthandler.cancel_dump_traceback_later()

    def _pong(self) -> None:
        self._loop_thread = threading.get_ident()
        self._last_pong = time.monotonic()
        delay = self._last_pong - self._ping_sent
        if delay >= SHORT_STALL_SECONDS:
            self._stalls.append(delay)
        self._ping_pending = False
        self._dumped_this_stall = False

    def check(self, now: float | None = None) -> str | None:
        """Ping the loop and dump stacks if it has been unresponsive too long.

        ``now`` is the time that the caller works with. Whatever happens after it
        belongs to the next round.
        """
        if now is None:
            now = time.monotonic()
        if self._loop.is_closed():
            self._stop.set()
            return None
        self._report_short_stalls()
        stalled_for = now - self._last_pong
        if self._ping_pending:
            if (
                self._stall_evidence is None
                and now - self._ping_sent >= SHORT_STALL_SECONDS
            ):
                self._stall_evidence = describe_threads(
                    self._loop_thread, only_suspects=True
                )
        else:
            self._ping_pending = True
            self._ping_sent = now
            try:
                self._loop.call_soon_threadsafe(self._pong)
            except RuntimeError:
                self._stop.set()
                return None
        if stalled_for < self._stall_seconds or self._dumped_this_stall:
            return None
        self._dumped_this_stall = self._reported = True
        try:
            path = write_hang_dump(
                self._dump_dir, stalled_for, self._keep, self._loop_thread
            )
        except OSError:
            return None
        self.dump_paths.append(path)
        LOGGER.warning(
            "Event loop unresponsive for %.1fs; thread dump written to %s",
            stalled_for,
            path,
        )
        return path

    def _report_short_stalls(self) -> None:
        """Save what the event loop was doing in finished stalls and count them."""
        while self._stalls:
            delay = self._stalls.pop(0)
            evidence, self._stall_evidence = self._stall_evidence, None
            self.short_stalls += 1
            self._write_short_stall(delay, evidence or "")
        now = time.monotonic()
        if self.short_stalls and now - self._last_report >= STALL_REPORT_SECONDS:
            self._reported = True
            LOGGER.warning(
                "The web server paused %d times for more than %.0fs in the last "
                "%.0f minutes; details are in %s",
                self.short_stalls,
                SHORT_STALL_SECONDS,
                (now - self._last_report) / 60,
                os.path.join(self._dump_dir, SHORT_STALL_FILE_NAME),
            )
            self.short_stalls = 0
            self._last_report = now
        elif not self.short_stalls:
            self._last_report = max(self._last_report, now - STALL_REPORT_SECONDS)

    def _write_short_stall(self, delay: float, evidence: str) -> None:
        self._reported = True
        path = os.path.join(self._dump_dir, SHORT_STALL_FILE_NAME)
        try:
            os.makedirs(self._dump_dir, exist_ok=True)
            if (
                os.path.isfile(path)
                and os.path.getsize(path) > MAX_SHORT_STALL_FILE_BYTES
            ):
                os.replace(path, f"{path}.1")
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(
                    f"=== {datetime.datetime.now().isoformat()} "
                    f"paused for {delay:.1f}s\n{evidence}\n"
                )
        except OSError:
            pass

    def _record_standstill(
        self, seconds: float, used: str, busy: dict[int, tuple[str, float]], stacks: str
    ) -> None:
        """Save what is known about a time in which not even this thread could run."""
        evidence = (
            "All of TNS stood still, even this recorder. Either one thread blocked all "
            f"others, or TNS got no CPU time.\n{used}\n"
        )
        for name, cpu_seconds in busy.values():
            evidence += f"The thread {name} was busy for {cpu_seconds:.1f}s.\n"
        evidence += f"\n{stacks}"
        if seconds < self._stall_seconds:
            self.short_stalls += 1
            after = describe_threads(self._loop_thread, only_suspects=True, busy=busy)
            self._write_short_stall(
                seconds, f"{evidence}\nStacks after it was over:\n\n{after}"
            )
            return
        self._reported = True
        try:
            path = write_hang_dump(
                self._dump_dir, seconds, self._keep, self._loop_thread, evidence, busy
            )
        except OSError:
            return
        self.dump_paths.append(path)
        LOGGER.warning(
            "All of TNS stood still for %.1fs; details are in %s", seconds, path
        )

    def _run(self) -> None:
        stacks = NativeStacks(self._dump_dir)
        times = ThreadTimes()
        gc.callbacks.append(_CLEAN_UPS)
        try:
            # Opens its file, and a virus scanner can make that slow
            stacks.alive()
            before = Usage.now()
            while True:
                self._reported = False
                times.note()
                stacks.alive()
                if self._stop.wait(self._poll_seconds):
                    return
                after = Usage.now()
                # Also when nothing is wrong, or a later report would contain them
                written = stacks.take()
                late = after.at - before.at - self._poll_seconds
                if late >= SHORT_STALL_SECONDS:
                    # The event loop could not answer either. That is no second problem
                    self._ping_sent = self._last_pong = after.at
                    self._stall_evidence = None
                    self._stalls.clear()
                    end = time.time()
                    if not after.was_asleep_since(before) and not sleep_between(
                        end - late - 1, end
                    ):
                        self._record_standstill(
                            late,
                            after.describe_since(before),
                            times.busy(late / 2),
                            written,
                        )
                self.check(after.at)
                # A standstill can begin at any moment, so no time is left out. Only a
                # report can take long although everything else runs.
                before = Usage.now() if self._reported else after
        finally:
            gc.callbacks.remove(_CLEAN_UPS)
            stacks.close()
