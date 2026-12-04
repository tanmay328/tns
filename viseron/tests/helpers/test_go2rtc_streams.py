"""Tests for go2rtc stream sync from ffmpeg camera config."""

from __future__ import annotations

from tns.helpers.go2rtc_streams import sync_go2rtc_streams


def _cfg() -> dict:
    return {
        "ffmpeg": {
            "camera": {
                "tns_3": {
                    "host": "192.168.11.26",
                    "port": 554,
                    "path": "/video/live?channel=1&subtype=0",
                    "username": "admin",
                    "password": "Tnspl@2026",
                },
                "custom": {"host": "10.0.0.9", "path": "/s", "password": "x"},
                "new_cam": {"host": "10.0.0.7", "path": "/a", "username": "u"},
            }
        },
        "go2rtc": {
            "streams": {
                "tns_3": ["rtsp://admin:Tnslpl%402026@192.168.11.26:554/video/live"],
                "custom": ["ffmpeg:rtsp://10.0.0.9/s#video=h264"],
            }
        },
    }


def test_stale_password_is_replaced_from_camera_config() -> None:
    """Corrected camera password propagates to go2rtc stream."""
    streams = sync_go2rtc_streams(_cfg())["go2rtc"]["streams"]
    assert streams["tns_3"] == [
        "rtsp://admin:Tnspl%402026@192.168.11.26:554/video/live?channel=1&subtype=0"
    ]


def test_custom_sources_untouched_and_missing_streams_added() -> None:
    """ffmpeg: sources are kept; cameras without a stream get one."""
    streams = sync_go2rtc_streams(_cfg())["go2rtc"]["streams"]
    assert streams["custom"] == ["ffmpeg:rtsp://10.0.0.9/s#video=h264"]
    assert streams["new_cam"] == ["rtsp://u@10.0.0.7:554/a"]


def test_noop_without_go2rtc_component() -> None:
    """No go2rtc key means nothing is created."""
    cfg = {"ffmpeg": {"camera": {"a": {"host": "h", "path": "/p"}}}}
    assert "go2rtc" not in sync_go2rtc_streams(cfg)
