"""Tests for tns.components.ffmpeg.pipe."""

from __future__ import annotations

import logging
import shutil
import subprocess as sp
import time
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest

from tns.components.ffmpeg.pipe import FFmpegPipe, startup_decode_level_func
from tns.helpers.platform import is_windows
from tns.watchdog.subprocess_watchdog import SubprocessWatchDog

if TYPE_CHECKING:
    from pathlib import Path

LOGGER = logging.getLogger(__name__)


def test_start_without_segment_command_starts_only_decoder() -> None:
    """No substream configured means no segment process."""
    with (
        patch("tns.components.ffmpeg.pipe.RestartablePopen") as popen,
        patch("tns.components.ffmpeg.pipe.LogPipe"),
    ):
        pipe = FFmpegPipe("cam", LOGGER, 10, decoder_command=["ffmpeg", "-i", "x"])
        pipe.start()

    assert popen.call_count == 1
    assert popen.call_args.args[0] == ["ffmpeg", "-i", "x"]
    assert popen.call_args.kwargs["name"] == "tns.camera.cam.pipe"
    assert popen.call_args.kwargs["register"] is False
    assert pipe.segment_process is None


def test_start_with_segment_command_starts_both() -> None:
    """Segment process starts first, then the decoder."""
    with (
        patch("tns.components.ffmpeg.pipe.RestartablePopen") as popen,
        patch("tns.components.ffmpeg.pipe.LogPipe"),
    ):
        pipe = FFmpegPipe(
            "cam",
            LOGGER,
            10,
            decoder_command=["ffmpeg", "-i", "x"],
            segment_command=["ffmpeg", "-i", "seg"],
        )
        pipe.start()

    assert popen.call_count == 2
    assert popen.call_args_list[0].kwargs["name"] == "tns.camera.cam.segments"
    assert popen.call_args_list[1].kwargs["name"] == "tns.camera.cam.pipe"


@pytest.mark.parametrize(
    ("segment_command", "expected_popen_count"),
    [
        pytest.param(None, 1, id="single_stream"),
        pytest.param(["ffmpeg", "-i", "seg"], 2, id="substream"),
    ],
)
def test_start_keeps_ffmpeg_in_the_frame_reader_process_group(
    segment_command: list[str] | None, expected_popen_count: int
) -> None:
    """Ffmpeg must stay in the process group of the frame reader.

    The pipe runs inside the frame reader process, which is the only holder of a
    handle on the FFmpeg processes. Giving them their own session would make them
    unreachable, and they would keep running when the frame reader is killed.
    """
    with (
        patch("tns.components.ffmpeg.pipe.RestartablePopen") as popen,
        patch("tns.components.ffmpeg.pipe.LogPipe"),
    ):
        pipe = FFmpegPipe(
            "cam",
            LOGGER,
            10,
            decoder_command=["ffmpeg", "-i", "x"],
            segment_command=segment_command,
        )
        pipe.start()

    assert popen.call_count == expected_popen_count
    for call in popen.call_args_list:
        assert call.kwargs["start_new_session"] is False


def test_read_returns_requested_number_of_bytes() -> None:
    """read() forwards the frame size to the decoder stdout."""
    with (
        patch("tns.components.ffmpeg.pipe.RestartablePopen") as popen,
        patch("tns.components.ffmpeg.pipe.LogPipe"),
    ):
        popen.return_value.stdout.read.return_value = b"1234"
        pipe = FFmpegPipe("cam", LOGGER, 10, decoder_command=["ffmpeg"])
        pipe.start()
        assert pipe.read(4) == b"1234"
        popen.return_value.stdout.read.assert_called_once_with(4)


def test_read_swallows_errors() -> None:
    """A read error must not kill the frame reader loop."""
    with (
        patch("tns.components.ffmpeg.pipe.RestartablePopen") as popen,
        patch("tns.components.ffmpeg.pipe.LogPipe"),
    ):
        popen.return_value.stdout.read.side_effect = OSError("boom")
        pipe = FFmpegPipe("cam", LOGGER, 10, decoder_command=["ffmpeg"])
        pipe.start()
        assert pipe.read(4) is None


def test_poll_returns_none_before_start() -> None:
    """Polling before start() must not raise."""
    pipe = FFmpegPipe("cam", LOGGER, 10, decoder_command=["ffmpeg"])
    assert pipe.poll() is None


