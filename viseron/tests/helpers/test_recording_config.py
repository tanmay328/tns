"""Tests for tns.helpers.filesystem_browser and tns.helpers.recording_config."""

from __future__ import annotations

import os
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from ruamel.yaml import YAML

import tns.config as tns_config_module
import tns.helpers.storage as storage_module
from tns.components.storage.config import _is_reserved_path, normalize_tier_path
from tns.const import TEMP_DIR
from tns.helpers.filesystem_browser import (
    browse_directory,
    create_directory_safe,
    get_disk_metrics,
    is_directory_writable,
    list_root_locations,
)
from tns.helpers.recording_config import (
    DEFAULT_PLAYBACK_SETTINGS,
    apply_recording_defaults_to_camera,
    get_playback_settings,
    get_playback_summary,
    save_playback_settings,
    update_camera_recording_override,
    update_recording_settings,
)


def _load_yaml_allowing_secret(raw_text: str) -> dict:
    """Load YAML safely while resolving !secret tags to their tag key names."""
    yaml_safe = YAML(typ="safe", pure=True)
    yaml_safe.constructor.add_constructor(
        "!secret",
        lambda loader, node: f"!secret:{loader.construct_scalar(node)}",
    )
    return yaml_safe.load(raw_text)


@pytest.fixture(autouse=True)
def isolate_storage_and_secrets(tmp_path, monkeypatch):
    """Redirect STORAGE_PATH and SECRETS_PATH to tmp_path for all tests."""
    tns_dir = tmp_path / ".tns"
    tns_dir.mkdir(exist_ok=True)
    secrets_file = tmp_path / "secrets.yaml"
    monkeypatch.setattr(storage_module, "STORAGE_PATH", str(tns_dir))
    monkeypatch.setattr(tns_config_module, "SECRETS_PATH", str(secrets_file))
    return tmp_path


@pytest.fixture(name="fake_vis")
def fake_vis_fixture():
    """Return a minimal TNS stand-in."""
    return SimpleNamespace(data={})


def _write_sample_config(
    tmp_path,
    *,
    with_secret: bool = True,
    two_cameras: bool = False,
) -> tuple[str, str]:
    """Create a sample config.yaml (and optional secrets.yaml) in tmp_path."""
    cfg_path = tmp_path / "config.yaml"
    if with_secret:
        secrets_path = tmp_path / "secrets.yaml"
        secrets_path.write_text("camera_password: SuperSecret123\n", encoding="utf-8")
        password_line = "      password: !secret camera_password  # keep secret tag\n"
    else:
        password_line = "      password: plain_pw\n"

    cam2_block = ""
    nvr_cam2 = ""
    md_cam2 = ""
    if two_cameras:
        cam2_block = (
            "    cam_2:\n"
            "      name: Back Yard\n"
            "      host: 192.168.1.12\n"
            "      port: 554\n"
            "      path: /stream1\n"
        )
        nvr_cam2 = "  cam_2: {}\n"
        md_cam2 = "        cam_2:\n          fps: 1\n"

    content = (
        "# Top comment must survive\n"
        "ffmpeg:\n"
        "  camera:\n"
        "    cam_1:\n"
        "      name: Front Door\n"
        "      host: 192.168.1.10\n"
        "      port: 554\n"
        "      path: /live\n"
        "      username: admin\n"
        f"{password_line}"
        f"{cam2_block}"
        "background_subtractor:\n"
        "  motion_detector:\n"
        "    cameras:\n"
        "      cam_1:\n"
        "        fps: 1\n"
        "        trigger_event_recording: true\n"
        f"{md_cam2}"
        "nvr:\n"
        "  cam_1: {}\n"
        f"{nvr_cam2}"
    )
    cfg_path.write_text(content, encoding="utf-8")
    return str(cfg_path), content


