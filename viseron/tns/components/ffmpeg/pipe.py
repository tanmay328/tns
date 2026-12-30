"""Lifecycle management for the FFmpeg subprocesses of a camera."""

from __future__ import annotations

import logging
import os
import re
import subprocess as sp
import threading
import time
from typing import TYPE_CHECKING, Any, BinaryIO

from tns.helpers.logs import LogPipe
from tns.helpers.platform import is_windows
from tns.watchdog.subprocess_watchdog import RestartablePopen

from .const import ORIN_RAWVIDEO_OUTPUT

if TYPE_CHECKING:
    from collections.abc import Callable

# A decoder joining a live stream mid-picture reports slice errors until the
# first keyframe arrives; that is expected on every (re)connect, not a fault.
STARTUP_DECODE_GRACE_SECONDS = 15.0
# FFmpeg ends by itself after this key press, and closes the file it is writing first.
_QUIT_KEY = b"q"
_DECODER_MESSAGE_RE = re.compile(r"^\[(?:h264|hevc|h265) @ ")


def startup_decode_level_func(
    default_level: int | None,
    started_at: float,
    grace_seconds: float = STARTUP_DECODE_GRACE_SECONDS,
    clock=time.monotonic,
):
    """Return a LogPipe level function that quiets startup decoder noise."""

    def _level(line: str) -> tuple[int | None, str]:
        if clock() - started_at < grace_seconds and _DECODER_MESSAGE_RE.match(line):
            return logging.DEBUG, line
        return default_level, line

    return _level


