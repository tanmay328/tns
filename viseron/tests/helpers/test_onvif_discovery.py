"""Tests for tns.helpers.onvif_discovery."""

from __future__ import annotations

import os
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, patch

import pytest
import requests
from onvif import CacheMode, ONVIFOperationException
from ruamel.yaml import YAML
from zeep.exceptions import Fault

from tns.helpers.onvif_discovery import (
    DEFAULT_ONVIF_PORTS,
    OnvifAuthError,
    OnvifConnectionError,
    discover_onvif_devices,
    enable_onvif_for_existing_cameras,
    extract_rtsp_path,
    extract_rtsp_port,
    parse_onvif_port,
    probe_onvif_profiles,
    redact_rtsp_credentials,
    resolve_onvif_port,
    upsert_onvif_cameras_in_config,
)

if TYPE_CHECKING:
    from pathlib import Path


def _make_profile(
    *,
    token: str,
    name: str,
    width: int,
    height: int,
    fps: float = 25.0,
    bitrate: int = 4096,
    encoding: str = "H264",
    video_source: str = "vs_1",
    has_ptz: bool = False,
) -> SimpleNamespace:
    """Create a synthetic ONVIF Media v1 profile object."""
    return SimpleNamespace(
        token=token,
        Name=name,
        VideoSourceConfiguration=SimpleNamespace(SourceToken=video_source),
        VideoEncoderConfiguration=SimpleNamespace(
            Encoding=encoding,
            Resolution=SimpleNamespace(Width=width, Height=height),
            RateControl=SimpleNamespace(FrameRateLimit=fps, BitrateLimit=bitrate),
        ),
        PTZConfiguration=SimpleNamespace(token="ptz_1") if has_ptz else None,
    )


def _make_http_401_error() -> ONVIFOperationException:
    """Create an ONVIFOperationException wrapping an HTTP 401 response."""
    resp = requests.Response()
    resp.status_code = 401
    http_err = requests.exceptions.HTTPError("401 Client Error: Unauthorized")
    http_err.response = resp
    return ONVIFOperationException("GetProfiles", http_err)


def test_parse_onvif_port() -> None:
    """parse_onvif_port normalizes auto/empty/zero to None and validates bounds."""
    assert parse_onvif_port("auto") is None
    assert parse_onvif_port(" AUTO ") is None
    assert parse_onvif_port("") is None
    assert parse_onvif_port(None) is None
    assert parse_onvif_port(0) is None
    assert parse_onvif_port("0") is None

    assert parse_onvif_port(8899) == 8899
    assert parse_onvif_port("8000") == 8000
    assert parse_onvif_port(1) == 1
    assert parse_onvif_port(65535) == 65535

    for invalid in ("abc", -1, 70000, True):
        with pytest.raises(ValueError):
            parse_onvif_port(invalid)

    with pytest.raises(TypeError):
        parse_onvif_port([])  # type: ignore[arg-type]


def test_rtsp_path_and_redaction_helpers() -> None:
    """extract_rtsp_path and redact_rtsp_credentials handle URLs and bad input."""
    assert (
        extract_rtsp_path("rtsp://admin:pass@192.168.1.10:554/cam/realmonitor?ch=1")
        == "/cam/realmonitor?ch=1"
    )
    assert extract_rtsp_path("rtsp://192.168.1.10:554") == "/"
    assert extract_rtsp_path("not-a-url") == ""
    assert extract_rtsp_path("") == ""

    assert (
        redact_rtsp_credentials("rtsp://admin:p%40ss@192.168.1.10:554/ch1?a=1")
        == "rtsp://192.168.1.10:554/ch1?a=1"
    )
    assert (
        redact_rtsp_credentials("rtsp://admin:secret@[fe80::1]:554/main")
        == "rtsp://[fe80::1]:554/main"
    )
    assert redact_rtsp_credentials("rtsp://192.168.1.10/live") == "rtsp://192.168.1.10/live"


