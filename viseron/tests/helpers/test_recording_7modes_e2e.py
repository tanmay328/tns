"""End-to-end verification across 7 recording modes, 4 formats, and Option C idle."""

from __future__ import annotations

import datetime
import os
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
from ruamel.yaml import YAML
from sqlalchemy import insert

import tns.config as tns_config_module
import tns.helpers.storage as storage_module
from tns.components.ffmpeg.camera import (
    CAMERA_SCHEMA as FFMPEG_CAMERA_SCHEMA,
    Camera,
    camera_requires_ffmpeg_pipeline,
    camera_requires_frame_reader,
)
from tns.components.ffmpeg.stream import Stream
from tns.components.go2rtc.const import COMPONENT as GO2RTC_COMPONENT
from tns.components.nvr.nvr import NVR
from tns.components.storage.check_tier import (
    FILES_DTYPE,
    RECORDINGS_DTYPE,
    get_continuous_files_to_move,
    get_recordings_to_move,
)
from tns.components.storage.const import (
    COMPONENT as STORAGE_COMPONENT,
    TIER_CATEGORY_RECORDER,
    TIER_SUBCATEGORY_SEGMENTS,
)
from tns.components.storage.models import Files
from tns.const import CAMERA_SEGMENT_DURATION
from tns.domain_registry import DomainState
from tns.domains.camera.const import DOMAIN as CAMERA_DOMAIN
from tns.domains.camera.hourly_compactor import prepare_continuous_download
from tns.domains.camera.recorder import ManualRecording
from tns.helpers.config_validation import validate_config
from tns.helpers.recording_config import (
    RECORDING_MODES,
    VALID_RECORDING_FORMATS,
    detect_recording_format,
    get_recording_settings,
    update_recording_settings,
)
from tns.helpers.rtsp_throttle import acquire_host_slot as real_acquire_host_slot
from tns.watchdog.thread_watchdog import RestartableThread, ThreadWatchDog

from tests.common import MockCamera

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from sqlalchemy.orm import Session

    from tests.conftest import MockTNS


@pytest.fixture(autouse=True)
def _isolate_e2e_environment(tmp_path: Path, monkeypatch: Any) -> Iterator[None]:
    """Isolate .tns storage, secrets, TEMP_DIR, and ThreadWatchDog across tests."""
    saved_items = ThreadWatchDog.registered_items[:]
    ThreadWatchDog.registered_items.clear()
    tns_dir = tmp_path / ".tns"
    tns_dir.mkdir(exist_ok=True)
    secrets_file = tmp_path / "secrets.yaml"
    temp_dir = os.path.join(str(tmp_path), "temp")
    monkeypatch.setattr(storage_module, "STORAGE_PATH", str(tns_dir))
    monkeypatch.setattr(tns_config_module, "SECRETS_PATH", str(secrets_file))
    with (
        patch("tns.domains.camera.TEMP_DIR", temp_dir),
        patch("tns.domains.camera.fragmenter.TEMP_DIR", temp_dir),
    ):
        try:
            yield
        finally:
            ThreadWatchDog.registered_items[:] = saved_items


def _configure_vis_storage(vis: MockTNS, tmp_path: Path) -> None:
    """Attach tmp_path directories and stub go2rtc onto MockTNS."""
    storage = vis.data[STORAGE_COMPONENT]
    storage.get_event_clips_path.return_value = os.path.join(str(tmp_path), "clips")
    storage.get_segments_path.return_value = os.path.join(str(tmp_path), "segments")
    storage.get_thumbnails_path.return_value = os.path.join(str(tmp_path), "thumbs")
    storage.get_snapshots_path.return_value = os.path.join(
        str(tmp_path), "snapshots", "object"
    )
    storage.get_timelapse_path.return_value = None

    go2rtc = MagicMock()
    go2rtc.get_restream_rtsp_url.return_value = None
    go2rtc.configured_cameras.return_value = ["onvif_nvr_ch1", "manual_rtsp_cam"]
    vis.data[GO2RTC_COMPONENT] = go2rtc


