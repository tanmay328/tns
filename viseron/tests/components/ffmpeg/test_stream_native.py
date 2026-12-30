"""Native Windows/Ubuntu parity tests for FFmpeg camera and stream."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess as sp
from dataclasses import replace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from tns.components.ffmpeg.camera import get_default_hwaccel_args
from tns.components.ffmpeg.const import (
    CONFIG_AUDIO_CODEC,
    CONFIG_CODEC,
    CONFIG_FFMPEG_LOGLEVEL,
    CONFIG_FFMPEG_RECOVERABLE_ERRORS,
    CONFIG_FFPROBE_LOGLEVEL,
    CONFIG_FPS,
    CONFIG_GLOBAL_ARGS,
    CONFIG_HEIGHT,
    CONFIG_HOST,
    CONFIG_HWACCEL_ARGS,
    CONFIG_INPUT_ARGS,
    CONFIG_PASSWORD,
    CONFIG_PATH,
    CONFIG_PIX_FMT,
    CONFIG_PORT,
    CONFIG_PROTOCOL,
    CONFIG_RAW_COMMAND,
    CONFIG_RECORDER,
    CONFIG_RECORDER_AUDIO_CODEC,
    CONFIG_RECORDER_AUDIO_FILTERS,
    CONFIG_RECORDER_CODEC,
    CONFIG_RECORDER_OUPTUT_ARGS,
    CONFIG_RECORDER_TIMESTAMPS,
    CONFIG_RECORDER_VIDEO_FILTERS,
    CONFIG_RTSP_TRANSPORT,
    CONFIG_STREAM_FORMAT,
    CONFIG_SUBSTREAM,
    CONFIG_USERNAME,
    CONFIG_VIDEO_FILTERS,
    CONFIG_WIDTH,
    DEFAULT_CODEC,
    DEFAULT_FFMPEG_LOGLEVEL,
    DEFAULT_FFPROBE_LOGLEVEL,
    DEFAULT_GLOBAL_ARGS,
    DEFAULT_HWACCEL_ARGS,
    DEFAULT_INPUT_ARGS,
    DEFAULT_PROTOCOL,
    DEFAULT_RAW_COMMAND,
    DEFAULT_RECORDER_AUDIO_CODEC,
    DEFAULT_RECORDER_AUDIO_FILTERS,
    DEFAULT_RECORDER_OUTPUT_ARGS,
    DEFAULT_RECORDER_VIDEO_FILTERS,
    DEFAULT_RTSP_TRANSPORT,
    DEFAULT_STREAM_FORMAT,
    DEFAULT_VIDEO_FILTERS,
    ENV_FFMPEG_PATH,
    ENV_HWACCEL_BACKEND,
    HWACCEL_CUDA,
    HWACCEL_D3D11VA,
    HWACCEL_DXVA2,
    HWACCEL_QSV,
    HWACCEL_VAAPI,
    ORIN_RAWVIDEO_OUTPUT,
)
from tns.components.ffmpeg.pipe import FFmpegPipe
from tns.components.ffmpeg.stream import _SILENCE, FFprobe, Stream
from tns.const import (
    ENV_CUDA_SUPPORTED,
    ENV_FFMPEG_BACKEND,
    ENV_VAAPI_SUPPORTED,
)
from tns.helpers.platform import find_ffmpeg_binary, find_ffprobe_binary
from tns.helpers.validators import UNDEFINED

from tests.common import MockCamera

FFMPEG = find_ffmpeg_binary() or "ffmpeg"
FFPROBE = find_ffprobe_binary() or "ffprobe"


def _build_stream_config(substream: bool = False) -> dict[str, Any]:
    config: dict[str, Any] = {
        CONFIG_HOST: "192.168.1.10",
        CONFIG_PORT: 554,
        CONFIG_PATH: "/stream1",
        CONFIG_USERNAME: "user",
        CONFIG_PASSWORD: "password",
        CONFIG_PROTOCOL: DEFAULT_PROTOCOL,
        CONFIG_STREAM_FORMAT: DEFAULT_STREAM_FORMAT,
        CONFIG_WIDTH: 1920,
        CONFIG_HEIGHT: 1080,
        CONFIG_FPS: 15,
        CONFIG_INPUT_ARGS: DEFAULT_INPUT_ARGS,
        CONFIG_HWACCEL_ARGS: DEFAULT_HWACCEL_ARGS,
        CONFIG_CODEC: "h264",
        CONFIG_AUDIO_CODEC: "aac",
        CONFIG_RTSP_TRANSPORT: DEFAULT_RTSP_TRANSPORT,
        CONFIG_VIDEO_FILTERS: list(DEFAULT_VIDEO_FILTERS),
        CONFIG_PIX_FMT: "nv12",
        CONFIG_GLOBAL_ARGS: list(DEFAULT_GLOBAL_ARGS),
        CONFIG_FFMPEG_LOGLEVEL: DEFAULT_FFMPEG_LOGLEVEL,
        CONFIG_FFMPEG_RECOVERABLE_ERRORS: [],
        CONFIG_FFPROBE_LOGLEVEL: DEFAULT_FFPROBE_LOGLEVEL,
        CONFIG_RAW_COMMAND: DEFAULT_RAW_COMMAND,
        CONFIG_RECORDER: {
            CONFIG_RECORDER_CODEC: UNDEFINED,
            CONFIG_RECORDER_AUDIO_CODEC: DEFAULT_RECORDER_AUDIO_CODEC,
            CONFIG_RECORDER_VIDEO_FILTERS: list(DEFAULT_RECORDER_VIDEO_FILTERS),
            CONFIG_RECORDER_AUDIO_FILTERS: list(DEFAULT_RECORDER_AUDIO_FILTERS),
            CONFIG_RECORDER_OUPTUT_ARGS: list(DEFAULT_RECORDER_OUTPUT_ARGS),
        },
        CONFIG_SUBSTREAM: None,
    }
    if substream:
        config[CONFIG_SUBSTREAM] = {
            CONFIG_PROTOCOL: DEFAULT_PROTOCOL,
            CONFIG_STREAM_FORMAT: DEFAULT_STREAM_FORMAT,
            CONFIG_PORT: 554,
            CONFIG_PATH: "/stream2",
            CONFIG_WIDTH: 640,
            CONFIG_HEIGHT: 360,
            CONFIG_FPS: 15,
            CONFIG_INPUT_ARGS: DEFAULT_INPUT_ARGS,
            CONFIG_HWACCEL_ARGS: DEFAULT_HWACCEL_ARGS,
            CONFIG_CODEC: "h264",
            CONFIG_AUDIO_CODEC: "aac",
            CONFIG_RTSP_TRANSPORT: DEFAULT_RTSP_TRANSPORT,
            CONFIG_PIX_FMT: "nv12",
            CONFIG_RAW_COMMAND: DEFAULT_RAW_COMMAND,
        }
    return config


def test_stream_resolves_native_executables_without_symlinks(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """Native runs use find_ffmpeg_binary() and skip /home/abc/bin symlinks."""
    monkeypatch.delenv(ENV_FFMPEG_PATH, raising=False)
    monkeypatch.delenv(ENV_FFMPEG_BACKEND, raising=False)
    monkeypatch.setattr("tns.components.ffmpeg.stream.is_container", lambda: False)
    monkeypatch.setattr(
        "tns.components.ffmpeg.stream.find_ffmpeg_binary",
        lambda: r"C:\TNS\bin\ffmpeg.exe",
    )

    config = _build_stream_config(substream=True)
    camera = MockCamera(
        identifier="front_cam",
        temp_segments_folder=str(tmp_path),
        config={CONFIG_RECORDER: {CONFIG_RECORDER_OUPTUT_ARGS: []}},
    )

    with patch("tns.components.ffmpeg.stream.os.symlink") as mock_symlink:
        stream = Stream(config, camera, "front_cam")

    mock_symlink.assert_not_called()
    assert stream.build_command()[0] == r"C:\TNS\bin\ffmpeg.exe"
    assert stream.build_segment_command()[0] == r"C:\TNS\bin\ffmpeg.exe"


def test_stream_uses_container_symlink_when_in_container(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """Container mode symlinks /home/abc/bin/<alias> and uses it in commands."""
    monkeypatch.delenv(ENV_FFMPEG_PATH, raising=False)
    monkeypatch.delenv(ENV_FFMPEG_BACKEND, raising=False)
    monkeypatch.setattr("tns.components.ffmpeg.stream.is_container", lambda: True)
    monkeypatch.setattr(
        "tns.components.ffmpeg.stream.find_ffmpeg_binary",
        lambda: "/usr/bin/ffmpeg",
    )
    monkeypatch.setattr(
        "tns.components.ffmpeg.stream.os.path.isdir",
        lambda path: path == "/home/abc/bin",
    )
    monkeypatch.setattr(
        "tns.components.ffmpeg.stream.os.path.exists",
        lambda path: path.startswith("/home/abc/bin/"),
    )

    config = _build_stream_config(substream=True)
    camera = MockCamera(
        identifier="front_cam",
        temp_segments_folder=str(tmp_path),
        config={CONFIG_RECORDER: {CONFIG_RECORDER_OUPTUT_ARGS: []}},
    )

    with patch("tns.components.ffmpeg.stream.os.symlink") as mock_symlink:
        stream = Stream(config, camera, "front_cam")

    assert mock_symlink.call_count == 2
    assert stream.build_command()[0] == "/home/abc/bin/ffmpeg_front_cam"
    assert stream.build_segment_command()[0] == "/home/abc/bin/ffmpeg_front_cam_seg"


@pytest.mark.parametrize(
    ("resolved_ffprobe", "expected_executable"),
    [
        (r"C:\TNS\bin\ffprobe.exe", r"C:\TNS\bin\ffprobe.exe"),
        (None, "ffprobe"),
    ],
)
def test_ffprobe_run_ffprobe_uses_find_ffprobe_binary(
    monkeypatch: pytest.MonkeyPatch,
    resolved_ffprobe: str | None,
    expected_executable: str,
) -> None:
    """FFprobe resolves its binary via find_ffprobe_binary() with safe fallback."""
    monkeypatch.setattr(
        "tns.components.ffmpeg.stream.find_ffprobe_binary",
        lambda: resolved_ffprobe,
    )
    config = _build_stream_config()
    ffprobe = FFprobe(config, "front_cam", 1)

    mock_pipe = MagicMock()
    mock_pipe.communicate.return_value = (b'{"streams": []}', b"")

    with (
        patch("tns.components.ffmpeg.stream.LogPipe"),
        patch(
            "tns.components.ffmpeg.stream.RestartablePopen", return_value=mock_pipe
        ) as popen,
        patch("tns.components.ffmpeg.stream.get_device", return_value=None),
    ):
        output = ffprobe.run_ffprobe("rtsp://192.168.1.10:554/stream1", config)

    assert output == {"streams": []}
    assert popen.call_args.args[0][0] == expected_executable


@pytest.mark.parametrize(
    ("windows", "sub_stream", "expected_pattern", "init_name", "playlist"),
    [
        (True, False, "%Y%m%d%H%M%S_%%04d.m4s", "init.mp4", "index.m3u8"),
        (False, False, "%s_%%04d.m4s", "init.mp4", "index.m3u8"),
        (True, True, "%Y%m%d%H%M%S_%%04d_sd.m4s", "init_sd.mp4", "index_sd.m3u8"),
        (False, True, "%s_%%04d_sd.m4s", "init_sd.mp4", "index_sd.m3u8"),
    ],
)
def test_segment_args_strftime_pattern_by_platform(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    windows: bool,
    sub_stream: bool,
    expected_pattern: str,
    init_name: str,
    playlist: str,
) -> None:
    """Windows uses %Y%m%d%H%M%S.m4s instead of MSVCRT-unsupported %s.m4s.

    Nothing of the substream overwrites a file that belongs to the mainstream.
    """
    monkeypatch.setattr("tns.components.ffmpeg.stream.is_windows", lambda: windows)
    monkeypatch.setattr("tns.components.ffmpeg.stream.is_container", lambda: False)
    monkeypatch.delenv(ENV_FFMPEG_BACKEND, raising=False)

    config = _build_stream_config()
    camera = MockCamera(
        identifier="front_cam",
        temp_segments_folder=str(tmp_path),
        config={CONFIG_RECORDER: {CONFIG_RECORDER_OUPTUT_ARGS: []}},
    )
    stream = Stream(config, camera, "front_cam")
    stream._substream = replace(stream._mainstream, url="rtsp://front_cam/sub")
    stream.records_sub_stream = sub_stream
    args = stream.segment_args()

    strftime_idx = args.index("-strftime")
    assert args[strftime_idx + 1] == "1"
    segment_filename_idx = args.index("-hls_segment_filename")
    assert args[segment_filename_idx + 1] == os.path.join(
        str(tmp_path), expected_pattern
    )
    init_idx = args.index("-hls_fmp4_init_filename")
    expected_init = os.path.join(str(tmp_path), init_name) if windows else init_name
    assert args[init_idx + 1] == expected_init
    assert args[-1] == os.path.join(str(tmp_path), playlist)


@pytest.mark.parametrize(
    ("main_sound", "sub_sound", "recorder_codec", "sub_stream", "expected"),
    [
        ("aac", "aac", DEFAULT_RECORDER_AUDIO_CODEC, True, ["-c:a", "copy"]),
        ("aac", None, DEFAULT_RECORDER_AUDIO_CODEC, True, "silence"),
        ("pcm_alaw", None, DEFAULT_RECORDER_AUDIO_CODEC, True, "silence"),
        ("aac", None, "copy", True, "silence"),
        (None, "aac", DEFAULT_RECORDER_AUDIO_CODEC, True, ["-an"]),
        (None, None, DEFAULT_RECORDER_AUDIO_CODEC, True, ["-an"]),
        # The user does not want any sound
        ("aac", None, None, True, ["-an"]),
        ("aac", "aac", None, True, ["-an"]),
        ("aac", None, DEFAULT_RECORDER_AUDIO_CODEC, False, ["-c:a", "copy"]),
        (None, "aac", DEFAULT_RECORDER_AUDIO_CODEC, False, ["-an"]),
    ],
)
def test_sub_stream_is_saved_with_the_tracks_of_the_main_stream(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    main_sound: str | None,
    sub_sound: str | None,
    recorder_codec: str | None,
    sub_stream: bool,
    expected: list[str] | str,
) -> None:
    """A browser stops playing where the sound of a recording begins or ends."""
    monkeypatch.setattr("tns.components.ffmpeg.stream.is_container", lambda: False)
    config = _build_stream_config()
    config[CONFIG_RECORDER][CONFIG_RECORDER_AUDIO_CODEC] = recorder_codec
    config[CONFIG_RECORDER][CONFIG_RECORDER_TIMESTAMPS] = "arrival"
    camera = MockCamera(identifier="front_cam", temp_segments_folder=str(tmp_path))
    stream = Stream(config, camera, "front_cam")
    stream._substream = replace(
        stream._mainstream, url="rtsp://front_cam/sub", audio_codec=sub_sound
    )
    stream._mainstream = replace(stream._mainstream, audio_codec=main_sound)
    stream.records_sub_stream = sub_stream

    command = stream.build_segment_command()

    has_silence = any(arg.startswith("anullsrc") for arg in command)
    assert has_silence is (expected == "silence")
    sound = "0:a:0?"
    if expected == "silence":
        expected = ["-c:a", "aac", "-shortest"]
        sound = "1:a:0"
        assert command.count("-i") == 2
        # Inputs have to come before the options of the output
        assert command.index("lavfi") < command.index("hls")
    # Without a picture FFmpeg has to stop, instead of recording the sound alone
    assert [
        command[index + 1] for index, arg in enumerate(command) if arg == "-map"
    ] == ["0:v:0", sound]
    assert stream.recorder_audio_args() == expected
    start = command.index(expected[0], command.index("hls"))
    assert command[start : start + len(expected)] == expected


def test_own_choice_of_streams_is_kept(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """Nothing is recorded twice when the user picks the streams."""
    monkeypatch.setattr("tns.components.ffmpeg.stream.is_container", lambda: False)
    config = _build_stream_config()
    config[CONFIG_RECORDER][CONFIG_RECORDER_OUPTUT_ARGS] = ["-map", "0:v:1"]
    camera = MockCamera(identifier="front_cam", temp_segments_folder=str(tmp_path))
    assert Stream(config, camera, "front_cam").segment_args().count("-map") == 1


def test_whatever_records_keeps_the_first_seconds(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """Only motion detection wants to be up to date from the first frame on.

    Converted video needs an FFmpeg that writes into the file when a frame arrived.
    """
    monkeypatch.setattr("tns.components.ffmpeg.stream.is_container", lambda: False)
    camera = MockCamera(identifier="front_cam", temp_segments_folder=str(tmp_path))
    with_sub_stream = Stream(_build_stream_config(substream=True), camera, "front_cam")
    assert "nobuffer" in " ".join(with_sub_stream.build_command())
    assert "nobuffer" not in " ".join(with_sub_stream.build_segment_command())
    # Here the same process records and detects
    only_main_stream = Stream(_build_stream_config(), camera, "front_cam")
    assert "nobuffer" not in " ".join(only_main_stream.build_command())

    config = _build_stream_config(substream=True)
    config[CONFIG_RECORDER][CONFIG_RECORDER_CODEC] = "h264_nvenc"
    converted = Stream(config, camera, "front_cam")
    for knows_times in (True, False):
        monkeypatch.setattr(
            "tns.components.ffmpeg.stream.ffmpeg_knows_arrival_times",
            lambda _path, knows=knows_times: knows,
        )
        command = " ".join(converted.build_segment_command())
        assert ("nobuffer" in command) is not knows_times
        assert ("-copyts" in command) is knows_times
        assert ("-output_ts_offset" in command) is knows_times


@pytest.mark.skipif(shutil.which(FFMPEG) is None, reason="ffmpeg is required")
def test_recorder_with_silent_track_stops_when_the_camera_does(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """Silence has no end. Without a limit it would go on and fill the disk."""
    monkeypatch.setattr("tns.components.ffmpeg.stream.is_container", lambda: False)
    camera = MockCamera(identifier="front_cam", temp_segments_folder=str(tmp_path))
    stream = Stream(_build_stream_config(), camera, "front_cam")
    stream._substream = replace(stream._mainstream, audio_codec=None)
    stream.records_sub_stream = True
    video, recording = str(tmp_path / "video.mp4"), str(tmp_path / "recording.mp4")
    quiet = [FFMPEG, "-v", "error", "-y"]
    sp.run(
        [*quiet, "-f", "lavfi", "-i", "testsrc2=s=176x144:r=10:d=3", video],
        check=True,
        timeout=30,
    )

    sp.run(
        [
            *(*quiet, "-i", video, *_SILENCE, "-c:v", "copy"),
            *(*stream.recorder_audio_args(), recording),
        ],
        check=True,
        timeout=30,
    )

    probed = sp.run(
        [
            *(FFPROBE, "-v", "error", "-show_entries", "stream=codec_name,duration"),
            *("-of", "csv=p=0", recording),
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    ).stdout.split()
    lengths = {
        codec: float(length) for codec, length in (line.split(",") for line in probed)
    }
    assert lengths == {
        "h264": pytest.approx(3.0, abs=0.1),
        "aac": pytest.approx(3.0, abs=0.2),
    }


@pytest.mark.parametrize(
    (
        "hwaccel_backend",
        "cuda_supported",
        "vaapi_supported",
        "windows",
        "render_device_exists",
        "expected",
    ),
    [
        ("d3d11va", None, None, True, False, HWACCEL_D3D11VA),
        ("dxva2", None, None, True, False, HWACCEL_DXVA2),
        ("cuda", None, None, True, False, HWACCEL_CUDA),
        ("qsv", None, None, False, False, HWACCEL_QSV),
        ("vaapi", None, None, True, True, DEFAULT_HWACCEL_ARGS),
        ("vaapi", None, None, False, False, DEFAULT_HWACCEL_ARGS),
        ("vaapi", None, None, False, True, HWACCEL_VAAPI),
        ("cpu", None, "true", False, True, DEFAULT_HWACCEL_ARGS),
        ("none", None, "true", False, True, DEFAULT_HWACCEL_ARGS),
        (None, None, "true", True, True, DEFAULT_HWACCEL_ARGS),
        (None, None, "true", False, False, DEFAULT_HWACCEL_ARGS),
        (None, None, "true", False, True, HWACCEL_VAAPI),
        (None, "true", "true", False, True, DEFAULT_HWACCEL_ARGS),
        (None, None, None, True, False, DEFAULT_HWACCEL_ARGS),
        (None, None, None, False, False, DEFAULT_HWACCEL_ARGS),
    ],
)
def test_get_default_hwaccel_args(
    monkeypatch: pytest.MonkeyPatch,
    hwaccel_backend: str | None,
    cuda_supported: str | None,
    vaapi_supported: str | None,
    windows: bool,
    render_device_exists: bool,
    expected: list[str],
) -> None:
    """Hardware accel selection honors OS guards and falls back to CPU cleanly."""
    for var, val in (
        (ENV_HWACCEL_BACKEND, hwaccel_backend),
        (ENV_CUDA_SUPPORTED, cuda_supported),
        (ENV_VAAPI_SUPPORTED, vaapi_supported),
    ):
        if val is None:
            monkeypatch.delenv(var, raising=False)
        else:
            monkeypatch.setenv(var, val)

    monkeypatch.setattr("tns.components.ffmpeg.camera.is_windows", lambda: windows)
    monkeypatch.setattr(
        "tns.components.ffmpeg.camera.os.path.exists",
        lambda path: render_device_exists if path == "/dev/dri/renderD128" else False,
    )

    assert get_default_hwaccel_args() == expected


def test_get_decoder_codec_hwaccel_backend_cuda(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TNS_HWACCEL_BACKEND=cuda enables CUDA CUVID decoder codec mapping."""
    monkeypatch.delenv(ENV_CUDA_SUPPORTED, raising=False)
    monkeypatch.setenv(ENV_HWACCEL_BACKEND, "cuda")

    stream = Stream.__new__(Stream)
    stream._ffmpeg_backend = None
    config = {CONFIG_CODEC: DEFAULT_CODEC, CONFIG_STREAM_FORMAT: "rtsp"}
    assert stream.get_decoder_codec(config, "h264") == ["-c:v", "h264_cuvid"]
    assert stream.get_decoder_codec(config, "hevc") == ["-c:v", "hevc_cuvid"]


