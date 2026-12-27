"""ONVIF device administration for a camera that TNS may not have loaded.

``components/onvif`` manages cameras that are already running in TNS. These calls
take an address and a login instead, so they also work before a camera is added.
"""

from __future__ import annotations

import datetime
import logging
import re
from dataclasses import dataclass
from importlib import resources
from typing import TYPE_CHECKING, Any

import tzlocal

from tns.helpers import onvif_discovery as onvif
from tns.helpers.camera_control import usable_ipv4

if TYPE_CHECKING:
    from tns.helpers.camera_control import NetworkSettings

LOGGER = logging.getLogger(__name__)

_TIMEOUT_SECONDS = 6.0
_ADMIN_LEVEL = "Administrator"
_SYSTEM_ZONEINFO = "/usr/share/zoneinfo"
_UNNAMED_ZONE_RE = re.compile(r"<[^>]*>")


@dataclass(slots=True)
class ClockState:
    """What a camera reports about its clock."""

    mode: str
    offset_seconds: float | None
    timezone: str | None
    daylight_savings: bool


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _host_entry(address: str) -> dict[str, str]:
    if ipv4 := usable_ipv4(address):
        return {"Type": "IPv4", "IPv4Address": ipv4}
    return {"Type": "DNS", "DNSname": address}


def local_posix_timezone() -> str | None:
    """Return this computer's time zone in the POSIX form ONVIF uses."""
    name = tzlocal.get_localzone_name()
    if not name:
        return None
    raw = b""
    try:
        raw = (resources.files("tzdata") / "zoneinfo" / name).read_bytes()
    except (ModuleNotFoundError, OSError):
        try:
            with open(f"{_SYSTEM_ZONEINFO}/{name}", "rb") as zone_file:
                raw = zone_file.read()
        except OSError:
            return None
    # A TZif file ends with the POSIX rule on a line of its own.
    footer = raw.rstrip(b"\n").rsplit(b"\n", 1)[-1].decode("ascii", errors="ignore")
    # Many cameras cannot read the <+0530> style of unnamed zones.
    return _UNNAMED_ZONE_RE.sub("UTC", footer) or None


class OnvifAdmin:
    """Device-management calls over one ONVIF login."""

    def __init__(self, client: Any, port: int) -> None:
        self._device = client.devicemgmt()
        self.port = port

    @classmethod
    def connect(
        cls,
        host: str,
        port: int | str | None,
        username: str,
        password: str,
        use_https: bool = False,
    ) -> OnvifAdmin:
        """Open a connection and confirm the login.

        Raises:
            OnvifAuthError: The camera refused the login.
            OnvifDiscoveryError: ONVIF is not available on the camera or in TNS.
        """
        if onvif.ONVIFClient is None:
            raise onvif.OnvifDiscoveryError("ONVIF support is not installed")
        resolved = onvif.resolve_onvif_port(host, port, use_https=use_https)
        for http_digest in (False, True):
            try:
                client = onvif.ONVIFClient(
                    host,
                    resolved,
                    username or None,
                    password or None,
                    http_digest=http_digest,
                    timeout=_TIMEOUT_SECONDS,
                    cache=onvif._get_mem_cache_mode(),
                    use_https=use_https,
                    verify_ssl=False,
                )
                admin = cls(client, resolved)
                admin.users()
            except Exception as err:  # pylint: disable=broad-except
                if not onvif._is_auth_error(err):
                    raise onvif.OnvifConnectionError(
                        f"ONVIF is not answering on {host}:{resolved}"
                    ) from err
                if http_digest or not username:
                    raise onvif.OnvifAuthError("The camera refused the login") from err
            else:
                return admin
        raise onvif.OnvifAuthError("The camera refused the login")

    def users(self) -> dict[str, str]:
        """Return ``{username: level}``."""
        return {
            str(user.Username): str(getattr(user, "UserLevel", None) or _ADMIN_LEVEL)
            for user in _as_list(self._device.GetUsers())
            if getattr(user, "Username", None)
        }

    def set_password(self, username: str, password: str) -> None:
        """Change the password of an existing account, keeping its level."""
        level = self.users().get(username, _ADMIN_LEVEL)
        self._device.SetUser(
            User=[{"Username": username, "Password": password, "UserLevel": level}]
        )

    def create_admin(self, username: str, password: str) -> None:
        """Create the first account on a camera that has none."""
        self._device.CreateUsers(
            User=[
                {
                    "Username": username,
                    "Password": password,
                    "UserLevel": _ADMIN_LEVEL,
                }
            ]
        )

    def set_network(self, settings: NetworkSettings) -> None:
        """Give the camera a static address, rebooting when it asks for it."""
        interfaces = _as_list(self._device.GetNetworkInterfaces())
        if not interfaces:
            raise onvif.OnvifDiscoveryError("The camera lists no network interface")
        interface = next(
            (item for item in interfaces if getattr(item, "Enabled", True)),
            interfaces[0],
        )
        # Gateway and DNS first: the address change can end the connection.
        self._device.SetNetworkDefaultGateway(IPv4Address=[settings.gateway])
        if settings.dns:
            self._device.SetDNS(
                FromDHCP=False,
                DNSManual=[{"Type": "IPv4", "IPv4Address": settings.dns}],
            )
        reboot_needed = self._device.SetNetworkInterfaces(
            InterfaceToken=interface.token,
            NetworkInterface={
                "Enabled": True,
                "IPv4": {
                    "Enabled": True,
                    "Manual": [
                        {"Address": settings.ip, "PrefixLength": settings.prefix}
                    ],
                    "DHCP": False,
                },
            },
        )
        if reboot_needed:
            self._device.SystemReboot()

    def clock(self) -> ClockState:
        """Read the clock and how far it is from this computer's."""
        state = self._device.GetSystemDateAndTime()
        utc = getattr(state, "UTCDateTime", None)
        offset = None
        if utc is not None:
            try:
                camera_time = datetime.datetime(
                    utc.Date.Year,
                    utc.Date.Month,
                    utc.Date.Day,
                    utc.Time.Hour,
                    utc.Time.Minute,
                    min(int(utc.Time.Second), 59),
                    tzinfo=datetime.timezone.utc,
                )
                now = datetime.datetime.now(tz=datetime.timezone.utc)
                offset = (camera_time - now).total_seconds()
            except (AttributeError, TypeError, ValueError):
                offset = None
        return ClockState(
            mode=str(getattr(state, "DateTimeType", "") or ""),
            offset_seconds=offset,
            timezone=getattr(getattr(state, "TimeZone", None), "TZ", None),
            daylight_savings=bool(getattr(state, "DaylightSavings", False)),
        )

    def set_clock(self, ntp_server: str | None, timezone: str | None) -> None:
        """Follow an NTP server, or take this computer's time when it is None."""
        before = self.clock()
        zone = timezone or before.timezone
        common = {
            # A POSIX zone with a comma carries daylight-saving rules.
            "DaylightSavings": (
                "," in timezone if timezone else before.daylight_savings
            ),
            "TimeZone": {"TZ": zone} if zone else None,
        }
        if ntp_server:
            self._device.SetNTP(FromDHCP=False, NTPManual=[_host_entry(ntp_server)])
            self._device.SetSystemDateAndTime(DateTimeType="NTP", **common)
            return
        now = datetime.datetime.now(tz=datetime.timezone.utc)
        self._device.SetSystemDateAndTime(
            DateTimeType="Manual",
            UTCDateTime={
                "Time": {"Hour": now.hour, "Minute": now.minute, "Second": now.second},
                "Date": {"Year": now.year, "Month": now.month, "Day": now.day},
            },
            **common,
        )
