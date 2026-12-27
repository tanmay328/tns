"""Uniview LAPI adapter (Uniview and its OEMs, incl. some CP Plus recorders).

Read paths were verified against a CP Plus VNR (Uniview OEM); the write mirrors
the read body with only substream fields changed and is read-back verified by
the registry, so a device that ignores it is reported, never assumed applied.
"""

from __future__ import annotations

import copy
import json
import logging
from typing import Any

from .base import (
    CameraControlAdapter,
    ChannelSource,
    SubstreamEncoding,
    usable_ipv4,
)

LOGGER = logging.getLogger(__name__)

_DEVICE_INFO_PATH = "/LAPI/V1.0/System/DeviceInfo"
_CHANNELS_PATH = "/LAPI/V1.0/Channels/System/ChannelDetailInfos"
_LAPI_OK = 0
# StreamType 0 = main, 1 = sub, 3 = third stream.
_SUBSTREAM_TYPE = 1
# Standalone Uniview cameras expose their single video source as channel 0.
_STANDALONE_CHANNEL = 0


def _streams_path(channel: int) -> str:
    return f"/LAPI/V1.0/Channels/{int(channel)}/Media/Video/Streams"


def _lapi_data(text: str) -> dict[str, Any] | None:
    """Return ``Response.Data`` when the LAPI call succeeded, else ``None``."""
    try:
        response = json.loads(text).get("Response") or {}
    except (ValueError, AttributeError):
        return None
    if response.get("StatusCode") != _LAPI_OK:
        return None
    data = response.get("Data")
    return data if isinstance(data, dict) else None


def _positive(value: Any) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _find_substream(data: dict[str, Any]) -> dict[str, Any] | None:
    for stream in data.get("VideoStreamInfos") or []:
        if isinstance(stream, dict) and stream.get("StreamType") == _SUBSTREAM_TYPE:
            return stream
    return None


def _find_address(node: Any) -> tuple[str, int | None] | None:
    """Find the first camera IPv4 (and its port) in a channel record.

    Firmware versions nest and name the address field differently, so any key
    mentioning an address is accepted as long as the value is a real IPv4.
    """
    if not isinstance(node, dict):
        return None
    for key, value in node.items():
        lowered = str(key).lower()
        if "address" in lowered or lowered.endswith("ip"):
            if address := usable_ipv4(value):
                return address, _positive(node.get("Port"))
    for value in node.values():
        if isinstance(value, dict) and (found := _find_address(value)):
            return found
    return None


class UniviewControlAdapter(CameraControlAdapter):
    """Substream encoder control over Uniview LAPI (JSON over HTTP Digest)."""

    brand_tokens = ("uniview", "unv")
    adapter_id = "uniview"
    # Published by Uniview; its newest cameras ship without a password instead.
    factory_login = ("admin", "123456")

    def _get_data(self, path: str) -> dict[str, Any] | None:
        try:
            resp = self._request("GET", path)
        except Exception as err:  # noqa: BLE001 - transport failure = unreadable
            LOGGER.debug("Uniview GET %s failed on %s: %s", path, self.host, err)
            return None
        return _lapi_data(resp.text) if resp.ok else None

    def probe(self) -> bool:
        """Return True when the device answers LAPI DeviceInfo."""
        return self._get_data(_DEVICE_INFO_PATH) is not None

    def list_channels(self) -> list[int]:
        """Return the recorder's channel ids, or the camera's single channel."""
        data = self._get_data(_CHANNELS_PATH)
        if data is not None:
            ids = {
                channel_id
                for info in data.get("DetailInfos") or []
                if isinstance(info, dict)
                and (channel_id := _positive(info.get("ID"))) is not None
            }
            return sorted(ids)
        streams = self._get_data(_streams_path(_STANDALONE_CHANNEL))
        if streams is not None and _find_substream(streams) is not None:
            return [_STANDALONE_CHANNEL]
        return []

    def list_channel_sources(self) -> dict[int, ChannelSource]:
        """Read each channel's camera address from ChannelDetailInfos."""
        data = self._get_data(_CHANNELS_PATH) or {}
        sources: dict[int, ChannelSource] = {}
        for info in data.get("DetailInfos") or []:
            channel = _positive(info.get("ID")) if isinstance(info, dict) else None
            found = _find_address(info)
            if channel is None or found is None:
                continue
            sources[channel] = ChannelSource(
                ip=found[0],
                port=found[1],
                model=str(info.get("DeviceModel") or "") or None,
                serial=str(info.get("SerialNumber") or "") or None,
            )
        return sources

    def get_substream_encoding(self, channel: int) -> SubstreamEncoding | None:
        """Read the StreamType-1 (substream) encoder of a channel."""
        data = self._get_data(_streams_path(channel))
        stream = _find_substream(data) if data is not None else None
        if stream is None:
            return None
        info = stream.get("VideoEncodeInfo") or {}
        resolution = info.get("Resolution") or {}
        return SubstreamEncoding(
            channel=channel,
            fps=_positive(info.get("FrameRate")),
            gop=_positive(info.get("IFrameInterval")),
            bitrate_kbps=_positive(info.get("BitRate")),
            width=_positive(resolution.get("Width")),
            height=_positive(resolution.get("Height")),
            codec=None,
        )

    def set_substream_encoding(
        self,
        channel: int,
        *,
        gop: int | None = None,
        fps: int | None = None,
        bitrate_kbps: int | None = None,
    ) -> bool:
        """PUT the channel's stream list back with only substream fields changed."""
        if gop is None and fps is None and bitrate_kbps is None:
            return False
        data = self._get_data(_streams_path(channel))
        if data is None:
            return False
        body = copy.deepcopy(data)
        stream = _find_substream(body)
        if stream is None:
            return False
        info = stream.setdefault("VideoEncodeInfo", {})
        if gop is not None:
            info["IFrameInterval"] = int(gop)
        if fps is not None:
            info["FrameRate"] = int(fps)
        if bitrate_kbps is not None:
            info["BitRate"] = int(bitrate_kbps)
        try:
            resp = self._request(
                "PUT",
                _streams_path(channel),
                data=json.dumps(body),
                headers={"Content-Type": "application/json"},
            )
        except Exception as err:  # noqa: BLE001
            LOGGER.debug("Uniview PUT failed on %s: %s", self.host, err)
            return False
        if not resp.ok:
            return False
        try:
            status = (json.loads(resp.text).get("Response") or {}).get("StatusCode")
        except (ValueError, AttributeError):
            return False
        return status == _LAPI_OK