def test_discover_onvif_devices_dedup_scopes_and_port() -> None:
    """discover_onvif_devices deduplicates by host/port and decodes scopes."""
    mock_discovery = MagicMock()
    mock_discovery.discover.return_value = [
        {
            "host": "192.168.1.20",
            "port": "8899",
            "use_https": False,
            "hostname": "cam-front",
            "xaddrs": ["http://192.168.1.20:8899/onvif/device_service"],
            "scopes": [
                "onvif://www.onvif.org/name/Front%20Cam",
                "onvif://www.onvif.org/hardware/IPC-HDW",
            ],
            "types": ["dn:NetworkVideoTransmitter"],
            "services": ["devicemgmt", "media"],
        },
        {
            "host": "192.168.1.20",
            "port": 8899,
            "use_https": False,
            "scopes": ["onvif://www.onvif.org/name/Duplicate"],
        },
        {
            "host": "192.168.1.21",
            "port": "bad_port",
            "use_https": False,
            "hostname": "side-cam",
            "scopes": [],
        },
    ]

    with patch(
        "tns.helpers.onvif_discovery.ONVIFDiscovery",
        return_value=mock_discovery,
    ) as discovery_cls:
        devices = discover_onvif_devices(
            timeout=3.6, interface="192.168.1.5", search="nv"
        )

    discovery_cls.assert_called_once_with(timeout=4, interface="192.168.1.5")
    mock_discovery.discover.assert_called_once_with(search="nv")

    assert len(devices) == 2
    assert devices[0]["host"] == "192.168.1.20"
    assert devices[0]["port"] == 8899
    assert devices[0]["name"] == "Front Cam"
    assert devices[0]["hardware"] == "IPC-HDW"

    assert devices[1]["host"] == "192.168.1.21"
    assert devices[1]["port"] == 80
    assert devices[1]["name"] == "side-cam"
    assert devices[1]["hardware"] is None


def test_resolve_onvif_port_explicit_and_auto() -> None:
    """resolve_onvif_port bypasses probing for explicit ports and picks 8899."""
    with patch("tns.helpers.onvif_discovery.ONVIFClient") as client_cls:
        assert resolve_onvif_port("192.168.1.30", 8080) == 8080
        client_cls.assert_not_called()

    seen_ports: list[int] = []

    def _only_8899_succeeds(
        host: str,
        port: int,
        username: str | None = None,  # noqa: ARG001
        password: str | None = None,  # noqa: ARG001
        **kwargs: Any,
    ) -> MagicMock:
        assert host == "192.168.1.30"
        assert kwargs.get("cache") == CacheMode.MEM
        seen_ports.append(port)
        if port != 8899:
            raise ONVIFOperationException(
                "GetServices", requests.exceptions.ConnectionError("refused")
            )
        client = MagicMock()
        client.services = [SimpleNamespace(Namespace="ns", XAddr="http://x")]
        return client

    with patch(
        "tns.helpers.onvif_discovery.ONVIFClient",
        side_effect=_only_8899_succeeds,
    ):
        resolved = resolve_onvif_port("192.168.1.30", "auto")

    assert resolved == 8899
    assert set(seen_ports) == set(DEFAULT_ONVIF_PORTS)

    def _all_fail(*_args: Any, **_kwargs: Any) -> MagicMock:
        raise ONVIFOperationException(
            "GetServices", requests.exceptions.Timeout("timed out")
        )

    with patch("tns.helpers.onvif_discovery.ONVIFClient", side_effect=_all_fail):
        assert resolve_onvif_port("192.168.1.30", "auto") == 80


def test_probe_onvif_profiles_single_camera_and_redaction() -> None:
    """probe_onvif_profiles ranks 1080p main + 360p sub and redacts credentials."""
    p_sub = _make_profile(
        token="prof_sub",
        name="SubStream",
        width=640,
        height=360,
        fps=15.0,
        bitrate=512,
        video_source="vs_1",
        has_ptz=False,
    )
    p_main = _make_profile(
        token="prof_main",
        name="MainStream",
        width=1920,
        height=1080,
        fps=30.0,
        bitrate=4096,
        video_source="vs_1",
        has_ptz=True,
    )

    media_mock = MagicMock()
    media_mock.GetProfiles.return_value = [p_sub, p_main]
    media_mock.GetStreamUri.side_effect = lambda **kw: SimpleNamespace(
        Uri=(
            "rtsp://admin:secret@192.168.1.40:554/Streaming/Channels/101"
            if kw["ProfileToken"] == "prof_main"
            else "rtsp://admin:secret@192.168.1.40:554/Streaming/Channels/102"
        )
    )

    device_mock = MagicMock()
    device_mock.GetDeviceInformation.return_value = SimpleNamespace(
        Manufacturer="Hikvision",
        Model="DS-2CD2143",
        FirmwareVersion="V5.7.1",
        SerialNumber="SN123",
        HardwareId="HW1",
    )

    client_mock = MagicMock()
    client_mock.devicemgmt.return_value = device_mock
    client_mock.media.return_value = media_mock

    with patch(
        "tns.helpers.onvif_discovery.ONVIFClient",
        return_value=client_mock,
    ) as client_cls:
        result = probe_onvif_profiles(
            "192.168.1.40",
            port=8000,
            username="admin",
            password="secret",
        )

    assert client_cls.call_args.kwargs["cache"] == CacheMode.MEM
    assert result["host"] == "192.168.1.40"
    assert result["resolved_port"] == 8000
    assert result["ptz_supported"] is True
    assert result["device_info"]["manufacturer"] == "Hikvision"
    assert result["device_info"]["model"] == "DS-2CD2143"
    assert result["recommended_main_profile"] == "prof_main"
    assert result["recommended_substream_profile"] == "prof_sub"
    assert result["recommended_main_path"] == "/Streaming/Channels/101"
    assert result["recommended_substream_path"] == "/Streaming/Channels/102"
    assert len(result["channels"]) == 1
    assert all("secret" not in p["rtsp_url"] for p in result["profiles"])
    assert result["profiles"][0]["rtsp_url"] == (
        "rtsp://192.168.1.40:554/Streaming/Channels/101"
    )


