"""Tests for global FFmpeg hwaccel probe, CPU fallback, nokey, and scale=640:-2."""

from __future__ import annotations

import logging
import queue
import subprocess as sp
import threading
import time
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from tns.components.ffmpeg.camera import Camera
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
    CONFIG_RECORD_ONLY,
    CONFIG_RECORDER,
    CONFIG_RECORDER_AUDIO_CODEC,
    CONFIG_RECORDER_AUDIO_FILTERS,
    CONFIG_RECORDER_CODEC,
    CONFIG_RECORDER_OUPTUT_ARGS,
    CONFIG_RECORDER_VIDEO_FILTERS,
    CONFIG_RTSP_TRANSPORT,
    CONFIG_SKIP_NON_KEYFRAMES,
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
    ENV_HWACCEL_BACKEND,
)
from tns.components.ffmpeg.frame_reader import (
    FrameReaderConfig,
    run_frame_reader_thread,
)
from tns.components.ffmpeg.hwaccel_probe import (
    HwaccelResolution,
    get_global_hwaccel_fallback_reason,
    is_global_hwaccel_disabled,
    probe_host_hwaccel_backend,
    reset_global_hwaccel_state,
    resolve_effective_hwaccel,
    trigger_global_hwaccel_fallback,
)
from tns.components.ffmpeg.stream import Stream
from tns.const import ENV_CUDA_SUPPORTED, ENV_FFMPEG_BACKEND
from tns.helpers.validators import UNDEFINED

from tests.common import MockCamera


@pytest.fixture(autouse=True)
def _clean_hwaccel_state(monkeypatch: pytest.MonkeyPatch) -> None:
    """Reset global hwaccel state and env overrides around every test."""
    monkeypatch.delenv(ENV_HWACCEL_BACKEND, raising=False)
    monkeypatch.delenv(ENV_CUDA_SUPPORTED, raising=False)
    monkeypatch.delenv(ENV_FFMPEG_BACKEND, raising=False)
    reset_global_hwaccel_state()
    yield
    reset_global_hwaccel_state()


def _make_config(
    *,
    width: int = 1920,
    height: int = 1080,
    fps: int = 15,
    codec: str = "h264",
    stream_format: str = DEFAULT_STREAM_FORMAT,
    substream: bool = False,
    substream_width: int = 640,
    substream_height: int = 360,
    substream_codec: str = "h264",
    skip_non_keyframes: str | bool = "auto",
    video_filters: list[str] | None = None,
    record_only: bool = False,
    hwaccel_args: list[str] | None = None,
) -> dict[str, Any]:
    config: dict[str, Any] = {
        CONFIG_HOST: "192.168.1.20",
        CONFIG_PORT: 554,
        CONFIG_PATH: "/cam/main",
        CONFIG_USERNAME: "admin",
        CONFIG_PASSWORD: "secret",
        CONFIG_PROTOCOL: DEFAULT_PROTOCOL,
        CONFIG_STREAM_FORMAT: stream_format,
        CONFIG_WIDTH: width,
        CONFIG_HEIGHT: height,
        CONFIG_FPS: fps,
        CONFIG_INPUT_ARGS: DEFAULT_INPUT_ARGS,
        CONFIG_HWACCEL_ARGS: list(hwaccel_args or DEFAULT_HWACCEL_ARGS),
        CONFIG_CODEC: codec,
        CONFIG_AUDIO_CODEC: "aac",
        CONFIG_RTSP_TRANSPORT: DEFAULT_RTSP_TRANSPORT,
        CONFIG_VIDEO_FILTERS: list(video_filters or DEFAULT_VIDEO_FILTERS),
        CONFIG_PIX_FMT: "nv12",
        CONFIG_GLOBAL_ARGS: list(DEFAULT_GLOBAL_ARGS),
        CONFIG_FFMPEG_LOGLEVEL: DEFAULT_FFMPEG_LOGLEVEL,
        CONFIG_FFMPEG_RECOVERABLE_ERRORS: [],
        CONFIG_FFPROBE_LOGLEVEL: DEFAULT_FFPROBE_LOGLEVEL,
        CONFIG_RAW_COMMAND: DEFAULT_RAW_COMMAND,
        CONFIG_SKIP_NON_KEYFRAMES: skip_non_keyframes,
        CONFIG_RECORD_ONLY: record_only,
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
            CONFIG_STREAM_FORMAT: stream_format,
            CONFIG_PORT: 554,
            CONFIG_PATH: "/cam/sub",
            CONFIG_WIDTH: substream_width,
            CONFIG_HEIGHT: substream_height,
            CONFIG_FPS: fps,
            CONFIG_INPUT_ARGS: DEFAULT_INPUT_ARGS,
            CONFIG_HWACCEL_ARGS: list(hwaccel_args or DEFAULT_HWACCEL_ARGS),
            CONFIG_CODEC: substream_codec,
            CONFIG_AUDIO_CODEC: "aac",
            CONFIG_RTSP_TRANSPORT: DEFAULT_RTSP_TRANSPORT,
            CONFIG_VIDEO_FILTERS: [],
            CONFIG_PIX_FMT: "nv12",
            CONFIG_RAW_COMMAND: DEFAULT_RAW_COMMAND,
            CONFIG_SKIP_NON_KEYFRAMES: skip_non_keyframes,
        }
    return config


