"""Tests for tns.components.ffmpeg.camera."""

from __future__ import annotations

import logging
import queue
import threading
import time
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest

from tns.components.ffmpeg import camera as camera_module
from tns.components.ffmpeg.camera import Camera
from tns.components.ffmpeg.const import (
    CONFIG_FFMPEG_LOGLEVEL,
    CONFIG_FFMPEG_RECOVERABLE_ERRORS,
    CONFIG_RAW_COMMAND,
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
    camera._still_image_available = True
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


def test_watchdog_cannot_restart_a_camera_that_is_stopping(camera: Camera) -> None:
    """Threads leave the watchdog before they are told to end."""
    camera._frame_reader, camera._frame_relay = camera._create_frame_reader()
    threads = {camera._frame_reader, camera._frame_relay}
    camera._active_frame_pipe = MagicMock()
    still_watched: list[bool] = []
    camera._active_frame_pipe.close.side_effect = lambda: still_watched.append(
        any(item in threads for item in ThreadWatchDog.registered_items)
    )
    with (
        patch.object(camera._frame_reader, "join"),
        patch.object(camera._frame_relay, "join"),
    ):
        camera._stop_camera()
    assert still_watched
    assert not any(still_watched)


def test_unloaded_camera_does_not_start_again(camera: Camera) -> None:
    """A late restart request leaves an unloaded camera stopped."""
    camera.unloading = True
    with patch.object(camera, "_create_frame_reader") as create:
        camera.start_camera()
        camera._start_camera()
    create.assert_not_called()
    assert not camera._capture_frames.is_set()


@pytest.mark.parametrize("decodes", [True, False])
def test_switching_the_stream_only_restarts_the_recorder(
    camera: Camera, decodes: bool
) -> None:
    """Whichever pipe records takes over the other stream, nothing else stops."""
    recorder_pipe = MagicMock()
    camera.stream = MagicMock(records_sub_stream=False, recorder_pipe=recorder_pipe)
    camera._active_frame_pipe = MagicMock() if decodes else None

    camera.record_sub_stream(False)
    recorder_pipe.restart_segment_process.assert_not_called()

    camera.record_sub_stream(True)
    assert camera.records_sub_stream
    assert camera.can_record_sub_stream is camera.stream.can_record_sub_stream
    recorder_pipe.restart_segment_process.assert_called_once_with()
    recorder_pipe.close.assert_not_called()
    if camera._active_frame_pipe:
        camera._active_frame_pipe.restart_segment_process.assert_called_once_with()
        camera._active_frame_pipe.close.assert_not_called()


def test_switching_the_stream_of_a_stopped_camera(camera: Camera) -> None:
    """The choice applies when the camera is started the next time."""
    camera.stream = MagicMock(records_sub_stream=False, recorder_pipe=None)
    camera._active_frame_pipe = None
    camera.record_sub_stream(True)
    assert camera.stream.records_sub_stream is True


def test_restart_replaces_watched_threads(camera: Camera) -> None:
    """Restarting after a crash does not keep watching the dead threads."""
    camera._frame_reader, camera._frame_relay = camera._create_frame_reader()
    dead = [camera._frame_reader, camera._frame_relay]
    fresh = (MagicMock(), MagicMock())
    with (
        patch.object(Camera, "is_recording_only", False),
        patch.object(camera, "_create_frame_reader", return_value=fresh),
    ):
        camera._start_camera()
    assert not any(thread in ThreadWatchDog.registered_items for thread in dead)
    fresh[1].start.assert_called_once()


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
    mock_vis.domain_registry.is_configured.side_effect = lambda domain, _cid: (
        domain == "motion_detector"
    )
    assert camera.is_recording_only is False

    # Waking from View-First Smart Idle (manual recording) uses frame_reader.
    mock_vis.domain_registry.is_configured.side_effect = None
    mock_vis.domain_registry.is_configured.return_value = False
    camera._woke_from_idle = True
    assert camera.is_recording_only is False


@pytest.mark.parametrize("is_saved", [True, False])
def test_camera_without_pictures_for_detection(
    camera: Camera, monkeypatch: pytest.MonkeyPatch, is_saved: bool
) -> None:
    """The sub stream fails. What counts is whether the video is recorded."""
    health = MagicMock()
    health.arrival.side_effect = lambda _identifier: MagicMock(
        silent_since=None, saved_at=time.monotonic() if is_saved else None
    )
    monkeypatch.setattr(camera_module, "get_stream_health_monitor", lambda _vis: health)
    seen: list[bool] = []
    monkeypatch.setattr(
        Camera, "connected", property(lambda _s: None, lambda _s, v: seen.append(v))
    )
    monkeypatch.setattr(Camera, "still_image_configured", False)
    monkeypatch.setattr(Camera, "still_image_available", False)
    camera._vis = MagicMock()
    camera.decode_error.set()
    camera._capture_frames.set()
    camera._pictures_arrive = True
    frames = MagicMock()

    def nothing(timeout: float) -> None:
        del timeout
        camera._frame_reader_stop_event.set()
        raise queue.Empty

    frames.get.side_effect = nothing
    camera._frame_queue = frames
    camera.relay_frame()
    assert seen
    assert set(seen) == {is_saved}
    camera._frame_relay = MagicMock()
    assert camera.receives_pictures is False
    # Waiting for pictures does not interrupt the recording
    camera._poll_timer = 0.0
    assert camera.poll_method() is not is_saved
    camera._frame_relay = None
    assert camera.receives_pictures is None


def test_waiting_for_a_camera_is_not_connected(
    camera: Camera, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FFmpeg keeps running while a camera is gone, so saved video counts."""
    now = [1000.0]
    saved_at: list[float | None] = [None]
    silent_since: list[float | None] = [None]
    seen: list[bool] = []
    steps = iter(
        [
            (1, None, None),  # Just started
            (60, None, None),  # Nothing came
            (61, 1061.0, None),
            (100, 1061.0, None),
            (120, 1061.0, None),  # Gone
            (130, 1130.0, None),
            (135, 1130.0, 1125.0),  # Connected, but sends nothing
        ]
    )

    def sleep(_seconds: float) -> None:
        try:
            after, saved_at[0], silent_since[0] = next(steps)
        except StopIteration:
            camera._capture_frames.clear()
            return
        now[0] = 1000.0 + after

    health = MagicMock()
    health.arrival.side_effect = lambda _identifier: MagicMock(
        saved_at=saved_at[0], silent_since=silent_since[0]
    )
    monkeypatch.setattr(camera_module, "get_stream_health_monitor", lambda _vis: health)
    monkeypatch.setattr(
        camera_module, "time", MagicMock(sleep=sleep, monotonic=lambda: now[0])
    )
    monkeypatch.setattr(
        Camera, "connected", property(lambda _self: None, lambda _s, v: seen.append(v))
    )
    monkeypatch.setattr(camera_module, "RestartableThread", MagicMock())
    camera._vis = MagicMock()
    monkeypatch.setattr(Camera, "_set_decode_mode", MagicMock())
    monkeypatch.setattr(Camera, "get_cached_snapshot_path", lambda _self: None)
    camera.stream.segment_process.subprocess.poll.return_value = None
    camera._start_recording_only()
    target = camera_module.RestartableThread.call_args.kwargs["target"]
    camera._capture_frames.set()
    target()
    assert seen[:7] == [True, False, True, True, False, True, False]
    camera._check_segment_process_thread = None


@pytest.fixture(name="checked")
def checked_fixture(
    camera: Camera, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Camera]:
    """Return a camera that looks at its format without waiting."""
    monkeypatch.setattr(camera_module, "RECHECK_DELAY_SECONDS", 0)
    camera._config[CONFIG_RAW_COMMAND] = None
    camera._format_check = threading.Lock()
    camera._recorder_changed = threading.Event()
    camera.stopped = threading.Event()
    with patch.object(camera, "restart_recorder"):
        yield camera


def _wait_for_check(camera: Camera) -> None:
    assert camera._format_check.acquire(timeout=5)
    camera._format_check.release()


@pytest.mark.parametrize("has_sub_stream", [True, False])
@pytest.mark.parametrize("changed", [True, False])
def test_new_format_starts_only_the_recorder_again(
    checked: Camera, changed: bool, has_sub_stream: bool
) -> None:
    """Without a sub stream, the decoder records too and gets new settings once."""
    checked._config[CONFIG_SUBSTREAM] = {} if not has_sub_stream else {"port": 1}
    checked.stream.check_format_again.return_value = changed
    checked.recorder_was_restarted(12.5)
    _wait_for_check(checked)
    checked.stream.check_format_again.assert_called_once_with(12.5)
    assert checked.restart_recorder.call_count == changed  # type: ignore[attr-defined]
    with patch.object(checked, "_make_frame_reader_config") as make:
        renewed = checked._renewed_frame_reader_config()
        assert (renewed is make.return_value) is (changed and not has_sub_stream)
        assert checked._renewed_frame_reader_config() is None


def test_format_check_never_holds_up_the_watchdog(checked: Camera) -> None:
    """It looks after all cameras, and this one takes its time to answer."""
    answer = threading.Event()
    checked.stream.check_format_again.side_effect = lambda _ran: answer.wait(5)
    began = time.monotonic()
    for _ in range(3):
        checked.recorder_was_restarted(1)
    assert time.monotonic() - began < 1
    answer.set()
    _wait_for_check(checked)
    # A second question while the first one is open helps nobody
    checked.stream.check_format_again.assert_called_once()

    checked.stream.check_format_again.side_effect = RuntimeError
    checked.recorder_was_restarted(1)
    _wait_for_check(checked)


def test_format_of_a_stopped_camera_is_not_checked(checked: Camera) -> None:
    """Nor of one that somebody records with a command of their own."""
    checked.stopped.set()
    checked.recorder_was_restarted(1)
    _wait_for_check(checked)
    checked.stopped.clear()
    checked._config[CONFIG_RAW_COMMAND] = "ffmpeg -i rtsp://cam out.mp4"
    checked.recorder_was_restarted(1)
    checked.stream.check_format_again.assert_not_called()
