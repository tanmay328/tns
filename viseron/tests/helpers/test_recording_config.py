"""Tests for tns.helpers.filesystem_browser and tns.helpers.recording_config."""

from __future__ import annotations

import os
import subprocess
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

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
    open_native_directory_dialog,
    open_native_directory_in_explorer,
)
from tns.helpers.recording_config import (
    DEFAULT_PLAYBACK_SETTINGS,
    RECORDING_SETTINGS_STORAGE_KEY,
    VALID_RECORDING_FORMATS,
    _apply_mode_preset_to_profile,
    _default_global_profile,
    apply_recording_defaults_to_camera,
    detect_recording_format,
    get_playback_settings,
    get_playback_summary,
    get_recording_settings,
    get_slow_network_settings,
    save_playback_settings,
    save_slow_network_settings,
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
        assert parsed["detr"]["object_detector"]["model_path"] == "dfine_nano"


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
                "model_path": "dfine_small",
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
    assert parsed_mog2["detr"]["object_detector"]["model_path"] == "dfine_small"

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
    assert "detr" not in parsed_none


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
        "max_analytics_snapshots": 500,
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


def test_slow_network_settings(fake_vis) -> None:
    """Nothing is switched unless somebody asks for it."""
    assert get_slow_network_settings(fake_vis) == {"action": "warn", "full_quality": []}

    saved = save_slow_network_settings(fake_vis, {"action": "sub_stream"})
    assert saved == {"action": "sub_stream", "full_quality": []}
    saved = save_slow_network_settings(
        fake_vis, {"full_quality": ["gate", "cash_desk", "gate"]}
    )
    assert saved == {"action": "sub_stream", "full_quality": ["cash_desk", "gate"]}
    assert get_slow_network_settings(fake_vis) == saved

    # Both kinds of settings are kept in the same file
    save_playback_settings(fake_vis, {"default_tab": "timeline"})
    assert get_slow_network_settings(fake_vis) == saved
    save_slow_network_settings(fake_vis, {"action": "warn"})
    assert get_playback_settings(fake_vis)["default_tab"] == "timeline"

    with pytest.raises(ValueError, match="action"):
        save_slow_network_settings(fake_vis, {"action": "delete"})
    assert get_slow_network_settings(fake_vis)["action"] == "warn"


@pytest.mark.parametrize(
    "stored",
    [
        None,
        "sub_stream",
        {"action": "delete"},
        {"action": None, "full_quality": "gate"},
    ],
)
def test_damaged_slow_network_settings(fake_vis, stored) -> None:
    """Whatever the file holds, recording goes on with the defaults."""
    storage_module.Storage(fake_vis, RECORDING_SETTINGS_STORAGE_KEY).save(
        {"slow_network": stored}
    )
    assert get_slow_network_settings(fake_vis) == {"action": "warn", "full_quality": []}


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
    assert yolo_domain["model_path"] == "dfine_nano"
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
                "model_path": "dfine_small",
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
    assert yolo_dom_3["model_path"] == "dfine_small"
    assert yolo_cam_3["labels"][0]["label"] == "car"
    assert cam_entry_3["recorder"]["lookback"] == 12
    assert cam_entry_3["recorder"]["idle_timeout"] == 20
    assert cam_entry_3["recorder"]["create_event_clip"] is True


def test_open_native_directory_dialog_linux_headless_and_gui_fallbacks(
    tmp_path, monkeypatch
) -> None:
    """Native dialog handles headless Linux, zenity/kdialog/tk, cancel, & Windows."""
    chosen = tmp_path / "picked_storage"
    chosen.mkdir()

    # 1. Headless Linux (no DISPLAY/WAYLAND_DISPLAY) -> unsupported with message.
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    with patch("tns.helpers.filesystem_browser.is_windows", return_value=False):
        headless = open_native_directory_dialog(str(tmp_path))
    assert headless["supported"] is False
    assert headless["cancelled"] is False
    assert headless["path"] is None
    assert "DISPLAY" in headless["error"]

    # 2. Graphical Linux with zenity selecting a folder.
    monkeypatch.setenv("DISPLAY", ":0")
    with (
        patch("tns.helpers.filesystem_browser.is_windows", return_value=False),
        patch(
            "tns.helpers.filesystem_browser.shutil.which",
            side_effect=lambda name: "/usr/bin/zenity" if name == "zenity" else None,
        ),
        patch(
            "tns.helpers.filesystem_browser.subprocess.run",
            return_value=subprocess.CompletedProcess(
                ["zenity"], 0, stdout=f"{chosen}\n", stderr=""
            ),
        ),
    ):
        ok = open_native_directory_dialog(str(tmp_path))
    assert ok["supported"] is True
    assert ok["cancelled"] is False
    assert ok["path"] == normalize_tier_path(str(chosen))
    assert ok["writable"] is True
    assert ok["disk"]["total_gb"] > 0

    # 3. Graphical Linux with zenity cancel (returncode 1).
    with (
        patch("tns.helpers.filesystem_browser.is_windows", return_value=False),
        patch(
            "tns.helpers.filesystem_browser.shutil.which",
            side_effect=lambda name: "/usr/bin/zenity" if name == "zenity" else None,
        ),
        patch(
            "tns.helpers.filesystem_browser.subprocess.run",
            return_value=subprocess.CompletedProcess(
                ["zenity"], 1, stdout="", stderr=""
            ),
        ),
    ):
        cancelled = open_native_directory_dialog(str(tmp_path))
    assert cancelled == {"supported": True, "cancelled": True, "path": None}

    # 4. Graphical Linux fallback to kdialog when zenity is absent.
    with (
        patch("tns.helpers.filesystem_browser.is_windows", return_value=False),
        patch(
            "tns.helpers.filesystem_browser.shutil.which",
            side_effect=lambda name: "/usr/bin/kdialog" if name == "kdialog" else None,
        ),
        patch(
            "tns.helpers.filesystem_browser.subprocess.run",
            return_value=subprocess.CompletedProcess(
                ["kdialog"], 0, stdout=f"{chosen}\n", stderr=""
            ),
        ),
    ):
        kd_res = open_native_directory_dialog(str(tmp_path))
    assert kd_res["supported"] is True
    assert kd_res["cancelled"] is False
    assert kd_res["path"] == normalize_tier_path(str(chosen))

    # 5. Windows tkinter fallback to PowerShell FolderBrowserDialog.
    with (
        patch("tns.helpers.filesystem_browser.is_windows", return_value=True),
        patch(
            "tns.helpers.filesystem_browser._pick_directory_tkinter",
            return_value=(False, None),
        ),
        patch(
            "tns.helpers.filesystem_browser.shutil.which",
            side_effect=lambda name: (
                "powershell.exe" if name == "powershell.exe" else None
            ),
        ),
        patch(
            "tns.helpers.filesystem_browser.subprocess.run",
            return_value=subprocess.CompletedProcess(
                ["powershell.exe"], 0, stdout=f"{chosen}\n", stderr=""
            ),
        ),
    ):
        win_ps = open_native_directory_dialog(str(tmp_path))
    assert win_ps["supported"] is True
    assert win_ps["cancelled"] is False
    assert win_ps["path"] == normalize_tier_path(str(chosen))

    # 6. Windows tkinter succeeds directly.
    fake_tk = MagicMock()
    fake_fd = MagicMock()
    fake_fd.askdirectory.return_value = str(chosen)
    with (
        patch("tns.helpers.filesystem_browser.is_windows", return_value=True),
        patch(
            "tns.helpers.filesystem_browser.importlib.import_module",
            side_effect=lambda mod: fake_tk if mod == "tkinter" else fake_fd,
        ),
    ):
        win_tk = open_native_directory_dialog(str(tmp_path))
    assert win_tk["supported"] is True
    assert win_tk["cancelled"] is False
    assert win_tk["path"] == normalize_tier_path(str(chosen))


def test_open_native_directory_in_explorer_cross_platform(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Explorer launcher handles Linux/headless/Windows/macOS, fallback, & reserved."""
    recordings_dir = tmp_path / "recordings"
    recordings_dir.mkdir()
    missing_camera_dir = recordings_dir / "segments" / "cam_1"

    # 1. Reserved path raises ValueError.
    with pytest.raises(ValueError, match="reserved"):
        open_native_directory_in_explorer(TEMP_DIR)

    # 2. Empty path or no existing directory returns opened=False.
    empty_res = open_native_directory_in_explorer("   ")
    assert empty_res == {
        "supported": True,
        "opened": False,
        "path": "",
        "error": "Directory does not exist",
    }

    with patch(
        "tns.helpers.filesystem_browser._resolve_existing_directory",
        return_value=None,
    ):
        missing_res = open_native_directory_in_explorer(str(missing_camera_dir))
    assert missing_res["supported"] is True
    assert missing_res["opened"] is False
    assert missing_res["error"] == "Directory does not exist"

    # 3. Linux headless (no DISPLAY / WAYLAND_DISPLAY) -> supported=False.
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    with patch("tns.helpers.filesystem_browser.sys.platform", "linux"):
        headless = open_native_directory_in_explorer(str(missing_camera_dir))
    assert headless["supported"] is False
    assert headless["opened"] is False
    assert headless["path"] == os.path.abspath(str(recordings_dir))
    assert "DISPLAY" in headless["error"]

    # 4. Linux GUI with xdg-open launches detached and walks up to ancestor.
    monkeypatch.setenv("DISPLAY", ":0")
    with (
        patch("tns.helpers.filesystem_browser.sys.platform", "linux"),
        patch(
            "tns.helpers.filesystem_browser.shutil.which",
            side_effect=lambda name: (
                "/usr/bin/xdg-open" if name == "xdg-open" else None
            ),
        ),
        patch("tns.helpers.filesystem_browser.subprocess.Popen") as mock_popen,
    ):
        linux_ok = open_native_directory_in_explorer(str(missing_camera_dir))
    assert linux_ok == {
        "supported": True,
        "opened": True,
        "path": os.path.abspath(str(recordings_dir)),
    }
    mock_popen.assert_called_once_with(
        ["/usr/bin/xdg-open", os.path.abspath(str(recordings_dir))],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )

    # 5. Linux GUI falls back to nautilus when xdg-open is absent.
    with (
        patch("tns.helpers.filesystem_browser.sys.platform", "linux"),
        patch(
            "tns.helpers.filesystem_browser.shutil.which",
            side_effect=lambda name: (
                "/usr/bin/nautilus" if name == "nautilus" else None
            ),
        ),
        patch("tns.helpers.filesystem_browser.subprocess.Popen") as mock_popen,
    ):
        nautilus_ok = open_native_directory_in_explorer(str(recordings_dir))
    assert nautilus_ok["opened"] is True
    mock_popen.assert_called_once_with(
        ["/usr/bin/nautilus", os.path.abspath(str(recordings_dir))],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )

    # 6. Linux GUI with no file manager found -> supported=False.
    with (
        patch("tns.helpers.filesystem_browser.sys.platform", "linux"),
        patch("tns.helpers.filesystem_browser.shutil.which", return_value=None),
    ):
        no_fm = open_native_directory_in_explorer(str(recordings_dir))
    assert no_fm["supported"] is False
    assert no_fm["opened"] is False

    # 7. Windows uses os.startfile first.
    mock_startfile = MagicMock()
    with (
        patch("tns.helpers.filesystem_browser.sys.platform", "win32"),
        patch(
            "tns.helpers.filesystem_browser.os.startfile",
            mock_startfile,
            create=True,
        ),
    ):
        win_ok = open_native_directory_in_explorer(str(recordings_dir))
    assert win_ok == {
        "supported": True,
        "opened": True,
        "path": os.path.abspath(str(recordings_dir)),
    }
    mock_startfile.assert_called_once_with(os.path.abspath(str(recordings_dir)))

    # 8. Windows falls back to explorer subprocess when os.startfile fails.
    with (
        patch("tns.helpers.filesystem_browser.sys.platform", "win32"),
        patch(
            "tns.helpers.filesystem_browser.os.startfile",
            side_effect=OSError("boom"),
            create=True,
        ),
        patch("tns.helpers.filesystem_browser.subprocess.Popen") as mock_popen,
    ):
        win_fallback = open_native_directory_in_explorer(str(recordings_dir))
    assert win_fallback["opened"] is True
    mock_popen.assert_called_once_with(
        ["explorer", os.path.abspath(str(recordings_dir))],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    # 9. macOS uses `open` detached.
    with (
        patch("tns.helpers.filesystem_browser.sys.platform", "darwin"),
        patch("tns.helpers.filesystem_browser.subprocess.Popen") as mock_popen,
    ):
        mac_ok = open_native_directory_in_explorer(str(recordings_dir))
    assert mac_ok["opened"] is True
    mock_popen.assert_called_once_with(
        ["open", os.path.abspath(str(recordings_dir))],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def test_recording_format_presets_detection_and_preservation(
    tmp_path, fake_vis
) -> None:
    """recording_format cycles cleanly through presets and preserves user args."""
    assert VALID_RECORDING_FORMATS == ("copy", "mp4", "h265", "h265_plus")
    assert detect_recording_format({}) == "copy"
    assert detect_recording_format({"codec": "copy"}) == "copy"
    assert detect_recording_format({"codec": "libx264"}) == "mp4"
    assert (
        detect_recording_format(
            {"codec": "libx265", "output_args": ["-preset", "veryfast", "-crf", "26"]}
        )
        == "h265"
    )
    assert (
        detect_recording_format(
            {
                "codec": "libx265",
                "output_args": [
                    "-preset",
                    "faster",
                    "-crf",
                    "28",
                    "-tag:v",
                    "hvc1",
                    "-x265-params",
                    "keyint=150:min-keyint=25:scenecut=40:bframes=4",
                ],
            }
        )
        == "h265_plus"
    )

    cfg_path, _ = _write_sample_config(tmp_path, with_secret=False)
    # Seed an unrelated user output_arg so we verify it is never clobbered.
    yaml_rt = YAML(typ="rt")
    with open(cfg_path, encoding="utf-8") as cfg_file:
        raw_cfg = yaml_rt.load(cfg_file)
    raw_cfg["ffmpeg"]["camera"]["cam_1"]["recorder"] = {
        "output_args": ["-movflags", "+faststart"]
    }
    with open(cfg_path, "w", encoding="utf-8") as cfg_file:
        yaml_rt.dump(raw_cfg, cfg_file)

    # 1. Switch to mp4. Sample config has motion trigger on, so create_event_clip
    # is forced True (event modes always write event_clips/).
    res_mp4 = update_recording_settings(
        fake_vis, cfg_path, {"recording_format": "mp4"}
    )
    assert res_mp4["storage_changed"] is False
    assert res_mp4["settings"]["recording_format"] == "mp4"
    assert res_mp4["settings"]["recorder"]["recording_format"] == "mp4"
    assert res_mp4["settings"]["cameras"]["cam_1"]["recording_format"] == "mp4"
    parsed_mp4 = YAML(typ="safe").load((tmp_path / "config.yaml").read_text())
    rec_mp4 = parsed_mp4["ffmpeg"]["camera"]["cam_1"]["recorder"]
    assert rec_mp4["codec"] == "libx264"
    assert rec_mp4["create_event_clip"] is True
    assert rec_mp4["output_args"] == [
        "-movflags",
        "+faststart",
        "-preset",
        "veryfast",
        "-crf",
        "23",
        "-pix_fmt",
        "yuv420p",
    ]

    # 2. Switch to h265_plus -> old mp4 preset args stripped, user args preserved,
    # and create_event_clip stays True under the active motion-trigger mode.
    res_h265p = update_recording_settings(
        fake_vis, cfg_path, {"recording_format": "h265_plus"}
    )
    assert res_h265p["settings"]["recording_format"] == "h265_plus"
    assert res_h265p["settings"]["cameras"]["cam_1"]["recording_format"] == "h265_plus"
    parsed_h265p = YAML(typ="safe").load((tmp_path / "config.yaml").read_text())
    rec_h265p = parsed_h265p["ffmpeg"]["camera"]["cam_1"]["recorder"]
    assert rec_h265p["codec"] == "libx265"
    assert rec_h265p["create_event_clip"] is True
    assert "-pix_fmt" not in rec_h265p["output_args"]
    assert rec_h265p["output_args"][:2] == ["-movflags", "+faststart"]
    assert "-x265-params" in rec_h265p["output_args"]

    # 3. Newly added camera inherits saved h265_plus codec/output_args and
    # create_event_clip=True from the active motion-trigger defaults.
    new_cam_entry: dict = {}
    apply_recording_defaults_to_camera(
        vis=fake_vis,
        payload={},
        cam_entry=new_cam_entry,
        motion_detector="background_subtractor",
        enable_yolo=False,
    )
    assert new_cam_entry["recorder"]["codec"] == "libx265"
    assert new_cam_entry["recorder"]["create_event_clip"] is True
    assert "-x265-params" in new_cam_entry["recorder"]["output_args"]

    # 3b. In continuous_only and off modes, choosing h265/mp4 must keep
    # create_event_clip=False even if it was previously True.
    res_explicit_clip = update_recording_settings(
        fake_vis,
        cfg_path,
        {"mode": "motion_only", "create_event_clip": True, "recording_format": "mp4"},
    )
    assert res_explicit_clip["settings"]["recorder"]["create_event_clip"] is True

    storage_dir = tmp_path / "cont_fmt_store"
    res_cont_h265 = update_recording_settings(
        fake_vis,
        cfg_path,
        {
            "mode": "continuous_only",
            "recording_format": "h265",
            "storage": {
                "recorder_path": str(storage_dir),
                "continuous": {"enabled": True, "max_age_days": 3},
            },
        },
    )
    assert res_cont_h265["settings"]["mode"] == "continuous_only"
    assert res_cont_h265["settings"]["recording_format"] == "h265"
    assert res_cont_h265["settings"]["recorder"]["create_event_clip"] is False
    assert res_cont_h265["settings"]["cameras"]["cam_1"]["create_event_clip"] is False

    res_off_mp4 = update_recording_settings(
        fake_vis,
        cfg_path,
        {"mode": "off", "recording_format": "mp4"},
    )
    assert res_off_mp4["settings"]["mode"] == "off"
    assert res_off_mp4["settings"]["recorder"]["create_event_clip"] is False

    # Event-trigger modes always force create_event_clip=True even if payload
    # sends False (disk event_clips must match UI recording count).
    res_no_clip = update_recording_settings(
        fake_vis,
        cfg_path,
        {
            "mode": "motion_only",
            "recording_format": "h265_plus",
            "create_event_clip": False,
        },
    )
    assert res_no_clip["settings"]["recorder"]["create_event_clip"] is True
    assert (
        res_no_clip["settings"]["cameras"]["cam_1"]["recording_format"] == "h265_plus"
    )

    # 4. Switch back to copy -> codec removed, preset args stripped, user args kept.
    res_copy = update_recording_settings(
        fake_vis, cfg_path, {"recording_format": "copy"}
    )
    assert res_copy["settings"]["recording_format"] == "copy"
    assert res_copy["settings"]["cameras"]["cam_1"]["recording_format"] == "copy"
    parsed_copy = YAML(typ="safe").load((tmp_path / "config.yaml").read_text())
    rec_copy = parsed_copy["ffmpeg"]["camera"]["cam_1"]["recorder"]
    assert "codec" not in rec_copy
    assert rec_copy["output_args"] == ["-movflags", "+faststart"]

    # 5. Invalid recording_format fails without mutating disk.
    before = (tmp_path / "config.yaml").read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="recording_format"):
        update_recording_settings(fake_vis, cfg_path, {"recording_format": "avi"})
    assert (tmp_path / "config.yaml").read_text(encoding="utf-8") == before


def test_storage_snapshots_same_as_recorder_omitted_defaults_to_synced(
    tmp_path, fake_vis
) -> None:
    """Omitting snapshots_same_as_recorder keeps snapshots synced with recorder."""
    cfg_path, _ = _write_sample_config(tmp_path, with_secret=False)
    rec_a = tmp_path / "rec_a"
    snap_a = tmp_path / "snap_a"
    rec_b = tmp_path / "rec_b"
    snap_b = tmp_path / "snap_b"

    # Start with explicitly separate recorder & snapshots paths.
    res_sep = update_recording_settings(
        fake_vis,
        cfg_path,
        {
            "storage": {
                "recorder_path": str(rec_a),
                "snapshots_path": str(snap_a),
                "snapshots_same_as_recorder": False,
            }
        },
    )
    assert res_sep["settings"]["storage"]["sync_snapshots_path"] is False
    assert res_sep["settings"]["storage"]["snapshots_same_as_recorder"] is False
    assert res_sep["settings"]["storage"]["snapshots_path"] == normalize_tier_path(
        str(snap_a)
    )

    # Mode-only update leaves separate storage untouched (storage_changed=False).
    res_mode = update_recording_settings(fake_vis, cfg_path, {"mode": "ai_yolo"})
    assert res_mode["storage_changed"] is False
    assert res_mode["settings"]["storage"]["snapshots_path"] == normalize_tier_path(
        str(snap_a)
    )

    # Changing recorder_path while omitting snapshots_same_as_recorder & snapshots_path
    # defaults to syncing snapshots with the new recorder_path.
    res_sync = update_recording_settings(
        fake_vis,
        cfg_path,
        {"storage": {"recorder_path": str(rec_b)}},
    )
    assert res_sync["storage_changed"] is True
    assert res_sync["settings"]["storage"]["sync_snapshots_path"] is True
    assert res_sync["settings"]["storage"]["snapshots_same_as_recorder"] is True
    assert res_sync["settings"]["storage"]["snapshots_path"] == normalize_tier_path(
        str(rec_b)
    )

    # Explicitly changing snapshots_path while omitting snapshots_same_as_recorder
    # honors the explicit snapshots_path.
    res_explicit = update_recording_settings(
        fake_vis,
        cfg_path,
        {
            "storage": {
                "recorder_path": str(rec_b),
                "snapshots_path": str(snap_b),
            }
        },
    )
    assert res_explicit["settings"]["storage"]["sync_snapshots_path"] is False
    assert res_explicit["settings"]["storage"]["snapshots_path"] == normalize_tier_path(
        str(snap_b)
    )
    assert get_recording_settings(fake_vis, cfg_path)["storage"]["snapshots_path"] == (
        normalize_tier_path(str(snap_b))
    )


def test_default_global_profile_and_non_motion_preset_deactivation() -> None:
    """Fresh profile defaults to Everything Off; non-motion presets clear motion/AI."""
    profile = _default_global_profile()
    assert profile["mode"] == "off"
    assert profile["continuous_recording"] is False
    assert profile["create_event_clip"] is False
    assert profile["motion_detector"]["engine"] == "none"
    assert profile["motion_detector"]["trigger_event_recording"] is False
    assert profile["yolo"]["enabled"] is False
    # Bare default is motion-gated (production default). Every named mode's
    # preset overrides this below; it only stands for the "custom" mode, and the
    # object_detector self-heals it to False when no motion detector exists.
    assert profile["yolo"]["scan_on_motion_only"] is True

    for non_motion_mode in ("off", "continuous_only", "ai_yolo", "continuous_ai"):
        working = _default_global_profile()
        working["motion_detector"]["engine"] = "background_subtractor"
        working["motion_detector"]["trigger_event_recording"] = True
        working["yolo"]["scan_on_motion_only"] = True

        _apply_mode_preset_to_profile(working, non_motion_mode)
        assert working["motion_detector"]["engine"] == "none", non_motion_mode
        assert working["motion_detector"]["trigger_event_recording"] is False
        assert working["yolo"]["scan_on_motion_only"] is False

    for motion_mode in ("motion_only", "continuous_motion", "motion_ai_hybrid"):
        working = _default_global_profile()
        _apply_mode_preset_to_profile(working, motion_mode)
        assert working["motion_detector"]["engine"] == "onvif", motion_mode
        assert working["motion_detector"]["trigger_event_recording"] is True


def test_storage_and_format_save_preserves_camera_yolo_and_analytics(tmp_path) -> None:
    """Saving storage/recording_format must never wipe per-camera YOLO/analytics."""
    cfg_path = tmp_path / "config.yaml"
    rec_dir = tmp_path / "recordings"
    rec_dir.mkdir()
    cfg_path.write_text(
        """
ffmpeg:
  camera:
    cam_a:
      name: Synthetic Cam A
      host: 192.0.2.10
      port: 554
      path: /stream1
      width: 1280
      height: 720
      fps: 15
      recorder:
        continuous_recording: true
nvr:
  cam_a: {}
storage: {}
""",
        encoding="utf-8",
    )
    fake_vis = SimpleNamespace(data={})

    # Global defaults remain off / continuous_motion (like Tab 0 default)
    update_recording_settings(
        fake_vis,
        str(cfg_path),
        {"mode": "continuous_motion", "apply_to_all_cameras": False},
    )

    # Enable per-camera YOLO + trespass + people_counter + lpr override on cam_a
    update_camera_recording_override(
        fake_vis,
        str(cfg_path),
        "cam_a",
        {
            "mode": "ai_yolo",
            "continuous_recording": True,
            "yolo": {
                "enabled": True,
                "scan_on_motion_only": False,
                "labels": [{"label": "person", "confidence": 0.6}],
            },
            "analytics": {
                "trespass": {
                    "enabled": True,
                    "line": [
                        {"x": 0.1, "y": 0.5},
                        {"x": 0.9, "y": 0.5},
                    ],
                },
                "people_counter": {"enabled": True},
                "lpr": {"enabled": True},
            },
        },
    )

    # Tab 1 save: storage + recording_format WITHOUT apply_to_all_cameras
    update_recording_settings(
        fake_vis,
        str(cfg_path),
        {
            "recording_format": "h265",
            "storage": {
                "recorder_path": str(rec_dir),
                "snapshots_path": str(rec_dir),
                "sync_snapshots_path": True,
                "snapshots_same_as_recorder": True,
            },
        },
    )

    raw_after = _load_yaml_allowing_secret(cfg_path.read_text(encoding="utf-8"))
    yolo_cams = raw_after["detr"]["object_detector"]["cameras"]
    assert "cam_a" in yolo_cams
    tripwire = yolo_cams["cam_a"]["tripwire"]
    assert tripwire["trespass"]["enabled"] is True
    assert len(tripwire["line"]) == 2
    assert tripwire["people_counter"]["enabled"] is True
    assert "cam_a" in raw_after["fastalpr"]["license_plate_recognition"]["cameras"]
    # Only the recording format should have updated on cam_a's recorder
    assert raw_after["ffmpeg"]["camera"]["cam_a"]["recorder"]["codec"] == "libx265"
    assert (
        raw_after["ffmpeg"]["camera"]["cam_a"]["recorder"]["continuous_recording"]
        is True
    )


def test_apply_to_all_motion_switch_preserves_tripwire_and_lpr(tmp_path) -> None:
    """Global apply_to_all switching motion engine keeps per-camera analytics."""
    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text(
        """
ffmpeg:
  camera:
    cam_a:
      name: Synthetic Cam A
      host: 192.0.2.10
      port: 554
      path: /stream1
      width: 1280
      height: 720
      fps: 15
    cam_b:
      name: Synthetic Cam B
      host: 192.0.2.11
      port: 554
      path: /stream1
      width: 1280
      height: 720
      fps: 15
nvr:
  cam_a: {}
  cam_b: {}
onvif:
  cameras:
    cam_a:
      port: 80
    cam_b:
      port: 80
  motion_detector:
    cameras:
      cam_a:
        fps: 1.0
        area: 0.08
      cam_b:
        fps: 1.0
        area: 0.08
storage: {}
""",
        encoding="utf-8",
    )
    fake_vis = SimpleNamespace(data={})

    # Per-camera tripwire + LPR on cam_a only.
    update_camera_recording_override(
        fake_vis,
        str(cfg_path),
        "cam_a",
        {
            "mode": "motion_only",
            "motion_detector": {"engine": "onvif", "fps": 1.0, "area": 0.08},
            "yolo": {
                "enabled": True,
                "fps": 1.0,
                "scan_on_motion_only": True,
                "labels": [{"label": "person", "confidence": 0.55}],
            },
            "analytics": {
                "trespass": {
                    "enabled": True,
                    "line": [
                        {"x": 0.2, "y": 0.5},
                        {"x": 0.8, "y": 0.6},
                    ],
                },
                "people_counter": {"enabled": True},
                "lpr": {"enabled": True},
            },
        },
    )

    # Global save: switch all cameras ONVIF -> MOG2 with global YOLO disabled.
    update_recording_settings(
        fake_vis,
        str(cfg_path),
        {
            "mode": "motion_only",
            "motion_detector": {"engine": "mog2", "fps": 1.0, "area": 0.1},
            "yolo": {"enabled": False},
            "apply_to_all_cameras": True,
        },
    )

    after_mog2 = _load_yaml_allowing_secret(cfg_path.read_text(encoding="utf-8"))
    # Both cameras switched from onvif -> mog2.
    assert "motion_detector" not in after_mog2["onvif"]
    assert set(after_mog2["mog2"]["motion_detector"]["cameras"].keys()) == {
        "cam_a",
        "cam_b",
    }
    # cam_a kept its YOLO, tripwire line, trespass, people_counter, and LPR.
    yolo_cams = after_mog2["detr"]["object_detector"]["cameras"]
    assert "cam_a" in yolo_cams
    assert "cam_b" not in yolo_cams
    trip = yolo_cams["cam_a"]["tripwire"]
    assert trip["trespass"]["enabled"] is True
    assert trip["people_counter"]["enabled"] is True
    assert len(trip["line"]) == 2
    assert trip["line"][0]["x"] == pytest.approx(0.2)
    assert "cam_a" in after_mog2["fastalpr"]["license_plate_recognition"]["cameras"]

    # Switching motion to none keeps cam_a tripwire alive with scan_on_motion_only off.
    update_recording_settings(
        fake_vis,
        str(cfg_path),
        {
            "mode": "off",
            "motion_detector": {"engine": "none", "trigger_event_recording": False},
            "yolo": {"enabled": False},
            "apply_to_all_cameras": True,
        },
    )
    after_none = _load_yaml_allowing_secret(cfg_path.read_text(encoding="utf-8"))
    assert "mog2" not in after_none
    assert (
        after_none["detr"]["object_detector"]["cameras"]["cam_a"]["scan_on_motion_only"]
        is False
    )

    # Explicit preserve_camera_analytics=False still overwrites and prunes cleanly.
    update_recording_settings(
        fake_vis,
        str(cfg_path),
        {
            "mode": "off",
            "motion_detector": {"engine": "none", "trigger_event_recording": False},
            "yolo": {"enabled": False},
            "apply_to_all_cameras": True,
            "preserve_camera_analytics": False,
        },
    )
    after_wipe = _load_yaml_allowing_secret(cfg_path.read_text(encoding="utf-8"))
    assert "detr" not in after_wipe
    assert "fastalpr" not in after_wipe


def test_max_analytics_snapshots_setting_validation_and_persistence() -> None:
    """max_analytics_snapshots defaults to 500, allows >2000, rejects invalid values."""
    fake_vis = SimpleNamespace(data={})
    assert get_playback_settings(fake_vis)["max_analytics_snapshots"] == 500

    saved = save_playback_settings(fake_vis, {"max_analytics_snapshots": 5000})
    assert saved["max_analytics_snapshots"] == 5000
    assert get_playback_settings(fake_vis)["max_analytics_snapshots"] == 5000

    for bad_val in (0, -5, 1.5, True, "500"):
        with pytest.raises(ValueError, match="max_analytics_snapshots"):
            save_playback_settings(fake_vis, {"max_analytics_snapshots": bad_val})
