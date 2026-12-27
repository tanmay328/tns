"""Tests for go2rtc configuration compatibility."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

import pytest
import voluptuous as vol
from ruamel.yaml import YAML

from tns.components.go2rtc import CONFIG_SCHEMA, Go2RTC, setup
from tns.components.go2rtc.const import ENV_GO2RTC_RTSP_PORT, GO2RTC_API_PORT
from tns.helpers.config_validation import ConfigValidationError, validate_config


@pytest.mark.parametrize(
    "options",
    [
        {},
        {"streams": {"front": ["rtsp://camera/live"]}, "api": {"listen": ":1984"}},
        {"custom": [None, True, 42, {"nested": "value"}], 1: "key"},
    ],
)
def test_passthrough(options: dict[Any, Any]) -> None:
    """Preserve arbitrary go2rtc options and ignore other components."""
    config = {"go2rtc": options, "logger": {}}
    legacy = vol.Schema(
        {vol.Required("go2rtc"): vol.Schema({}, extra=vol.ALLOW_EXTRA)},
        extra=vol.ALLOW_EXTRA,
    )
    validated = validate_config(CONFIG_SCHEMA, config)
    assert validated.go2rtc == legacy(config)["go2rtc"]


@pytest.mark.parametrize(
    "config",
    [
        {},
        {"go2rtc": None},
        {"go2rtc": []},
        {"go2rtc": "streams"},
        {"go2rtc": 1},
        {"go2rtc": True},
    ],
)
def test_invalid_config(config: dict[str, Any]) -> None:
    """Require a mapping rather than coercing invalid component sections."""
    with pytest.raises(ConfigValidationError):
        validate_config(CONFIG_SCHEMA, config)


@pytest.mark.parametrize(
    "options",
    [
        {},
        {
            "streams": {"front": ["rtsp://camera/live#timeout=9"]},
            "custom": {"enabled": True},
        },
        {"streams": {"front": "ffmpeg:front#video=h264"}, "custom": [None, 42, False]},
    ],
)
def test_setup_writes_yaml(tmp_path: Path, options: dict[str, Any]) -> None:
    """Keep YAML output and the dictionary read by ONVIF compatible."""
    target = tmp_path / "go2rtc.yaml"
    vis = Mock(data={})
    with (
        patch("tns.components.go2rtc.GO2RTC_CONFIG", str(target)),
        patch("tns.components.go2rtc.Go2RTC.restart") as restart,
    ):
        assert setup(vis, validate_config(CONFIG_SCHEMA, {"go2rtc": options}))
    assert YAML().load(target) == {
        **options,
        "api": {"listen": f"127.0.0.1:{GO2RTC_API_PORT}"},
        "rtsp": {"listen": "127.0.0.1:8554"},
    }
    assert vis.data["go2rtc"]._config["go2rtc"] == options
    restart.assert_called_once_with()


def _written(tmp_path: Path, options: dict[str, Any]) -> tuple[Go2RTC, Path]:
    target = tmp_path / "go2rtc.yaml"
    with (
        patch("tns.components.go2rtc.GO2RTC_CONFIG", str(target)),
        patch("tns.components.go2rtc.Go2RTC.restart"),
    ):
        return Go2RTC(Mock(data={}), {"go2rtc": options}), target


@pytest.mark.parametrize("cameras", [0, 1, 40])
def test_only_this_pc_reaches_go2rtc(tmp_path: Path, cameras: int) -> None:
    """The API and RTSP have no login, so they never listen on the network."""
    streams = {f"cam_{n}": [f"rtsp://camera/{n}"] for n in range(cameras)}
    options: dict[str, Any] = {"streams": streams, "api": {"origin": "*"}, "rtsp": None}
    go2rtc, target = _written(tmp_path, options)

    written = YAML().load(target)
    assert written["api"] == {
        "origin": "*",
        "listen": f"127.0.0.1:{GO2RTC_API_PORT}",
    }
    assert written["rtsp"] == {"listen": "127.0.0.1:8554"}
    assert written["streams"] == {
        name: [f"{source}#timeout=15" for source in sources]
        for name, sources in streams.items()
    }
    # Browsers on other computers receive WebRTC video directly.
    assert "webrtc" not in written
    # Reload compares with what the user wrote.
    assert go2rtc._config["go2rtc"] == {
        "streams": streams,
        "api": {"origin": "*"},
        "rtsp": None,
    }


def test_ports_from_the_environment_reach_go2rtc(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A changed port moves go2rtc itself, not only where TNS looks for it."""
    monkeypatch.setenv(ENV_GO2RTC_RTSP_PORT, "18554")
    monkeypatch.setattr("tns.components.go2rtc.GO2RTC_API_PORT", 11984)
    _go2rtc, target = _written(tmp_path, {})
    written = YAML().load(target)
    assert written["api"]["listen"] == "127.0.0.1:11984"
    assert written["rtsp"]["listen"] == "127.0.0.1:18554"


@pytest.mark.parametrize(
    ("listen", "warns"),
    [
        (":8554", True),
        ("0.0.0.0:8554", True),
        ("[::]:8554", True),
        ("192.0.2.5:8554", True),
        ("127.0.0.1:8554", False),
        ("[::1]:8554", False),
        ("localhost:8554", False),
        ("", False),
    ],
)
def test_listen_chosen_by_the_user_is_kept(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, listen: str, warns: bool
) -> None:
    """Opening go2rtc on purpose works, and TNS says once what it means."""
    options = {
        "streams": {"front": ["rtsp://admin:secret@camera/live"]},
        "rtsp": {"listen": listen},
    }
    go2rtc, target = _written(tmp_path, options)
    with patch("tns.components.go2rtc.GO2RTC_CONFIG", str(target)):
        go2rtc._create_config()
    assert YAML().load(target)["rtsp"]["listen"] == listen
    warnings = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    assert len(warnings) == int(warns)
    assert "secret" not in caplog.text


def test_hot_added_camera_keeps_go2rtc_closed(tmp_path: Path) -> None:
    """Every change of cameras writes the file again."""
    go2rtc, target = _written(tmp_path, {"streams": {}})
    with patch("tns.components.go2rtc.GO2RTC_CONFIG", str(target)):
        go2rtc.sync_streams_live({"streams": {"cam_1": ["rtsp://a"]}})
        added = YAML().load(target)
        go2rtc.sync_streams_live({"streams": {}})
        removed = YAML().load(target)
    for written in (added, removed):
        assert written["api"]["listen"] == f"127.0.0.1:{GO2RTC_API_PORT}"
        assert written["rtsp"]["listen"] == "127.0.0.1:8554"
    assert list(added["streams"]) == ["cam_1"]
    assert not removed["streams"]
