"""Tests for Option C View-First Smart Idle, lazy ffprobe, and snapshot cache."""

from __future__ import annotations

import os
import threading
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, patch

import cv2
import numpy as np
import pytest

from tns.components.ffmpeg.camera import (
    CAMERA_SCHEMA,
    Camera,
    camera_requires_ffmpeg_pipeline,
)
from tns.components.go2rtc.const import COMPONENT as GO2RTC_COMPONENT
from tns.components.nvr.nvr import NVR
from tns.components.storage.const import (
    COMPONENT as STORAGE_COMPONENT,
    LATEST_SNAPSHOT_FILENAME,
)
from tns.domain_registry import DomainState
from tns.domains.camera.const import (
    CONFIG_CONTINUOUS_RECORDING,
    CONFIG_RECORDER,
    CONFIG_SCHEDULE,
    CONFIG_SCHEDULE_CONTINUOUS,
    CONFIG_SCHEDULE_EVENTS,
    DOMAIN as CAMERA_DOMAIN,
)
from tns.domains.camera.recorder import ManualRecording
from tns.helpers.config_validation import validate_config
from tns.watchdog.thread_watchdog import RestartableThread, ThreadWatchDog

if TYPE_CHECKING:
    from collections.abc import Iterator

    from tests.conftest import MockTNS


def _make_camera_config(
    *,
    continuous_recording: bool = False,
    timelapse: dict[str, Any] | None = None,
    schedule: dict[str, Any] | None = None,
    record_only: bool = False,
    width: int | None = None,
    height: int | None = None,
) -> dict[str, Any]:
    """Build a validated CAMERA_SCHEMA dictionary for View-First tests."""
    recorder_cfg: dict[str, Any] = {
        CONFIG_CONTINUOUS_RECORDING: continuous_recording,
    }
    if timelapse is not None:
        recorder_cfg["timelapse"] = timelapse
    if schedule is not None:
        recorder_cfg[CONFIG_SCHEDULE] = schedule

    raw: dict[str, Any] = {
        "name": "Idle Cam",
        "host": "192.168.10.50",
        "port": 554,
        "path": "/Streaming/Channels/101",
        "username": "admin",
        "password": "secret",
        "record_only": record_only,
        CONFIG_RECORDER: recorder_cfg,
    }
    if width is not None:
        raw["width"] = width
    if height is not None:
        raw["height"] = height
    return validate_config(CAMERA_SCHEMA, raw)


def _configure_storage_paths(vis: MockTNS, tmp_path: Any) -> str:
    """Point MockTNS storage paths at tmp_path and return object snapshots dir."""
    storage = vis.data[STORAGE_COMPONENT]
    snap_obj_dir = os.path.join(str(tmp_path), "snapshots", "object")
    storage.get_event_clips_path.return_value = os.path.join(str(tmp_path), "clips")
    storage.get_segments_path.return_value = os.path.join(str(tmp_path), "segments")
    storage.get_thumbnails_path.return_value = os.path.join(str(tmp_path), "thumbs")
    storage.get_snapshots_path.return_value = snap_obj_dir
    storage.get_timelapse_path.return_value = None

    go2rtc = MagicMock()
    go2rtc.configured_cameras.return_value = ["idle_cam", "active_cam"]
    vis.data[GO2RTC_COMPONENT] = go2rtc
    return snap_obj_dir


def _register_camera_entry(vis: MockTNS, identifier: str) -> None:
    """Register camera domain entry in MockTNS before instantiating Camera."""
    vis.domain_registry.register(
        component_name="ffmpeg",
        component_path="tns.components.ffmpeg",
        domain=CAMERA_DOMAIN,
        identifier=identifier,
        config={},
    )


def _mark_camera_loaded(vis: MockTNS, identifier: str, camera: Camera) -> None:
    """Mark Camera instance LOADED in MockTNS domain_registry for NVR lookup."""
    vis.domain_registry.set_state(
        domain=CAMERA_DOMAIN,
        identifier=identifier,
        state=DomainState.LOADED,
        instance=camera,
    )


