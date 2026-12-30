"""FFmpeg frame reader, executed in an in-process thread or child process."""

from __future__ import annotations

import contextlib
import logging
import queue
import statistics
import threading
import time
from dataclasses import dataclass
from itertools import pairwise
from queue import Full
from typing import TYPE_CHECKING, Any

import setproctitle

from tns.helpers.logs import UnhelpfullLogFilter, enable_child_logging
from tns.helpers.platform import force_exit_process

from .const import (
    DEFAULT_RESTART_DELAY,
    FFMPEG_LOGLEVELS,
    MAX_EMPTY_FRAMES,
    MAX_RESTART_DELAY,
)
from .hwaccel_probe import hwaccel_failure, note_hwaccel_failure
from .pipe import FFmpegPipe

if TYPE_CHECKING:
    from collections.abc import Callable
    from multiprocessing import Queue
    from multiprocessing.synchronize import Event

_HW_STARTUP_STEADY_FRAME_COUNT = 3
_HW_STARTUP_FAILURE_THRESHOLD = 2
_HW_STARTUP_RETRY_DELAY = 0.1
_NOKEY_FIRST_FRAME_TIMEOUT_SECONDS = 3.5
_NOKEY_SAMPLE_FRAME_COUNT = 3
_NOKEY_MIN_MEDIAN_GAP_SECONDS = 2.8
_NOKEY_TARGET_FPS_MULTIPLIER = 2.0
_NOKEY_MIN_TARGET_FPS = 0.1
# A slow moment of the network looks like too few keyframes. Decoding only those is
# tried again after this time, and later each time that it does not last.
_NOKEY_RETRY_SECONDS = 120.0
_NOKEY_MAX_RETRY_SECONDS = 3600.0
_NOKEY_TRUSTED_SECONDS = 600.0


@dataclass(frozen=True)
class FrameReaderConfig:
    """Everything the frame reader child process needs, as plain picklable data."""

    camera_identifier: str
    decoder_command: list[str]
    segment_command: list[str] | Callable[[], list[str]] | None
    frame_bytes_size: int
    ffmpeg_loglevel: str
    recoverable_errors: list[str]
    sensitive_strings: tuple[str, ...]
    log_level: int
    dedicated_rawvideo_fd: bool = False
    fallback_decoder_command: list[str] | None = None
    non_nokey_decoder_command: list[str] | None = None
    software_non_nokey_decoder_command: list[str] | None = None
    hwaccel_backend: str = "cpu"
    auto_hwaccel: bool = False
    nokey_enabled: bool = False
    target_fps: float = 1.0
    on_decode_mode_change: Callable[[str], None] | None = None
    on_pipe_change: Callable[[FFmpegPipe | None], None] | None = None
    # Both get the seconds that the recorder worked. Without a sub stream, the decoder
    # records as well
    on_recorder_restart: Callable[[float], None] | None = None
    # Returns new settings if there are any, once
    renewed: Callable[[], FrameReaderConfig | None] | None = None


def frame_reader_logger_name(camera_identifier: str) -> str:
    """Return the name of the logger the frame reader child process creates.

    Kept here instead of derived from the stream module so that the parent can
    resolve its log level without the child having to import anything heavy.
    """
    return f"tns.components.ffmpeg.stream.{camera_identifier}"


def _attach_unhelpful_log_filter(
    logger: logging.Logger, recoverable_errors: list[str]
) -> None:
    """Attach UnhelpfullLogFilter to logger once without duplicating filters."""
    if not any(isinstance(flt, UnhelpfullLogFilter) for flt in logger.filters):
        logger.addFilter(UnhelpfullLogFilter(recoverable_errors))


def _select_command(
    config: FrameReaderConfig, *, hw: bool, nokey: bool
) -> list[str]:
    """Select the appropriate FFmpeg decoder command for the active mode."""
    if hw:
        if nokey:
            return config.decoder_command
        return config.non_nokey_decoder_command or config.decoder_command
    if nokey:
        return (
            config.fallback_decoder_command
            or config.software_non_nokey_decoder_command
            or config.decoder_command
        )
    if config.software_non_nokey_decoder_command:
        return config.software_non_nokey_decoder_command
    if not config.auto_hwaccel and config.non_nokey_decoder_command:
        return config.non_nokey_decoder_command
    return config.fallback_decoder_command or config.decoder_command


def _report_decode_mode(config: FrameReaderConfig, mode: str) -> None:
    """Invoke decode mode callback when registered."""
    if config.on_decode_mode_change is not None:
        config.on_decode_mode_change(mode)


def _report_first_decode_mode(config: FrameReaderConfig, *, using_hw: bool) -> None:
    """Tell what decodes when the frame reader starts."""
    if using_hw:
        _report_decode_mode(config, f"hw:{config.hwaccel_backend}")
    elif config.auto_hwaccel and hwaccel_failure(config.camera_identifier):
        _report_decode_mode(config, "cpu_fallback")
    else:
        _report_decode_mode(config, "cpu")