def _write_multi_camera_config(tmp_path: Path) -> tuple[Path, Path]:
    """Create a multi-camera YAML with one ONVIF NVR channel and one manual RTSP cam."""
    storage_dir = tmp_path / "storage_root"
    storage_dir.mkdir(parents=True, exist_ok=True)
    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text(
        "storage:\n"
        "  recorder:\n"
        "    tiers:\n"
        f"      - path: {str(storage_dir).replace(os.sep, '/')}\n"
        "        events:\n"
        "          max_age:\n"
        "            days: 7\n"
        "ffmpeg:\n"
        "  camera:\n"
        "    onvif_nvr_ch1:\n"
        "      name: ONVIF NVR Ch1\n"
        "      host: 192.168.10.20\n"
        "      port: 554\n"
        "      path: /Streaming/Channels/101\n"
        "      username: admin\n"
        "      password: secret\n"
        "    manual_rtsp_cam:\n"
        "      name: Manual RTSP Gate\n"
        "      host: 192.168.10.30\n"
        "      port: 554\n"
        "      path: /live\n"
        "      username: admin\n"
        "      password: secret\n"
        "onvif:\n"
        "  cameras:\n"
        "    onvif_nvr_ch1:\n"
        "      port: 80\n"
        "      username: admin\n"
        "      password: secret\n"
        "nvr:\n"
        "  onvif_nvr_ch1: {}\n"
        "  manual_rtsp_cam: {}\n",
        encoding="utf-8",
    )
    return cfg_path, storage_dir


def _sync_registry_from_yaml(vis: MockTNS, parsed_cfg: dict[str, Any]) -> None:
    """Mirror YAML motion_detector and object_detector domains into vis registry."""
    vis.domain_registry._domains.clear()  # type: ignore[attr-defined]
    vis.set_config(parsed_cfg)

    for cam_id in ("onvif_nvr_ch1", "manual_rtsp_cam"):
        vis.domain_registry.register(
            component_name="ffmpeg",
            component_path="tns.components.ffmpeg",
            domain=CAMERA_DOMAIN,
            identifier=cam_id,
            config=parsed_cfg["ffmpeg"]["camera"][cam_id],
        )

    for engine in ("onvif", "mog2", "background_subtractor"):
        md_cams = (
            parsed_cfg.get(engine, {})
            .get("motion_detector", {})
            .get("cameras", {})
        )
        for cam_id, md_cfg in md_cams.items():
            vis.domain_registry.register(
                component_name=engine,
                component_path=f"tns.components.{engine}",
                domain="motion_detector",
                identifier=cam_id,
                config=md_cfg,
            )

    yolo_od = parsed_cfg.get("yolo", {}).get("object_detector", {})
    for cam_id in yolo_od.get("cameras", {}):
        vis.domain_registry.register(
            component_name="yolo",
            component_path="tns.components.yolo",
            domain="object_detector",
            identifier=cam_id,
            config={"object_detector": yolo_od},
        )


