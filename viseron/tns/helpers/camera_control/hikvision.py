"""Hikvision native ISAPI adapter (``/ISAPI/Streaming/channels``).

The live substream for channel ``N`` is streaming channel id ``N02`` (main is
``N01``). Encoder state is read and written as the device's own XML document;
we edit only the specific fields we own via targeted substitution so every
other vendor field in the document is preserved untouched on PUT.

``maxFrameRate`` is expressed in hundredths of a frame per second (``1500`` is
15 fps) on Hikvision firmware. All quirks are contained in this module.
"""

from __future__ import annotations

import logging
import re

from tns.helpers.camera_control.base import CameraControlAdapter, SubstreamEncoding

LOGGER = logging.getLogger(__name__)

_DEVICE_INFO_PATH = "/ISAPI/System/deviceInfo"
_CHANNEL_LIST_PATH = "/ISAPI/Streaming/channels"
_FPS_SCALE = 100
# Streaming channel ids are ``<channel><stream>``: 101 main, 102 substream.
_SUBSTREAM_ID_BASE = 100
_SUBSTREAM_ID_SUFFIX = 2


def _channel_path(channel: int) -> str:
    return f"/ISAPI/Streaming/channels/{int(channel)}02"


def _read_tag(xml: str, tag: str) -> str | None:
    match = re.search(rf"<{tag}>\s*([^<]*?)\s*</{tag}>", xml)
    return match.group(1) if match else None


def _write_tag(xml: str, tag: str, value: int) -> tuple[str, bool]:
    """Replace the first ``<tag>..</tag>`` value; return (xml, replaced)."""
    pattern = re.compile(rf"(<{tag}>)\s*[^<]*?\s*(</{tag}>)")
    new_xml, count = pattern.subn(rf"\g<1>{int(value)}\g<2>", xml, count=1)
    return new_xml, count > 0


def _to_int(value: str | None) -> int | None:
    if value is None:
        return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


class HikvisionControlAdapter(CameraControlAdapter):
    """Hikvision encoder control via ISAPI streaming channels."""

    brand_tokens = ("hikvision", "hik-connect", "hiwatch", "ezviz")
    adapter_id = "hikvision"

    def probe(self) -> bool:
        """Return True when the device answers ISAPI deviceInfo."""
        try:
            resp = self._request("GET", _DEVICE_INFO_PATH)
        except Exception as err:  # noqa: BLE001
            LOGGER.debug("Hikvision probe transport error on %s: %s", self.host, err)
            return False
        return resp.ok and "DeviceInfo" in resp.text

    def list_channels(self) -> list[int]:
        """Return 1-based channels that expose a ``<ch>02`` substream."""
        try:
            resp = self._request("GET", _CHANNEL_LIST_PATH)
        except Exception as err:  # noqa: BLE001
            LOGGER.debug(
                "Hikvision channel list transport error on %s: %s", self.host, err
            )
            return []
        if not resp.ok:
            return []
        channels = {
            int(stream_id) // _SUBSTREAM_ID_BASE
            for stream_id in re.findall(r"<id>\s*(\d+)\s*</id>", resp.text)
            if int(stream_id) % _SUBSTREAM_ID_BASE == _SUBSTREAM_ID_SUFFIX
            and int(stream_id) >= _SUBSTREAM_ID_BASE
        }
        return sorted(channels)

    def _get_channel_xml(self, channel: int) -> str | None:
        try:
            resp = self._request("GET", _channel_path(channel))
        except Exception as err:  # noqa: BLE001
            LOGGER.debug("Hikvision GET transport error on %s: %s", self.host, err)
            return None
        if not resp.ok or "<Video" not in resp.text:
            return None
        return resp.text

    def get_substream_encoding(self, channel: int) -> SubstreamEncoding | None:
        """Read streaming channel ``<ch>02`` (the substream)."""
        xml = self._get_channel_xml(channel)
        if xml is None:
            return None
        raw_fps = _to_int(_read_tag(xml, "maxFrameRate"))
        fps = (raw_fps // _FPS_SCALE) if raw_fps and raw_fps >= _FPS_SCALE else raw_fps
        bitrate = _to_int(_read_tag(xml, "constantBitRate")) or _to_int(
            _read_tag(xml, "vbrUpperCap")
        )
        return SubstreamEncoding(
            channel=channel,
            fps=fps,
            gop=_to_int(_read_tag(xml, "GovLength")),
            bitrate_kbps=bitrate,
            width=_to_int(_read_tag(xml, "videoResolutionWidth")),
            height=_to_int(_read_tag(xml, "videoResolutionHeight")),
            codec=_read_tag(xml, "videoCodecType"),
        )

    def set_substream_encoding(
        self,
        channel: int,
        *,
        gop: int | None = None,
        fps: int | None = None,
        bitrate_kbps: int | None = None,
    ) -> bool:
        """Edit owned fields in the channel XML in place and PUT it back."""
        xml = self._get_channel_xml(channel)
        if xml is None:
            return False

        changed = False
        if gop is not None:
            xml, replaced = _write_tag(xml, "GovLength", gop)
            changed = changed or replaced
        if fps is not None:
            xml, replaced = _write_tag(xml, "maxFrameRate", int(fps) * _FPS_SCALE)
            changed = changed or replaced
        if bitrate_kbps is not None:
            for tag in ("constantBitRate", "vbrUpperCap"):
                xml, replaced = _write_tag(xml, tag, bitrate_kbps)
                changed = changed or replaced
        if not changed:
            return False

        try:
            resp = self._request(
                "PUT",
                _channel_path(channel),
                data=xml,
                headers={"Content-Type": "application/xml"},
            )
        except Exception as err:  # noqa: BLE001
            LOGGER.debug("Hikvision PUT transport error on %s: %s", self.host, err)
            return False
        return resp.ok
