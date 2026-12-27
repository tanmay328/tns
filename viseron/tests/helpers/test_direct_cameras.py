"""Tests for direct-camera helpers; every device here is synthetic."""

from __future__ import annotations

import json
import subprocess
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from tns.helpers import direct_cameras, nvr_presets
from tns.helpers.camera_control import ChannelSource, HttpResponse
from tns.helpers.camera_control.base import CameraControlAdapter, usable_ipv4
from tns.helpers.camera_control.dahua import DahuaControlAdapter
from tns.helpers.camera_control.hikvision import HikvisionControlAdapter
from tns.helpers.camera_control.uniview import UniviewControlAdapter
from tns.helpers.camera_sources import build_device_tree
from tns.helpers.onvif_discovery import (
    find_rtsp_only_hosts,
    normalize_mac,
    normalize_onvif_uuid,
)

HOST = "198.51.100.20"
# What recorders report for an empty channel.
UNSET_ADDRESS = "0.0.0.0"  # noqa: S104
UNIVIEW_BODY = json.dumps(
    {
        "Response": {
            "StatusCode": 0,
            "Data": {
                "DetailInfos": [
                    {
                        "ID": 1,
                        "DeviceModel": "IPC-A",
                        "AddressInfo": {"Address": "198.51.100.21", "Port": 80},
                    },
                    {"ID": 2, "AddressInfo": {"Address": UNSET_ADDRESS}},
                    {"ID": 3, "IPAddress": "198.51.100.23"},
                    "garbage",
                ]
            },
        }
    }
)
HIKVISION_BODY = """<InputProxyChannelList version="1.0">
<InputProxyChannel version="1.0"><id>1</id><sourceInputPortDescriptor>
<ipAddress>198.51.100.21</ipAddress><managePortNo>8000</managePortNo>
<model>DS-X</model><serialNumber>SN1</serialNumber></sourceInputPortDescriptor>
</InputProxyChannel>
<InputProxyChannel version="1.0"><id>2</id></InputProxyChannel>
</InputProxyChannelList>"""
_DAHUA_KEY = "table.RemoteDevice.uuid:System_CONFIG_NETCAMERA_INFO_"
DAHUA_BODY = "\r\n".join(
    [
        f"{_DAHUA_KEY}0.Address=198.51.100.21",
        f"{_DAHUA_KEY}0.Port=37777",
        f"{_DAHUA_KEY}0.Enable=true",
        f"{_DAHUA_KEY}1.Address=198.51.100.22",
        f"{_DAHUA_KEY}1.Enable=false",
    ]
)


def _adapter(
    adapter_cls: type[CameraControlAdapter], status: int, body: str
) -> CameraControlAdapter:
    return adapter_cls(
        host=HOST,
        username="u",
        password="p",
        http_port=80,
        use_https=False,
        transport=lambda *_args, **_kwargs: HttpResponse(status, body),
        timeout=1.0,
    )


@pytest.mark.parametrize(
    ("adapter_cls", "body", "expected"),
    [
        (UniviewControlAdapter, UNIVIEW_BODY, {1: "198.51.100.21", 3: "198.51.100.23"}),
        (HikvisionControlAdapter, HIKVISION_BODY, {1: "198.51.100.21"}),
        (DahuaControlAdapter, DAHUA_BODY, {1: "198.51.100.21"}),
    ],
)
def test_channel_sources_per_vendor(
    adapter_cls: type[CameraControlAdapter], body: str, expected: dict[int, str]
) -> None:
    """Each dialect maps channels to camera IPs, dropping empty/disabled ones."""
    sources = _adapter(adapter_cls, 200, body).list_channel_sources()
    assert {channel: source.ip for channel, source in sources.items()} == expected


