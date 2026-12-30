"""Watchdog for long-running Popen instances."""

from __future__ import annotations

import contextlib
import logging
import subprocess as sp
import threading
from typing import TYPE_CHECKING

from tns.const import TNS_SIGNAL_SHUTDOWN
from tns.helpers import utcnow
from tns.helpers.power import run_at_full_speed
from tns.watchdog import WatchDog

if TYPE_CHECKING:
    from collections.abc import Callable

    from apscheduler.schedulers.background import BackgroundScheduler

    _Base = sp.Popen[bytes]
else:
    _Base = object

LOGGER = logging.getLogger(__name__)

# Seconds between tries to restart a process that asked for a quick restart. The last
# value repeats, so a camera that stays away is not flooded with connections.
QUICK_RESTART_DELAYS = (1, 2, 4, 8, 16, 30)
# A process that ran this long worked, so its next restart is quick again.
QUICK_RESTART_RESET_SECONDS = 60
# How long a process may take to end by itself before it is terminated.
QUIT_TIMEOUT_SECONDS = 3


class RestartablePopen(_Base):
    """A restartable subprocess.

    Like subprocess.Popen, but registers itself in a watchdog which monitors the
    process.
    """

    def __init__(
        self,
        *args,
        name: str | None = None,
        grace_period: int = 20,
        register: bool = True,
        stage: str | None = TNS_SIGNAL_SHUTDOWN,
        start_new_session: bool = True,
        quick_restart: bool = False,
        on_restart: Callable[[float], None] | None = None,
        **kwargs,
    ) -> None:
        self._args = args
        self._name = name
        self._grace_period = grace_period
        self._kwargs = kwargs
        self._kwargs["start_new_session"] = start_new_session
        self._subprocess: sp.Popen | None = None
        self._started = False
        self._quick_restart = quick_restart
        self._on_restart = on_restart
        self._ran_for = 0.0
        self._quick_restarts = 0
        self._restart_at: float | None = None
        self._terminated = False
        self._restart_lock = threading.RLock()
        self.start()
        if register:
            SubprocessWatchDog.register(self)
        setattr(self, "__stage__", stage)

    def __getattr__(self, attr):
        """Forward all undefined attribute calls to sp.Popen."""
        if attr in self.__class__.__dict__:
            return getattr(self, attr)
        return getattr(self._subprocess, attr)

    def __repr__(self) -> str:
        """Return string representation of the subprocess."""
        return (
            f"<RestartablePopen name={self._name} "
            f"pid={self._subprocess.pid if self._subprocess else None}>"
        )

    @property
    def name(self) -> str | None:
        """Return subprocess name."""
        return self._name

    @property
    def grace_period(self) -> int:
        """Return subprocess grace period."""
        return self._grace_period

    @property
    def subprocess(self) -> sp.Popen | None:
        """Return subprocess."""
        return self._subprocess

    @property
    def started(self) -> bool:
        """Return if subprocess has started."""
        return self._started

    @property
    def start_time(self) -> float:
        """Return subprocess start time."""
        return self._start_time

    @property
    def quick_restart(self) -> bool:
        """Return if the subprocess is restarted within seconds."""
        return self._quick_restart

    def quick_restart_due(self, now: float) -> bool:
        """Return if the ended subprocess should be started again now.

        The first call after the end plans the restart, with a growing delay when the
        subprocess keeps ending soon after it was started.
        """
        if self._restart_at is None:
            if now - self._start_time >= QUICK_RESTART_RESET_SECONDS:
                self._quick_restarts = 0
            delay = QUICK_RESTART_DELAYS[
                min(self._quick_restarts, len(QUICK_RESTART_DELAYS) - 1)
            ]
            self._ran_for = now - self._start_time
            self._restart_at = now + delay
            self._quick_restarts += 1
            return False
        return now >= self._restart_at

    def tell_restarted(self) -> None:
        """Tell the owner that the subprocess ended, and for how long it had worked.

        The watchdog looks after all cameras, so the owner must not take any time.
        """
        if self._on_restart is not None:
            self._on_restart(self._ran_for)

    def retry_later(self) -> None:
        """Plan another try after a restart that failed."""
        self._restart_at = None
        self._started = not self._terminated

    def start(self) -> None:
        """Start the subprocess."""
        self._subprocess = sp.Popen(
            *self._args,
            **self._kwargs,
        )
        run_at_full_speed(self._subprocess.pid)
        self._start_time = utcnow().timestamp()
        self._restart_at = None
        self._started = True

    def restart(self) -> None:
        """Restart the subprocess, unless it was terminated in the meantime."""
        with self._restart_lock:
            if self._terminated:
                return
            self._started = False
            if self._subprocess:
                self._subprocess.terminate()
                try:
                    self._subprocess.communicate(timeout=5)
                except sp.TimeoutExpired:
                    LOGGER.debug("Subprocess did not terminate, killing instead.")
                    self._subprocess.kill()
                    self._subprocess.communicate()
            self.start()

    def restart_with(self, command: list[str], quit_input: bytes) -> None:
        """Run another command from now on.

        ``quit_input`` makes the subprocess end by itself. Unlike being terminated, that
        lets it finish what it is writing.
        """
        with self._restart_lock:
            if self._terminated:
                return
            # Keeps the watchdog from restarting it when it ends
            self._started = False
            self._args = (command, *self._args[1:])
            if self._subprocess:
                with contextlib.suppress(OSError, ValueError, sp.TimeoutExpired):
                    self._subprocess.communicate(quit_input, QUIT_TIMEOUT_SECONDS)
            try:
                self.restart()
            except OSError as error:
                LOGGER.error(f"Process {self.name} could not be started: {error}")
                self.retry_later()

    def terminate(self) -> None:
        """Terminate the subprocess."""
        SubprocessWatchDog.unregister(self)
        # Waits for a restart in progress, which would leave a second copy running
        with self._restart_lock:
            self._terminated = True
            self._started = False
            if self._subprocess:
                self._subprocess.terminate()


