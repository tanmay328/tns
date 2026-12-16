"""Tests for tns.components.ffmpeg.camera."""

from __future__ import annotations

import logging
import queue
import threading
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest

from tns.components.ffmpeg.camera import Camera
from tns.components.ffmpeg.const import (
    CONFIG_FFMPEG_LOGLEVEL,
    CONFIG_FFMPEG_RECOVERABLE_ERRORS,
    CONFIG_RECORD_ONLY,
    CONFIG_SUBSTREAM,
)
from tns.components.ffmpeg.frame_reader import (
    FrameReaderConfig,
    frame_reader_logger_name,
    run_frame_reader_thread,
)
from tns.helpers.logs import UnhelpfullLogFilter
from tns.watchdog.thread_watchdog import RestartableThread, ThreadWatchDog

if TYPE_CHECKING:
    from collections.abc import Iterator

LOGGER_NAME = frame_reader_logger_name("cam")


@pytest.fixture(name="camera")
def camera_fixture() -> Iterator[Camera]:
    """Return a camera with only what the frame reader methods need."""
    camera = object.__new__(Camera)
    camera._identifier = "cam"
    camera._logger = MagicMock()
    camera._frame_queue = queue.Queue(maxsize=2)
    camera._capture_frames = threading.Event()
    camera._frame_reader_stop_event = threading.Event()
    camera.decode_error = threading.Event()
    camera._frame_reader = None
    camera._frame_relay = None
    camera._check_segment_process_thread = None
    camera.stream = MagicMock()
    camera.stream.use_rawvideo_fd = False
    camera.stream.build_command.return_value = ["ffmpeg", "-i", "rtsp://cam"]
    camera.stream.frame_bytes_size = 4
    camera._config = {
        CONFIG_SUBSTREAM: None,
        CONFIG_FFMPEG_LOGLEVEL: "error",
        CONFIG_FFMPEG_RECOVERABLE_ERRORS: [],
        CONFIG_RECORD_ONLY: False,
    }

    registered_threads = ThreadWatchDog.registered_items[:]
    logger = logging.getLogger(LOGGER_NAME)
    saved_filters = logger.filters[:]
    try:
        yield camera
    finally:
        camera._stop_camera()
        ThreadWatchDog.registered_items[:] = registered_threads
        logger.filters[:] = saved_filters
        logger.setLevel(logging.NOTSET)


def test_create_frame_reader_returns_registered_threads(camera: Camera) -> None:
    """_create_frame_reader builds RestartableThread pairs with queue.Queue."""
    frame_reader, frame_relay = camera._create_frame_reader()

    assert isinstance(frame_reader, RestartableThread)
    assert isinstance(frame_relay, RestartableThread)
    assert isinstance(camera._frame_queue, queue.Queue)
    assert frame_reader in ThreadWatchDog.registered_items
    assert frame_relay in ThreadWatchDog.registered_items
    assert frame_reader._restartable_target is run_frame_reader_thread
    assert frame_reader._stop_target == camera._stop_frame_reader


def test_stop_camera_stops_and_unregisters_threads(camera: Camera) -> None:
    """_stop_camera signals stop_event, joins threads, and unregisters watchdog."""
    camera._frame_reader, camera._frame_relay = camera._create_frame_reader()
    camera._capture_frames.set()

    with (
        patch.object(camera._frame_reader, "join") as reader_join,
        patch.object(camera._frame_relay, "join") as relay_join,
    ):
        frame_reader = camera._frame_reader
        frame_relay = camera._frame_relay
        camera._stop_camera()

    assert not camera._capture_frames.is_set()
    assert camera._frame_reader_stop_event.is_set()
    assert frame_reader not in ThreadWatchDog.registered_items
    assert frame_relay not in ThreadWatchDog.registered_items
    reader_join.assert_called_once_with(timeout=5)
    relay_join.assert_called_once_with(timeout=5)
    assert camera._frame_reader is None
    assert camera._frame_relay is None


