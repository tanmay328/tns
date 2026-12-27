"""Follow how far FFmpeg is with a file."""

from __future__ import annotations

import subprocess as sp
import tempfile
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from typing import TYPE_CHECKING, NamedTuple

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Sequence

_OUT_TIME = b"out_time_us="


class _Report(NamedTuple):
    output_path: str
    seconds: float
    callback: Callable[[float], None]


_REPORT: ContextVar[_Report | None] = ContextVar("ffmpeg_progress", default=None)


@contextmanager
def report_progress(
    output_path: str, seconds: float, callback: Callable[[float], None] | None
) -> Iterator[None]:
    """Report the percentage of a file of this length while it is written.

    Only the FFmpeg that writes ``output_path`` counts. The parts it is made of are
    copied before, which is quick. What the callback raises ends FFmpeg.
    """
    if callback is None or seconds <= 0:
        yield
        return
    token = _REPORT.set(_Report(output_path, seconds, callback))
    try:
        yield
    finally:
        _REPORT.reset(token)


def run_ffmpeg(
    command: Sequence[str],
    output_path: str,
    *,
    stdin: bytes | None = None,
    timeout: float,
) -> sp.CompletedProcess[bytes] | None:
    """Run FFmpeg and report its progress. None if nobody asked for this file.

    A long recording can take hours to convert, so ``timeout`` is how long FFmpeg may
    go on without getting any further.
    """
    report = _REPORT.get()
    if report is None or report.output_path != output_path:
        return None
    command = [command[0], "-progress", "pipe:1", "-nostats", *command[1:]]
    with tempfile.TemporaryFile() as errors:
        process = sp.Popen(  # noqa: S603
            command,
            stdin=sp.DEVNULL if stdin is None else sp.PIPE,
            stdout=sp.PIPE,
            stderr=errors,
        )
        stuck = _KillWhenStuck(process, timeout)
        try:
            if stdin is not None and process.stdin is not None:
                try:
                    process.stdin.write(stdin)
                    process.stdin.close()
                except OSError:
                    # FFmpeg ended early. Its exit code and output tell why
                    pass
            for line in process.stdout or ():
                if line.startswith(_OUT_TIME):
                    if _report_time(line[len(_OUT_TIME) :], report):
                        stuck.not_yet()
            process.wait()
        finally:
            stuck.cancel()
            if process.poll() is None:
                process.kill()
                process.wait()
            if process.stdout is not None:
                process.stdout.close()
        if stuck.killed:
            raise sp.TimeoutExpired(command, timeout)
        errors.seek(0)
        return sp.CompletedProcess(command, process.returncode, b"", errors.read())


class _KillWhenStuck:
    """End a process that makes no progress."""

    def __init__(self, process: sp.Popen[bytes], seconds: float) -> None:
        self.killed = False
        self._process = process
        self._seconds = seconds
        self._last_progress = time.monotonic()
        self._over = threading.Event()
        self._thread = threading.Thread(
            target=self._wait, name="ffmpeg_progress", daemon=True
        )
        self._thread.start()

    def not_yet(self) -> None:
        """Start counting again."""
        self._last_progress = time.monotonic()

    def cancel(self) -> None:
        """Stop counting."""
        self._over.set()
        self._thread.join()

    def _wait(self) -> None:
        while (left := self._last_progress + self._seconds - time.monotonic()) > 0:
            if self._over.wait(left):
                return
        self.killed = True
        self._process.kill()


def _report_time(value: bytes, report: _Report) -> bool:
    """Pass a time on and return if it is known."""
    try:
        seconds = int(value) / 1_000_000
    except ValueError:
        # "N/A" until the first frame is written
        return False
    report.callback(max(0.0, min(100.0, 100 * seconds / report.seconds)))
    return True