def _report_pipe_change(
    config: FrameReaderConfig, pipe: FFmpegPipe | None
) -> None:
    """Invoke active pipe callback when registered."""
    if config.on_pipe_change is not None:
        config.on_pipe_change(pipe)


def _is_stopping(stop_event: threading.Event | None) -> bool:
    """Return True when the frame reader stop_event has been signaled."""
    return stop_event is not None and stop_event.is_set()


def _wait_retry_delay(
    stop_event: threading.Event | None, capture_frames: Any, delay: float
) -> bool:
    """Sleep for retry backoff; return True if stopped before resuming."""
    if stop_event is not None:
        return stop_event.wait(delay) or not capture_frames.is_set()
    time.sleep(delay)
    return False


def _should_trigger_hw_fallback(
    using_hw: bool,
    steady_frames_received: int,
    consecutive_hw_init_failures: int,
) -> tuple[int, bool]:
    """Count failed starts of the hardware decoder, and return if it is suspected."""
    if not using_hw or steady_frames_received >= _HW_STARTUP_STEADY_FRAME_COUNT:
        return consecutive_hw_init_failures, False
    updated = consecutive_hw_init_failures + 1
    return updated, updated >= _HW_STARTUP_FAILURE_THRESHOLD


class _HardwareTrial:
    """Find out if the hardware decoder or the camera is to blame for a failure.

    The processor is tried when the hardware does not start. If that does not work
    either, it is the camera. If it does, the camera may have come back just then, so
    the hardware gets one more chance.
    """

    def __init__(self) -> None:
        self._suspected = False
        self._processor_worked = False

    def suspect(self) -> None:
        """The processor is tried now."""
        self._suspected = True

    def camera_to_blame(self) -> bool:
        """Return if the processor did not get a picture either."""
        blamed = self._suspected
        if blamed:
            self._suspected = self._processor_worked = False
        return blamed

    def hardware_works(self) -> None:
        """Forget earlier failures."""
        self._processor_worked = False

    def processor_works(self) -> str | None:
        """Return "again" to try the hardware once more, "faulty" to give up on it."""
        if not self._suspected:
            return None
        self._suspected = False
        if self._processor_worked:
            return "faulty"
        self._processor_worked = True
        return "again"


def _keyframes_are_enough(
    config: FrameReaderConfig,
    started_at: float,
    arrivals: list[float],
    logger: logging.Logger,
) -> bool | None:
    """Note a decoded keyframe and judge how often they come, None if too early."""
    now = time.monotonic()
    if not arrivals and now - started_at >= _NOKEY_FIRST_FRAME_TIMEOUT_SECONDS:
        logger.info(
            "Camera %s first keyframe took %.2fs (>%.1fs) with -skip_frame nokey; "
            "switching to full decode. Configure a 1-2s substream GOP in "
            "Settings -> Stream Encoder for optimal CPU savings.",
            config.camera_identifier,
            now - started_at,
            _NOKEY_FIRST_FRAME_TIMEOUT_SECONDS,
        )
        return False
    arrivals.append(now)
    if len(arrivals) < _NOKEY_SAMPLE_FRAME_COUNT:
        return None
    median_gap = statistics.median(
        later - earlier for earlier, later in pairwise(arrivals)
    )
    max_allowed_gap = max(
        _NOKEY_MIN_MEDIAN_GAP_SECONDS,
        _NOKEY_TARGET_FPS_MULTIPLIER / max(config.target_fps, _NOKEY_MIN_TARGET_FPS),
    )
    if median_gap <= max_allowed_gap:
        return True
    logger.info(
        "Camera %s median keyframe interval %.2fs exceeded %.2fs with -skip_frame "
        "nokey; switching to full decode. Configure a 1-2s substream GOP in "
        "Settings -> Stream Encoder.",
        config.camera_identifier,
        median_gap,
        max_allowed_gap,
    )
    return False