def test_run_frame_reader_thread_attaches_filter_idempotently() -> None:
    """run_frame_reader_thread uses queue.Queue and attaches filter once."""
    logger = logging.getLogger(LOGGER_NAME)
    logger.filters.clear()
    config = FrameReaderConfig(
        camera_identifier="cam",
        decoder_command=["ffmpeg", "-i", "rtsp://cam"],
        segment_command=None,
        frame_bytes_size=4,
        ffmpeg_loglevel="error",
        recoverable_errors=["transient"],
        sensitive_strings=(),
        log_level=logging.INFO,
    )
    frame_queue: queue.Queue[bytes] = queue.Queue(maxsize=2)
    capture_frames = threading.Event()
    decode_error = threading.Event()
    stop_event = threading.Event()

    def _read_and_stop(_size: int) -> bytes:
        stop_event.set()
        return b"1234"

    with patch("tns.components.ffmpeg.frame_reader.FFmpegPipe") as mock_pipe_cls:
        mock_pipe_cls.return_value.read.side_effect = _read_and_stop
        capture_frames.set()
        run_frame_reader_thread(
            config, frame_queue, capture_frames, decode_error, stop_event
        )
        stop_event.clear()
        run_frame_reader_thread(
            config, frame_queue, capture_frames, decode_error, stop_event
        )

    unhelpful_filters = [
        flt for flt in logger.filters if isinstance(flt, UnhelpfullLogFilter)
    ]
    assert len(unhelpful_filters) == 1
    assert frame_queue.get_nowait() == b"1234"
    assert frame_queue.get_nowait() == b"1234"
    assert mock_pipe_cls.return_value.close.call_count == 2


def test_run_frame_reader_thread_drops_on_full_queue() -> None:
    """Full queue frames are dropped without blocking and stop_event exits cleanly."""
    config = FrameReaderConfig(
        camera_identifier="cam",
        decoder_command=["ffmpeg", "-i", "rtsp://cam"],
        segment_command=None,
        frame_bytes_size=4,
        ffmpeg_loglevel="error",
        recoverable_errors=[],
        sensitive_strings=(),
        log_level=logging.INFO,
    )
    frame_queue: queue.Queue[bytes] = queue.Queue(maxsize=1)
    frame_queue.put_nowait(b"old0")
    capture_frames = threading.Event()
    capture_frames.set()
    decode_error = threading.Event()
    stop_event = threading.Event()

    def _read_then_stop(_size: int) -> bytes:
        stop_event.set()
        return b"new1"

    with patch("tns.components.ffmpeg.frame_reader.FFmpegPipe") as mock_pipe_cls:
        mock_pipe_cls.return_value.read.side_effect = _read_then_stop
        run_frame_reader_thread(
            config, frame_queue, capture_frames, decode_error, stop_event
        )

    assert frame_queue.get_nowait() == b"old0"
    assert frame_queue.empty()
    mock_pipe_cls.return_value.close.assert_called_once()


def test_auto_recording_only_when_no_frame_scanners_configured(
    camera: Camera,
) -> None:
    """Cameras without frame scanners skip frame_reader and use record_only."""
    mock_vis = MagicMock()
    mock_vis.domain_registry.is_configured.return_value = False
    mock_vis.config = {}
    camera._vis = mock_vis
    camera._woke_from_idle = False

    assert camera.is_recording_only is True
    with (
        patch.object(camera, "_start_recording_only") as mock_rec_only,
        patch.object(camera, "_create_frame_reader") as mock_reader,
    ):
        camera._start_camera()
    mock_rec_only.assert_called_once_with()
    mock_reader.assert_not_called()

    # Enabling motion_detector switches back to frame_reader.
    mock_vis.domain_registry.is_configured.side_effect = (
        lambda domain, _cid: domain == "motion_detector"
    )
    assert camera.is_recording_only is False

    # Waking from View-First Smart Idle (manual recording) uses frame_reader.
    mock_vis.domain_registry.is_configured.side_effect = None
    mock_vis.domain_registry.is_configured.return_value = False
    camera._woke_from_idle = True
    assert camera.is_recording_only is False