def test_close_terminates_and_kills_on_timeout() -> None:
    """A stubborn ffmpeg process gets killed after the terminate timeout."""
    with (
        patch("tns.components.ffmpeg.pipe.RestartablePopen") as popen,
        patch("tns.components.ffmpeg.pipe.LogPipe"),
    ):
        process = popen.return_value
        process.communicate.side_effect = [sp.TimeoutExpired("ffmpeg", 5), None]
        pipe = FFmpegPipe("cam", LOGGER, 10, decoder_command=["ffmpeg"])
        pipe.start()
        pipe.close()

    process.terminate.assert_called_once()
    process.kill.assert_called_once()


def test_start_sets_windows_process_group_flags_when_on_windows() -> None:
    """On Windows, FFmpeg is isolated from raw console CTRL_C_EVENT."""
    with (
        patch("tns.components.ffmpeg.pipe.is_windows", return_value=True),
        patch("tns.components.ffmpeg.pipe.RestartablePopen") as popen,
        patch("tns.components.ffmpeg.pipe.LogPipe"),
    ):
        pipe = FFmpegPipe(
            "cam",
            LOGGER,
            10,
            decoder_command=["ffmpeg", "-i", "x"],
            segment_command=["ffmpeg", "-i", "seg"],
        )
        pipe.start()

    expected_flags = getattr(sp, "CREATE_NO_WINDOW", 0) | getattr(
        sp, "CREATE_NEW_PROCESS_GROUP", 0
    )
    assert popen.call_count == 2
    for call in popen.call_args_list:
        assert call.kwargs["start_new_session"] is False
        if expected_flags:
            assert call.kwargs["creationflags"] == expected_flags


def test_close_is_idempotent() -> None:
    """Calling close() concurrently or twice terminates the process once."""
    with (
        patch("tns.components.ffmpeg.pipe.RestartablePopen") as popen,
        patch("tns.components.ffmpeg.pipe.LogPipe"),
    ):
        process = popen.return_value
        pipe = FFmpegPipe("cam", LOGGER, 10, decoder_command=["ffmpeg"])
        pipe.start()
        pipe.close()
        pipe.close()

    process.terminate.assert_called_once()


def test_recorder_is_started_again_with_the_command_of_the_moment() -> None:
    """The decoder keeps running, so object detection notices nothing."""
    streams = ["main", "sub", "main"]
    with (
        patch("tns.components.ffmpeg.pipe.RestartablePopen") as popen,
        patch("tns.components.ffmpeg.pipe.LogPipe"),
    ):
        pipe = FFmpegPipe(
            "cam",
            LOGGER,
            10,
            decoder_command=["ffmpeg", "decode"],
            segment_command=lambda: ["ffmpeg", streams.pop(0)],
        )
        # Not running yet, so there is nothing to start again
        pipe.restart_segment_process()
        pipe.start()
        assert popen.call_args_list[0].args[0] == ["ffmpeg", "main"]
        recorder = pipe.segment_process
        pipe.restart_segment_process()
        recorder.restart_with.assert_called_once_with(["ffmpeg", "sub"], b"q")
        assert popen.call_count == 2
        recorder.terminate.assert_not_called()

        pipe.close()
        pipe.restart_segment_process()
        recorder.restart_with.assert_called_once()
        assert streams == ["main"]


def test_decoder_is_started_again_without_touching_the_recorder() -> None:
    """Trouble with the sub stream must not interrupt the recording."""
    with (
        patch("tns.components.ffmpeg.pipe.RestartablePopen") as popen,
        patch("tns.components.ffmpeg.pipe.LogPipe") as log_pipe,
    ):
        recorder, first, second, third = (MagicMock() for _ in range(4))
        popen.side_effect = [recorder, first, second, third]
        pipe = FFmpegPipe(
            "cam",
            LOGGER,
            10,
            decoder_command=["ffmpeg", "keyframes"],
            segment_command=["ffmpeg", "record"],
        )
        # Not running yet, so there is nothing to start again
        pipe.restart_decoder()
        popen.assert_not_called()

        pipe.start()
        pipe.restart_decoder()
        first.terminate.assert_called_once()
        assert popen.call_args.args[0] == ["ffmpeg", "keyframes"]
        pipe.restart_decoder(["ffmpeg", "all frames"])
        second.terminate.assert_called_once()
        assert popen.call_args.args[0] == ["ffmpeg", "all frames"]
        assert popen.call_args.kwargs["name"] == "tns.camera.cam.pipe"

        third.poll.return_value = 5
        assert pipe.poll() == 5
        recorder.terminate.assert_not_called()
        assert pipe.segment_process is recorder
        log_pipe.assert_called_once()

        pipe.close()
        recorder.terminate.assert_called_once()
        third.terminate.assert_called_once()
        # The camera is being stopped by another thread
        pipe.restart_decoder()
        assert popen.call_count == 4