def test_probe_onvif_profiles_multichannel_nvr_grouping() -> None:
    """Multi-channel NVRs group and rank main/substream per VideoSource Token."""
    profiles = [
        _make_profile(
            token="ch1_sub",
            name="Ch1 Sub",
            width=640,
            height=480,
            video_source="VideoSource_1",
        ),
        _make_profile(
            token="ch1_main",
            name="Ch1 Main",
            width=2560,
            height=1440,
            video_source="VideoSource_1",
        ),
        _make_profile(
            token="ch2_main",
            name="Ch2 Main",
            width=1920,
            height=1080,
            video_source="VideoSource_2",
        ),
        _make_profile(
            token="ch2_sub",
            name="Ch2 Sub",
            width=352,
            height=288,
            video_source="VideoSource_2",
        ),
    ]
    uris = {
        "ch1_main": "rtsp://192.168.1.75:554/cam/realmonitor?channel=1&subtype=0",
        "ch1_sub": "rtsp://192.168.1.75:554/cam/realmonitor?channel=1&subtype=1",
        "ch2_main": "rtsp://192.168.1.75:554/cam/realmonitor?channel=2&subtype=0",
        "ch2_sub": "rtsp://192.168.1.75:554/cam/realmonitor?channel=2&subtype=1",
    }

    media_mock = MagicMock()
    media_mock.GetProfiles.return_value = profiles
    media_mock.GetStreamUri.side_effect = lambda **kw: SimpleNamespace(
        Uri=uris[kw["ProfileToken"]]
    )

    client_mock = MagicMock()
    client_mock.devicemgmt.return_value.GetDeviceInformation.return_value = None
    client_mock.media.return_value = media_mock

    with patch("tns.helpers.onvif_discovery.ONVIFClient", return_value=client_mock):
        result = probe_onvif_profiles("192.168.1.75", port=80)

    assert len(result["channels"]) == 2
    ch1, ch2 = result["channels"]
    assert ch1["video_source_token"] == "VideoSource_1"
    assert ch1["channel_index"] == 1
    assert ch1["main_profile"] == "ch1_main"
    assert ch1["substream_profile"] == "ch1_sub"
    assert ch1["main_path"] == "/cam/realmonitor?channel=1&subtype=0"
    assert ch1["substream_path"] == "/cam/realmonitor?channel=1&subtype=1"

    assert ch2["video_source_token"] == "VideoSource_2"
    assert ch2["channel_index"] == 2
    assert ch2["main_profile"] == "ch2_main"
    assert ch2["substream_profile"] == "ch2_sub"
    assert ch2["main_path"] == "/cam/realmonitor?channel=2&subtype=0"
    assert ch2["substream_path"] == "/cam/realmonitor?channel=2&subtype=1"


def test_probe_onvif_profiles_digest_fallback_and_errors() -> None:
    """Digest fallback retries HTTP 401; persistent auth/connection failures raise."""
    digest_flags: list[bool] = []
    p_main = _make_profile(
        token="main",
        name="Main",
        width=1920,
        height=1080,
        video_source="vs_1",
    )

    def _wsse_fails_digest_works(
        host: str,  # noqa: ARG001
        port: int,  # noqa: ARG001
        username: str | None = None,  # noqa: ARG001
        password: str | None = None,  # noqa: ARG001
        http_digest: bool = False,
        **_kwargs: Any,
    ) -> MagicMock:
        digest_flags.append(http_digest)
        client = MagicMock()
        client.devicemgmt.return_value.GetDeviceInformation.return_value = None
        if not http_digest:
            client.media.return_value.GetProfiles.side_effect = _make_http_401_error()
        else:
            client.media.return_value.GetProfiles.return_value = [p_main]
            client.media.return_value.GetStreamUri.return_value = SimpleNamespace(
                Uri="rtsp://192.168.1.50:554/stream1"
            )
        return client

    with patch(
        "tns.helpers.onvif_discovery.ONVIFClient",
        side_effect=_wsse_fails_digest_works,
    ):
        res = probe_onvif_profiles(
            "192.168.1.50", port=80, username="admin", password="pw"
        )

    assert digest_flags == [False, True]
    assert res["recommended_main_path"] == "/stream1"

    # Persistent 401 raises OnvifAuthError.
    def _always_401(*_args: Any, **_kwargs: Any) -> MagicMock:
        client = MagicMock()
        client.devicemgmt.return_value.GetDeviceInformation.return_value = None
        client.media.return_value.GetProfiles.side_effect = _make_http_401_error()
        return client

    with (
        patch("tns.helpers.onvif_discovery.ONVIFClient", side_effect=_always_401),
        pytest.raises(OnvifAuthError),
    ):
        probe_onvif_profiles(
            "192.168.1.50", port=80, username="admin", password="wrong"
        )

    # Unreachable auto-discovery raises OnvifConnectionError.
    def _unreachable(*_args: Any, **_kwargs: Any) -> MagicMock:
        raise ONVIFOperationException(
            "GetServices", requests.exceptions.ConnectionError("unreachable")
        )

    with (
        patch("tns.helpers.onvif_discovery.ONVIFClient", side_effect=_unreachable),
        pytest.raises(OnvifConnectionError),
    ):
        probe_onvif_profiles("192.168.1.99", port="auto")