def test_filesystem_browser_navigation_and_filtering(tmp_path) -> None:
    """browse_directory handles root view, subpath sorting, and hidden/system skips."""
    (tmp_path / "BetaCam").mkdir()
    (tmp_path / "alpha_rec").mkdir()
    (tmp_path / ".hidden").mkdir()
    (tmp_path / "$RECYCLE.BIN").mkdir()
    (tmp_path / "System Volume Information").mkdir()
    (tmp_path / "sample.txt").write_text("file", encoding="utf-8")

    root_view = browse_directory(None, current_storage_path=str(tmp_path / "alpha_rec"))
    assert root_view["is_root"] is True
    assert root_view["directories"] == []
    assert isinstance(root_view["roots"], list)
    assert len(root_view["roots"]) >= 1
    assert any(item["label"] == "Current Storage" for item in root_view["quick_paths"])

    sub_view = browse_directory(str(tmp_path))
    assert sub_view["is_root"] is False
    assert sub_view["writable"] is True
    assert sub_view["is_reserved"] is False
    assert sub_view["disk"]["total_gb"] > 0
    assert [d["name"] for d in sub_view["directories"]] == ["alpha_rec", "BetaCam"]
    assert sub_view["parent_path"] == os.path.dirname(os.path.abspath(str(tmp_path)))

    with pytest.raises(FileNotFoundError):
        browse_directory(str(tmp_path / "does_not_exist"))
    with pytest.raises(NotADirectoryError):
        browse_directory(str(tmp_path / "sample.txt"))


def test_filesystem_browser_rejects_reserved_and_unsafe_creation(tmp_path) -> None:
    """Reserved temp paths and path traversal or invalid folder names fail cleanly."""
    assert _is_reserved_path("/tmp") is True
    assert _is_reserved_path("/tmp/tns") is True
    assert _is_reserved_path(TEMP_DIR) is True

    for reserved in ("/tmp", "/tmp/tns", TEMP_DIR):
        with pytest.raises(ValueError, match="reserved"):
            browse_directory(reserved)
        with pytest.raises(ValueError, match="reserved"):
            create_directory_safe(reserved, "recordings")

    created = create_directory_safe(str(tmp_path), "NVR_Recordings")
    assert created["created"] is True
    assert created["writable"] is True
    assert os.path.isdir(created["path"])

    nested = create_directory_safe(created["path"], "2026")
    assert os.path.isdir(nested["path"])

    bad_names = (
        "",
        "   ",
        "..",
        "../escape",
        "bad/name",
        "bad\\name",
        "a:b",
        "x*y",
        "CON",
    )
    for bad_name in bad_names:
        with pytest.raises(ValueError):
            create_directory_safe(str(tmp_path), bad_name)


def test_filesystem_browser_handles_os_errors_and_writability(tmp_path) -> None:
    """Disk metrics, writability, and Windows unready drives degrade gracefully."""
    assert is_directory_writable(str(tmp_path)) is True
    assert is_directory_writable(str(tmp_path / "missing")) is False

    # Probe files must be cleaned up.
    probes = [p for p in os.listdir(tmp_path) if p.startswith(".tns_write_probe_")]
    assert probes == []

    with patch("tns.helpers.filesystem_browser.open", side_effect=OSError("denied")):
        assert is_directory_writable(str(tmp_path)) is False

    with patch(
        "tns.helpers.filesystem_browser.psutil.disk_usage",
        side_effect=OSError("unready"),
    ):
        metrics = get_disk_metrics(str(tmp_path))
        assert metrics == {
            "total_gb": 0.0,
            "used_gb": 0.0,
            "free_gb": 0.0,
            "percent": 0.0,
        }

    fake_part = SimpleNamespace(mountpoint="Z:\\")
    with (
        patch("tns.helpers.filesystem_browser.is_windows", return_value=True),
        patch(
            "tns.helpers.filesystem_browser.psutil.disk_partitions",
            return_value=[fake_part],
        ),
        patch("tns.helpers.filesystem_browser.os.path.exists", return_value=True),
        patch("tns.helpers.filesystem_browser.os.path.isdir", return_value=True),
        patch(
            "tns.helpers.filesystem_browser.psutil.disk_usage",
            side_effect=OSError("no media in drive"),
        ),
    ):
        assert list_root_locations() == []


