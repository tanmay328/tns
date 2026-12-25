"""Tests for grouping cameras into physical devices (NVR/DVR -> channels)."""

from __future__ import annotations

from typing import Any

from tns.helpers.camera_sources import build_device_tree

NVR_A = "192.0.2.10"
NVR_B = "192.0.2.20"
CAM_HOST = "198.51.100.7"


def _cam(name: str, source: str, **extra: Any) -> dict[str, Any]:
    return {"name": name, "source_type": source, "connected": True, **extra}


def test_zero_cameras_gives_no_devices() -> None:
    """A clean install yields an empty tree, never an error."""
    assert build_device_tree({}, {}, {}) == []
    assert build_device_tree(None, None, {}) == []


def test_single_standalone_camera() -> None:
    """One camera is one standalone device with one channel."""
    devices = build_device_tree(
        {"gate": _cam("Gate", "camera")}, {}, {"gate": CAM_HOST}
    )
    assert len(devices) == 1
    dev = devices[0]
    assert dev["role"] == "standalone"
    assert dev["name"] == "Gate"
    assert dev["status"] == "online"
    assert [c["identifier"] for c in dev["channels"]] == ["gate"]


def test_nvr_channels_grouped_by_host_with_failed_channels() -> None:
    """N channels on one host collapse into one NVR; failed ones stay visible."""
    cameras = {
        f"a_ch{n}": _cam(f"A ch {n}", "nvr", connected=n != 2) for n in (1, 2, 3)
    }
    failed = {"a_ch4": {"name": "A ch 4", "source_type": "nvr"}}
    hosts = dict.fromkeys([*cameras, *failed], NVR_A)
    devices = build_device_tree(
        cameras, failed, hosts, {"a_ch1": {"source_type": "nvr", "nvr_name": "Lobby"}}
    )
    assert len(devices) == 1
    dev = devices[0]
    assert dev["role"] == "nvr"
    assert dev["name"] == "Lobby"
    assert dev["host"] == NVR_A
    assert dev["counts"] == {
        "total": 4,
        "online": 2,
        "idle": 0,
        "offline": 1,
        "failed": 1,
    }
    assert dev["status"] == "degraded"
    statuses = {c["identifier"]: c["status"] for c in dev["channels"]}
    assert statuses == {
        "a_ch1": "online",
        "a_ch2": "offline",
        "a_ch3": "online",
        "a_ch4": "failed",
    }


def test_mixed_two_nvrs_and_standalone_sorted_nvr_first() -> None:
    """Several NVRs plus cameras never merge across hosts."""
    cameras = {
        "a_ch1": _cam("A1", "nvr"),
        "b_ch1": _cam("B1", "nvr", connected=False),
        "b_ch2": _cam("B2", "nvr", connected=False),
        "door": _cam("Door", "camera"),
    }
    hosts = {"a_ch1": NVR_A, "b_ch1": NVR_B, "b_ch2": NVR_B, "door": CAM_HOST}
    devices = build_device_tree(cameras, {}, hosts)
    assert [d["role"] for d in devices] == ["nvr", "nvr", "standalone"]
    by_host = {d["host"]: d for d in devices}
    assert by_host[NVR_A]["status"] == "online"
    assert by_host[NVR_B]["status"] == "offline"
    assert by_host[NVR_B]["name"] == NVR_B
    assert len(by_host[NVR_B]["channels"]) == 2


def test_view_first_idle_counts_as_healthy() -> None:
    """An idle (view-first) channel is not reported as a fault."""
    devices = build_device_tree(
        {"a_ch1": _cam("A1", "nvr", connected=False, view_first_idle=True)},
        {},
        {"a_ch1": NVR_A},
    )
    assert devices[0]["channels"][0]["status"] == "idle"
    assert devices[0]["status"] == "online"


def test_nvr_channel_without_known_host_still_listed() -> None:
    """A channel whose host is unknown gets its own device instead of vanishing."""
    devices = build_device_tree({"x_ch1": _cam("X1", "nvr")}, {}, {})
    assert len(devices) == 1
    assert devices[0]["id"] == "nvr:x_ch1"
