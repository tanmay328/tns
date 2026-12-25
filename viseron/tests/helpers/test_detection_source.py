"""Tests for the detection-source selector (camera edge first, TNS fallback)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from ruamel.yaml import YAML

import tns.config as tns_config_module
import tns.helpers.storage as storage_module
from tns.helpers.recording_config import (
    DEFAULT_DETECTION_SOURCE,
    apply_detection_source,
    derive_detection_source,
    effective_detection_source,
    get_recording_settings,
    update_camera_recording_override,
    update_recording_settings,
)

CAMERA_ONLY = "camera_only"
ONLY_EDGE = {"motion_detector": {"detection_source": CAMERA_ONLY}}

CONFIG = """\
ffmpeg:
  camera:
    edge_cam:
      name: Edge Cam
      host: 192.0.2.10
      port: 554
      path: /live
    plain_cam:
      name: Plain Cam
      host: 192.0.2.11
      port: 554
      path: /live
onvif:
  cameras:
    edge_cam:
      port: 80
background_subtractor:
  motion_detector:
    cameras:
      edge_cam:
        fps: 1
        trigger_event_recording: true
      plain_cam:
        fps: 1
        trigger_event_recording: true
nvr:
  edge_cam: {}
  plain_cam: {}
"""


@pytest.fixture(autouse=True)
def isolate_storage_and_secrets(tmp_path, monkeypatch):
    """Redirect STORAGE_PATH and SECRETS_PATH to tmp_path for all tests."""
    tns_dir = tmp_path / ".tns"
    tns_dir.mkdir(exist_ok=True)
    monkeypatch.setattr(storage_module, "STORAGE_PATH", str(tns_dir))
    monkeypatch.setattr(
        tns_config_module, "SECRETS_PATH", str(tmp_path / "secrets.yaml")
    )


@pytest.fixture(name="vis")
def vis_fixture():
    """Return a minimal TNS stand-in."""
    return SimpleNamespace(data={})


@pytest.fixture(name="cfg_path")
def cfg_path_fixture(tmp_path) -> str:
    """Write the two-camera config (one ONVIF-capable) and return its path."""
    path = tmp_path / "config.yaml"
    path.write_text(CONFIG, encoding="utf-8")
    return str(path)


def _motion_entry(cfg_path: str, camera_id: str) -> tuple[str, dict]:
    with open(cfg_path, encoding="utf-8") as handle:
        data = YAML(typ="safe").load(handle)
    for engine in ("onvif", "mog2", "background_subtractor"):
        cams = ((data.get(engine) or {}).get("motion_detector") or {}).get(
            "cameras"
        ) or {}
        if camera_id in cams:
            return engine, cams[camera_id]
    return "none", {}


def test_derive_and_apply_round_trip() -> None:
    """Each source maps to exactly one engine/fallback state and back."""
    assert DEFAULT_DETECTION_SOURCE == "camera_first"
    for source in ("camera_first", "camera_only", "tns"):
        motion = {"engine": "mog2", "fallback_to_mog2": True}
        apply_detection_source(motion, source)
        assert derive_detection_source(motion) == source
    motion = {"engine": "background_subtractor"}
    apply_detection_source(motion, "tns")
    assert motion["engine"] == "background_subtractor"
    assert derive_detection_source({"engine": "none"}) is None
    with pytest.raises(ValueError, match="detection_source"):
        apply_detection_source({"engine": "mog2"}, "cloud")


def test_effective_source_degrades_without_edge_events() -> None:
    """Camera sources fall back to TNS on cameras without ONVIF events."""
    assert effective_detection_source("camera_first", edge_available=False) == "tns"
    assert effective_detection_source("camera_only", edge_available=False) == "tns"
    assert (
        effective_detection_source("camera_first", edge_available=True)
        == "camera_first"
    )
    assert effective_detection_source(None, edge_available=True) is None


def test_read_path_reports_source_and_availability(vis, cfg_path) -> None:
    """Settings expose the derived source and per-camera edge availability."""
    settings = get_recording_settings(vis, cfg_path)
    edge, plain = settings["cameras"]["edge_cam"], settings["cameras"]["plain_cam"]
    assert edge["detection_source"] == "tns"
    assert edge["detection_source_available"] is True
    assert plain["detection_source_available"] is False
    assert settings["detection_source_available"] is True
    assert settings["detection_sources"] == ["camera_first", "camera_only", "tns"]
    assert "detection_source" not in edge["motion_detector"]


def test_zero_cameras_has_no_edge_availability(vis, tmp_path) -> None:
    """A clean install reports no edge availability and never errors."""
    path = tmp_path / "empty.yaml"
    path.write_text("ffmpeg: {}\n", encoding="utf-8")
    settings = get_recording_settings(vis, str(path))
    assert settings["cameras"] == {}
    assert settings["detection_source_available"] is False


def test_per_camera_override_is_isolated(vis, cfg_path) -> None:
    """Setting one camera's source never touches another camera."""
    res = update_camera_recording_override(
        vis, cfg_path, "edge_cam", ONLY_EDGE
    )
    assert res["camera"]["detection_source"] == "camera_only"
    engine, entry = _motion_entry(cfg_path, "edge_cam")
    assert engine == "onvif"
    assert entry["fallback_to_mog2"] is False
    assert _motion_entry(cfg_path, "plain_cam")[0] == "background_subtractor"