def test_every_start_of_the_decoder_may_complain_for_a_while() -> None:
    """A decoder that joins a stream in the middle of a picture reports errors."""
    line = "[h264 @ 000001] non-existing PPS 0 referenced"
    with (
        patch("tns.components.ffmpeg.pipe.RestartablePopen"),
        patch("tns.components.ffmpeg.pipe.LogPipe") as log_pipe,
    ):
        pipe = FFmpegPipe("cam", LOGGER, logging.ERROR, decoder_command=["ffmpeg"])
        pipe.start()
        level = log_pipe.call_args.kwargs["output_level_func"]
        assert level(line) == (logging.DEBUG, line)
        pipe._decoder_started_at -= 60
        assert level(line) == (logging.ERROR, line)
        pipe.restart_decoder()
        assert level(line) == (logging.DEBUG, line)


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is required")
def test_switching_the_stream_keeps_the_unfinished_piece(tmp_path: Path) -> None:
    """The recorder closes the piece it is writing, and only one copy is running."""

    def command(name: str) -> list[str]:
        init = f"{name}_init.mp4"
        return (
            ["ffmpeg", "-v", "error", "-re", "-f", "lavfi", "-i", "testsrc=r=10"]
            + ["-c:v", "libx264", "-preset", "ultrafast", "-g", "10", "-f", "hls"]
            + ["-hls_time", "60", "-hls_segment_type", "fmp4"]
            + ["-hls_fmp4_init_filename"]
            + [str(tmp_path / init) if is_windows() else init]
            + ["-hls_segment_filename", str(tmp_path / f"{name}%d.m4s")]
            + [str(tmp_path / f"{name}.m3u8")]
        )

    streams = ["main", "sub"]
    items = SubprocessWatchDog.registered_items
    pipe = FFmpegPipe(
        "cam",
        LOGGER,
        logging.ERROR,
        segment_command=lambda: command(streams.pop(0)),
    )
    try:
        pipe.start()
        assert pipe.segment_process is not None
        first = pipe.segment_process.subprocess
        time.sleep(3)
        pipe.restart_segment_process()
        assert first is not None
        assert first.poll() is not None
        assert "#EXTINF" in (tmp_path / "main.m3u8").read_text()
        assert pipe.segment_process.subprocess is not first
        time.sleep(3)
        assert pipe.segment_process.poll() is None
    finally:
        pipe.close()
        SubprocessWatchDog.registered_items = items
    video = tmp_path / "main.mp4"
    video.write_bytes(
        (tmp_path / "main_init.mp4").read_bytes()
        + (tmp_path / "main0.m4s").read_bytes()
    )
    frames = sp.run(
        ["ffprobe", "-v", "error", "-count_packets", "-show_entries"]
        + ["stream=nb_read_packets", "-of", "csv=p=0", str(video)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert int(frames.strip().strip(",")) >= 15


def test_startup_decoder_noise_is_debug_only_during_grace() -> None:
    """Mid-picture join errors are DEBUG at startup and ERROR afterwards."""
    now = {"t": 100.0}
    level = startup_decode_level_func(
        logging.ERROR, started_at=100.0, grace_seconds=15.0, clock=lambda: now["t"]
    )
    line = "[h264 @ 00000274ba8f5e00] cabac_init_idc 4 overflow"
    assert level(line) == (logging.DEBUG, line)
    assert level("[hevc @ 0x55] Could not find ref with POC 3")[0] == logging.DEBUG
    other = "[rtsp @ 0x55] method SETUP failed: 461 Unsupported Transport"
    assert level(other) == (logging.ERROR, other)

    now["t"] = 116.0
    assert level(line) == (logging.ERROR, line)