def test_update_storage_tiers_preserves_comments_and_secrets(
    tmp_path, fake_vis
) -> None:
    """Updating storage preserves comments and !secret tags in config.yaml."""
    cfg_path, _ = _write_sample_config(tmp_path, with_secret=True)
    target_dir = tmp_path / "SurveillanceData"

    res = update_recording_settings(
        fake_vis,
        cfg_path,
        {
            "storage": {
                "recorder_path": str(target_dir),
                "sync_snapshots_path": True,
                "continuous": {"enabled": False},
                "events": {"max_age_days": 14, "max_size_gb": 50},
                "snapshots": {"max_age_days": 10},
            }
        },
    )
    assert res["storage_changed"] is True
    assert res["config_changed"] is True
    assert os.path.isdir(target_dir)

    raw_text = (tmp_path / "config.yaml").read_text(encoding="utf-8")
    assert "# Top comment must survive" in raw_text
    assert "!secret camera_password" in raw_text
    assert "SuperSecret123" not in raw_text

    parsed = _load_yaml_allowing_secret(raw_text)
    expected_path = normalize_tier_path(str(target_dir))
    assert parsed["storage"]["recorder"]["tiers"][0]["path"] == expected_path
    assert parsed["storage"]["snapshots"]["tiers"][0]["path"] == expected_path
    assert "continuous" not in parsed["storage"]["recorder"]["tiers"][0]
    assert parsed["storage"]["recorder"]["tiers"][0]["events"]["max_age"] == {
        "days": 14
    }
    assert parsed["storage"]["recorder"]["tiers"][0]["events"]["max_size"] == {
        "gb": 50.0
    }

    # Mode-only update without changing storage reports storage_changed=False.
    res_mode = update_recording_settings(fake_vis, cfg_path, {"mode": "ai_yolo"})
    assert res_mode["storage_changed"] is False
    assert res_mode["settings"]["mode"] == "ai_yolo"


@pytest.mark.parametrize(
    ("mode_id", "expected_cont", "expected_md_trig", "expected_yolo"),
    [
        ("off", False, False, False),
        ("motion_only", False, True, False),
        ("continuous_only", True, False, False),
        ("continuous_motion", True, True, False),
        ("ai_yolo", False, False, True),
        ("continuous_ai", True, False, True),
        ("motion_ai_hybrid", False, True, True),
    ],
)
def test_all_seven_recording_modes_and_engine_switching(
    tmp_path,
    fake_vis,
    mode_id: str,
    expected_cont: bool,
    expected_md_trig: bool,
    expected_yolo: bool,
) -> None:
    """All 7 recording presets round-trip accurately and clean up inactive engines."""
    cfg_path, _ = _write_sample_config(tmp_path, with_secret=True)
    storage_dir = tmp_path / "rec_store"

    # Seed storage first so switching continuous modes keeps a valid temp path.
    update_recording_settings(
        fake_vis,
        cfg_path,
        {
            "storage": {
                "recorder_path": str(storage_dir),
                "continuous": {"enabled": True, "max_age_days": 7},
                "events": {"max_age_days": 7},
            }
        },
    )

    res = update_recording_settings(fake_vis, cfg_path, {"mode": mode_id})
    settings = res["settings"]
    assert settings["mode"] == mode_id
    assert settings["recorder"]["continuous_recording"] is expected_cont
    assert settings["motion_detector"]["trigger_event_recording"] is expected_md_trig
    assert settings["yolo"]["enabled"] is expected_yolo

    cam = settings["cameras"]["cam_1"]
    assert cam["mode"] == mode_id
    if expected_yolo:
        parsed = _load_yaml_allowing_secret(
            (tmp_path / "config.yaml").read_text(encoding="utf-8")
        )
        assert parsed["yolo"]["object_detector"]["model_path"] == "yolov8n.pt"


def test_engine_switching_cleans_inactive_motion_and_yolo_roots(
    tmp_path, fake_vis
) -> None:
    """Switching background_subtractor <-> mog2 <-> none prunes stale roots."""
    cfg_path, _ = _write_sample_config(tmp_path, with_secret=False)

    # Switch to mog2 + YOLO enabled.
    update_recording_settings(
        fake_vis,
        cfg_path,
        {
            "mode": "motion_ai_hybrid",
            "motion_detector": {"engine": "mog2", "trigger_event_recording": True},
            "yolo": {
                "enabled": True,
                "model_path": "yolov8s.pt",
                "labels": [
                    {
                        "label": "car",
                        "confidence": 0.65,
                        "trigger_event_recording": True,
                    }
                ],
            },
        },
    )
    parsed_mog2 = YAML(typ="safe").load(
        (tmp_path / "config.yaml").read_text(encoding="utf-8")
    )
    assert "background_subtractor" not in parsed_mog2
    assert "cam_1" in parsed_mog2["mog2"]["motion_detector"]["cameras"]
    assert parsed_mog2["yolo"]["object_detector"]["model_path"] == "yolov8s.pt"

    # Switch motion to none & disable YOLO -> both mog2 and yolo pruned cleanly.
    update_recording_settings(
        fake_vis,
        cfg_path,
        {
            "mode": "off",
            "motion_detector": {"engine": "none", "trigger_event_recording": False},
            "yolo": {"enabled": False},
        },
    )
    parsed_none = YAML(typ="safe").load(
        (tmp_path / "config.yaml").read_text(encoding="utf-8")
    )
    assert "background_subtractor" not in parsed_none
    assert "mog2" not in parsed_none
    assert "yolo" not in parsed_none