def test_enable_onvif_for_existing_cameras_preserves_secrets_and_comments(
    tmp_path: Path,
) -> None:
    """enable_onvif_for_existing_cameras keeps !secret tags without YAML anchors."""
    cfg_path = os.path.join(str(tmp_path), "config.yaml")
    initial_yaml = (
        "# Main TNS surveillance config\n"
        "ffmpeg:\n"
        "  camera:\n"
        "    cam_existing:\n"
        "      name: Existing Cam\n"
        "      host: 192.168.1.10\n"
        "      port: 554\n"
        "      path: /live\n"
        "    cam_secret:\n"
        "      name: Secret Cam\n"
        "      host: 192.168.1.11\n"
        "      port: 554\n"
        "      path: /live\n"
        "      username: !secret cam_user  # secret username comment\n"
        "      password: !secret cam_pass  # secret password comment\n"
        "    cam_plain:\n"
        "      name: Plain Cam\n"
        "      host: 192.168.1.12\n"
        "      port: 554\n"
        "      path: /live\n"
        "      username: admin\n"
        "      password: plain_password_123\n"
        "\n"
        "onvif:\n"
        "  cameras:\n"
        "    cam_existing:\n"
        "      port: 8899  # keep existing onvif port\n"
        "      username: existing_user\n"
        "      password: existing_pass\n"
    )
    with open(cfg_path, "w", encoding="utf-8") as handle:
        handle.write(initial_yaml)

    resolved_ports = {"192.168.1.11": 8080, "192.168.1.12": 8000}

    def _fake_resolve(host: str, *_args: Any, **_kwargs: Any) -> int:
        return resolved_ports.get(host, 80)

    with patch(
        "tns.helpers.onvif_discovery.resolve_onvif_port",
        side_effect=_fake_resolve,
    ) as resolve_mock:
        summary = enable_onvif_for_existing_cameras(cfg_path, probe_ports=True)

    assert summary == {
        "added": ["cam_secret", "cam_plain"],
        "skipped": ["cam_existing"],
        "failed": [],
        "total_configured": 3,
    }
    # Ensure credentials never leak in the summary dict.
    assert "plain_password_123" not in str(summary)
    assert "existing_pass" not in str(summary)

    # Secret TaggedScalar credentials must probe with "" rather than "!secret".
    secret_probe_call = next(
        call for call in resolve_mock.call_args_list if call.args[0] == "192.168.1.11"
    )
    assert secret_probe_call.kwargs["username"] == ""
    assert secret_probe_call.kwargs["password"] == ""

    with open(cfg_path, encoding="utf-8") as handle:
        updated_text = handle.read()

    assert "# Main TNS surveillance config" in updated_text
    assert "# keep existing onvif port" in updated_text
    assert "!secret cam_user" in updated_text
    assert "!secret cam_pass" in updated_text
    assert "&id" not in updated_text
    assert "*id" not in updated_text

    yaml_rt = YAML(typ="rt")
    with open(cfg_path, encoding="utf-8") as handle:
        parsed = yaml_rt.load(handle)

    onvif_cams = parsed["onvif"]["cameras"]
    assert onvif_cams["cam_existing"]["port"] == 8899
    assert onvif_cams["cam_secret"]["port"] == 8080
    assert onvif_cams["cam_secret"]["username"].value == "cam_user"
    assert onvif_cams["cam_secret"]["username"].tag.value == "!secret"
    assert onvif_cams["cam_secret"]["password"].value == "cam_pass"
    assert onvif_cams["cam_plain"]["port"] == 8000
    assert onvif_cams["cam_plain"]["username"] == "admin"

    # Re-running with all cameras present makes zero changes.
    second = enable_onvif_for_existing_cameras(cfg_path, probe_ports=False)
    assert second["added"] == []
    assert second["skipped"] == ["cam_existing", "cam_secret", "cam_plain"]

    # Upsert with overwrite=False preserves existing cam_plain port 8000.
    upsert_summary = upsert_onvif_cameras_in_config(
        cfg_path,
        [
            {"identifier": "cam_plain", "port": 80, "username": "other"},
            {"identifier": "cam_new", "port": 8899, "username": "u"},
        ],
        overwrite=False,
    )
    assert upsert_summary == {
        "added": ["cam_new"],
        "updated": [],
        "skipped": ["cam_plain"],
    }