def test_all_7_recording_modes_e2e_pipeline_matrix(
    vis: MockTNS, tmp_path: Path
) -> None:
    """Exercise all 7 recording modes end-to-end across ONVIF and manual RTSP."""
    _configure_vis_storage(vis, tmp_path)
    cfg_path, storage_dir = _write_multi_camera_config(tmp_path)

    assert len(RECORDING_MODES) == 7
    assert {mode["id"] for mode in RECORDING_MODES} == {
        "off",
        "motion_only",
        "continuous_only",
        "continuous_motion",
        "ai_yolo",
        "continuous_ai",
        "motion_ai_hybrid",
    }

    # 0. Initial config starts cleanly in off mode.
    assert get_recording_settings(vis, str(cfg_path))["mode"] == "off"

    # 1. Mode: off -> View-First Idle, 0 ffprobe, 0 frame_readers, manual wake/sleep.
    res_off = update_recording_settings(vis, str(cfg_path), {"mode": "off"})
    assert res_off["settings"]["mode"] == "off"
    parsed_off = YAML(typ="safe").load(cfg_path.read_text(encoding="utf-8"))
    assert "motion_detector" not in parsed_off.get("onvif", {})
    assert "mog2" not in parsed_off
    assert "background_subtractor" not in parsed_off
    assert "yolo" not in parsed_off
    assert "onvif_nvr_ch1" in parsed_off["onvif"]["cameras"]

    _sync_registry_from_yaml(vis, parsed_off)
    onvif_cam_cfg = validate_config(
        FFMPEG_CAMERA_SCHEMA, parsed_off["ffmpeg"]["camera"]["onvif_nvr_ch1"]
    )
    rtsp_cam_cfg = validate_config(
        FFMPEG_CAMERA_SCHEMA, parsed_off["ffmpeg"]["camera"]["manual_rtsp_cam"]
    )
    assert camera_requires_ffmpeg_pipeline(vis, "onvif_nvr_ch1", onvif_cam_cfg) is False
    assert camera_requires_frame_reader(vis, "onvif_nvr_ch1", onvif_cam_cfg) is False
    assert (
        camera_requires_ffmpeg_pipeline(vis, "manual_rtsp_cam", rtsp_cam_cfg) is False
    )
    assert camera_requires_frame_reader(vis, "manual_rtsp_cam", rtsp_cam_cfg) is False

    with (
        patch("tns.components.ffmpeg.stream.FFprobe.run_ffprobe") as mock_ffprobe,
        patch(
            "tns.components.nvr.nvr.OperationStateSensor", return_value=MagicMock()
        ),
        patch(
            "tns.components.nvr.nvr.RestartableThread",
            return_value=MagicMock(spec=RestartableThread),
        ),
    ):
        idle_camera = Camera(vis, onvif_cam_cfg, "onvif_nvr_ch1", attempt=1)
        vis.domain_registry.set_state(
            CAMERA_DOMAIN, "onvif_nvr_ch1", DomainState.LOADED, instance=idle_camera
        )
        idle_nvr = NVR(
            vis=vis,
            config={},
            camera_identifier="onvif_nvr_ch1",
            object_detector=False,
            motion_detector=False,
        )
        assert mock_ffprobe.call_count == 0
        assert idle_camera.view_first_idle is True
        assert idle_camera.decode_mode == "idle"
        assert idle_camera._frame_reader is None

    slot_calls: list[tuple[str, int]] = []

    def _spy_slot(host: str, max_concurrent: int = 3):
        slot_calls.append((host, max_concurrent))
        return real_acquire_host_slot(host, max_concurrent=max_concurrent)

    def _fake_probe_popen(*_args: Any, **_kwargs: Any) -> MagicMock:
        proc = MagicMock()
        payload = (
            b'{"streams":[{"codec_type":"video","codec_name":"h264",'
            b'"width":1920,"height":1080,"avg_frame_rate":"25/1"}]}'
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
            "tns.components.ffmpeg.stream.acquire_host_slot", side_effect=_spy_slot
        ),
        patch(
            "tns.components.ffmpeg.stream.RestartablePopen",
            side_effect=_fake_probe_popen,
        ),
        patch("tns.components.ffmpeg.stream.LogPipe", return_value=MagicMock()),
        patch("tns.domains.camera.fragmenter.Fragmenter.start"),
        patch("tns.domains.camera.fragmenter.Fragmenter.stop"),
        patch.object(
            idle_camera,
            "_create_frame_reader",
            return_value=(reader_thread, relay_thread),
        ),
    ):
        idle_nvr.start_manual_recording(ManualRecording(duration=30))
        assert slot_calls == [("192.168.10.20", 3)]
        assert idle_camera.stream._probed is True
        assert idle_camera.view_first_idle is False
        idle_nvr.stop_manual_recording()
        assert idle_camera.view_first_idle is True
        assert idle_camera.decode_mode == "idle"
        idle_nvr.unload()

    # 2. Mode: continuous_only -> FFmpeg active, recording-only, 0 frame_readers.
    res_cont = update_recording_settings(
        vis,
        str(cfg_path),
        {
            "mode": "continuous_only",
            "storage": {
                "recorder_path": str(storage_dir),
                "continuous": {"enabled": True, "max_age_days": 3},
            },
        },
    )
    assert res_cont["settings"]["mode"] == "continuous_only"
    assert res_cont["settings"]["storage"]["continuous"]["enabled"] is True
    parsed_cont = YAML(typ="safe").load(cfg_path.read_text(encoding="utf-8"))
    assert "motion_detector" not in parsed_cont.get("onvif", {})
    assert "mog2" not in parsed_cont
    assert "yolo" not in parsed_cont

    _sync_registry_from_yaml(vis, parsed_cont)
    onvif_cont_cfg = validate_config(
        FFMPEG_CAMERA_SCHEMA, parsed_cont["ffmpeg"]["camera"]["onvif_nvr_ch1"]
    )
    rtsp_cont_cfg = validate_config(
        FFMPEG_CAMERA_SCHEMA, parsed_cont["ffmpeg"]["camera"]["manual_rtsp_cam"]
    )
    assert (
        camera_requires_ffmpeg_pipeline(vis, "onvif_nvr_ch1", onvif_cont_cfg) is True
    )
    assert (
        camera_requires_frame_reader(vis, "onvif_nvr_ch1", onvif_cont_cfg) is False
    )
    assert (
        camera_requires_ffmpeg_pipeline(vis, "manual_rtsp_cam", rtsp_cont_cfg) is True
    )
    assert (
        camera_requires_frame_reader(vis, "manual_rtsp_cam", rtsp_cont_cfg) is False
    )

    probe_payload = {
        "streams": [
            {
                "codec_type": "video",
                "codec_name": "h264",
                "width": 1920,
                "height": 1080,
                "avg_frame_rate": "25/1",
            }
        ]
    }
    with (
        patch(
            "tns.components.ffmpeg.stream.FFprobe.run_ffprobe",
            return_value=probe_payload,
        ),
        patch(
            "tns.components.nvr.nvr.OperationStateSensor", return_value=MagicMock()
        ),
        patch(
            "tns.components.nvr.nvr.RestartableThread",
            return_value=MagicMock(spec=RestartableThread),
        ),
        patch("tns.domains.camera.fragmenter.Fragmenter.start"),
        patch.object(Camera, "_create_frame_reader") as mock_create_reader,
        patch("tns.components.ffmpeg.stream.Stream.record_only") as mock_record_only,
    ):
        cont_camera = Camera(vis, onvif_cont_cfg, "onvif_nvr_ch1", attempt=1)
        vis.domain_registry.set_state(
            CAMERA_DOMAIN, "onvif_nvr_ch1", DomainState.LOADED, instance=cont_camera
        )
        assert cont_camera.is_recording_only is True
        cont_nvr = NVR(
            vis=vis,
            config={},
            camera_identifier="onvif_nvr_ch1",
            object_detector=False,
            motion_detector=False,
        )
        mock_record_only.assert_called_once_with()
        mock_create_reader.assert_not_called()
        assert cont_camera.view_first_idle is False
        assert cont_camera._frame_reader is None
        assert cont_camera.decode_mode == "recording_only"
        cont_nvr.unload()

    # 3. Modes: motion_only, continuous_motion, motion_ai_hybrid.
    for motion_mode in ("motion_only", "continuous_motion", "motion_ai_hybrid"):
        res_md = update_recording_settings(vis, str(cfg_path), {"mode": motion_mode})
        assert res_md["settings"]["mode"] == motion_mode
        parsed_md = YAML(typ="safe").load(cfg_path.read_text(encoding="utf-8"))

        onvif_md_cams = parsed_md["onvif"]["motion_detector"]["cameras"]
        mog2_md_cams = parsed_md["mog2"]["motion_detector"]["cameras"]
        assert "onvif_nvr_ch1" in onvif_md_cams
        assert onvif_md_cams["onvif_nvr_ch1"]["fallback_to_mog2"] is True
        assert onvif_md_cams["onvif_nvr_ch1"]["trigger_event_recording"] is True
        assert "manual_rtsp_cam" not in onvif_md_cams
        assert "manual_rtsp_cam" in mog2_md_cams
        assert mog2_md_cams["manual_rtsp_cam"]["trigger_event_recording"] is True
        assert "background_subtractor" not in parsed_md

        if motion_mode == "motion_ai_hybrid":
            yolo_cams = parsed_md["yolo"]["object_detector"]["cameras"]
            assert yolo_cams["onvif_nvr_ch1"]["scan_on_motion_only"] is True
            assert yolo_cams["manual_rtsp_cam"]["scan_on_motion_only"] is True
        else:
            assert "yolo" not in parsed_md

        _sync_registry_from_yaml(vis, parsed_md)
        onvif_cfg = validate_config(
            FFMPEG_CAMERA_SCHEMA, parsed_md["ffmpeg"]["camera"]["onvif_nvr_ch1"]
        )
        rtsp_cfg = validate_config(
            FFMPEG_CAMERA_SCHEMA, parsed_md["ffmpeg"]["camera"]["manual_rtsp_cam"]
        )

        # ONVIF camera keeps frame_reader idle until motion arrives.
        assert camera_requires_frame_reader(vis, "onvif_nvr_ch1", onvif_cfg) is False
        expected_ffmpeg_onvif = motion_mode == "continuous_motion"
        assert (
            camera_requires_ffmpeg_pipeline(vis, "onvif_nvr_ch1", onvif_cfg)
            is expected_ffmpeg_onvif
        )
        # Non-ONVIF manual RTSP camera uses local mog2, requiring frame_reader.
        assert camera_requires_frame_reader(vis, "manual_rtsp_cam", rtsp_cfg) is True
        assert camera_requires_ffmpeg_pipeline(vis, "manual_rtsp_cam", rtsp_cfg) is True

    # 4. Modes: ai_yolo, continuous_ai -> prune all motion blocks cleanly.
    for ai_mode in ("ai_yolo", "continuous_ai"):
        res_ai = update_recording_settings(vis, str(cfg_path), {"mode": ai_mode})
        assert res_ai["settings"]["mode"] == ai_mode
        parsed_ai = YAML(typ="safe").load(cfg_path.read_text(encoding="utf-8"))
        assert "motion_detector" not in parsed_ai.get("onvif", {})
        assert "mog2" not in parsed_ai
        assert "background_subtractor" not in parsed_ai
        yolo_cams = parsed_ai["yolo"]["object_detector"]["cameras"]
        assert yolo_cams["onvif_nvr_ch1"]["scan_on_motion_only"] is False
        assert yolo_cams["manual_rtsp_cam"]["scan_on_motion_only"] is False

        _sync_registry_from_yaml(vis, parsed_ai)
        for cam_id in ("onvif_nvr_ch1", "manual_rtsp_cam"):
            cam_cfg = validate_config(
                FFMPEG_CAMERA_SCHEMA, parsed_ai["ffmpeg"]["camera"][cam_id]
            )
            assert (
                cam_cfg["recorder"]["continuous_recording"]
                is (ai_mode == "continuous_ai")
            )
            assert camera_requires_frame_reader(vis, cam_id, cam_cfg) is True
            assert camera_requires_ffmpeg_pipeline(vis, cam_id, cam_cfg) is True

    # 5. Switch back to off -> zero stale domain blocks, credentials intact.
    update_recording_settings(vis, str(cfg_path), {"mode": "off"})
    parsed_final = YAML(typ="safe").load(cfg_path.read_text(encoding="utf-8"))
    assert "yolo" not in parsed_final
    assert "mog2" not in parsed_final
    assert "background_subtractor" not in parsed_final
    assert "motion_detector" not in parsed_final.get("onvif", {})
    assert parsed_final["onvif"]["cameras"]["onvif_nvr_ch1"]["password"] == "secret"