@pytest.mark.parametrize(
    "adapter_cls",
    [UniviewControlAdapter, HikvisionControlAdapter, DahuaControlAdapter],
)
@pytest.mark.parametrize(
    ("status", "body"), [(200, ""), (200, "<html>nope"), (500, "x"), (401, "")]
)
def test_channel_sources_survive_bad_answers(
    adapter_cls: type[CameraControlAdapter], status: int, body: str
) -> None:
    """Malformed or refused answers mean "unknown", never an exception."""
    assert _adapter(adapter_cls, status, body).list_channel_sources() == {}


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("198.51.100.9", "198.51.100.9"),
        (UNSET_ADDRESS, None),
        ("127.0.0.1", None),
        ("camera.local", None),
        (None, None),
    ],
)
def test_usable_ipv4(value: Any, expected: str | None) -> None:
    """Only real camera addresses pass."""
    assert usable_ipv4(value) == expected


def test_identity_normalizers() -> None:
    """MAC and ONVIF UUID spellings collapse to one form."""
    assert normalize_mac("AA-BB-CC-00-11-22") == "aa:bb:cc:00:11:22"
    assert normalize_mac("00:00:00:00:00:00") is None
    assert normalize_mac("nope") is None
    assert normalize_onvif_uuid("urn:uuid:ABC-1") == "abc-1"
    assert normalize_onvif_uuid(None) is None


def test_locate_channel_cameras_maps_and_falls_back() -> None:
    """Known channels get an address; the rest are left for manual pairing."""
    cameras = {
        "site_ch2": {"name": "Yard", "path": "/unicast/c2/s0/live"},
        "site_ch1": {"name": "Gate", "path": "/unicast/c1/s0/live"},
        "odd": {"path": "/whatever"},
    }
    adapter = MagicMock(adapter_id="fake")
    adapter.list_channel_sources.return_value = {1: ChannelSource(ip="198.51.100.21")}
    with (
        patch.object(direct_cameras, "resolve_adapter", return_value=adapter),
        patch.object(
            direct_cameras, "find_reachable_hosts", return_value={"198.51.100.21"}
        ),
        patch.object(direct_cameras, "is_on_local_subnet", return_value=True),
    ):
        result = direct_cameras.locate_channel_cameras(HOST, cameras)
    assert result["supported"] is True
    assert [ch["identifier"] for ch in result["channels"]] == [
        "site_ch1",
        "site_ch2",
        "odd",
    ]
    assert result["channels"][0]["reachable"] is True
    assert result["channels"][1]["source_ip"] is None

    with patch.object(direct_cameras, "resolve_adapter", return_value=None):
        unsupported = direct_cameras.locate_channel_cameras(HOST, cameras)
    assert unsupported["supported"] is False
    assert len(unsupported["channels"]) == len(cameras)


@pytest.mark.parametrize(
    "outcome",
    [
        subprocess.TimeoutExpired("ffmpeg", 1),
        OSError("missing"),
        MagicMock(returncode=1, stdout=b""),
    ],
)
def test_preview_failures_return_none(outcome: Any) -> None:
    """A camera that never answers gives no preview instead of an error."""
    kwargs = (
        {"side_effect": outcome}
        if isinstance(outcome, Exception)
        else {"return_value": outcome}
    )
    with patch.object(direct_cameras.subprocess, "run", **kwargs):
        assert direct_cameras.grab_preview_jpeg(HOST, 554, "/a") is None


def _probe_result(status: str, path: str) -> dict[str, Any]:
    return {
        "status": status,
        "path": path,
        "codec": "h264",
        "width": 1,
        "height": 1,
        "error": None if status == "online" else status,
    }


def _detect(online: set[str], status: str = "offline", **kwargs: Any) -> Any:
    tried: list[str] = []

    def _probe(_host: str, _port: int, path: str, *_args: Any) -> dict[str, Any]:
        tried.append(path)
        return _probe_result("online" if path in online else status, path)

    with (
        patch.object(nvr_presets, "probe_camera_stream", side_effect=_probe),
        patch.object(nvr_presets.socket, "create_connection"),
    ):
        return nvr_presets.detect_camera_rtsp(HOST, **kwargs), tried