def test_probe_onvif_profiles_media2_fallback() -> None:
    """probe_onvif_profiles falls back to Media2 when Media v1 fails."""
    p2_main = SimpleNamespace(
        token="m2_main",
        Name="Media2 Main",
        Configurations=SimpleNamespace(
            VideoSource=SimpleNamespace(SourceToken="vs_2"),
            VideoEncoder=SimpleNamespace(
                Encoding="H265",
                Resolution=SimpleNamespace(Width=3840, Height=2160),
                RateControl=SimpleNamespace(FrameRateLimit=20, BitrateLimit=6144),
            ),
            PTZ=None,
        ),
    )

    client_mock = MagicMock()
    client_mock.devicemgmt.return_value.GetDeviceInformation.return_value = None
    client_mock.media.return_value.GetProfiles.side_effect = RuntimeError(
        "Media v1 unavailable"
    )
    media2_mock = MagicMock()
    media2_mock.GetProfiles.return_value = [p2_main]
    media2_mock.GetStreamUri.return_value = SimpleNamespace(
        Uri="rtsp://admin:pass@192.168.1.80:554/media2/live"
    )
    client_mock.media2.return_value = media2_mock

    with patch("tns.helpers.onvif_discovery.ONVIFClient", return_value=client_mock):
        res = probe_onvif_profiles("192.168.1.80", port=80)

    media2_mock.GetProfiles.assert_called_once_with(Type="All")
    media2_mock.GetStreamUri.assert_called_once_with(
        Protocol="RTSP", ProfileToken="m2_main"
    )
    assert res["recommended_main_profile"] == "m2_main"
    assert res["recommended_main_path"] == "/media2/live"
    assert res["profiles"][0]["encoding"] == "H265"
    assert res["profiles"][0]["rtsp_url"] == "rtsp://192.168.1.80:554/media2/live"


def test_enable_onvif_backfills_missing_port_on_existing_dict(
    tmp_path: Path,
) -> None:
    """Existing onvif.cameras dict missing 'port' gets resolved port filled."""
    cfg_path = os.path.join(str(tmp_path), "config.yaml")
    with open(cfg_path, "w", encoding="utf-8") as handle:
        handle.write(
            "ffmpeg:\n"
            "  camera:\n"
            "    cam_1:\n"
            "      host: 192.168.1.55\n"
            "      port: 554\n"
            "      path: /live\n"
            "onvif:\n"
            "  cameras:\n"
            "    cam_1:\n"
            "      username: admin\n"
        )

    with patch(
        "tns.helpers.onvif_discovery.resolve_onvif_port",
        return_value=8899,
    ):
        summary = enable_onvif_for_existing_cameras(cfg_path, probe_ports=True)

    assert summary == {
        "added": [],
        "skipped": ["cam_1"],
        "failed": [],
        "total_configured": 1,
    }
    yaml_rt = YAML(typ="rt")
    with open(cfg_path, encoding="utf-8") as handle:
        parsed = yaml_rt.load(handle)
    assert parsed["onvif"]["cameras"]["cam_1"]["port"] == 8899
    assert parsed["onvif"]["cameras"]["cam_1"]["username"] == "admin"


def test_discover_onvif_devices_sorts_by_ip_and_port() -> None:
    """discover_onvif_devices sorts IPv4 numerically, then port, then hostnames."""
    mock_discovery = MagicMock()
    mock_discovery.discover.return_value = [
        {"host": "192.168.11.100", "port": 80, "scopes": []},
        {"host": "cam-host.local", "port": 80, "scopes": []},
        {"host": "192.168.11.9", "port": 80, "scopes": []},
        {"host": "192.168.11.75", "port": 8000, "scopes": []},
        {"host": "192.168.11.75", "port": 80, "scopes": []},
    ]

    with patch(
        "tns.helpers.onvif_discovery.ONVIFDiscovery",
        return_value=mock_discovery,
    ):
        devices = discover_onvif_devices()

    assert [(d["host"], d["port"]) for d in devices] == [
        ("192.168.11.9", 80),
        ("192.168.11.75", 80),
        ("192.168.11.75", 8000),
        ("192.168.11.100", 80),
        ("cam-host.local", 80),
    ]


