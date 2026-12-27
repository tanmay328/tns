"""Tests for go2rtc consumers."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

import pytest

from tns.components.ffmpeg.const import CONFIG_STREAM_FORMAT
from tns.components.ffmpeg.stream import Stream
from tns.components.go2rtc import CONFIG_SCHEMA, Go2RTC, setup
from tns.components.go2rtc.const import ENV_GO2RTC_RESTREAM
from tns.components.onvif.utils import extract_rtsp_from_go2rtc
from tns.helpers.config_validation import validate_config


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        ({}, None),
        ({"streams": {}}, None),
        ({"streams": {"front": "rtsp://camera/live"}}, "rtsp://camera/live"),
        (
            {"streams": {"front": ["ffmpeg:camera", "rtsp://camera/live"]}},
            "rtsp://camera/live",
        ),
    ],
)
def test_onvif_stream_lookup(
    tmp_path: Path, options: dict[str, Any], expected: str | None
) -> None:
    """ONVIF can read the configuration stored by the migrated component."""
    vis = Mock(data={})
    camera = Mock(_vis=vis, identifier="front")
    with (
        patch("tns.components.go2rtc.GO2RTC_CONFIG", str(tmp_path / "go2rtc.yaml")),
        patch("tns.components.go2rtc.Go2RTC.restart"),
    ):
        assert setup(vis, validate_config(CONFIG_SCHEMA, {"go2rtc": options}))
    assert extract_rtsp_from_go2rtc(camera) == expected


def test_go2rtc_restream_rtsp_url_resolution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Go2RTC exposes local RTSP restream URLs only when safe and running."""
    vis = Mock(data={})
    options = {
        "streams": {
            "cam1": ["rtsp://192.168.1.10:554/stream1"],
            "cam1__sub": ["rtsp://192.168.1.10:554/stream2"],
            "loop_cam": ["rtsp://127.0.0.1:8554/loop_cam"],
        }
    }
    with (
        patch("tns.components.go2rtc.GO2RTC_CONFIG", str(tmp_path / "go2rtc.yaml")),
        patch("tns.components.go2rtc.Go2RTC.restart"),
    ):
        go2rtc = Go2RTC(vis, {"go2rtc": options})

    # Not running yet -> None
    assert go2rtc.get_restream_rtsp_url("cam1") is None

    # Running subprocess -> returns local RTSP restream URL
    fake_proc = Mock()
    fake_proc.poll.return_value = None
    go2rtc._process = fake_proc  # pylint: disable=protected-access
    assert go2rtc.get_restream_rtsp_url("cam1") == "rtsp://127.0.0.1:8554/cam1"
    assert (
        go2rtc.get_restream_rtsp_url("cam1__sub")
        == "rtsp://127.0.0.1:8554/cam1__sub"
    )
    # Unknown stream and loopback stream are rejected
    assert go2rtc.get_restream_rtsp_url("missing") is None
    assert go2rtc.get_restream_rtsp_url("loop_cam") is None

    # Explicit env opt-out disables restreaming
    monkeypatch.setenv(ENV_GO2RTC_RESTREAM, "false")
    assert go2rtc.get_restream_rtsp_url("cam1") is None
    monkeypatch.delenv(ENV_GO2RTC_RESTREAM, raising=False)

    # Custom rtsp.listen port is honored, and empty listen disables it
    go2rtc._config["go2rtc"]["rtsp"] = {"listen": ":9554"}  # pylint: disable=protected-access
    assert go2rtc.get_restream_rtsp_url("cam1") == "rtsp://127.0.0.1:9554/cam1"
    go2rtc._config["go2rtc"]["rtsp"] = {"listen": ""}  # pylint: disable=protected-access
    assert go2rtc.get_restream_rtsp_url("cam1") is None