def test_per_camera_overrides_and_validation_rollbacks(tmp_path, fake_vis) -> None:
    """Per-camera overrides work independently; invalid input never mutates disk."""
    cfg_path, _ = _write_sample_config(tmp_path, with_secret=True, two_cameras=True)

    override_res = update_camera_recording_override(
        fake_vis,
        cfg_path,
        "cam_2",
        {
            "mode": "ai_yolo",
            "lookback": 15,
            "idle_timeout": 25,
            "create_event_clip": True,
            "schedule": {
                "enabled": True,
                "timezone": "Asia/Kolkata",
                "events": [{"start": "0 8 * * mon-fri", "end": "0 18 * * mon-fri"}],
                "continuous": [],
            },
        },
    )
    assert override_res["restart_required"] is False
    assert override_res["camera"]["mode"] == "ai_yolo"
    assert override_res["camera"]["lookback"] == 15
    assert override_res["camera"]["schedule"]["enabled"] is True
    assert override_res["settings"]["cameras"]["cam_1"]["mode"] == "motion_only"

    snapshot_before = (tmp_path / "config.yaml").read_text(encoding="utf-8")

    # Invalid cron must fail without modifying config.yaml.
    with pytest.raises(ValueError, match="schedule"):
        update_camera_recording_override(
            fake_vis,
            cfg_path,
            "cam_1",
            {
                "schedule": {
                    "enabled": True,
                    "events": [{"start": "invalid cron", "end": "0 18 * * *"}],
                }
            },
        )
    assert (tmp_path / "config.yaml").read_text(encoding="utf-8") == snapshot_before

    # Invalid timezone must fail without modifying config.yaml.
    with pytest.raises(ValueError, match="schedule"):
        update_camera_recording_override(
            fake_vis,
            cfg_path,
            "cam_1",
            {
                "schedule": {
                    "enabled": True,
                    "timezone": "Invalid/Zone_XYZ",
                    "events": [{"start": "0 8 * * *", "end": "0 18 * * *"}],
                }
            },
        )
    assert (tmp_path / "config.yaml").read_text(encoding="utf-8") == snapshot_before

    # Non-writable path rejection must leave config.yaml untouched.
    unwritable_dir = tmp_path / "ro_dir"
    unwritable_dir.mkdir()
    with (
        patch(
            "tns.helpers.recording_config.is_directory_writable",
            return_value=False,
        ),
        pytest.raises(ValueError, match="not writable"),
    ):
        update_recording_settings(
            fake_vis,
            cfg_path,
            {"storage": {"recorder_path": str(unwritable_dir)}},
        )
    assert (tmp_path / "config.yaml").read_text(encoding="utf-8") == snapshot_before

    # Reserved path rejection (/tmp and TEMP_DIR) must leave config.yaml untouched.
    for reserved_path in ("/tmp", "/tmp/tns", TEMP_DIR):
        with pytest.raises(ValueError, match="reserved"):
            update_recording_settings(
                fake_vis,
                cfg_path,
                {"storage": {"recorder_path": reserved_path}},
            )
        assert (tmp_path / "config.yaml").read_text(encoding="utf-8") == snapshot_before

    # Reset camera override back to global defaults.
    reset_res = update_camera_recording_override(
        fake_vis, cfg_path, "cam_2", {"reset_to_defaults": True}
    )
    assert reset_res["camera"]["lookback"] == 5

    with pytest.raises(KeyError):
        update_camera_recording_override(
            fake_vis, cfg_path, "missing_cam", {"mode": "off"}
        )