def _read_frames_loop(
    config: FrameReaderConfig,
    frame_queue: Any,
    capture_frames: Any,
    decode_error: Any,
    logger: logging.Logger,
    stop_event: threading.Event | None = None,
) -> None:
    """Read frames from FFmpegPipe and push them onto frame_queue."""
    using_hw = (
        config.auto_hwaccel
        and config.hwaccel_backend != "cpu"
        and hwaccel_failure(config.camera_identifier) is None
    )
    using_nokey = config.nokey_enabled

    _report_first_decode_mode(config, using_hw=using_hw)

    pipe = FFmpegPipe(
        config.camera_identifier,
        logger,
        FFMPEG_LOGLEVELS[config.ffmpeg_loglevel],
        decoder_command=_select_command(config, hw=using_hw, nokey=using_nokey),
        segment_command=config.segment_command,
        dedicated_rawvideo_fd=config.dedicated_rawvideo_fd,
        on_recorder_restart=config.on_recorder_restart,
    )

    decode_error.clear()
    restart_delay = DEFAULT_RESTART_DELAY
    empty_frames = 0
    steady_frames_received = 0
    consecutive_hw_init_failures = 0
    first_frame_timestamps: list[float] = []
    nokey_verified = False
    nokey_verified_at = 0.0
    nokey_retry_delay = _NOKEY_RETRY_SECONDS
    nokey_retry_at = 0.0
    trial = _HardwareTrial()
    pipe_started_at = time.monotonic() if using_nokey else 0.0

    def _hot_swap_pipe(*, new_hw: bool, new_nokey: bool) -> None:
        nonlocal using_hw, using_nokey, empty_frames, restart_delay
        nonlocal steady_frames_received, first_frame_timestamps, nokey_verified
        nonlocal pipe_started_at, decoder_started_at
        using_hw = new_hw
        using_nokey = new_nokey
        pipe.restart_decoder(_select_command(config, hw=using_hw, nokey=using_nokey))
        decoder_started_at = time.monotonic()
        decode_error.clear()
        empty_frames = 0
        restart_delay = DEFAULT_RESTART_DELAY
        steady_frames_received = 0
        first_frame_timestamps = []
        nokey_verified = False
        pipe_started_at = time.monotonic() if using_nokey else 0.0

    def _try_processor() -> None:
        trial.suspect()
        _report_decode_mode(config, "cpu")
        _hot_swap_pipe(new_hw=False, new_nokey=using_nokey)

    def _decode_every_frame() -> None:
        nonlocal nokey_retry_at, nokey_retry_delay
        _hot_swap_pipe(new_hw=using_hw, new_nokey=False)
        nokey_retry_at = time.monotonic() + nokey_retry_delay
        nokey_retry_delay = min(nokey_retry_delay * 2, _NOKEY_MAX_RETRY_SECONDS)

    _report_pipe_change(config, pipe)
    pipe.start()
    decoder_started_at = time.monotonic()

    try:
        while capture_frames.is_set() and (
            stop_event is None or not stop_event.is_set()
        ):
            if config.renewed is not None and (new := config.renewed()) is not None:
                config = new
                _hot_swap_pipe(new_hw=using_hw, new_nokey=using_nokey)
            if decode_error.is_set():
                ran_for = time.monotonic() - decoder_started_at
                if (
                    using_hw
                    and steady_frames_received < _HW_STARTUP_STEADY_FRAME_COUNT
                    and consecutive_hw_init_failures == 0
                ):
                    consecutive_hw_init_failures = 1

                if (
                    using_hw
                    and consecutive_hw_init_failures >= _HW_STARTUP_FAILURE_THRESHOLD
                ):
                    _try_processor()
                    continue

                wait_delay = (
                    min(restart_delay, _HW_STARTUP_RETRY_DELAY)
                    if using_hw
                    and steady_frames_received < _HW_STARTUP_STEADY_FRAME_COUNT
                    else restart_delay
                )
                # A dead or unreachable camera would otherwise spawn a new decode
                # process every few seconds indefinitely. Back off exponentially so
                # the retry rate drops quickly once failures are clearly persistent.
                if _is_stopping(stop_event):
                    break
                logger.warning(
                    "Camera failed to produce frames, restarting in %s seconds",
                    wait_delay,
                )
                if _wait_retry_delay(stop_event, capture_frames, wait_delay):
                    break
                logger.error("Restarting frame pipe")
                if (
                    steady_frames_received < _HW_STARTUP_STEADY_FRAME_COUNT
                    and trial.camera_to_blame()
                ):
                    using_hw = True
                    consecutive_hw_init_failures = 0
                    _report_decode_mode(config, f"hw:{config.hwaccel_backend}")
                    pipe.restart_decoder(
                        _select_command(config, hw=True, nokey=using_nokey)
                    )
                else:
                    pipe.restart_decoder()
                if (
                    nokey_verified
                    and time.monotonic() - nokey_verified_at >= _NOKEY_TRUSTED_SECONDS
                ):
                    nokey_retry_delay = _NOKEY_RETRY_SECONDS
                decoder_started_at = time.monotonic()
                if config.segment_command is None and config.on_recorder_restart:
                    config.on_recorder_restart(ran_for)
                decode_error.clear()
                empty_frames = 0
                steady_frames_received = 0
                first_frame_timestamps = []
                nokey_verified = False
                pipe_started_at = time.monotonic() if using_nokey else 0.0
                if not (
                    using_hw
                    and consecutive_hw_init_failures > 0
                ):
                    restart_delay = min(restart_delay * 2, MAX_RESTART_DELAY)

            frame_bytes = pipe.read(config.frame_bytes_size)
            if frame_bytes:
                restart_delay = DEFAULT_RESTART_DELAY
                empty_frames = 0
                steady_frames_received += 1
                if steady_frames_received >= _HW_STARTUP_STEADY_FRAME_COUNT:
                    consecutive_hw_init_failures = 0
                    verdict = None
                    if using_hw:
                        trial.hardware_works()
                    else:
                        verdict = trial.processor_works()
                    if verdict == "again":
                        _report_decode_mode(config, f"hw:{config.hwaccel_backend}")
                        _hot_swap_pipe(new_hw=True, new_nokey=using_nokey)
                        continue
                    if verdict == "faulty":
                        note_hwaccel_failure(
                            config.camera_identifier,
                            config.hwaccel_backend,
                            "The decoder did not start, the processor can decode it",
                        )
                        _report_decode_mode(config, "cpu_fallback")
                    if (
                        config.nokey_enabled
                        and not using_nokey
                        and time.monotonic() >= nokey_retry_at
                    ):
                        logger.debug("Trying again to decode only keyframes")
                        _hot_swap_pipe(new_hw=using_hw, new_nokey=True)
                        continue
                # Dont queue frames if consumer is not ready
                with contextlib.suppress(Full):
                    frame_queue.put_nowait(frame_bytes)

                if using_nokey and not nokey_verified:
                    enough = _keyframes_are_enough(
                        config, pipe_started_at, first_frame_timestamps, logger
                    )
                    if enough is False:
                        _decode_every_frame()
                    elif enough:
                        nokey_verified = True
                        nokey_verified_at = time.monotonic()
                continue

            if _is_stopping(stop_event):
                break

            if pipe.poll() is not None:
                if _is_stopping(stop_event):
                    break
                logger.error("Frame reader process has exited")
                consecutive_hw_init_failures, trip_fallback = (
                    _should_trigger_hw_fallback(
                        using_hw,
                        steady_frames_received,
                        consecutive_hw_init_failures,
                    )
                )
                if trip_fallback:
                    _try_processor()
                    continue
                decode_error.set()
                continue

            if (
                using_nokey
                and not nokey_verified
                and not first_frame_timestamps
                and (time.monotonic() - pipe_started_at)
                >= _NOKEY_FIRST_FRAME_TIMEOUT_SECONDS
            ):
                logger.info(
                    "Camera %s produced no keyframe within %.1fs with "
                    "-skip_frame nokey; switching to full decode. Configure a "
                    "1-2s substream GOP in Settings -> Stream Encoder.",
                    config.camera_identifier,
                    _NOKEY_FIRST_FRAME_TIMEOUT_SECONDS,
                )
                _decode_every_frame()
                continue

            empty_frames += 1
            if empty_frames >= MAX_EMPTY_FRAMES:
                if _is_stopping(stop_event):
                    break
                logger.error("Did not receive a frame")
                consecutive_hw_init_failures, trip_fallback = (
                    _should_trigger_hw_fallback(
                        using_hw,
                        steady_frames_received,
                        consecutive_hw_init_failures,
                    )
                )
                if trip_fallback:
                    _try_processor()
                    continue
                decode_error.set()
    finally:
        _report_pipe_change(config, None)
        pipe.close()