def test_detect_tries_brand_first_and_stops_on_success() -> None:
    """The hinted brand's path is the first one probed; a hit ends the search."""
    result, tried = _detect({"/media/video1", "/media/video2"}, brand_hint="Uniview")
    assert tried == ["/media/video1", "/media/video2"]
    assert result["status"] == "online"
    assert result["substream_path"] == "/media/video2"


def test_detect_drops_a_dead_substream() -> None:
    """A guessed substream that does not play is not offered."""
    result, _tried = _detect({"/media/video1"}, brand_hint="Uniview")
    assert result["status"] == "online"
    assert result["substream_path"] == ""


def test_detect_stops_on_wrong_password() -> None:
    """One rejected login ends the search, so cameras do not lock the account."""
    result, tried = _detect(set(), status="auth_error")
    assert result["status"] == "auth_error"
    assert len(tried) == 1


def test_detect_explicit_path_is_the_only_one_tried() -> None:
    """A path typed by the operator is never swapped for a guess."""
    result, tried = _detect(set(), path="/mine")
    assert result["status"] == "offline"
    assert tried == ["/mine"]


def test_slow_cameras_get_a_second_check() -> None:
    """A camera that misses the quick check is found by the longer one."""
    quick, slow, off = "198.51.100.1", "198.51.100.2", "198.51.100.3"
    retried: set[str] = set()

    def check(
        target: tuple[str, int], timeout: float | None = None
    ) -> tuple[str, int] | None:
        if timeout is not None:
            retried.add(target[0])
        answers = target[0] == quick or (target[0] == slow and timeout is not None)
        return target if answers else None

    with patch.object(direct_cameras, "_check_tcp_port_open", side_effect=check):
        assert direct_cameras.find_reachable_hosts([quick, slow, off]) == {quick, slow}
        assert direct_cameras.find_reachable_hosts([]) == set()
    assert retried == {slow, off}


def test_detect_unreachable_host_is_not_probed() -> None:
    """Nothing on the RTSP port is reported without starting ffprobe."""
    with (
        patch.object(nvr_presets.socket, "create_connection", side_effect=OSError),
        patch.object(nvr_presets, "probe_camera_stream") as probe,
    ):
        assert nvr_presets.detect_camera_rtsp(HOST)["status"] == "unreachable"
    probe.assert_not_called()


def test_camera_path_candidates_are_distinct() -> None:
    """No path is probed twice, with or without a brand hint."""
    for hint in (None, "Hikvision", "unknown brand"):
        paths = [c["main_path"] for c in nvr_presets.camera_path_candidates(hint)]
        assert paths
        assert len(paths) == len(set(paths))


def test_rtsp_only_hosts_exclude_onvif_devices() -> None:
    """Hosts that already answered ONVIF are not listed twice."""
    with patch(
        "tns.helpers.onvif_discovery._check_tcp_port_open", side_effect=lambda t: t
    ):
        found = find_rtsp_only_hosts(["198.51.100.20-21"], {"198.51.100.20"})
    assert [dev["host"] for dev in found] == ["198.51.100.21"]
    assert found[0]["onvif_available"] is False


def test_device_tree_exposes_direct_identity() -> None:
    """Direct cameras carry their identity; old registry entries still work."""
    cameras = {"a": {"name": "A"}, "b": {"name": "B"}}
    sources = {
        "a": {
            "source_type": "camera",
            "device": {"model": "M1", "evil": "x"},
            "connection": "onvif",
        },
        "b": {"source_type": "camera", "nvr_name": None},
    }
    hosts = {"a": "198.51.100.1", "b": "198.51.100.2"}
    tree = {
        dev["channels"][0]["identifier"]: dev
        for dev in build_device_tree(cameras, {}, hosts, sources)
    }
    assert tree["a"]["info"] == {"model": "M1"}
    assert tree["a"]["connection"] == "onvif"
    assert tree["b"]["info"] == {}