class FFmpegPipe:
    """FFmpeg subprocesses for a camera."""

    def __init__(
        self,
        camera_identifier: str,
        logger: logging.Logger,
        loglevel: int,
        decoder_command: list[str] | None = None,
        segment_command: list[str] | Callable[[], list[str]] | None = None,
        dedicated_rawvideo_fd: bool = False,
        on_recorder_restart: Callable[[float], None] | None = None,
    ) -> None:
        self._camera_identifier = camera_identifier
        self._logger = logger
        self._loglevel = loglevel
        self._decoder_command = decoder_command
        self._segment_command = segment_command
        self._dedicated_rawvideo_fd = dedicated_rawvideo_fd
        self._on_recorder_restart = on_recorder_restart

        self._pipe: RestartablePopen | None = None
        self._decoder_started_at = 0.0
        self._log_pipe: LogPipe | None = None
        self._rawvideo_pipe: BinaryIO | None = None
        self.segment_process: RestartablePopen | None = None
        self._segment_lock = threading.Lock()
        self._close_lock = threading.Lock()

    def _close_log_pipe(self) -> None:
        try:
            if self._log_pipe:
                self._log_pipe.close()
                if self._dedicated_rawvideo_fd:
                    self._log_pipe.join(timeout=1)
                self._log_pipe = None
        except OSError as error:
            self._logger.error("Failed to close log pipe: %s", error)

    def _close_rawvideo_pipe(self) -> None:
        if self._rawvideo_pipe:
            try:
                self._rawvideo_pipe.close()
            except OSError as error:
                self._logger.error("Failed to close rawvideo pipe: %s", error)
            self._rawvideo_pipe = None

    def _start_decoder_with_rawvideo_fd(self) -> None:
        """Create the pipe here; the forkserver payload contains no live FD."""
        if is_windows():
            raise RuntimeError(
                "jetson_orin_r39 rawvideo FD transport is not supported on Windows"
            )
        if (
            not self._decoder_command
            or self._decoder_command[-1] != ORIN_RAWVIDEO_OUTPUT
        ):
            raise RuntimeError(
                "Orin decoder command must end with rawvideo output token"
            )

        read_fd, write_fd = os.pipe()
        process: RestartablePopen | None = None
        try:
            self._rawvideo_pipe = os.fdopen(read_fd, "rb", buffering=0)
            read_fd = -1
            command = [*self._decoder_command[:-1], f"pipe:{write_fd}"]
            self._logger.debug("FFmpeg decoder command: %s", " ".join(command))
            process = RestartablePopen(
                command,
                name=f"tns.camera.{self._camera_identifier}.pipe",
                register=False,
                stdin=sp.DEVNULL,
                stdout=sp.DEVNULL,
                stderr=self._log_pipe,
                pass_fds=(write_fd,),
                start_new_session=False,
            )
            self._pipe = process
        finally:
            # Only FFmpeg keeps a write end after successful spawn, so EOF is visible.
            os.close(write_fd)
            if read_fd >= 0:
                os.close(read_fd)
            if process is None:
                self._close_rawvideo_pipe()

    @staticmethod
    def _windows_popen_kwargs() -> dict[str, Any]:
        """Isolate FFmpeg from console CTRL_C_EVENT on Windows."""
        if not is_windows():
            return {}
        flags = getattr(sp, "CREATE_NO_WINDOW", 0) | getattr(
            sp, "CREATE_NEW_PROCESS_GROUP", 0
        )
        return {"creationflags": flags} if flags else {}

    def _current_segment_command(self) -> list[str] | None:
        command = self._segment_command
        if callable(command):
            command = command()
        if command:
            self._logger.debug(f"FFmpeg segments command: {' '.join(command)}")
        return command

    def restart_segment_process(self) -> None:
        """Start the recorder again with the command that applies by now.

        The decoder keeps running.
        """
        with self._segment_lock:
            if self.segment_process and (command := self._current_segment_command()):
                self.segment_process.restart_with(command, _QUIT_KEY)

    def restart_decoder(self, command: list[str] | None = None) -> None:
        """Start the decoder again, with another command if there is one.

        The recorder has its own connection and goes on.
        """
        with self._close_lock:
            if self._log_pipe is None:
                # Closed by another thread
                return
            if command is not None:
                self._decoder_command = command
            decoder = self._pipe
            self._pipe = None
            if decoder:
                self._terminate(decoder, "pipe")
            self._close_rawvideo_pipe()
            self._start_decoder()

    def _log_level(self, line: str) -> tuple[int | None, str]:
        return startup_decode_level_func(self._loglevel, self._decoder_started_at)(line)

    def start(self) -> None:
        """Start the FFmpeg subprocesses.

        Called from inside the frame reader process, which is the only holder of
        a handle on these processes. start_new_session=False keeps them in the
        frame reader's process group so that killing it takes them with it.
        """
        self._close_rawvideo_pipe()
        self._close_log_pipe()
        self._decoder_started_at = time.monotonic()
        try:
            self._log_pipe = LogPipe(
                self._logger, self._loglevel, output_level_func=self._log_level
            )

            with self._segment_lock:
                if segment_command := self._current_segment_command():
                    self.segment_process = RestartablePopen(
                        segment_command,
                        name=f"tns.camera.{self._camera_identifier}.segments",
                        stdin=sp.PIPE,
                        stdout=sp.PIPE,
                        stderr=self._log_pipe,
                        start_new_session=False,
                        quick_restart=True,
                        on_restart=self._on_recorder_restart,
                        **self._windows_popen_kwargs(),
                    )

            self._start_decoder()
        except Exception:
            # A segment may already be running when decoder startup fails.
            if self._dedicated_rawvideo_fd:
                self.close()
            raise

    def _start_decoder(self) -> None:
        if not self._decoder_command:
            return
        self._decoder_started_at = time.monotonic()
        if self._dedicated_rawvideo_fd:
            self._start_decoder_with_rawvideo_fd()
            return
        self._logger.debug(f"FFmpeg decoder command: {' '.join(self._decoder_command)}")
        self._pipe = RestartablePopen(
            self._decoder_command,
            name=f"tns.camera.{self._camera_identifier}.pipe",
            register=False,
            stdin=sp.DEVNULL,
            stdout=sp.PIPE,
            stderr=self._log_pipe,
            start_new_session=False,
            **self._windows_popen_kwargs(),
        )

    def poll(self) -> int | None:
        """Poll the decoder subprocess."""
        if self._pipe:
            return self._pipe.poll()
        return None

    def _read_rawvideo_frame(self, frame_bytes_size: int) -> bytes | None:
        """Read one complete frame from the dedicated rawvideo pipe."""
        if not self._rawvideo_pipe:
            return None
        frame = bytearray()
        while len(frame) < frame_bytes_size:
            chunk = self._rawvideo_pipe.read(frame_bytes_size - len(frame))
            if not chunk:
                if frame:
                    self._logger.error(
                        "Partial rawvideo frame at EOF: expected %s bytes, got %s",
                        frame_bytes_size,
                        len(frame),
                    )
                return None
            frame.extend(chunk)
        return bytes(frame)

    def read(self, frame_bytes_size: int) -> bytes | None:
        """Return a single frame from the decoder subprocess."""
        try:
            if self._pipe and self._pipe.stdout:
                return self._pipe.stdout.read(frame_bytes_size)
            if self._dedicated_rawvideo_fd:
                return self._read_rawvideo_frame(frame_bytes_size)
        except Exception:  # pylint: disable=broad-except
            self._logger.exception("Error reading frame from pipe")
        return None

    def _terminate(self, process: RestartablePopen, description: str) -> None:
        self._logger.debug(f"Terminating {description}")
        try:
            process.terminate()
            try:
                process.communicate(timeout=5)
            except sp.TimeoutExpired:
                self._logger.debug("FFmpeg did not terminate, killing instead.")
                process.kill()
                process.communicate()
        except (AttributeError, OSError) as error:
            self._logger.error(f"Failed to close {description}: {error}")

    def close(self) -> None:
        """Close the FFmpeg subprocesses safely."""
        with self._close_lock:
            self._logger.debug("Closing pipe")
            with self._segment_lock:
                segment_process = self.segment_process
                self.segment_process = None
            decoder_pipe = self._pipe
            self._pipe = None
            if segment_process:
                self._terminate(segment_process, "segment process")
            if decoder_pipe:
                self._terminate(decoder_pipe, "pipe")
            self._close_rawvideo_pipe()
            self._close_log_pipe()
