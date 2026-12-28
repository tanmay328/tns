"""Tests for camera credential read/update helpers."""

from __future__ import annotations

import pytest
from ruamel.yaml import YAML

from tns.components.webserver.api.v1.cameras import (
    _get_camera_credentials,
    _update_camera_credentials,
    _update_device_credentials,
)

CONFIG = """\
# keep me
ffmpeg:
  camera:
    tns_3:
      name: tns 3
      host: 192.168.11.26
      port: 554
      path: /video/live?channel=1&subtype=0
      username: admin
      password: Tnslpl@2026
      stream_format: rtsp
go2rtc:
  streams:
    tns_3:
      - rtsp://admin:Tnslpl%402026@192.168.11.26:554/video/live?channel=1&subtype=0
"""


def test_get_credentials_hides_password(tmp_path) -> None:
    """Password is never returned, only whether one exists."""
    cfg = tmp_path / "config.yaml"
    cfg.write_text(CONFIG, encoding="utf-8")
    details = _get_camera_credentials(str(cfg), "tns_3")
    assert details["username"] == "admin"
    assert details["has_password"] is True
    assert "password" not in details
    with pytest.raises(KeyError):
        _get_camera_credentials(str(cfg), "missing")


def test_update_credentials_fixes_password_in_camera_and_go2rtc(tmp_path) -> None:
    """New password updates both ffmpeg camera and go2rtc stream URL."""
    cfg = tmp_path / "config.yaml"
    cfg.write_text(CONFIG, encoding="utf-8")
    result = _update_camera_credentials(
        str(cfg), "tns_3", {"username": "admin", "password": "Example@123"}
    )
    text = cfg.read_text(encoding="utf-8")
    assert "# keep me" in text
    loaded = YAML(typ="safe").load(text)
    assert loaded["ffmpeg"]["camera"]["tns_3"]["password"] == "Example@123"
    assert loaded["go2rtc"]["streams"]["tns_3"] == [
        "rtsp://admin:Example%40123@192.168.11.26:554/video/live?channel=1&subtype=0"
    ]
    assert loaded["go2rtc"]["streams"]["tns_3__sub"] == [
        "rtsp://admin:Example%40123@192.168.11.26:554/video/live?channel=1&subtype=1"
    ]
    assert result["go2rtc"]["identifier"] == "tns_3"


def test_update_credentials_blank_password_keeps_existing(tmp_path) -> None:
    """Blank password keeps the stored one while host can change."""
    cfg = tmp_path / "config.yaml"
    cfg.write_text(CONFIG, encoding="utf-8")
    _update_camera_credentials(str(cfg), "tns_3", {"host": "10.0.0.5", "password": ""})
    loaded = YAML(typ="safe").load(cfg.read_text(encoding="utf-8"))
    assert loaded["ffmpeg"]["camera"]["tns_3"]["password"] == "Tnslpl@2026"
    assert loaded["go2rtc"]["streams"]["tns_3"][0].startswith(
        "rtsp://admin:Tnslpl%402026@10.0.0.5:554"
    )


NVR_CONFIG = """\
# nvr
ffmpeg:
  camera:
    nvr_ch1:
      name: NVR ch 1
      host: 192.0.2.10
      port: 554
      path: /cam/realmonitor?channel=1&subtype=0
      username: admin
      password: oldpass
    nvr_ch2:
      name: NVR ch 2
      host: 192.0.2.10
      port: 554
      path: /cam/realmonitor?channel=2&subtype=0
      username: admin
      password: oldpass
    other:
      name: Other
      host: 198.51.100.7
      port: 554
      path: /live
      username: admin
      password: keep
go2rtc:
  streams:
    nvr_ch1:
      - rtsp://admin:oldpass@192.0.2.10:554/cam/realmonitor?channel=1&subtype=0
    nvr_ch2:
      - rtsp://admin:oldpass@192.0.2.10:554/cam/realmonitor?channel=2&subtype=0
    other:
      - rtsp://admin:keep@198.51.100.7:554/live
"""


def test_device_credentials_update_all_channels_in_one_write(tmp_path) -> None:
    """One change reaches every listed channel and leaves other devices alone."""
    cfg = tmp_path / "config.yaml"
    cfg.write_text(NVR_CONFIG, encoding="utf-8")
    result = _update_device_credentials(
        str(cfg),
        ["nvr_ch1", "nvr_ch2"],
        {"host": "192.0.2.99", "username": "svc", "password": "n3w@pw"},
    )
    assert [res["identifier"] for res in result["updated"]] == ["nvr_ch1", "nvr_ch2"]
    assert result["missing"] == []
    text = cfg.read_text(encoding="utf-8")
    assert "# nvr" in text
    loaded = YAML(typ="safe").load(text)
    for cam_id, channel in (("nvr_ch1", 1), ("nvr_ch2", 2)):
        cam = loaded["ffmpeg"]["camera"][cam_id]
        assert cam["host"] == "192.0.2.99"
        assert cam["username"] == "svc"
        assert cam["password"] == "n3w@pw"
        expected_url = (
            "rtsp://svc:n3w%40pw@192.0.2.99:554/cam/realmonitor"
            f"?channel={channel}&subtype=0"
        )
        assert loaded["go2rtc"]["streams"][cam_id] == [expected_url]
    assert loaded["ffmpeg"]["camera"]["other"]["password"] == "keep"
    assert loaded["ffmpeg"]["camera"]["other"]["host"] == "198.51.100.7"
    assert result["updated"][-1]["go2rtc"]["config"]["streams"]["nvr_ch1"]


def test_device_credentials_missing_channel_is_isolated(tmp_path) -> None:
    """A stale channel id is reported and does not block the others."""
    cfg = tmp_path / "config.yaml"
    cfg.write_text(NVR_CONFIG, encoding="utf-8")
    result = _update_device_credentials(
        str(cfg), ["gone", "nvr_ch1"], {"password": "fresh"}
    )
    assert result["missing"] == ["gone"]
    assert [res["identifier"] for res in result["updated"]] == ["nvr_ch1"]
    loaded = YAML(typ="safe").load(cfg.read_text(encoding="utf-8"))
    assert loaded["ffmpeg"]["camera"]["nvr_ch1"]["password"] == "fresh"
    assert loaded["ffmpeg"]["camera"]["nvr_ch2"]["password"] == "oldpass"


def test_device_credentials_nothing_found_does_not_write(tmp_path) -> None:
    """No matching channels leaves config.yaml byte-identical."""
    cfg = tmp_path / "config.yaml"
    cfg.write_text(NVR_CONFIG, encoding="utf-8")
    result = _update_device_credentials(str(cfg), ["gone"], {"password": "x"})
    assert result == {"updated": [], "missing": ["gone"]}
    assert cfg.read_text(encoding="utf-8") == NVR_CONFIG