def _make_vis(*domains_configured: str, camera_id: str = "cam1") -> MagicMock:
    vis = MagicMock()
    vis.data = {}
    vis.config = {}
    vis.domain_registry.is_configured.side_effect = (
        lambda domain, identifier: (
            identifier == camera_id and domain in domains_configured
        )
    )
    return vis


def test_probe_runs_once_globally_across_16_cameras_and_honors_overrides(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Startup hwaccel probe runs once across 16 resolutions and honors overrides."""
    monkeypatch.setattr("tns.components.ffmpeg.hwaccel_probe.is_windows", lambda: True)
    calls: list[list[str]] = []

    def _fake_run(cmd: list[str], **_kwargs: Any) -> sp.CompletedProcess[bytes]:
        calls.append(cmd)
        if "cuda" in cmd:
            return sp.CompletedProcess(cmd, 1, b"", b"Cannot load nvcuda.dll")
        if "d3d11va" in cmd:
            return sp.CompletedProcess(cmd, 0, b"\x00" * 6144, b"")
        return sp.CompletedProcess(cmd, 1, b"", b"unsupported")

    with patch("tns.components.ffmpeg.hwaccel_probe.sp.run", side_effect=_fake_run):
        resolutions = [resolve_effective_hwaccel("ffmpeg.exe", None) for _ in range(16)]

    # Exactly 2 subprocess calls total (cuda fail + d3d11va succeed), never 16x.
    assert len(calls) == 2
    assert all(
        res == HwaccelResolution("d3d11va", ["-hwaccel", "d3d11va"], auto_probed=True)
        for res in resolutions
    )

    # TNS_HWACCEL_BACKEND=cpu overrides cached auto-probe.
    monkeypatch.setenv(ENV_HWACCEL_BACKEND, "cpu")
    cpu_res = resolve_effective_hwaccel("ffmpeg.exe", None)
    assert cpu_res == HwaccelResolution("cpu", [], auto_probed=False)
    monkeypatch.delenv(ENV_HWACCEL_BACKEND)

    # Explicit per-camera hwaccel_args wins over auto-probe and env var.
    monkeypatch.setenv(ENV_HWACCEL_BACKEND, "cpu")
    explicit = resolve_effective_hwaccel("ffmpeg.exe", ["-hwaccel", "qsv"])
    assert explicit == HwaccelResolution("qsv", ["-hwaccel", "qsv"], auto_probed=False)


def test_linux_probe_checks_vaapi_render_node_and_timeout_falls_back_to_cpu(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Linux probe skips inaccessible VAAPI render node and survives timeout."""
    monkeypatch.setattr(
        "tns.components.ffmpeg.hwaccel_probe.is_windows", lambda: False
    )
    monkeypatch.setattr(
        "tns.components.ffmpeg.hwaccel_probe.os.path.exists",
        lambda path: path == "/dev/dri/renderD128",
    )
    monkeypatch.setattr(
        "tns.components.ffmpeg.hwaccel_probe.os.access",
        lambda _path, _mode: True,
    )

    def _fake_linux_run(cmd: list[str], **_kwargs: Any) -> sp.CompletedProcess[bytes]:
        if "cuda" in cmd:
            return sp.CompletedProcess(cmd, 1, b"", b"no cuda")
        if "vaapi" in cmd:
            return sp.CompletedProcess(cmd, 0, b"\x00" * 6144, b"")
        return sp.CompletedProcess(cmd, 1, b"", b"")

    with patch(
        "tns.components.ffmpeg.hwaccel_probe.sp.run", side_effect=_fake_linux_run
    ):
        assert probe_host_hwaccel_backend("ffmpeg") == "vaapi"

    reset_global_hwaccel_state()
    monkeypatch.setattr(
        "tns.components.ffmpeg.hwaccel_probe.os.access",
        lambda _path, _mode: False,
    )
    with patch(
        "tns.components.ffmpeg.hwaccel_probe.sp.run",
        side_effect=sp.TimeoutExpired(cmd="ffmpeg", timeout=2.5),
    ):
        assert probe_host_hwaccel_backend("ffmpeg") == "cpu"


def test_global_circuit_breaker_logs_once_and_disables_all_cameras(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """First camera tripping fallback warns once and disables auto-hwaccel globally."""
    with caplog.at_level(logging.WARNING):
        first = trigger_global_hwaccel_fallback("cam1", "d3d11va", "driver error")
        second = trigger_global_hwaccel_fallback("cam2", "d3d11va", "driver error")

    assert first is True
    assert second is False
    assert is_global_hwaccel_disabled() is True
    assert get_global_hwaccel_fallback_reason() == "driver error"
    warnings = [rec for rec in caplog.records if rec.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "ALL cameras" in warnings[0].message
    assert resolve_effective_hwaccel("ffmpeg", None) == HwaccelResolution(
        "cpu", [], auto_probed=False
    )


def test_single_camera_hwaccel_failure_trips_all_3_concurrent_cameras() -> None:
    """One camera failing hwaccel twice forces all 3 running cameras to CPU fallback."""
    decode_modes: dict[str, str] = {"cam1": "idle", "cam2": "idle", "cam3": "idle"}
    mode_events = {
        "cam1_fallback": threading.Event(),
        "cam2_fallback": threading.Event(),
        "cam3_fallback": threading.Event(),
    }
    swapped_commands: dict[str, list[list[str]]] = {"cam1": [], "cam2": [], "cam3": []}
    lock = threading.Lock()

    class _FakePipe:
        def __init__(
            self,
            camera_identifier: str,
            _logger: logging.Logger,
            _loglevel: int,
            decoder_command: list[str] | None = None,
            **_kwargs: Any,
        ) -> None:
            self.cam = camera_identifier
            self.cmd = list(decoder_command or [])
            with lock:
                swapped_commands[self.cam].append(self.cmd)
            self._exited = False

        def restart_decoder(self, command: list[str] | None = None) -> None:
            if command is not None:
                self.cmd = command
                with lock:
                    swapped_commands[self.cam].append(command)
            self._exited = False

        def start(self) -> None:
            self._exited = False

        def poll(self) -> int | None:
            return 1 if self._exited else None

        def read(self, _size: int) -> bytes | None:
            # Camera 1 fails whenever hwaccel command is active; succeeds on CPU.
            if self.cam == "cam1" and "-hwaccel" in self.cmd:
                self._exited = True
                return b""
            # Cameras 2 and 3 yield healthy frames on hwaccel without failing.
            time.sleep(0.01)
            return b"1234"

        def close(self) -> None:
            return None

    configs = {}
    queues: dict[str, queue.Queue[bytes]] = {}
    captures: dict[str, threading.Event] = {}
    decode_errors: dict[str, threading.Event] = {}
    stops: dict[str, threading.Event] = {}

    for cam_id in ("cam1", "cam2", "cam3"):
        def _make_cb(cid: str):
            def _cb(mode: str) -> None:
                with lock:
                    decode_modes[cid] = mode
                if mode == "cpu_fallback":
                    mode_events[f"{cid}_fallback"].set()

            return _cb

        configs[cam_id] = FrameReaderConfig(
            camera_identifier=cam_id,
            decoder_command=["ffmpeg", "-hwaccel", "d3d11va", "-i", f"rtsp://{cam_id}"],
            segment_command=None,
            frame_bytes_size=4,
            ffmpeg_loglevel="error",
            recoverable_errors=[],
            sensitive_strings=(),
            log_level=logging.INFO,
            fallback_decoder_command=["ffmpeg", "-i", f"rtsp://{cam_id}"],
            non_nokey_decoder_command=[
                "ffmpeg",
                "-hwaccel",
                "d3d11va",
                "-i",
                f"rtsp://{cam_id}",
            ],
            software_non_nokey_decoder_command=["ffmpeg", "-i", f"rtsp://{cam_id}"],
            hwaccel_backend="d3d11va",
            auto_hwaccel=True,
            nokey_enabled=False,
            target_fps=1.0,
            on_decode_mode_change=_make_cb(cam_id),
        )
        queues[cam_id] = queue.Queue(maxsize=4)
        captures[cam_id] = threading.Event()
        captures[cam_id].set()
        decode_errors[cam_id] = threading.Event()
        stops[cam_id] = threading.Event()

    threads: list[threading.Thread] = []
    with patch("tns.components.ffmpeg.frame_reader.FFmpegPipe", side_effect=_FakePipe):
        for cam_id in ("cam1", "cam2", "cam3"):
            thread = threading.Thread(
                target=run_frame_reader_thread,
                args=(
                    configs[cam_id],
                    queues[cam_id],
                    captures[cam_id],
                    decode_errors[cam_id],
                    stops[cam_id],
                ),
                daemon=True,
            )
            thread.start()
            threads.append(thread)

        try:
            for ev_name, ev in mode_events.items():
                assert ev.wait(timeout=4.0), f"Timed out waiting for {ev_name}"
        finally:
            for cam_id in ("cam1", "cam2", "cam3"):
                captures[cam_id].clear()
                stops[cam_id].set()
            for thread in threads:
                thread.join(timeout=3.0)

    assert is_global_hwaccel_disabled() is True
    assert decode_modes == {
        "cam1": "cpu_fallback",
        "cam2": "cpu_fallback",
        "cam3": "cpu_fallback",
    }
    # Cameras 2 and 3 ran initial hwaccel, then hot-swapped straight to software CPU.
    for cam_id in ("cam2", "cam3"):
        assert swapped_commands[cam_id][0] == [
            "ffmpeg",
            "-hwaccel",
            "d3d11va",
            "-i",
            f"rtsp://{cam_id}",
        ]
        assert swapped_commands[cam_id][-1] == ["ffmpeg", "-i", f"rtsp://{cam_id}"]


def test_skip_frame_nokey_eligibility_and_segment_command_invariant(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    """-skip_frame nokey applies only to eligible analysis pipes, never segments."""
    monkeypatch.setenv(ENV_HWACCEL_BACKEND, "cpu")
    monkeypatch.setenv(ENV_CUDA_SUPPORTED, "true")
    monkeypatch.setattr("tns.components.ffmpeg.stream.is_container", lambda: False)
    monkeypatch.setattr(
        "tns.components.ffmpeg.stream.find_ffmpeg_binary", lambda: "ffmpeg"
    )

    vis = _make_vis("motion_detector", camera_id="cam1")

    # 1) Substream H.264 @ output_fps=1.0 -> -skip_frame nokey immediately before -i.
    cfg_sub = _make_config(
        substream=True, codec=DEFAULT_CODEC, substream_codec=DEFAULT_CODEC
    )
    cam = MockCamera(
        identifier="cam1",
        temp_segments_folder=str(tmp_path),
        config={CONFIG_RECORDER: {CONFIG_RECORDER_OUPTUT_ARGS: []}},
    )
    with patch(
        "tns.components.ffmpeg.stream.FFprobe.stream_information",
        side_effect=[
            (1920, 1080, 15, "h264", "aac"),
            (640, 360, 15, "h264", "aac"),
        ],
    ):
        stream = Stream(cfg_sub, cam, "cam1", vis=vis)
    stream.output_fps = 1

    cmd = stream.build_command()
    i_idx = cmd.index("-i")
    assert cmd[i_idx - 2 : i_idx] == ["-skip_frame", "nokey"]
    assert "-hwaccel" not in cmd

    # Verify force_software=True strips both -hwaccel and *_cuvid.
    monkeypatch.setenv(ENV_HWACCEL_BACKEND, "cuda")
    cuda_cmd = stream.build_command()
    assert "-hwaccel" in cuda_cmd
    assert "h264_cuvid" in cuda_cmd
    sw_cmd = stream.build_command(force_software=True)
    assert "h264_cuvid" not in sw_cmd
    assert "-hwaccel" not in sw_cmd
    sw_i_idx = sw_cmd.index("-i")
    assert sw_cmd[sw_i_idx - 2 : sw_i_idx] == ["-skip_frame", "nokey"]
    monkeypatch.setenv(ENV_HWACCEL_BACKEND, "cpu")

    # Non-nokey variant omits -skip_frame nokey.
    non_nokey_cmd = stream.build_command(allow_skip_keyframes=False)
    assert "-skip_frame" not in non_nokey_cmd

    # Segment command NEVER has -hwaccel, -skip_frame nokey, or scale=640:-2.
    seg_cmd = stream.build_segment_command()
    assert "-hwaccel" not in seg_cmd
    assert "-skip_frame" not in seg_cmd
    assert "nokey" not in seg_cmd
    assert "scale=640:-2" not in " ".join(seg_cmd)
    out_args = seg_cmd[seg_cmd.index("-i") :]
    cv_idx = out_args.index("-c:v")
    assert out_args[cv_idx : cv_idx + 2] == ["-c:v", "copy"]

    # 2) output_fps=5.0 -> omit -skip_frame nokey under auto.
    stream.output_fps = 5
    assert "-skip_frame" not in stream.build_command()

    # 3) No substream (attached segment_args) -> omit -skip_frame nokey.
    cfg_single = _make_config(substream=False, skip_non_keyframes="auto")
    stream_single = Stream(cfg_single, cam, "cam1", vis=vis)
    stream_single.output_fps = 1
    assert "-skip_frame" not in stream_single.build_command()

    # 4) MJPEG substream -> omit -skip_frame nokey even when skip_non_keyframes=True.
    cfg_mjpeg = _make_config(
        substream=True,
        stream_format="mjpeg",
        substream_codec="mjpeg",
        skip_non_keyframes=True,
    )
    stream_mjpeg = Stream(cfg_mjpeg, cam, "cam1", vis=vis)
    stream_mjpeg.output_fps = 1
    assert "-skip_frame" not in stream_mjpeg.build_command()


def test_long_gop_nokey_hotswap_on_4s_frame_gaps() -> None:
    """Long-GOP stream (4.0s frame gaps) hot-swaps away from -skip_frame nokey."""
    seen_commands: list[list[str]] = []

    class _FakePipe:
        def __init__(
            self,
            _cam: str,
            _logger: logging.Logger,
            _loglevel: int,
            decoder_command: list[str] | None = None,
            **_kwargs: Any,
        ) -> None:
            self.cmd = list(decoder_command or [])
            seen_commands.append(self.cmd)

        def restart_decoder(self, command: list[str]) -> None:
            seen_commands.append(command)

        def start(self) -> None:
            return None

        def poll(self) -> int | None:
            return None

        def read(self, _size: int) -> bytes | None:
            if len(seen_commands) >= 2 and len(frame_reads) >= 4:
                stop_event.set()
            frame_reads.append(1)
            return b"1234"

        def close(self) -> None:
            return None

    frame_reads: list[int] = []
    frame_queue: queue.Queue[bytes] = queue.Queue(maxsize=10)
    capture_frames = threading.Event()
    capture_frames.set()
    decode_error = threading.Event()
    stop_event = threading.Event()

    config = FrameReaderConfig(
        camera_identifier="cam_gop",
        decoder_command=["ffmpeg", "-skip_frame", "nokey", "-i", "rtsp://cam"],
        segment_command=None,
        frame_bytes_size=4,
        ffmpeg_loglevel="error",
        recoverable_errors=[],
        sensitive_strings=(),
        log_level=logging.INFO,
        non_nokey_decoder_command=["ffmpeg", "-i", "rtsp://cam"],
        hwaccel_backend="cpu",
        auto_hwaccel=False,
        nokey_enabled=True,
        target_fps=1.0,
    )

    # First frame quick (0.1s), then 4.0s keyframe gaps -> median 4.0s > 2.8s.
    monotonic_values = iter([0.0, 0.1, 4.1, 8.1, 8.2, 8.3])
    with (
        patch("tns.components.ffmpeg.frame_reader.FFmpegPipe", side_effect=_FakePipe),
        patch(
            "tns.components.ffmpeg.frame_reader.time.monotonic",
            side_effect=lambda: next(monotonic_values, 10.0),
        ),
    ):
        run_frame_reader_thread(
            config, frame_queue, capture_frames, decode_error, stop_event
        )

    assert seen_commands == [
        ["ffmpeg", "-skip_frame", "nokey", "-i", "rtsp://cam"],
        ["ffmpeg", "-i", "rtsp://cam"],
    ]


def test_scale_640_cap_geometry_and_high_res_post_processor_bypass(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    """1920x1080 pure motion/YOLO scales to 640x360; fastalpr/dlib preserves native."""
    monkeypatch.setenv(ENV_HWACCEL_BACKEND, "cpu")
    monkeypatch.setattr("tns.components.ffmpeg.stream.is_container", lambda: False)
    monkeypatch.setattr(
        "tns.components.ffmpeg.stream.find_ffmpeg_binary", lambda: "ffmpeg"
    )

    cam = MockCamera(
        identifier="cam1",
        temp_segments_folder=str(tmp_path),
        config={CONFIG_RECORDER: {CONFIG_RECORDER_OUPTUT_ARGS: []}},
    )

    # 1) Pure motion_detector + object_detector at 1920x1080 -> 640x360 + scale=640:-2.
    vis_motion = _make_vis("motion_detector", "object_detector", camera_id="cam1")
    stream_scaled = Stream(
        _make_config(width=1920, height=1080, fps=15), cam, "cam1", vis=vis_motion
    )
    stream_scaled.output_fps = 1

    assert stream_scaled.width == 640
    assert stream_scaled.height == 360
    assert stream_scaled.color_plane_width == 640
    assert stream_scaled.color_plane_height == 540
    assert stream_scaled.frame_bytes_size == int(640 * 360 * 1.5)
    assert (stream_scaled.mainstream.width, stream_scaled.mainstream.height) == (
        1920,
        1080,
    )
    assert stream_scaled.filter_args() == ["-vf", "fps=1,scale=640:-2"]
    assert "scale=640:-2" not in " ".join(stream_scaled.build_segment_command())

    # 2) fastalpr (license_plate_recognition) preserves native 1920x1080.
    vis_lpr = _make_vis(
        "motion_detector", "license_plate_recognition", camera_id="cam1"
    )
    stream_lpr = Stream(
        _make_config(width=1920, height=1080, fps=15), cam, "cam1", vis=vis_lpr
    )
    assert stream_lpr.width == 1920
    assert stream_lpr.height == 1080
    assert stream_lpr.frame_bytes_size == int(1920 * 1080 * 1.5)
    assert "scale=640:-2" not in " ".join(stream_lpr.filter_args())

    # 3) dlib (face_recognition) via vis.config also preserves native 1920x1080.
    vis_face = MagicMock()
    vis_face.data = {}
    vis_face.domain_registry.is_configured.return_value = False
    vis_face.config = {
        "motion_detector": {"motion_detector": {"cameras": {"cam1": {}}}},
        "dlib": {"face_recognition": {"cameras": {"cam1": {}}}},
    }
    stream_face = Stream(
        _make_config(width=1920, height=1080, fps=15), cam, "cam1", vis=vis_face
    )
    assert stream_face.width == 1920
    assert stream_face.height == 1080

    # 4) 1280x720 (<= 1280px) preserves native resolution.
    stream_720p = Stream(
        _make_config(width=1280, height=720, fps=15), cam, "cam1", vis=vis_motion
    )
    assert stream_720p.width == 1280
    assert stream_720p.height == 720
    assert "scale=640:-2" not in " ".join(stream_720p.filter_args())

    # 5) record_only preserves native resolution.
    stream_rec = Stream(
        _make_config(width=1920, height=1080, fps=15, record_only=True),
        cam,
        "cam1",
        vis=vis_motion,
    )
    assert stream_rec.width == 1920
    assert stream_rec.height == 1080


def test_camera_decode_mode_transitions(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    """Camera tracks decode_mode across frame_reader, recording_only, and idle."""
    monkeypatch.setattr("tns.components.ffmpeg.stream.is_container", lambda: False)
    monkeypatch.setattr(
        "tns.components.ffmpeg.stream.find_ffmpeg_binary", lambda: "ffmpeg"
    )
    monkeypatch.setattr("tns.components.ffmpeg.hwaccel_probe.is_windows", lambda: True)

    def _fake_probe(cmd: list[str], **_kwargs: Any) -> sp.CompletedProcess[bytes]:
        if "d3d11va" in cmd:
            return sp.CompletedProcess(cmd, 0, b"\x00" * 6144, b"")
        return sp.CompletedProcess(cmd, 1, b"", b"no cuda")

    camera = object.__new__(Camera)
    camera._identifier = "cam1"
    camera._logger = MagicMock()
    camera._vis = _make_vis("motion_detector", camera_id="cam1")
    camera._frame_queue = queue.Queue(maxsize=2)
    camera._capture_frames = threading.Event()
    camera._frame_reader_stop_event = threading.Event()
    camera.decode_error = threading.Event()
    camera._frame_reader = None
    camera._frame_relay = None
    camera._check_segment_process_thread = None
    camera._decode_mode_lock = threading.Lock()
    camera._decode_mode = "idle"
    camera._woke_from_idle = False
    camera._view_first_idle = False
    camera.temp_segments_folder = str(tmp_path)
    # Analysis at 2 fps or less decodes in software so Live keeps the GPU, and auto
    # nokey only applies at 1.5 fps or less, so nokey is forced on for the hw path.
    camera._config = _make_config(substream=True, skip_non_keyframes=True)

    with patch("tns.components.ffmpeg.hwaccel_probe.sp.run", side_effect=_fake_probe):
        camera.stream = Stream(camera._config, camera, "cam1", vis=camera._vis)
        camera.stream.output_fps = 5
        reader, _relay = camera._create_frame_reader()
        try:
            reader_cfg = reader._args[0]
            assert reader_cfg.auto_hwaccel is True
            assert reader_cfg.hwaccel_backend == "d3d11va"
            assert reader_cfg.nokey_enabled is True
            assert "-hwaccel" in reader_cfg.decoder_command
            assert "-hwaccel" not in (reader_cfg.fallback_decoder_command or [])
            assert "-skip_frame" not in (reader_cfg.non_nokey_decoder_command or [])
            assert "-hwaccel" not in (
                reader_cfg.software_non_nokey_decoder_command or []
            )
            assert "-skip_frame" not in (
                reader_cfg.software_non_nokey_decoder_command or []
            )
            reader_cfg.on_decode_mode_change("hw:d3d11va")
            assert camera.decode_mode == "hw:d3d11va"
        finally:
            camera._stop_camera()

    with (
        patch.object(camera, "get_cached_snapshot_path", return_value=None),
        patch.object(camera.stream, "record_only"),
        patch("tns.components.ffmpeg.camera.RestartableThread"),
    ):
        camera._start_recording_only()
        assert camera.decode_mode == "recording_only"

    with patch("tns.domains.camera.AbstractCamera.enter_view_first_idle"):
        camera.enter_view_first_idle()
        assert camera.decode_mode == "idle"