def test_camera_source_on_non_onvif_camera_falls_back_to_tns(vis, cfg_path) -> None:
    """Camera first on a camera without ONVIF is stored as TNS motion."""
    res = update_camera_recording_override(
        vis,
        cfg_path,
        "plain_cam",
        {"motion_detector": {"detection_source": "camera_first"}},
    )
    assert res["camera"]["effective_detection_source"] == "tns"
    assert _motion_entry(cfg_path, "plain_cam")[0] == "mog2"


def test_mode_preset_change_keeps_source_choice(vis, cfg_path) -> None:
    """Switching between motion modes keeps the camera's chosen source."""
    update_camera_recording_override(
        vis, cfg_path, "edge_cam", ONLY_EDGE
    )
    res = update_camera_recording_override(
        vis, cfg_path, "edge_cam", {"mode": "motion_ai_hybrid"}
    )
    assert res["camera"]["detection_source"] == "camera_only"


def test_global_apply_to_all_respects_per_camera_opt_out(vis, cfg_path) -> None:
    """Global source reaches all cameras only when apply_to_all_cameras is on."""
    update_camera_recording_override(
        vis, cfg_path, "edge_cam", ONLY_EDGE
    )
    update_recording_settings(
        vis,
        cfg_path,
        {
            "apply_to_all_cameras": False,
            "motion_detector": {"engine": "mog2", "detection_source": "tns"},
        },
    )
    engine, entry = _motion_entry(cfg_path, "edge_cam")
    assert engine == "onvif"
    assert entry["fallback_to_mog2"] is False

    update_recording_settings(
        vis,
        cfg_path,
        {"motion_detector": {"engine": "onvif", "detection_source": "camera_first"}},
    )
    settings = get_recording_settings(vis, cfg_path)
    assert settings["cameras"]["edge_cam"]["detection_source"] == "camera_first"
    assert settings["cameras"]["plain_cam"]["effective_detection_source"] == "tns"
    assert settings["detection_source"] == "camera_first"


def test_conflicting_or_disabled_input_is_rejected_without_writing(
    vis, cfg_path
) -> None:
    """Contradictory payloads fail loudly and leave config.yaml untouched."""
    with open(cfg_path, encoding="utf-8") as handle:
        before = handle.read()
    with pytest.raises(ValueError, match="conflicts"):
        update_camera_recording_override(
            vis,
            cfg_path,
            "edge_cam",
            {"motion_detector": {"engine": "mog2", "detection_source": "camera_first"}},
        )
    with pytest.raises(ValueError, match="needs motion detection"):
        update_camera_recording_override(
            vis,
            cfg_path,
            "edge_cam",
            {"motion_detector": {"engine": "none", "detection_source": "tns"}},
        )
    with open(cfg_path, encoding="utf-8") as handle:
        assert handle.read() == before


def test_camera_only_source_keeps_tripwire_yolo_scanning(vis, cfg_path) -> None:
    """Camera-edge motion never gates the tripwire: YOLO keeps scanning every
    frame and the tripwire tuning survives the YAML write-back."""
    update_camera_recording_override(
        vis,
        cfg_path,
        "edge_cam",
        {
            "motion_detector": {"detection_source": CAMERA_ONLY},
            "yolo": {"enabled": True, "fps": 5.0, "scan_on_motion_only": True},
            "analytics": {
                "trespass": {
                    "enabled": True,
                    "line": [{"x": 0.2, "y": 0.5}, {"x": 0.8, "y": 0.5}],
                    "line_mode": "extended",
                    "jitter_sensitivity": 70,
                }
            },
        },
    )
    with open(cfg_path, encoding="utf-8") as handle:
        data = YAML(typ="safe").load(handle)
    yolo_cam = data["yolo"]["object_detector"]["cameras"]["edge_cam"]
    assert yolo_cam["scan_on_motion_only"] is False
    assert yolo_cam["tripwire"]["trespass"]["enabled"] is True
    assert yolo_cam["tripwire"]["line_mode"] == "extended"
    assert yolo_cam["tripwire"]["jitter_sensitivity"] == 70
    plain_cams = data["yolo"]["object_detector"]["cameras"]
    assert "plain_cam" not in plain_cams

    edge = get_recording_settings(vis, cfg_path)["cameras"]["edge_cam"]
    trespass = edge["analytics"]["trespass"]
    assert trespass["line_mode"] == "extended"
    assert trespass["jitter_sensitivity"] == 70
