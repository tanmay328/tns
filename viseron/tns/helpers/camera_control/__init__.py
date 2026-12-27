"""Native camera/NVR control plane: topology detection + vendor adapters.

TNS mirrors what a vendor app (KVMS Pro / iVMS / SmartPSS) does toward an
NVR: it consumes the device's substream for live and can set a short keyframe
interval (GOP) at the source so the browser renders its first frame quickly
on devices that ship long-GOP substreams.

Many multi-channel NVRs expose their ONVIF encoder surface as **read-only**
while their **native HTTP API is writable** (the same API the vendor app uses
internally). This package provides those native adapters as the primary
short-GOP writer, with the existing ONVIF path (:mod:`tns.helpers.onvif_encoder`)
as the opportunistic first-try and a one-time operator guide as the last resort.

Zero-hardcoding: no camera IDs, IPs, counts, or site specifics live here.
Topology is derived from configuration, the adapter is selected per detected
brand with a generic fallback, and every vendor quirk lives in its own module.
Transport is injectable so the whole subsystem is unit-testable with synthetic
devices and never requires a real camera to be online.
"""

from __future__ import annotations

from tns.helpers.camera_control.base import (
    CameraControlAdapter,
    ChannelSource,
    ControlResult,
    HttpResponse,
    HttpTransport,
    NetworkSettings,
    SubstreamEncoding,
    default_http_transport,
    usable_ipv4,
)
from tns.helpers.camera_control.registry import (
    ADAPTERS,
    apply_short_gop_native,
    resolve_adapter,
)
from tns.helpers.camera_control.topology import (
    DeviceRole,
    classify_device_role,
    detect_topology,
)

__all__ = [
    "ADAPTERS",
    "CameraControlAdapter",
    "ChannelSource",
    "ControlResult",
    "DeviceRole",
    "HttpResponse",
    "HttpTransport",
    "NetworkSettings",
    "SubstreamEncoding",
    "apply_short_gop_native",
    "classify_device_role",
    "default_http_transport",
    "detect_topology",
    "resolve_adapter",
    "usable_ipv4",
]
