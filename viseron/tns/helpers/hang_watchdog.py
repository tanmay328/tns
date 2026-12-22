"""Event-loop stall watchdog that writes all-thread stack dumps to disk.

A frozen server (every thread parked on one lock) logs nothing and answers
nothing, so the only useful evidence is a stack dump taken while it is stuck.
The watchdog pings the asyncio loop from its own thread; when a ping goes
unanswered for the stall budget it writes ``faulthandler`` output for every
thread to ``<config>/hang_dumps``. It never logs before the dump is on disk,
because the logging lock may be the one that is stuck.
"""

from __future__ import annotations

import asyncio
import datetime
import faulthandler
import logging
import os
import threading
import time

LOGGER = logging.getLogger(__name__)

ENV_HANG_WATCHDOG_SEC = "TNS_HANG_WATCHDOG_SEC"
DEFAULT_HANG_WATCHDOG_SEC = 15.0
HANG_DUMP_DIR_NAME = "hang_dumps"
MAX_HANG_DUMPS = 5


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
        dumps = sorted(
            name
            for name in os.listdir(dump_dir)
            if name.startswith("hang-") and name.endswith(".txt")
        )
    except OSError:
        return
    for name in dumps[: max(0, len(dumps) - keep)]:
        try:
            os.remove(os.path.join(dump_dir, name))
        except OSError:
            pass


def write_hang_dump(
    dump_dir: str, stalled_for: float, keep: int = MAX_HANG_DUMPS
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
            else max(0.5, min(5.0, stall_seconds / 3))
        )
        self._keep = keep
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_pong = time.monotonic()
        self._ping_pending = False
        self._dumped_this_stall = False
        self.dump_paths: list[str] = []

    def start(self) -> bool:
        """Start the watchdog thread; return False when disabled or running."""
        if self._stall_seconds <= 0 or self._thread is not None:
            return False
        self._last_pong = time.monotonic()
        self._thread = threading.Thread(
            target=self._run, name="tns_hang_watchdog", daemon=True
        )
        self._thread.start()
        return True

    def stop(self) -> None:
        """Stop the watchdog thread."""
        self._stop.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=self._poll_seconds + 1)

    def _pong(self) -> None:
        self._last_pong = time.monotonic()
        self._ping_pending = False
        self._dumped_this_stall = False

    def check(self) -> str | None:
        """Ping the loop and dump stacks if it has been unresponsive too long."""
        if self._loop.is_closed():
            self._stop.set()
            return None
        if not self._ping_pending:
            self._ping_pending = True
            try:
                self._loop.call_soon_threadsafe(self._pong)
            except RuntimeError:
                self._stop.set()
                return None
        stalled_for = time.monotonic() - self._last_pong
        if stalled_for < self._stall_seconds or self._dumped_this_stall:
            return None
        self._dumped_this_stall = True
        try:
            path = write_hang_dump(self._dump_dir, stalled_for, self._keep)
        except OSError:
            return None
        self.dump_paths.append(path)
        LOGGER.warning(
            "Event loop unresponsive for %.1fs; thread dump written to %s",
            stalled_for,
            path,
        )
        return path

    def _run(self) -> None:
        while not self._stop.wait(self._poll_seconds):
            self.check()