def _make_cp_vnr_profile(
    *,
    token: str,
    name: str,
    width: int | None,
    height: int | None,
    channel: int | None,
) -> SimpleNamespace:
    """Build a synthetic CP-VNR-3216 Media v1 profile object."""
    vsc = (
        SimpleNamespace(
            token=f"00{channel}00",
            SourceToken=f"00{channel}00",
            Name=f"VideoSourceConfig_Channel{channel}",
        )
        if channel is not None
        else None
    )
    resolution = (
        SimpleNamespace(Width=width, Height=height)
        if width is not None and height is not None
        else None
    )
    return SimpleNamespace(
        token=token,
        Name=name,
        VideoSourceConfiguration=vsc,
        VideoEncoderConfiguration=SimpleNamespace(
            Encoding="H264",
            Resolution=resolution,
            RateControl=SimpleNamespace(FrameRateLimit=25.0, BitrateLimit=2048),
        ),
        PTZConfiguration=None,
    )


def test_probe_onvif_profiles_cp_vnr_ordering_ranking_osd_and_rtsp_port() -> None:
    """Reproduces CP-VNR-3216 quirks: bogus Ch0, ordering, 0x0 MainStream, OSD, port."""
    assert extract_rtsp_port("rtsp://192.168.1.75:554/unicast/c1/s0/live") == 554
    assert extract_rtsp_port("rtsp://192.168.1.75:8554/unicast/c8/s0/live") == 8554
    assert extract_rtsp_port("rtsp://192.168.1.75/unicast/c2/s0/live") is None

    profiles = [
        # Bogus global/zero profile with VideoSourceConfiguration=None, Resolution=None
        _make_cp_vnr_profile(
            token="00000",
            name="ZeroProfile",
            width=None,
            height=None,
            channel=None,
        ),
        # Out-of-order & mismatched resolutions across channels 8, 2, 10, 11, 1.
        _make_cp_vnr_profile(
            token="ch8_main",
            name="MainStream",
            width=3840,
            height=2160,
            channel=8,
        ),
        _make_cp_vnr_profile(
            token="ch2_main",
            name="MainStream",
            width=1920,
            height=1080,
            channel=2,
        ),
        _make_cp_vnr_profile(
            token="ch10_main",
            name="MainStream",
            width=1280,
            height=720,
            channel=10,
        ),
        _make_cp_vnr_profile(
            token="ch11_main",
            name="MainStream",
            width=1920,
            height=1080,
            channel=11,
        ),
        # Ch 1 SubStream2 (0x0), SubStream1 (352x288), MainStream (0x0)
        _make_cp_vnr_profile(
            token="ch1_sub2",
            name="SubStream2",
            width=0,
            height=0,
            channel=1,
        ),
        _make_cp_vnr_profile(
            token="ch1_sub1",
            name="SubStream1",
            width=352,
            height=288,
            channel=1,
        ),
        _make_cp_vnr_profile(
            token="00100",
            name="MainStream",
            width=0,
            height=0,
            channel=1,
        ),
    ]

    uris = {
        "00000": "rtsp://admin:pw@192.168.11.75:554/unicast/c0/s0/live",
        "ch8_main": "rtsp://admin:pw@192.168.11.75:8554/unicast/c8/s0/live",
        "ch2_main": "rtsp://admin:pw@192.168.11.75/unicast/c2/s0/live",
        "ch10_main": "rtsp://admin:pw@192.168.11.75:554/unicast/c10/s0/live",
        "ch11_main": "rtsp://admin:pw@192.168.11.75:554/unicast/c11/s0/live",
        "ch1_sub2": "rtsp://admin:pw@192.168.11.75:554/unicast/c1/s2/live",
        "ch1_sub1": "rtsp://admin:pw@192.168.11.75:554/unicast/c1/s1/live",
        "00100": "rtsp://admin:pw@192.168.11.75:554/unicast/c1/s0/live",
    }

    def _fake_get_osds(**kw: Any) -> list[SimpleNamespace]:
        config_token = kw["ConfigurationToken"]
        if config_token == "00100":
            return [
                SimpleNamespace(
                    Type="Text",
                    TextString=SimpleNamespace(Type="DateAndTime", PlainText=None),
                ),
                SimpleNamespace(
                    Type="Text",
                    TextString=SimpleNamespace(
                        Type="Plain", PlainText="TRANING ENTRY"
                    ),
                ),
            ]
        if config_token == "00800":
            return [
                SimpleNamespace(
                    Type="Text",
                    TextString=SimpleNamespace(Type="DateAndTime", PlainText=None),
                ),
                SimpleNamespace(
                    Type="Text",
                    TextString=SimpleNamespace(Type="Plain", PlainText="MAIN ENTRY"),
                ),
            ]
        return [
            SimpleNamespace(
                Type="Text",
                TextString=SimpleNamespace(Type="DateAndTime", PlainText=None),
            )
        ]

    media_mock = MagicMock()
    media_mock.GetProfiles.return_value = profiles
    media_mock.GetStreamUri.side_effect = lambda **kw: SimpleNamespace(
        Uri=uris[kw["ProfileToken"]]
    )
    media_mock.GetOSDs.side_effect = _fake_get_osds

    client_mock = MagicMock()
    client_mock.devicemgmt.return_value.GetDeviceInformation.return_value = None
    client_mock.media.return_value = media_mock

    with patch("tns.helpers.onvif_discovery.ONVIFClient", return_value=client_mock):
        result = probe_onvif_profiles(
            "192.168.11.75", port=80, username="admin", password="pw"
        )

    assert len(result["channels"]) == 5
    assert all(ch["video_source_token"] is not None for ch in result["channels"])
    assert all(p["video_source_token"] is not None for p in result["profiles"])
    assert [ch["channel_index"] for ch in result["channels"]] == [1, 2, 8, 10, 11]

    by_ch = {ch["channel_index"]: ch for ch in result["channels"]}
    assert by_ch[1]["main_profile"] == "00100"
    assert by_ch[1]["main_path"] == "/unicast/c1/s0/live"
    assert by_ch[1]["substream_profile"] == "ch1_sub1"
    assert by_ch[1]["substream_path"] == "/unicast/c1/s1/live"
    assert by_ch[1]["channel_name"] == "TRANING ENTRY"
    assert by_ch[1]["rtsp_port"] == 554
    assert by_ch[2]["rtsp_port"] is None
    assert by_ch[8]["channel_name"] == "MAIN ENTRY"
    assert by_ch[8]["rtsp_port"] == 8554
    assert by_ch[10]["channel_name"] is None
    assert result["recommended_rtsp_port"] == 554

    # GetOSDs called once per unique VSC token (5 channels, despite 3 profiles on Ch 1).
    called_tokens = [
        call.kwargs["ConfigurationToken"]
        for call in media_mock.GetOSDs.call_args_list
    ]
    assert len(called_tokens) == 5
    assert set(called_tokens) == {"00100", "00200", "00800", "001000", "001100"}