class SubprocessWatchDog(WatchDog):
    """A watchdog for long running processes."""

    registered_items: list[RestartablePopen] = []
    started: bool = False

    def __init__(self, background_scheduler: BackgroundScheduler) -> None:
        super().__init__()
        background_scheduler.add_job(
            self.watchdog,
            "interval",
            id="subprocess_watchdog",
            name="subprocess_watchdog",
            seconds=15,
            max_instances=1,
            coalesce=True,
            replace_existing=True,
        )
        background_scheduler.add_job(
            self.quick_watchdog,
            "interval",
            id="subprocess_quick_watchdog",
            name="subprocess_quick_watchdog",
            seconds=1,
            max_instances=1,
            coalesce=True,
            replace_existing=True,
        )
        # Clear registered items on creation, useful when start watchdogs in child procs
        SubprocessWatchDog.registered_items = []
        SubprocessWatchDog.started = True

    def watchdog(self) -> None:
        """Check for stopped processes and restart them."""
        for registered_process in list(self.registered_items):
            if registered_process.quick_restart or not registered_process.started:
                continue
            if (
                registered_process.subprocess
                and registered_process.subprocess.poll() is None
            ):
                continue
            now = utcnow().timestamp()
            if now - registered_process.start_time < registered_process.grace_period:
                continue

            LOGGER.error(f"Process {registered_process.name} has exited, restarting")
            registered_process.restart()

    def quick_watchdog(self) -> None:
        """Restart stopped processes that asked for a quick restart."""
        for process in list(self.registered_items):
            if (
                not process.quick_restart
                or not process.started
                or (process.subprocess and process.subprocess.poll() is None)
                or not process.quick_restart_due(utcnow().timestamp())
            ):
                continue
            LOGGER.error(f"Process {process.name} has exited, restarting")
            try:
                process.restart()
            except OSError as error:
                LOGGER.error(f"Process {process.name} could not be started: {error}")
                process.retry_later()
                continue
            process.tell_restarted()
