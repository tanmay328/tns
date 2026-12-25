"""FFmpeg frame reader, executed in an in-process thread or child process."""

from __future__ import annotations

import contextlib
import logging
import queue
import statistics
import threading
import time
from dataclasses import dataclass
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
from .hwaccel_probe import (
    is_global_hwaccel_disabled,
    trigger_global_hwaccel_fallback,
)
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


@dataclass(frozen=True)
class FrameReaderConfig:
    """Everything the frame reader child process needs, as plain picklable data."""

    camera_identifier: str
    decoder_command: list[str]
    segment_command: list[str] | None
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
    """Increment startup hwaccel failure count and report if global fallback trips."""
    if not using_hw or steady_frames_received >= _HW_STARTUP_STEADY_FRAME_COUNT:
        return consecutive_hw_init_failures, False
    updated = consecutive_hw_init_failures + 1
    return updated, updated >= _HW_STARTUP_FAILURE_THRESHOLD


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
        and not is_global_hwaccel_disabled()
    )
    using_nokey = config.nokey_enabled

    if using_hw:
        _report_decode_mode(config, f"hw:{config.hwaccel_backend}")
    elif config.auto_hwaccel and is_global_hwaccel_disabled():
        _report_decode_mode(config, "cpu_fallback")
    else:
        _report_decode_mode(config, "cpu")

    def _build_pipe(cmd: list[str]) -> FFmpegPipe:
        return FFmpegPipe(
            config.camera_identifier,
            logger,
            FFMPEG_LOGLEVELS[config.ffmpeg_loglevel],
            decoder_command=cmd,
            segment_command=config.segment_command,
            dedicated_rawvideo_fd=config.dedicated_rawvideo_fd,
        )

    pipe = _build_pipe(_select_command(config, hw=using_hw, nokey=using_nokey))

    decode_error.clear()
    restart_delay = DEFAULT_RESTART_DELAY
    empty_frames = 0
    steady_frames_received = 0
    consecutive_hw_init_failures = 0
    first_frame_timestamps: list[float] = []
    nokey_verified = False
    pipe_started_at = time.monotonic() if using_nokey else 0.0

    def _hot_swap_pipe(*, new_hw: bool, new_nokey: bool) -> None:
        nonlocal pipe, using_hw, using_nokey, empty_frames, restart_delay
        nonlocal steady_frames_received, first_frame_timestamps, nokey_verified
        nonlocal pipe_started_at
        using_hw = new_hw
        using_nokey = new_nokey
        _report_pipe_change(config, None)
        pipe.close()
        pipe = _build_pipe(_select_command(config, hw=using_hw, nokey=using_nokey))
        _report_pipe_change(config, pipe)
        pipe.start()
        decode_error.clear()
        empty_frames = 0
        restart_delay = DEFAULT_RESTART_DELAY
        steady_frames_received = 0
        first_frame_timestamps = []
        nokey_verified = False
        pipe_started_at = time.monotonic() if using_nokey else 0.0

    _report_pipe_change(config, pipe)
    pipe.start()

    try:
        while capture_frames.is_set() and (
            stop_event is None or not stop_event.is_set()
        ):
            if using_hw and is_global_hwaccel_disabled():
                logger.info(
                    "Switching camera %s to CPU software decode due to global "
                    "hardware decode fallback",
                    config.camera_identifier,
                )
                _report_decode_mode(config, "cpu_fallback")
                _hot_swap_pipe(new_hw=False, new_nokey=using_nokey)
                continue

            if decode_error.is_set():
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
                    trigger_global_hwaccel_fallback(
                        config.camera_identifier,
                        config.hwaccel_backend,
                        "consecutive hardware decoder startup failures",
                    )
                    _report_decode_mode(config, "cpu_fallback")
                    _hot_swap_pipe(new_hw=False, new_nokey=using_nokey)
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
                if using_hw and is_global_hwaccel_disabled():
                    _report_decode_mode(config, "cpu_fallback")
                    _hot_swap_pipe(new_hw=False, new_nokey=using_nokey)
                    continue
                logger.error("Restarting frame pipe")
                pipe.close()
                pipe.start()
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
                # Dont queue frames if consumer is not ready
                with contextlib.suppress(Full):
                    frame_queue.put_nowait(frame_bytes)

                if using_nokey and not nokey_verified:
                    now = time.monotonic()
                    if (
                        not first_frame_timestamps
                        and (now - pipe_started_at)
                        >= _NOKEY_FIRST_FRAME_TIMEOUT_SECONDS
                    ):
                        logger.info(
                            "Camera %s first keyframe took %.2fs (>%.1fs) with "
                            "-skip_frame nokey; switching to full decode. Configure a "
                            "1-2s substream GOP in Settings -> Stream Encoder for "
                            "optimal CPU savings.",
                            config.camera_identifier,
                            now - pipe_started_at,
                            _NOKEY_FIRST_FRAME_TIMEOUT_SECONDS,
                        )
                        _hot_swap_pipe(new_hw=using_hw, new_nokey=False)
                        continue
                    first_frame_timestamps.append(now)
                    if len(first_frame_timestamps) >= _NOKEY_SAMPLE_FRAME_COUNT:
                        gaps = [
                            first_frame_timestamps[idx]
                            - first_frame_timestamps[idx - 1]
                            for idx in range(1, len(first_frame_timestamps))
                        ]
                        median_gap = statistics.median(gaps)
                        max_allowed_gap = max(
                            _NOKEY_MIN_MEDIAN_GAP_SECONDS,
                            _NOKEY_TARGET_FPS_MULTIPLIER
                            / max(config.target_fps, _NOKEY_MIN_TARGET_FPS),
                        )
                        if median_gap > max_allowed_gap:
                            logger.info(
                                "Camera %s median keyframe interval %.2fs exceeded "
                                "%.2fs with -skip_frame nokey; switching to full "
                                "decode. Configure a 1-2s substream GOP in "
                                "Settings -> Stream Encoder.",
                                config.camera_identifier,
                                median_gap,
                                max_allowed_gap,
                            )
                            _hot_swap_pipe(new_hw=using_hw, new_nokey=False)
                            continue
                        nokey_verified = True
                continue

            if _is_stopping(stop_event):
                break

            if using_hw and is_global_hwaccel_disabled():
                _report_decode_mode(config, "cpu_fallback")
                _hot_swap_pipe(new_hw=False, new_nokey=using_nokey)
                continue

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
                    trigger_global_hwaccel_fallback(
                        config.camera_identifier,
                        config.hwaccel_backend,
                        "consecutive hardware decoder startup failures",
                    )
                    _report_decode_mode(config, "cpu_fallback")
                    _hot_swap_pipe(new_hw=False, new_nokey=using_nokey)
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
                _hot_swap_pipe(new_hw=using_hw, new_nokey=False)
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
                    trigger_global_hwaccel_fallback(
                        config.camera_identifier,
                        config.hwaccel_backend,
                        "consecutive hardware decoder startup failures",
                    )
                    _report_decode_mode(config, "cpu_fallback")
                    _hot_swap_pipe(new_hw=False, new_nokey=using_nokey)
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