def test_probe_onvif_profiles_get_osds_fault_resilience() -> None:
    """GetOSDs Fault and ONVIFOperationException fall back to channel_name=None."""
    profile = _make_cp_vnr_profile(
        token="ch1_main",
        name="MainStream",
        width=1920,
        height=1080,
        channel=1,
    )

    for exc in (
        Fault("ActionNotSupported"),
        ONVIFOperationException("GetOSDs", RuntimeError("osd failed")),
    ):
        media_mock = MagicMock()
        media_mock.GetProfiles.return_value = [profile]
        media_mock.GetStreamUri.return_value = SimpleNamespace(
            Uri="rtsp://192.168.11.75:554/unicast/c1/s0/live"
        )
        media_mock.GetOSDs.side_effect = exc

        client_mock = MagicMock()
        client_mock.devicemgmt.return_value.GetDeviceInformation.return_value = None
        client_mock.media.return_value = media_mock

        with patch("tns.helpers.onvif_discovery.ONVIFClient", return_value=client_mock):
            result = probe_onvif_profiles("192.168.11.75", port=80)

    assert len(result["channels"]) == 1
    assert result["channels"][0]["channel_name"] is None
    assert result["channels"][0]["main_path"] == "/unicast/c1/s0/live"
    assert result["channels"][0]["rtsp_port"] == 554