def test_ffmpeg_stream_prefers_local_go2rtc_restream() -> None:
    """FFmpeg Stream routes RTSP inputs through local go2rtc restream when active."""
    go2rtc_mock = Mock()
    go2rtc_mock.is_running = True
    go2rtc_mock.get_restream_rtsp_url.side_effect = (
        lambda name: f"rtsp://127.0.0.1:8554/{name}"
    )
    vis = Mock(data={"go2rtc": go2rtc_mock})

    stream = Stream.__new__(Stream)
    stream._vis = vis  # pylint: disable=protected-access
    stream._camera = Mock(_vis=vis)  # pylint: disable=protected-access
    stream._camera_identifier = "nvr_ch1"  # pylint: disable=protected-access
    stream._logger = Mock()  # pylint: disable=protected-access

    assert (
        stream._resolve_go2rtc_restream_url(  # pylint: disable=protected-access
            {CONFIG_STREAM_FORMAT: "rtsp"}, is_substream=False
        )
        == "rtsp://127.0.0.1:8554/nvr_ch1"
    )
    assert (
        stream._resolve_go2rtc_restream_url(  # pylint: disable=protected-access
            {CONFIG_STREAM_FORMAT: "rtsp"}, is_substream=True
        )
        == "rtsp://127.0.0.1:8554/nvr_ch1__sub"
    )
    # Non-RTSP formats stay direct
    assert (
        stream._resolve_go2rtc_restream_url(  # pylint: disable=protected-access
            {CONFIG_STREAM_FORMAT: "mjpeg"}, is_substream=False
        )
        is None
    )


@pytest.mark.parametrize(
    ("records_sub_stream", "source", "name"),
    [(False, "nvr_ch1", "mainstream"), (True, "nvr_ch1__sub", "substream")],
)
def test_build_segment_command_uses_mainstream_when_substream_configured(
    records_sub_stream: bool, source: str, name: str
) -> None:
    """Continuous segments use mainstream; Live SD/MOG2 keep the substream.

    Only on a slow network the substream can be recorded for a while.
    """
    from tns.components.ffmpeg.const import (  # pylint: disable=import-outside-toplevel
        CONFIG_FFMPEG_LOGLEVEL,
        CONFIG_GLOBAL_ARGS,
        CONFIG_RAW_COMMAND,
        CONFIG_SUBSTREAM,
    )
    from tns.components.ffmpeg.stream import (  # pylint: disable=import-outside-toplevel
        StreamInformation,
    )

    go2rtc_mock = Mock()
    go2rtc_mock.is_running = True
    go2rtc_mock.get_restream_rtsp_url.side_effect = (
        lambda name: f"rtsp://127.0.0.1:8554/{name}"
    )
    vis = Mock(data={"go2rtc": go2rtc_mock})

    stream = Stream.__new__(Stream)
    stream._vis = vis  # pylint: disable=protected-access
    stream._camera = Mock(_vis=vis)  # pylint: disable=protected-access
    stream._camera_identifier = "nvr_ch1"  # pylint: disable=protected-access
    stream._logger = Mock()  # pylint: disable=protected-access
    stream._config = {  # pylint: disable=protected-access
        CONFIG_SUBSTREAM: {CONFIG_STREAM_FORMAT: "rtsp"},
        CONFIG_GLOBAL_ARGS: [],
        CONFIG_FFMPEG_LOGLEVEL: "error",
        CONFIG_RAW_COMMAND: None,
        CONFIG_STREAM_FORMAT: "rtsp",
    }
    stream._mainstream = StreamInformation(  # pylint: disable=protected-access
        1920,
        1080,
        15,
        "h264",
        "aac",
        "rtsp://nvr/main",
        {CONFIG_STREAM_FORMAT: "rtsp"},
    )
    stream._substream = StreamInformation(  # pylint: disable=protected-access
        640,
        360,
        15,
        "h264",
        "aac",
        "rtsp://nvr/sub",
        {CONFIG_STREAM_FORMAT: "rtsp"},
    )
    stream.stream_command = Mock(  # type: ignore[method-assign]
        return_value=["-i", "placeholder"]
    )
    stream.segment_args = Mock(return_value=["-f", "hls", "out.m3u8"])  # type: ignore[method-assign]
    stream.executable_for_command = Mock(return_value="ffmpeg")  # type: ignore[method-assign]
    stream.records_sub_stream = records_sub_stream

    cmd = stream.build_segment_command()
    assert cmd[0] == "ffmpeg"
    stream.stream_command.assert_called_once()
    call_args = stream.stream_command.call_args
    assert call_args[0][2] == f"rtsp://127.0.0.1:8554/{source}"
    stream._logger.info.assert_called()  # pylint: disable=protected-access
    assert name in stream._logger.info.call_args[0]  # pylint: disable=protected-access