def test_playback_settings_and_summary(tmp_path, fake_vis) -> None:
    """Playback settings persist across loads and summary reflects active config."""
    assert get_playback_settings(fake_vis) == DEFAULT_PLAYBACK_SETTINGS

    saved = save_playback_settings(
        fake_vis,
        {
            "default_tab": "timeline",
            "default_playback_speed": 2,
            "lookback_adjust": False,
            "group_cameras": True,
            "show_mode_banner": False,
        },
    )
    assert saved == {
        "default_tab": "timeline",
        "default_playback_speed": 2,
        "lookback_adjust": False,
        "group_cameras": True,
        "show_mode_banner": False,
    }
    assert get_playback_settings(fake_vis) == saved

    with pytest.raises(ValueError, match="default_tab"):
        save_playback_settings(fake_vis, {"default_tab": "grid"})
    with pytest.raises(ValueError, match="default_playback_speed"):
        save_playback_settings(fake_vis, {"default_playback_speed": 3})
    with pytest.raises(ValueError, match="default_playback_speed"):
        save_playback_settings(fake_vis, {"default_playback_speed": True})

    cfg_path, _ = _write_sample_config(tmp_path, with_secret=True)
    storage_dir = tmp_path / "rec_summary"
    update_recording_settings(
        fake_vis,
        cfg_path,
        {
            "mode": "continuous_motion",
            "storage": {
                "recorder_path": str(storage_dir),
                "continuous": {"enabled": True, "max_age_days": 5},
                "events": {"max_age_days": 10},
            },
        },
    )

    summary_resp = get_playback_summary(fake_vis, cfg_path)
    assert summary_resp["playback"] == saved
    summary = summary_resp["summary"]
    assert summary["mode"] == "continuous_motion"
    assert summary["continuous_enabled"] is True
    assert summary["events_enabled"] is True
    assert summary["events_retention_days"] == 10
    assert summary["continuous_retention_days"] == 5
    assert summary["camera_count"] == 1
    assert "SuperSecret123" not in str(summary_resp)


def test_apply_recording_defaults_to_camera_compatibility(tmp_path, fake_vis) -> None:
    """Verify add-camera defaults compatibility for YOLO and motion-only cameras."""
    # Case 1: enable_yolo=True, no saved defaults -> md_cam stays {"fps": 1}.
    cam_entry = {}
    md_cam = {}
    yolo_domain = {}
    yolo_cam = {}
    apply_recording_defaults_to_camera(
        vis=fake_vis,
        payload={},
        cam_entry=cam_entry,
        motion_detector="background_subtractor",
        enable_yolo=True,
        md_cam=md_cam,
        yolo_domain=yolo_domain,
        yolo_cam=yolo_cam,
    )
    assert md_cam == {"fps": 1}
    assert yolo_domain["model_path"] == "yolov8n.pt"
    assert "recorder" not in cam_entry

    # Case 2: enable_yolo=False, no saved defaults -> trigger_event_recording=True.
    cam_entry_2 = {}
    md_cam_2 = {}
    apply_recording_defaults_to_camera(
        vis=fake_vis,
        payload={},
        cam_entry=cam_entry_2,
        motion_detector="background_subtractor",
        enable_yolo=False,
        md_cam=md_cam_2,
    )
    assert md_cam_2 == {"fps": 1, "trigger_event_recording": True}

    # Case 3: Saved defaults propagate into newly added cameras.
    cfg_path = str(tmp_path / "empty_config.yaml")
    update_recording_settings(
        fake_vis,
        cfg_path,
        {
            "mode": "motion_ai_hybrid",
            "lookback": 12,
            "idle_timeout": 20,
            "create_event_clip": True,
            "yolo": {
                "enabled": True,
                "model_path": "yolov8m.pt",
                "labels": [
                    {
                        "label": "car",
                        "confidence": 0.6,
                        "trigger_event_recording": True,
                    }
                ],
            },
        },
    )
    cam_entry_3 = {}
    md_cam_3 = {}
    yolo_dom_3 = {}
    yolo_cam_3 = {}
    apply_recording_defaults_to_camera(
        vis=fake_vis,
        payload={},
        cam_entry=cam_entry_3,
        motion_detector="background_subtractor",
        enable_yolo=True,
        md_cam=md_cam_3,
        yolo_domain=yolo_dom_3,
        yolo_cam=yolo_cam_3,
    )
    assert md_cam_3["trigger_event_recording"] is True
    assert yolo_dom_3["model_path"] == "yolov8m.pt"
    assert yolo_cam_3["labels"][0]["label"] == "car"
    assert cam_entry_3["recorder"]["lookback"] == 12
    assert cam_entry_3["recorder"]["idle_timeout"] == 20
    assert cam_entry_3["recorder"]["create_event_clip"] is True
