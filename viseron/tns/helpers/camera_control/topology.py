"""Connection topology auto-detection (zero wiring assumptions).

A host that serves more than one configured camera (channel-templated paths
from the same IP) is an NVR/DVR *device*; a single reachable host is a
standalone IP camera. This mirrors how vendor apps manage an NVR as one device
versus connecting directly to a lone camera, and it is derived purely from the
user's configuration -- no brand, IP, count, or site specifics are assumed, so
it works for 0, 1, or N devices of any vendor.
"""

from __future__ import annotations

from enum import Enum
from typing import Any

from tns.helpers.onvif_encoder import list_onvif_devices_from_config


class DeviceRole(str, Enum):
    """Detected role of a configured network video device."""

    NVR = "nvr"
    STANDALONE = "standalone"


def classify_device_role(device: dict[str, Any]) -> DeviceRole:
    """Classify one grouped device entry as an NVR/DVR or a standalone camera.

    ``device`` is an entry from
    :func:`tns.helpers.onvif_encoder.list_onvif_devices_from_config`, which has
    already grouped configured cameras by ``(host, port, use_https)`` and
    counted the channels sharing that host.
    """
    try:
        count = int(device.get("camera_count", 0))
    except (TypeError, ValueError):
        count = 0
    return DeviceRole.NVR if count > 1 else DeviceRole.STANDALONE


def detect_topology(config_path: str) -> list[dict[str, Any]]:
    """Return configured devices, each tagged with its detected role.

    Each entry is the grouped device dict plus a ``role`` key. Returns an empty
    list for a fresh install with no cameras (clean 0-camera behavior).
    """
    devices = list_onvif_devices_from_config(config_path)
    for device in devices:
        device["role"] = classify_device_role(device).value
    return devices
