"""Dahua / CP-Plus native CGI adapter (``configManager.cgi``).

CP Plus is a Dahua OEM, so both speak the Dahua CGI dialect. Encoder config is
read and written through ``/cgi-bin/configManager.cgi`` over HTTP Digest -- the
same interface SmartPSS/KVMS Pro use internally, and the one that stays writable
on NVRs whose ONVIF surface is locked read-only.

Dahua channels are 0-based in the CGI (``Encode[0]`` is channel 1); the live
substream is ``ExtraFormat[0]``. All quirks are contained in this module.
"""

from __future__ import annotations

import logging
import re
from urllib.parse import quote

from tns.helpers.camera_control.base import (
    CameraControlAdapter,
    ChannelSource,
    NetworkSettings,
    SubstreamEncoding,
    usable_ipv4,
)

LOGGER = logging.getLogger(__name__)

_ENCODE_GET_PATH = "/cgi-bin/configManager.cgi?action=getConfig&name=Encode"
_ENCODE_SET_PATH = "/cgi-bin/configManager.cgi?action=setConfig"
_NETWORK_GET_PATH = "/cgi-bin/configManager.cgi?action=getConfig&name=Network"
_PASSWORD_PATH = "/cgi-bin/userManager.cgi?action=modifyPassword"  # noqa: S105
_DEFAULT_INTERFACE = "eth0"
_NTP_PORT = 123
_REMOTE_DEVICE_PATH = "/cgi-bin/configManager.cgi?action=getConfig&name=RemoteDevice"
# Remote cameras are keyed by 0-based channel, e.g.
# ``table.RemoteDevice.uuid:System_CONFIG_NETCAMERA_INFO_0.Address``.
_REMOTE_DEVICE_KEY_RE = re.compile(
    r"^table\.RemoteDevice\.[^.]*NETCAMERA_INFO_(\d+)\.(\w+)$"
)
_SUBSTREAM_KEY_RE = re.compile(r"^table\.Encode\[(\d+)\]\.ExtraFormat\[0\]\.Video\.")


def _parse_encode_table(text: str) -> dict[str, str]:
    """Parse ``key=value`` CGI lines into a flat dict (values kept as strings)."""
    table: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or "=" not in line:
            continue
        key, _, value = line.partition("=")
        table[key.strip()] = value.strip()
    return table


def _to_int(value: str | None) -> int | None:
    if value is None:
        return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