def test_probe_onvif_profiles_accepts_non_foreign_osd_vsc_ref() -> None:
    """Accept CP Plus OSDs echoing osd.token in VideoSourceConfigurationToken."""
    p1 = _make_cp_vnr_profile(
        token="ch1_main",
        name="MainStream",
        width=1920,
        height=1080,
        channel=1,
    )
    p2 = _make_cp_vnr_profile(
        token="ch2_main",
        name="MainStream",
        width=1920,
        height=1080,
        channel=2,
    )
    uris = {
        "ch1_main": "rtsp://192.168.11.75:554/unicast/c1/s0/live",
        "ch2_main": "rtsp://192.168.11.75:554/unicast/c2/s0/live",
    }

    def _get_osds(**kw: Any) -> list[SimpleNamespace]:
        if kw["ConfigurationToken"] == "00100":
            return [
                SimpleNamespace(
                    token="00100",
                    VideoSourceConfigurationToken=SimpleNamespace(
                        _value_1="00100", _attr_1=None
                    ),
                    Type="Text",
                    TextString=SimpleNamespace(Type="DateAndTime", PlainText=None),
                ),
                SimpleNamespace(
                    token="00101",
                    VideoSourceConfigurationToken=SimpleNamespace(
                        _value_1="00101", _attr_1=None
                    ),
                    Type="Text",
                    TextString=SimpleNamespace(Type="Plain", PlainText="CP IP Cam"),
                ),
            ]
        # Ch 2 includes an unscoped foreign OSD from Ch 1 plus Ch 2's echoed-token OSD.
        return [
            SimpleNamespace(
                token="00100",
                VideoSourceConfigurationToken=SimpleNamespace(
                    _value_1="00100", _attr_1=None
                ),
                Type="Text",
                TextString=SimpleNamespace(Type="Plain", PlainText="Wrong Foreign Ch"),
            ),
            SimpleNamespace(
                token="00201",
                VideoSourceConfigurationToken=SimpleNamespace(
                    _value_1="00201", _attr_1=None
                ),
                Type="Text",
                TextString=SimpleNamespace(Type="Plain", PlainText="TRANING ENTRY"),
            ),
        ]

    media_mock = MagicMock()
    media_mock.GetProfiles.return_value = [p1, p2]
    media_mock.GetStreamUri.side_effect = lambda **kw: SimpleNamespace(
        Uri=uris[kw["ProfileToken"]]
    )
    media_mock.GetOSDs.side_effect = _get_osds

    client_mock = MagicMock()
    client_mock.devicemgmt.return_value.GetDeviceInformation.return_value = None
    client_mock.media.return_value = media_mock

    with patch("tns.helpers.onvif_discovery.ONVIFClient", return_value=client_mock):
        result = probe_onvif_profiles(
            "192.168.11.75", port=80, username="admin1", password="pw"
        )

    by_ch = {ch["channel_index"]: ch for ch in result["channels"]}
    assert by_ch[1]["channel_name"] == "CP IP Cam"
    assert by_ch[2]["channel_name"] == "TRANING ENTRY"


def test_probe_onvif_profiles_skips_unconfigured_zero_substream() -> None:
    """Prefer active SubStream1 (matching main res) over dead 0x0 SubStream2."""
    p_main = _make_cp_vnr_profile(
        token="ch14_main",
        name="MediaProfile_Channel14_MainStream",
        width=1280,
        height=720,
        channel=14,
    )
    p_main.VideoEncoderConfiguration.RateControl = SimpleNamespace(
        FrameRateLimit=15.0, BitrateLimit=1024
    )
    p_sub1 = _make_cp_vnr_profile(
        token="ch14_sub1",
        name="MediaProfile_Channel14_SubStream1",
        width=1280,
        height=720,
        channel=14,
    )
    p_sub1.VideoEncoderConfiguration.RateControl = SimpleNamespace(
        FrameRateLimit=15.0, BitrateLimit=512
    )
    p_sub2 = _make_cp_vnr_profile(
        token="ch14_sub2",
        name="MediaProfile_Channel14_SubStream2",
        width=0,
        height=0,
        channel=14,
    )
    p_sub2.VideoEncoderConfiguration.RateControl = SimpleNamespace(
        FrameRateLimit=0.0, BitrateLimit=0
    )
    uris = {
        "ch14_main": "rtsp://192.168.11.75:554/unicast/c14/s0/live",
        "ch14_sub1": "rtsp://192.168.11.75:554/unicast/c14/s1/live",
        "ch14_sub2": "rtsp://192.168.11.75:554/unicast/c14/s2/live",
    }

    media_mock = MagicMock()
    media_mock.GetProfiles.return_value = [p_main, p_sub1, p_sub2]
    media_mock.GetStreamUri.side_effect = lambda **kw: SimpleNamespace(
        Uri=uris[kw["ProfileToken"]]
    )
    media_mock.GetOSDs.return_value = []

    client_mock = MagicMock()
    client_mock.devicemgmt.return_value.GetDeviceInformation.return_value = None
    client_mock.media.return_value = media_mock

    with patch("tns.helpers.onvif_discovery.ONVIFClient", return_value=client_mock):
        result = probe_onvif_profiles(
            "192.168.11.75", port=80, username="admin1", password="pw"
        )

    assert len(result["channels"]) == 1
    ch14 = result["channels"][0]
    assert ch14["main_profile"] == "ch14_main"
    assert ch14["main_path"] == "/unicast/c14/s0/live"
    assert ch14["substream_profile"] == "ch14_sub1"
    assert ch14["substream_path"] == "/unicast/c14/s1/live"
