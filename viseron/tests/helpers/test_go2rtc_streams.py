"""Tests for go2rtc stream sync from ffmpeg camera config."""

from __future__ import annotations

import pytest

from tns.helpers.go2rtc_streams import (
    is_same_source,
    with_time_limit,
    infer_substream_path,
    make_substream_id,
    strip_substream_suffix,
    sync_go2rtc_streams,
)


def _cfg() -> dict:
    return {
        "ffmpeg": {
            "camera": {
                "tns_3": {
                    "host": "192.168.11.26",
                    "port": 554,
                    "path": "/video/live?channel=1&subtype=0",
                    "username": "admin",
                    "password": "Example@123",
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
        "rtsp://admin:Example%40123@192.168.11.26:554/video/live?channel=1&subtype=0"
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


def test_substream_sync_explicit_inferred_and_pruned() -> None:
    """Register explicit and inferred __sub streams and prune stale entries."""
    cfg = {
        "ffmpeg": {
            "camera": {
                "nvr_ch1": {
                    "host": "192.168.11.75",
                    "port": 554,
                    "path": "/unicast/c1/s0/live",
                    "username": "admin",
                    "password": "Pw@1",
                    "substream": {"path": "/unicast/c1/s1/live"},
                },
                "cp_cam": {
                    "host": "192.168.11.24",
                    "port": 554,
                    "path": "/video/live?channel=1&subtype=0",
                    "username": "admin",
                    "password": "Pw@2",
                },
                "single_cam": {
                    "host": "10.0.0.8",
                    "port": 554,
                    "path": "/custom_only",
                },
            }
        },
        "go2rtc": {
            "streams": {
                "single_cam__sub": ["rtsp://10.0.0.8:554/stale_sub"],
            }
        },
    }
    streams = sync_go2rtc_streams(cfg)["go2rtc"]["streams"]
    assert streams["nvr_ch1"] == [
        "rtsp://admin:Pw%401@192.168.11.75:554/unicast/c1/s0/live"
    ]
    assert streams[make_substream_id("nvr_ch1")] == [
        "rtsp://admin:Pw%401@192.168.11.75:554/unicast/c1/s1/live"
    ]
    assert streams[make_substream_id("cp_cam")] == [
        "rtsp://admin:Pw%402@192.168.11.24:554/video/live?channel=1&subtype=1"
    ]
    assert "single_cam__sub" not in streams


def test_infer_substream_path_multi_vendor_conventions() -> None:
    """Cover major NVR/DVR/IP camera vendor main-to-substream RTSP patterns."""
    assert (
        infer_substream_path("/video/live?channel=2&subtype=0")
        == "/video/live?channel=2&subtype=1"
    )
    assert (
        infer_substream_path("/cam/realmonitor?channel=16&subtype=0")
        == "/cam/realmonitor?channel=16&subtype=1"
    )
    assert infer_substream_path("/Streaming/Channels/101") == "/Streaming/Channels/102"
    assert (
        infer_substream_path("/Streaming/Channels/1601") == "/Streaming/Channels/1602"
    )
    assert infer_substream_path("/unicast/c12/s0/live") == "/unicast/c12/s1/live"
    assert infer_substream_path("/chID=3&streamType=main") == "/chID=3&streamType=sub"
    assert infer_substream_path("/h264Preview_04_main") == "/h264Preview_04_sub"
    assert infer_substream_path("/ch2/main/av_stream") == "/ch2/sub/av_stream"
    assert infer_substream_path("/Live/Channel/5/Main") == "/Live/Channel/5/Sub"
    assert infer_substream_path("/ch01/0") == "/ch01/1"
    assert infer_substream_path("/stream1?channel=4") == "/stream2?channel=4"
    assert (
        infer_substream_path("/rtsp_tunnel?h26x=4&line=1&inst=1")
        == "/rtsp_tunnel?h26x=4&line=1&inst=2"
    )
    assert infer_substream_path("/video/live?channel=1&subtype=1") == ""
    assert infer_substream_path("/s") == ""
    assert strip_substream_suffix("nvr_ch1__sub") == ("nvr_ch1", True)
    assert strip_substream_suffix("nvr_ch1") == ("nvr_ch1", False)


@pytest.mark.parametrize(
    ("sources", "expected"),
    [
        ("rtsp://user:p%40ss@cam:554/live?channel=1&subtype=0", True),
        (["rtsp://user:p%40ss@CAM:554/live?channel=1&subtype=0#timeout=9"], True),
        ("rtsp://user:p%40ss@cam:554/live?channel=2&subtype=0", False),
        ("rtsp://user:old@cam:554/live?channel=1&subtype=0", False),
        ("rtsp://user:p%40ss@other:554/live?channel=1&subtype=0", False),
        (["ffmpeg:cam#video=h264"], False),
        (["rtsp://user:p%40ss@cam:554/live?channel=1&subtype=0", "exec:x"], False),
        ([], False),
        (None, False),
    ],
)
def test_is_same_source(sources, expected) -> None:
    """A stream that go2rtc still pulls with old settings is not the same."""
    url = "rtsp://user:p%40ss@cam:554/live?channel=1&subtype=0"
    assert is_same_source(sources, url) is expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("rtsp://cam/live", "rtsp://cam/live#timeout=15"),
        ("RTSPS://cam/live?a=1#media=video", "RTSPS://cam/live?a=1#media=video#timeout=15"),
        ("rtsp://cam/live#timeout=9", "rtsp://cam/live#timeout=9"),
        ("ffmpeg:cam#video=h264", "ffmpeg:cam#video=h264"),
        ("http://cam/stream", "http://cam/stream"),
        ("", ""),
        (None, None),
    ],
)
def test_late_cameras_get_more_time(source, expected) -> None:
    """After 5 s go2rtc would connect again and throw late video away."""
    assert with_time_limit(source) == expected
