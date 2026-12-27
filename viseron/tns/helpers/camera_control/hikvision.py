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
from http import HTTPStatus
from xml.sax.saxutils import escape

from tns.helpers.camera_control import hikvision_activation
from tns.helpers.camera_control.base import (
    CameraControlAdapter,
    ChannelSource,
    NetworkSettings,
    SubstreamEncoding,
    usable_ipv4,
)

LOGGER = logging.getLogger(__name__)

_DEVICE_INFO_PATH = "/ISAPI/System/deviceInfo"
_CHANNEL_LIST_PATH = "/ISAPI/Streaming/channels"
_INPUT_PROXY_PATH = "/ISAPI/ContentMgmt/InputProxy/channels"
_INPUT_PROXY_RE = re.compile(
    r"<InputProxyChannel(?:\s[^>]*)?>(.*?)</InputProxyChannel>", re.DOTALL
)
_USERS_PATH = "/ISAPI/Security/users"
_USER_RE = re.compile(r"<User(?:\s[^>]*)?>.*?</User>", re.DOTALL)
_IP_ADDRESS_PATH = "/ISAPI/System/Network/interfaces/1/ipAddress"
_TIME_PATH = "/ISAPI/System/time"
_NTP_PATH = "/ISAPI/System/time/ntpServers/1"
_REBOOT_PATH = "/ISAPI/System/reboot"
_INTEGRATE_PATH = "/ISAPI/System/Network/Integrate"
_ONVIF_USERS_PATH = "/ISAPI/Security/ONVIF/users"
_CHALLENGE_PATH = "/ISAPI/Security/challenge"
_ACTIVATE_PATH = "/ISAPI/System/activate"
# ResponseStatus codes: 1 = OK, 7 = accepted, takes effect after a reboot.
_STATUS_OK = 1
_STATUS_REBOOT_REQUIRED = 7
_XML_HEADERS = {"Content-Type": "application/xml"}
_XML_DECLARATION = '<?xml version="1.0" encoding="UTF-8"?>'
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


def _write_text(xml: str, tag: str, value: str) -> str:
    """Replace the first ``<tag>`` value with escaped text."""
    pattern = re.compile(rf"(<{tag}(?:\s[^>]*)?>)[^<]*(</{tag}>)")
    return pattern.sub(lambda m: f"{m.group(1)}{escape(value)}{m.group(2)}", xml, 1)