@pytest.mark.parametrize(
    ("recording_format", "expected_codec", "expected_arg_marker"),
    [
        ("copy", "copy", None),
        ("mp4", "libx264", "-crf"),
        ("h265", "libx265", "-tag:v"),
        ("h265_plus", "libx265", "-x265-params"),
    ],
)
def test_all_4_recording_formats_stream_and_download_e2e(
    vis: MockTNS,
    tmp_path: Path,
    get_db_session: Callable[[], Session],
    recording_format: str,
    expected_codec: str,
    expected_arg_marker: str | None,
) -> None:
    """Round-trip all 4 formats via config, Stream.build_segment_command, download."""
    assert set(VALID_RECORDING_FORMATS) == {"copy", "mp4", "h265", "h265_plus"}
    _configure_vis_storage(vis, tmp_path)
    cfg_path, storage_dir = _write_multi_camera_config(tmp_path)

    res = update_recording_settings(
        vis,
        str(cfg_path),
        {
            "mode": "continuous_only",
            "recording_format": recording_format,
            "storage": {
                "recorder_path": str(storage_dir),
                "continuous": {"enabled": True, "max_age_days": 3},
            },
        },
    )
    assert res["settings"]["recording_format"] == recording_format
    assert (
        res["settings"]["cameras"]["onvif_nvr_ch1"]["recording_format"]
        == recording_format
    )

    parsed_cfg = YAML(typ="safe").load(cfg_path.read_text(encoding="utf-8"))
    raw_cam = parsed_cfg["ffmpeg"]["camera"]["onvif_nvr_ch1"]
    assert detect_recording_format(raw_cam.get("recorder")) == recording_format

    validated_cam = validate_config(FFMPEG_CAMERA_SCHEMA, raw_cam)
    # A camera that already sends the chosen codec is copied, not encoded.
    source_codec = "hevc" if recording_format == "mp4" else "h264"
    mock_cam = MockCamera(
        identifier="onvif_nvr_ch1",
        temp_segments_folder=str(tmp_path / "temp_segments"),
        config=validated_cam,
    )
    with (
        patch("tns.components.ffmpeg.stream.is_container", return_value=False),
        patch(
            "tns.components.ffmpeg.stream.find_ffmpeg_binary", return_value="ffmpeg"
        ),
        patch(
            "tns.components.ffmpeg.stream.FFprobe.stream_information",
            return_value=(1920, 1080, 25, source_codec, "aac"),
        ),
    ):
        stream = Stream(validated_cam, mock_cam, "onvif_nvr_ch1", vis=vis)
    seg_cmd = stream.build_segment_command()
    assert "-hwaccel" not in seg_cmd
    assert "-skip_frame" not in seg_cmd
    assert "scale=640:-2" not in " ".join(seg_cmd)
    assert "-hls_fmp4_init_filename" in seg_cmd
    out_portion = seg_cmd[seg_cmd.index("-i") :]
    assert out_portion[out_portion.index("-c:v") + 1] == expected_codec
    if expected_arg_marker is not None:
        assert expected_arg_marker in out_portion
    else:
        assert "-x265-params" not in out_portion
        assert "-crf" not in out_portion

    # Verify prepare_continuous_download full-hour fast path + sub-range trim.
    hour_10 = datetime.datetime(2026, 12, 14, 10, 0, 0, tzinfo=datetime.timezone.utc)
    seg_dir = tmp_path / "segments" / "onvif_nvr_ch1"
    seg_dir.mkdir(parents=True, exist_ok=True)
    hourly_file = str(seg_dir / "2026-12-14_10-00.mp4")
    with open(hourly_file, "wb") as handle:
        handle.write(b"COMPACTED_HOUR")

    with get_db_session() as session:
        session.execute(
            insert(Files).values(
                tier_id=0,
                tier_path=str(tmp_path),
                camera_identifier="onvif_nvr_ch1",
                category=TIER_CATEGORY_RECORDER,
                subcategory=TIER_SUBCATEGORY_SEGMENTS,
                path=hourly_file,
                directory=str(seg_dir),
                filename="2026-12-14_10-00.mp4",
                size=1024,
                duration=3600.0,
                orig_ctime=hour_10,
            )
        )
        session.commit()

    # The instant path is decided by the file's probed codec, not the config.
    probed_codec = {"mp4": "h264", "h265": "hevc", "h265_plus": "hevc"}.get(
        recording_format
    )
    with (
        patch(
            "tns.domains.camera.hourly_compactor._run_ffmpeg_export"
        ) as mock_fast_export,
        patch(
            "tns.domains.camera.hourly_compactor._probe_video_codec",
            return_value=probed_codec,
        ),
    ):
        fast_artifact = prepare_continuous_download(
            get_db_session,
            "onvif_nvr_ch1",
            int(hour_10.timestamp()),
            int((hour_10 + datetime.timedelta(hours=1)).timestamp()),
            requested_format=recording_format,
            stored_format=recording_format,
            utc_offset=datetime.timedelta(0),
            segments_folder=str(seg_dir),
            temp_dir=str(tmp_path / "dl_tmp"),
        )
    mock_fast_export.assert_not_called()
    assert fast_artifact is not None
    assert fast_artifact.file_path == hourly_file
    assert fast_artifact.delete_after_send is False

    captured_cmds: list[list[str]] = []

    def _fake_export(
        ffmpeg_cmd: list[str], output_path: str, **_kwargs: object
    ) -> bool:
        captured_cmds.append(ffmpeg_cmd)
        with open(output_path, "wb") as out_f:
            out_f.write(b"SUBRANGE_OUT")
        return True

    with patch(
        "tns.domains.camera.hourly_compactor._run_ffmpeg_export",
        side_effect=_fake_export,
    ):
        sub_artifact = prepare_continuous_download(
            get_db_session,
            "onvif_nvr_ch1",
            int((hour_10 + datetime.timedelta(minutes=15)).timestamp()),
            int((hour_10 + datetime.timedelta(minutes=25)).timestamp()),
            requested_format=recording_format,
            stored_format="copy",
            utc_offset=datetime.timedelta(0),
            segments_folder=str(seg_dir),
            temp_dir=str(tmp_path / "dl_tmp"),
        )

    assert sub_artifact is not None
    assert sub_artifact.delete_after_send is True
    assert os.path.isfile(sub_artifact.file_path)
    assert len(captured_cmds) == 1
    cmd = captured_cmds[0]
    assert cmd[cmd.index("-ss") + 1] == "900.000"
    assert cmd[cmd.index("-t") + 1] == "600.000"
    assert cmd[cmd.index("-c:v") + 1] == expected_codec
    if expected_arg_marker is not None:
        assert expected_arg_marker in cmd