@pytest.fixture(autouse=True)
def _isolate_camera_runtime(tmp_path: Any) -> Iterator[None]:
    """Keep TEMP_DIR and ThreadWatchDog clean across tests."""
    saved_items = ThreadWatchDog.registered_items[:]
    ThreadWatchDog.registered_items.clear()
    temp_dir = os.path.join(str(tmp_path), "temp")
    with (
        patch("tns.domains.camera.TEMP_DIR", temp_dir),
        patch("tns.domains.camera.fragmenter.TEMP_DIR", temp_dir),
    ):
        try:
            yield
        finally:
            ThreadWatchDog.registered_items[:] = saved_items


def test_everything_off_camera_boots_in_view_first_idle_without_ffprobe(
    vis: MockTNS, tmp_path: Any
) -> None:
    """Everything-off camera uses lazy_probe=True, zero ffprobe, and View-First Idle."""
    _configure_storage_paths(vis, tmp_path)
    cfg = _make_camera_config(continuous_recording=False)
    assert camera_requires_ffmpeg_pipeline(vis, "idle_cam", cfg) is False

    with (
        patch("tns.components.ffmpeg.stream.FFprobe.run_ffprobe") as mock_ffprobe,
        patch(
            "tns.domains.camera.fragmenter.LogPipe",
            side_effect=AssertionError("LogPipe must stay lazy when idle"),
        ),
        patch.object(Camera, "_start_camera") as mock_start_camera,
    ):
        _register_camera_entry(vis, "idle_cam")
        camera = Camera(vis, cfg, "idle_cam", attempt=1)
        _mark_camera_loaded(vis, "idle_cam", camera)
        assert mock_ffprobe.call_count == 0
        assert camera.stream._probed is False
        assert camera.view_first_idle is True
        assert camera.fragmenter._log_pipe_ffmpeg_instance is None
        assert camera.fragmenter._fragment_worker is None

        with (
            patch(
                "tns.components.nvr.nvr.OperationStateSensor",
                return_value=MagicMock(),
            ),
            patch(
                "tns.components.nvr.nvr.RestartableThread",
                return_value=MagicMock(spec=RestartableThread),
            ),
            patch.object(camera.fragmenter, "start") as mock_frag_start,
        ):
            nvr = NVR(
                vis=vis,
                config={},
                camera_identifier="idle_cam",
                object_detector=False,
                motion_detector=False,
            )

    assert nvr is not None
    assert mock_ffprobe.call_count == 0
    mock_start_camera.assert_not_called()
    mock_frag_start.assert_not_called()
    assert camera.view_first_idle is True
    assert camera.is_on is True
    assert camera.connected is True
    assert camera.live_stream_available is True
    assert camera.as_dict()["view_first_idle"] is True