def _write_block_ip(xml: str, block: str, address: str) -> str:
    """Set ``<block><ipAddress>``, adding the block when the device omits it."""
    pattern = re.compile(rf"<{block}>.*?</{block}>", re.DOTALL)
    replacement = f"<{block}><ipAddress>{address}</ipAddress></{block}>"
    if pattern.search(xml):
        return pattern.sub(replacement, xml, 1)
    return xml.replace("</IPAddress>", f"{replacement}</IPAddress>", 1)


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

    def list_channel_sources(self) -> dict[int, ChannelSource]:
        """Read each IP channel's camera address from the input proxy list."""
        try:
            resp = self._request("GET", _INPUT_PROXY_PATH)
        except Exception as err:  # noqa: BLE001
            LOGGER.debug(
                "Hikvision input proxy transport error on %s: %s", self.host, err
            )
            return {}
        if not resp.ok:
            return {}
        sources: dict[int, ChannelSource] = {}
        for xml in _INPUT_PROXY_RE.findall(resp.text):
            channel = _to_int(_read_tag(xml, "id"))
            address = usable_ipv4(_read_tag(xml, "ipAddress"))
            if not channel or address is None:
                continue
            sources[channel] = ChannelSource(
                ip=address,
                port=_to_int(_read_tag(xml, "managePortNo")),
                model=_read_tag(xml, "model") or None,
                serial=_read_tag(xml, "serialNumber") or None,
            )
        return sources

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

    def _send(self, method: str, path: str, body: str | None = None) -> int | None:
        """Send a write and return the ISAPI status code, or None when refused.

        Never logs the error text: request bodies here can hold passwords.
        """
        try:
            resp = self._request(method, path, data=body, headers=_XML_HEADERS)
        except Exception as err:  # noqa: BLE001
            LOGGER.debug(
                "Hikvision %s %s failed on %s: %s",
                method,
                path,
                self.host,
                type(err).__name__,
            )
            return None
        if not resp.ok:
            return None
        status = _to_int(_read_tag(resp.text, "statusCode"))
        if status is None:
            return _STATUS_OK
        return status if status in (_STATUS_OK, _STATUS_REBOOT_REQUIRED) else None

    def _read_xml(self, path: str) -> str | None:
        try:
            resp = self._request("GET", path)
        except Exception as err:  # noqa: BLE001
            LOGGER.debug("Hikvision GET %s failed on %s: %s", path, self.host, err)
            return None
        return resp.text if resp.ok else None

    def change_password(self, username: str, new_password: str) -> bool:
        """PUT the account back with a new password."""
        users = self._read_xml(_USERS_PATH) or ""
        for user in _USER_RE.findall(users):
            user_id = _read_tag(user, "id")
            if _read_tag(user, "userName") != escape(username) or not user_id:
                continue
            body = re.sub(
                r"<(password|loginPassword)>.*?</\1>|<(password|loginPassword)/>",
                "",
                user,
                flags=re.DOTALL,
            )
            password = f"<password>{escape(new_password)}</password>"
            confirm = f"<loginPassword>{escape(self.password)}</loginPassword>"
            # Newer firmware also wants the current password; older rejects it.
            return any(
                self._send(
                    "PUT",
                    f"{_USERS_PATH}/{user_id}",
                    _XML_DECLARATION + body.replace("</User>", f"{extra}</User>"),
                )
                is not None
                for extra in (password, password + confirm)
            )
        return False

    def set_network(self, settings: NetworkSettings) -> bool:
        """Write a static address, rebooting when the device asks for it."""
        xml = self._read_xml(_IP_ADDRESS_PATH)
        if xml is None or "<ipAddress>" not in xml:
            return False
        xml = _write_text(xml, "addressingType", "static")
        xml = _write_text(xml, "ipAddress", settings.ip)
        xml = _write_text(xml, "subnetMask", settings.netmask)
        xml = _write_block_ip(xml, "DefaultGateway", settings.gateway)
        if settings.dns:
            xml = _write_block_ip(xml, "PrimaryDNS", settings.dns)
        status = self._send("PUT", _IP_ADDRESS_PATH, xml)
        if status == _STATUS_REBOOT_REQUIRED:
            self._send("PUT", _REBOOT_PATH)
        return status is not None

    def set_ntp_server(self, server: str) -> bool:
        """Set NTP server 1 and switch the clock to NTP mode."""
        address = usable_ipv4(server)
        target = (
            f"<addressingFormatType>ipaddress</addressingFormatType>"
            f"<ipAddress>{address}</ipAddress>"
            if address
            else f"<addressingFormatType>hostname</addressingFormatType>"
            f"<hostName>{escape(server)}</hostName>"
        )
        body = (
            f"{_XML_DECLARATION}<NTPServer><id>1</id>{target}<portNo>123</portNo>"
            "<synchronizeInterval>60</synchronizeInterval></NTPServer>"
        )
        if self._send("PUT", _NTP_PATH, body) is None:
            return False
        xml = self._read_xml(_TIME_PATH)
        if xml is None or "<timeMode>" not in xml:
            return False
        return (
            self._send("PUT", _TIME_PATH, _write_text(xml, "timeMode", "NTP"))
            is not None
        )

    def enable_onvif(self, username: str, password: str) -> bool:
        """Turn ONVIF on and create its login, which Hikvision keeps separate."""
        xml = self._read_xml(_INTEGRATE_PATH)
        onvif = re.search(r"<ONVIF>.*?</ONVIF>", xml or "", re.DOTALL)
        if xml is None or onvif is None:
            return False
        enabled = _write_text(onvif.group(0), "enable", "true")
        if (
            self._send("PUT", _INTEGRATE_PATH, xml.replace(onvif.group(0), enabled, 1))
            is None
        ):
            return False
        user = (
            f"<User><id>1</id><userName>{escape(username)}</userName>"
            f"<password>{escape(password)}</password>"
            "<userType>administrator</userType></User>"
        )
        return (
            self._send("POST", _ONVIF_USERS_PATH, _XML_DECLARATION + user) is not None
            or self._send("PUT", f"{_ONVIF_USERS_PATH}/1", _XML_DECLARATION + user)
            is not None
        )

    def activate(self, password: str) -> bool:
        """Set the first admin password (Hikvision ISAPI guide, section 5.1.1)."""
        key = hikvision_activation.ActivationKey.create()
        if key is None:
            return False
        # The guide says CBC, but working clients use ECB. The wrong one decrypts
        # to unprintable bytes, which the password rules refuse; the caller still
        # has to confirm the result by logging in.
        for cipher_mode in hikvision_activation.CIPHER_MODES:
            challenge = self._challenge(key)
            if challenge is None:
                return False
            body = (
                f"{_XML_DECLARATION}<ActivateInfo><password>"
                f"{key.encrypt_password(challenge, password, cipher_mode)}"
                "</password></ActivateInfo>"
            )
            if self._send("PUT", _ACTIVATE_PATH, body) is not None:
                return True
        return False

    def _challenge(self, key: hikvision_activation.ActivationKey) -> str | None:
        body = f"{_XML_DECLARATION}<PublicKey><key>{key.public_key}</key></PublicKey>"
        try:
            resp = self._request(
                "POST", _CHALLENGE_PATH, data=body, headers=_XML_HEADERS
            )
        except Exception as err:  # noqa: BLE001
            LOGGER.debug("Hikvision challenge failed on %s: %s", self.host, err)
            return None
        encrypted = _read_tag(resp.text, "key")
        if resp.status_code != HTTPStatus.OK or not encrypted:
            return None
        return key.decrypt_challenge(encrypted)