def test_compacted_hourly_interval_retention_and_continuous_expiry_e2e() -> None:
    """Compacted hourly MP4 is kept during active events and expires cleanly."""
    hour_10 = datetime.datetime(2026, 12, 14, 10, 0, 0, tzinfo=datetime.timezone.utc)
    hourly_path = "/store/segments/onvif_nvr_ch1/2026-12-14_10-00.mp4"
    files_data = [
        (1, 500_000_000, int(hour_10.timestamp()), hourly_path, "/store", 3600.0)
    ]
    files_arr = np.array(files_data, dtype=FILES_DTYPE)
    event_start = hour_10 + datetime.timedelta(minutes=40)
    event_end = hour_10 + datetime.timedelta(minutes=42)
    event_created = hour_10 + datetime.timedelta(minutes=41)
    recordings_arr = np.array(
        [
            (
                10,
                int(event_created.timestamp()),
                int(event_start.timestamp()),
                int(event_end.timestamp()),
                int(event_created.timestamp()),
            )
        ],
        dtype=RECORDINGS_DTYPE,
    )

    now = hour_10 + datetime.timedelta(hours=5)
    # Events retention is 6h -> 10:41 event is still active -> hourly file retained.
    kept = get_recordings_to_move(
        recordings_data=recordings_arr,
        files_data=files_arr,
        segment_length=CAMERA_SEGMENT_DURATION,
        max_bytes=0,
        min_age_timestamp=now.timestamp(),
        min_bytes=0,
        max_age_timestamp=(now - datetime.timedelta(hours=6)).timestamp(),
        file_min_age_timestamp=now.timestamp(),
        drain=False,
    )
    assert len(kept) == 0

    # Events retention expires (max_age=2h) and continuous retention expires -> deleted.
    expired_rec = get_recordings_to_move(
        recordings_data=recordings_arr,
        files_data=files_arr,
        segment_length=CAMERA_SEGMENT_DURATION,
        max_bytes=0,
        min_age_timestamp=now.timestamp(),
        min_bytes=0,
        max_age_timestamp=(now - datetime.timedelta(hours=2)).timestamp(),
        file_min_age_timestamp=now.timestamp(),
        drain=False,
    )
    assert len(expired_rec) == 1

    kept_cont = get_continuous_files_to_move(
        data=files_arr,
        max_bytes=0,
        min_age_timestamp=now.timestamp(),
        min_bytes=0,
        max_age_timestamp=(now - datetime.timedelta(hours=6)).timestamp(),
        file_min_age_timestamp=now.timestamp(),
        drain=False,
        now=now,
        schedule_entries=None,
        timezone=None,
        lookback_seconds=5,
    )
    assert len(kept_cont) == 0

    expired_cont = get_continuous_files_to_move(
        data=files_arr,
        max_bytes=0,
        min_age_timestamp=now.timestamp(),
        min_bytes=0,
        max_age_timestamp=(now - datetime.timedelta(hours=2)).timestamp(),
        file_min_age_timestamp=now.timestamp(),
        drain=False,
        now=now,
        schedule_entries=None,
        timezone=None,
        lookback_seconds=5,
    )
    assert len(expired_cont) == 1
