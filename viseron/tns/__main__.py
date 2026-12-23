"""Start TNS."""

from __future__ import annotations

import logging
import multiprocessing as mp
import os
import signal
import subprocess
import sys
import threading

from tns import TNS, setup_tns
from tns.const import RESTART_EXIT_CODE
from tns.helpers import kill_zombie_processes
from tns.helpers.logs import enable_logging
from tns.helpers.named_timer import NamedTimer
from tns.helpers.platform import attach_windows_job_object, force_exit_process
from tns.reload import reload_config

LOGGER = logging.getLogger("tns.main")
SUPERVISED_CHILD_ENV = "TNS_SUPERVISED_CHILD"


def _reload_config_safe(vis: TNS) -> None:
    """Reload config, logging (instead of raising) on unexpected errors.

    Runs on a daemon thread spawned from a signal handler, so there is no
    caller able to observe or report an exception.
    """
    try:
        reload_config(vis)
    except Exception:  # pylint: disable=broad-except
        LOGGER.exception("Unhandled error during SIGHUP-triggered config reload")


def main() -> int:
    """Start TNS."""
    tns: TNS | None = None
    shutdown_thread: threading.Thread | None = None
    reload_thread: threading.Thread | None = None

    def signal_term(*_) -> None:
        """Start tns.shutdown() on a daemon thread to not block the MainThread."""
        nonlocal shutdown_thread
        if tns and shutdown_thread is None:
            shutdown_thread = threading.Thread(
                target=tns.shutdown, name="tns_shutdown", daemon=True
            )
            shutdown_thread.start()

    def signal_hup(*_) -> None:
        """Start a config reload on a daemon thread to not block the MainThread."""
        nonlocal reload_thread
        if tns is None:
            return
        if reload_thread is not None and reload_thread.is_alive():
            LOGGER.warning("Config reload already in progress, ignoring SIGHUP")
            return
        reload_thread = threading.Thread(
            target=_reload_config_safe,
            args=(tns,),
            name="tns_reload",
            daemon=True,
        )
        reload_thread.start()

    # Listen to signals
    signal.signal(signal.SIGTERM, signal_term)
    signal.signal(signal.SIGINT, signal_term)
    if hasattr(signal, "SIGHUP"):
        signal.signal(signal.SIGHUP, signal_hup)

    attach_windows_job_object()
    kill_zombie_processes()
    tns = TNS()
    enable_logging()
    setup_tns(tns)

    # Keep the process alive until a shutdown signal is received. A SIGHUP
    # only triggers a config reload and must not end this loop.
    while shutdown_thread is None and not tns.shutdown_event.is_set():
        tns.shutdown_event.wait(timeout=1.0)

    # Wait for the shutdown thread to finish if it was started by the signal
    if shutdown_thread is not None:
        shutdown_thread.join()

    def shutdown_failed() -> None:
        LOGGER.debug("Shutdown failed. Exiting forcefully.")
        LOGGER.debug(f"Active threads: {threading.enumerate()}")
        LOGGER.debug(f"Active processes: {mp.active_children()}")
        force_exit_process(exit_code=tns.exit_code if tns else 1)

    LOGGER.debug(f"Active threads: {threading.enumerate()}")
    shutdown_timer = NamedTimer(2, shutdown_failed, name="ShutdownTimer")
    shutdown_timer.daemon = True
    shutdown_timer.start()

    if tns:
        return tns.exit_code
    return 0


def _supervise() -> int:
    """Relaunch TNS in-process-group when it exits with RESTART_EXIT_CODE.

    Native installs have no Docker/s6/systemd supervisor, so a UI-triggered
    restart (exit code 100) would otherwise end the process and leave the UI
    stuck on "restarting" until someone starts TNS manually. Set
    TNS_NO_SUPERVISOR=1 when an external supervisor handles restarts.
    """
    env = {**os.environ, SUPERVISED_CHILD_ENV: "1"}
    while True:
        proc = subprocess.Popen(  # noqa: S603
            [sys.executable, "-m", "tns", *sys.argv[1:]], env=env
        )
        while True:
            try:
                code = proc.wait()
                break
            except KeyboardInterrupt:
                # Ctrl+C is delivered to the child too; let it shut down cleanly.
                continue
        if code != RESTART_EXIT_CODE:
            return code
        LOGGER.info("Restart requested, relaunching TNS")


def init() -> int:
    """Initialize."""
    if __name__ == "__main__":
        if sys.argv[1:2] == ["reset-admin"]:
            from tns.components.webserver import (  # noqa: PLC0415
                reset_admin,
            )

            return reset_admin.run(sys.argv[2:])
        if not os.environ.get(SUPERVISED_CHILD_ENV) and not os.environ.get(
            "TNS_NO_SUPERVISOR"
        ):
            return _supervise()
        return main()
    return 1


if __name__ == "__main__":
    sys.exit(init())