def test_active_pipeline_features_require_ffmpeg_and_start_immediately(
    vis: MockTNS, tmp_path: Any
) -> None:
    """Recording, motion, AI, schedule, and timelapse bypass View-First Idle."""
    _configure_storage_paths(vis, tmp_path)

    # 1. Continuous recording
    cont_cfg = _make_camera_config(continuous_recording=True)
    assert camera_requires_ffmpeg_pipeline(vis, "active_cam", cont_cfg) is True

    # 2. Schedule entries (events or continuous)
    sched_cfg = _make_camera_config(
        continuous_recording=False,
        schedule={
            CONFIG_SCHEDULE_EVENTS: [{"start": "0 8 * * *", "end": "0 18 * * *"}],
            CONFIG_SCHEDULE_CONTINUOUS: [],
        },
    )
    assert camera_requires_ffmpeg_pipeline(vis, "sched_cam", sched_cfg) is True

    # 3. Timelapse config on storage / vis.config (and restore vis.config after check)
    off_cfg = _make_camera_config(continuous_recording=False)
    vis.set_config({"storage": {"timelapse": {"interval": {"minutes": 1}}}})
    assert camera_requires_ffmpeg_pipeline(vis, "tl_cam", off_cfg) is True
    vis.set_config({})

    # 4. Registered motion or AI domain in vis.domain_registry / vis.config
    vis.domain_registry.register(
        component_name="background_subtractor",
        component_path="tns.components.background_subtractor",
        domain="motion_detector",
        identifier="md_cam",
        config={},
    )
    assert camera_requires_ffmpeg_pipeline(vis, "md_cam", off_cfg) is True

    vis.set_config(
        {"yolo": {"object_detector": {"cameras": {"yolo_cam": {"fps": 1}}}}}
    )
    assert camera_requires_ffmpeg_pipeline(vis, "yolo_cam", off_cfg) is True
    vis.set_config({})

    # 5. Active camera probes eagerly and starts FFmpeg + Fragmenter on NVR boot.
    probe_payload = {
        "streams": [
            {
                "codec_type": "video",
                "codec_name": "h264",
                "width": 1280,
                "height": 720,
                "avg_frame_rate": "25/1",
            }
        ]
    }
    with (
        patch(
            "tns.components.ffmpeg.stream.FFprobe.run_ffprobe",
            return_value=probe_payload,
        ) as mock_ffprobe,
        patch.object(Camera, "_start_camera") as mock_start_camera,
        patch(
            "tns.domains.camera.fragmenter.Fragmenter.start"
        ) as mock_frag_start,
        patch(
            "tns.components.nvr.nvr.OperationStateSensor",
            return_value=MagicMock(),
        ),
        patch(
            "tns.components.nvr.nvr.RestartableThread",
            return_value=MagicMock(spec=RestartableThread),
        ),
    ):
        _register_camera_entry(vis, "active_cam")
        camera = Camera(vis, cont_cfg, "active_cam", attempt=1)
        _mark_camera_loaded(vis, "active_cam", camera)
        assert mock_ffprobe.call_count == 1
        assert camera.stream._probed is True
        assert camera.view_first_idle is False
        assert camera.resolution == (1280, 720)

        NVR(
            vis=vis,
            config={},
            camera_identifier="active_cam",
            object_detector=False,
            motion_detector=False,
        )

    mock_frag_start.assert_called_once_with()
    mock_start_camera.assert_called_once_with()
    assert camera.view_first_idle is False


def test_manual_recording_wakes_with_ensure_probed_and_returns_to_idle(
    vis: MockTNS, tmp_path: Any
) -> None:
    """Manual recording wakes View-First camera via acquire_host_slot and sleeps."""
    _configure_storage_paths(vis, tmp_path)
    cfg = _make_camera_config(continuous_recording=False)

    with (
        patch("tns.components.ffmpeg.stream.FFprobe.run_ffprobe") as mock_ffprobe,
        patch(
            "tns.components.nvr.nvr.OperationStateSensor",
            return_value=MagicMock(),
        ),
        patch(
            "tns.components.nvr.nvr.RestartableThread",
            return_value=MagicMock(spec=RestartableThread),
        ),
    ):
        _register_camera_entry(vis, "idle_cam")
        camera = Camera(vis, cfg, "idle_cam", attempt=1)
        _mark_camera_loaded(vis, "idle_cam", camera)
        nvr = NVR(
            vis=vis,
            config={},
            camera_identifier="idle_cam",
            object_detector=False,
            motion_detector=False,
        )
        assert mock_ffprobe.call_count == 0
        assert camera.view_first_idle is True

    slot_hosts: list[str] = []
    real_acquire = __import__(
        "tns.helpers.rtsp_throttle", fromlist=["acquire_host_slot"]
    ).acquire_host_slot

    def _spy_acquire(host: str, max_concurrent: int = 3):
        slot_hosts.append(host)
        return real_acquire(host, max_concurrent=max_concurrent)

    def _fake_popen(*_args: Any, **_kwargs: Any) -> MagicMock:
        proc = MagicMock()
        payload = (
            b'{"streams":[{"codec_type":"video","codec_name":"h264",'
            b'"width":2560,"height":1440,"avg_frame_rate":"20/1"}]}'
        )
        proc.communicate.return_value = (payload, b"")
        proc.wait.return_value = 0
        return proc

    reader_thread = MagicMock(spec=RestartableThread)
    reader_thread.is_alive.return_value = True
    relay_thread = MagicMock(spec=RestartableThread)
    relay_thread.is_alive.return_value = True

    with (
        patch(
            "tns.helpers.device_reachability.Device.answers", return_value=True
        ),
        patch(
            "tns.components.ffmpeg.stream.acquire_host_slot",
            side_effect=_spy_acquire,
        ),
        patch("tns.components.ffmpeg.stream.RestartablePopen", side_effect=_fake_popen),
        patch("tns.components.ffmpeg.stream.LogPipe", return_value=MagicMock()),
        patch(
            "tns.domains.camera.fragmenter.Fragmenter.start"
        ) as mock_frag_start,
        patch("tns.domains.camera.fragmenter.Fragmenter.stop") as mock_frag_stop,
        patch.object(
            camera,
            "_create_frame_reader",
            return_value=(reader_thread, relay_thread),
        ),
    ):
        nvr.start_manual_recording(ManualRecording(duration=30))

        assert slot_hosts == ["192.168.10.50"]
        assert camera.stream._probed is True
        assert camera.resolution == (2560, 1440)
        assert camera.view_first_idle is False
        assert camera.is_on is True
        mock_frag_start.assert_called_once_with()
        reader_thread.start.assert_called_once_with()
        relay_thread.start.assert_called_once_with()
        assert nvr._woke_for_manual_recording is True

        # Stopping manual recording tears down FFmpeg and returns to View-First Idle.
        nvr.stop_manual_recording()

    mock_frag_stop.assert_called_once_with()
    reader_thread.stop.assert_called_once_with()
    relay_thread.stop.assert_called_once_with()
    assert nvr._woke_for_manual_recording is False
    assert camera.view_first_idle is True
    assert camera.is_on is True
    assert camera.connected is True
    assert camera.live_stream_available is True