class DahuaControlAdapter(CameraControlAdapter):
    """Dahua/CP-Plus encoder control via ``configManager.cgi``."""

    brand_tokens = ("dahua", "cp plus", "cp-plus", "cpplus", "amcrest", "lorex")
    adapter_id = "dahua"

    def _substream_prefix(self, channel: int) -> str:
        # 1-based channel -> 0-based CGI index; substream is ExtraFormat[0].
        return f"Encode[{max(0, int(channel) - 1)}].ExtraFormat[0].Video"

    def probe(self) -> bool:
        """Return True when the device answers the Dahua Encode CGI."""
        try:
            resp = self._request("GET", _ENCODE_GET_PATH)
        except Exception as err:  # noqa: BLE001 - transport failure = not this brand
            LOGGER.debug("Dahua probe transport error on %s: %s", self.host, err)
            return False
        return resp.ok and "Encode[" in resp.text

    def list_channels(self) -> list[int]:
        """Return 1-based channels that expose an ``ExtraFormat[0]`` substream."""
        try:
            resp = self._request("GET", _ENCODE_GET_PATH)
        except Exception as err:  # noqa: BLE001
            LOGGER.debug("Dahua channel list transport error on %s: %s", self.host, err)
            return []
        if not resp.ok:
            return []
        indices = {
            int(match.group(1)) + 1
            for key in _parse_encode_table(resp.text)
            if (match := _SUBSTREAM_KEY_RE.match(key))
        }
        return sorted(indices)

    def list_channel_sources(self) -> dict[int, ChannelSource]:
        """Read each IP channel's camera address from the RemoteDevice table."""
        try:
            resp = self._request("GET", _REMOTE_DEVICE_PATH)
        except Exception as err:  # noqa: BLE001
            LOGGER.debug("Dahua RemoteDevice transport error on %s: %s", self.host, err)
            return {}
        if not resp.ok:
            return {}
        records: dict[int, dict[str, str]] = {}
        for key, value in _parse_encode_table(resp.text).items():
            if match := _REMOTE_DEVICE_KEY_RE.match(key):
                records.setdefault(int(match.group(1)) + 1, {})[match.group(2)] = value
        sources: dict[int, ChannelSource] = {}
        for channel, record in records.items():
            address = usable_ipv4(record.get("Address"))
            if address is None or record.get("Enable", "true").lower() == "false":
                continue
            sources[channel] = ChannelSource(
                ip=address,
                port=_to_int(record.get("Port")),
                model=record.get("DeviceType") or None,
                serial=record.get("SerialNo") or None,
            )
        return sources

    def get_substream_encoding(self, channel: int) -> SubstreamEncoding | None:
        """Read ``Encode[ch-1].ExtraFormat[0]`` for a 1-based channel."""
        try:
            resp = self._request("GET", _ENCODE_GET_PATH)
        except Exception as err:  # noqa: BLE001
            LOGGER.debug("Dahua getConfig transport error on %s: %s", self.host, err)
            return None
        if not resp.ok:
            return None

        table = _parse_encode_table(resp.text)
        prefix = f"table.{self._substream_prefix(channel)}"
        if not any(key.startswith(prefix) for key in table):
            return None
        return SubstreamEncoding(
            channel=channel,
            fps=_to_int(table.get(f"{prefix}.FPS")),
            gop=_to_int(table.get(f"{prefix}.GOP")),
            bitrate_kbps=_to_int(table.get(f"{prefix}.BitRate")),
            width=_to_int(table.get(f"{prefix}.Width")),
            height=_to_int(table.get(f"{prefix}.Height")),
            codec=table.get(f"{prefix}.Compression"),
        )

    def set_substream_encoding(
        self,
        channel: int,
        *,
        gop: int | None = None,
        fps: int | None = None,
        bitrate_kbps: int | None = None,
    ) -> bool:
        """Write substream fields via ``configManager.cgi?action=setConfig``."""
        prefix = self._substream_prefix(channel)
        params: list[str] = []
        if gop is not None:
            params.append(f"{prefix}.GOP={int(gop)}")
        if fps is not None:
            params.append(f"{prefix}.FPS={int(fps)}")
        if bitrate_kbps is not None:
            params.append(f"{prefix}.BitRate={int(bitrate_kbps)}")
        if not params:
            return False

        query = "&".join(quote(p, safe="=[].") for p in params)
        try:
            resp = self._request("GET", f"{_ENCODE_SET_PATH}&{query}")
        except Exception as err:  # noqa: BLE001
            LOGGER.debug("Dahua setConfig transport error on %s: %s", self.host, err)
            return False
        # Dahua answers "OK" (200) on success; some firmwares return "Error".
        return resp.ok and "error" not in resp.text.strip().lower()

    def _send(self, path: str) -> bool:
        """GET a write path; never logs the error, which can quote a password."""
        try:
            resp = self._request("GET", path)
        except Exception as err:  # noqa: BLE001
            LOGGER.debug("Dahua write failed on %s: %s", self.host, type(err).__name__)
            return False
        return resp.ok and "error" not in resp.text.strip().lower()

    def change_password(self, username: str, new_password: str) -> bool:
        """Change an account's password with ``userManager.cgi``."""
        return self._send(
            f"{_PASSWORD_PATH}&name={quote(username, safe='')}"
            f"&pwd={quote(new_password, safe='')}"
            f"&pwdOld={quote(self.password, safe='')}"
        )

    def set_network(self, settings: NetworkSettings) -> bool:
        """Write a static address on the default network interface."""
        try:
            resp = self._request("GET", _NETWORK_GET_PATH)
        except Exception as err:  # noqa: BLE001
            LOGGER.debug("Dahua network read failed on %s: %s", self.host, err)
            return False
        table = _parse_encode_table(resp.text) if resp.ok else {}
        interface = table.get("table.Network.DefaultInterface") or _DEFAULT_INTERFACE
        prefix = f"Network.{interface}"
        if not any(key.startswith(f"table.{prefix}.") for key in table):
            return False
        params = [
            f"{prefix}.DhcpEnable=false",
            f"{prefix}.IPAddress={settings.ip}",
            f"{prefix}.SubnetMask={settings.netmask}",
            f"{prefix}.DefaultGateway={settings.gateway}",
        ]
        if settings.dns:
            params.append(f"{prefix}.DnsServers[0]={settings.dns}")
        return self._send(f"{_ENCODE_SET_PATH}&{'&'.join(params)}")

    def set_ntp_server(self, server: str) -> bool:
        """Enable NTP with the given server."""
        return self._send(
            f"{_ENCODE_SET_PATH}&NTP.Enable=true"
            f"&NTP.Address={quote(server, safe='')}&NTP.Port={_NTP_PORT}"
        )