def run_frame_reader_thread(
    config: FrameReaderConfig,
    frame_queue: queue.Queue[bytes],
    capture_frames: threading.Event,
    decode_error: threading.Event,
    stop_event: threading.Event | None = None,
) -> None:
    """Read frames from FFmpeg in-process and put them on frame_queue."""
    logger = logging.getLogger(frame_reader_logger_name(config.camera_identifier))
    _attach_unhelpful_log_filter(logger, config.recoverable_errors)
    _read_frames_loop(
        config,
        frame_queue,
        capture_frames,
        decode_error,
        logger,
        stop_event=stop_event,
    )
    logger.debug("Frame reader thread stopped")


def run_frame_reader(
    config: FrameReaderConfig,
    frame_queue: Queue[bytes],  # pylint: disable=unsubscriptable-object
    capture_frames: Event,
    decode_error: Event,
) -> None:
    """Read frames from FFmpeg and put them on the queue."""
    setproctitle.setproctitle(f"tns.camera.{config.camera_identifier}.read_frames")
    enable_child_logging(config.sensitive_strings, config.log_level)

    logger = logging.getLogger(frame_reader_logger_name(config.camera_identifier))
    _attach_unhelpful_log_filter(logger, config.recoverable_errors)
    _read_frames_loop(config, frame_queue, capture_frames, decode_error, logger)

    frame_queue.close()
    logger.debug("Frame reader stopped")
    force_exit_process()