def test_atomic_cache_latest_snapshot_writes_and_persists_across_idle(
    vis: MockTNS, tmp_path: Any
) -> None:
    """cache_latest_snapshot writes atomically via os.replace and marks available."""
    snap_obj_dir = _configure_storage_paths(vis, tmp_path)
    cfg = _make_camera_config(continuous_recording=False)

    # Create a real 320x180 JPEG payload to verify dimension inspection too.
    blank_bgr = np.zeros((180, 320, 3), dtype=np.uint8)
    ok, encoded = cv2.imencode(".jpg", blank_bgr)
    assert ok is True
    jpeg_bytes = encoded.tobytes()

    camera = Camera(vis, cfg, "idle_cam", attempt=1)
    assert camera.still_image_available is False

    replace_calls: list[tuple[str, str]] = []
    real_replace = os.replace

    def _spy_replace(src: str, dst: str) -> None:
        replace_calls.append((src, dst))
        real_replace(src, dst)

    with patch("tns.domains.camera.os.replace", side_effect=_spy_replace):
        written_path = camera.cache_latest_snapshot(jpeg_bytes)

    # Clean idle/Home cache lives under temp segments — never YOLO object_detector.
    expected_path = os.path.join(
        camera.temp_segments_folder, LATEST_SNAPSHOT_FILENAME
    )
    assert written_path == expected_path
    assert os.path.isfile(expected_path)
    with open(expected_path, "rb") as cached_file:
        assert cached_file.read() == jpeg_bytes
    assert len(replace_calls) == 1
    src_tmp, dst_final = replace_calls[0]
    assert f".tmp.{os.getpid()}.{threading.get_ident()}" in src_tmp
    assert dst_final == expected_path
    assert camera.still_image_available is True
    assert camera.still_image_width == 320
    assert camera.still_image_height == 180

    # Object-detector folder must not be selected for the clean cache path.
    assert camera.get_cached_snapshot_path() == expected_path
    assert snap_obj_dir not in (camera.get_cached_snapshot_path() or "")

    # New instance sees cached snapshot on disk and immediately marks available.
    camera_restarted = Camera(vis, cfg, "idle_cam", attempt=1)
    assert camera_restarted.still_image_available is True