def test_ffmpeg_pipe_rawvideo_fd_rejected_on_windows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """jetson_orin_r39 rawvideo FD transport fails cleanly on Windows."""
    monkeypatch.setattr("tns.components.ffmpeg.pipe.is_windows", lambda: True)
    pipe = FFmpegPipe(
        "cam",
        logging.getLogger(__name__),
        logging.INFO,
        decoder_command=["ffmpeg", ORIN_RAWVIDEO_OUTPUT],
        dedicated_rawvideo_fd=True,
    )

    with pytest.raises(RuntimeError, match="not supported on Windows"):
        pipe._start_decoder_with_rawvideo_fd()


def test_camera_input_args_omit_removed_ffmpeg_vsync() -> None:
    """FFmpeg 8/9+ removed -vsync; CAMERA_INPUT_ARGS must not pass it."""
    from tns.components.ffmpeg.const import (  # noqa: PLC0415
        CAMERA_INPUT_ARGS as FFMPEG_CAMERA_INPUT_ARGS,
    )
    from tns.const import CAMERA_INPUT_ARGS as CORE_CAMERA_INPUT_ARGS  # noqa: PLC0415

    assert "-vsync" not in FFMPEG_CAMERA_INPUT_ARGS
    assert "-vsync" not in CORE_CAMERA_INPUT_ARGS
