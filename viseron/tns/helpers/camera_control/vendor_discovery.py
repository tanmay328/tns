"""Vendor LAN searches that also find cameras which are not set up yet.

New cameras often have ONVIF off and a factory address outside the site's
network, so WS-Discovery misses them. Hikvision (SADP) and Dahua (DHIP) cameras
answer their vendor's multicast search anyway, and say whether a password was
set. Searches only listen and ask; they never change a device.
"""

from __future__ import annotations

import json
import logging
import re
import selectors
import socket
import struct
import time
import uuid
from contextlib import suppress
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any, Literal

from tns.helpers.camera_control.base import usable_ipv4

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

LOGGER = logging.getLogger(__name__)

#: Brands whose own search below finds their cameras.
VENDOR_SEARCH_BRANDS = frozenset({"hikvision", "dahua"})

SetupState = Literal["new", "ready", "unknown"]

_MAX_DATAGRAM = 16384
_MULTICAST_TTL = 2

_SADP_GROUP = "239.255.255.250"
_SADP_PORT = 37020

_DHIP_GROUP = "239.255.255.251"
_DHIP_PORT = 37810
_DHIP_HEADER = struct.Struct("<I4sQIIII")
_DHIP_HEADER_SIZE = 32
_DHIP_HEADER_WORD = 0x20
# Low two bits of "Init": 1 = waiting for a first password, 2 = has one.
_DHIP_INIT_MASK = 0x3
_DHIP_INIT_STATES: dict[int, SetupState] = {1: "new", 2: "ready"}


@dataclass(slots=True)
class FoundDevice:
    """One device that answered a vendor search."""

    brand: str
    host: str
    mac: str
    state: SetupState
    model: str = ""
    serial: str = ""
    firmware: str = ""
    netmask: str = ""
    gateway: str = ""
    dhcp: bool = False
    http_port: int = 80

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable view."""
        return asdict(self)


def _port(value: Any) -> int:
    try:
        port = int(value)
    except (TypeError, ValueError):
        return 80
    return port if 0 < port <= 65535 else 80  # noqa: PLR2004


def _mac(value: Any) -> str:
    digits = re.sub(r"[^0-9a-f]", "", str(value or "").lower())
    if len(digits) != 12:  # noqa: PLR2004
        return ""
    return ":".join(digits[i : i + 2] for i in range(0, 12, 2))


def build_sadp_probe() -> bytes:
    """Build the Hikvision search message."""
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        f"<Probe><Uuid>{str(uuid.uuid4()).upper()}</Uuid>"
        "<Types>inquiry</Types></Probe>"
    ).encode()


def parse_sadp_reply(data: bytes) -> FoundDevice | None:
    """Read a Hikvision answer; anything else on the port returns None."""
    xml = data.decode("utf-8", errors="replace")
    if "<ProbeMatch" not in xml:
        return None

    def tag(name: str) -> str:
        # Firmware versions disagree on case (IPv4Address / Ipv4Address).
        match = re.search(rf"<{name}>([^<]*)</{name}>", xml, re.IGNORECASE)
        return match.group(1).strip() if match else ""

    host = usable_ipv4(tag("IPv4Address"))
    if host is None:
        return None
    activated = tag("Activated").lower()
    state: SetupState = "unknown"
    if activated:
        state = "new" if activated == "false" else "ready"
    model = tag("DeviceDescription")
    return FoundDevice(
        brand="hikvision",
        host=host,
        mac=_mac(tag("MAC")),
        state=state,
        model=model,
        serial=tag("DeviceSN").removeprefix(model),
        firmware=tag("SoftwareVersion"),
        netmask=usable_ipv4(tag("IPv4SubnetMask")) or "",
        gateway=usable_ipv4(tag("IPv4Gateway")) or "",
        dhcp=tag("DHCP").lower() == "true",
        http_port=_port(tag("HttpPort")),
    )


def build_dhip_probe() -> bytes:
    """Build the Dahua search message."""
    body = json.dumps(
        {"method": "DHDiscover.search", "params": {"mac": "", "uni": 1}}
    ).encode()
    size = len(body)
    return _DHIP_HEADER.pack(_DHIP_HEADER_WORD, b"DHIP", 0, size, 0, size, 0) + body


def parse_dhip_reply(data: bytes) -> FoundDevice | None:
    """Read a Dahua answer; anything else on the port returns None."""
    if data[4:8] != b"DHIP":
        return None
    try:
        reply = json.loads(
            data[_DHIP_HEADER_SIZE:].decode("utf-8", errors="replace").strip("\0\n ")
        )
        info = reply["params"]["deviceInfo"]
        address = info.get("IPv4Address") or {}
        host = usable_ipv4(address.get("IPAddress"))
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    if host is None:
        return None
    init = info.get("Init")
    state = (
        _DHIP_INIT_STATES.get(init & _DHIP_INIT_MASK, "unknown")
        if isinstance(init, int)
        else "unknown"
    )
    return FoundDevice(
        brand="dahua",
        host=host,
        mac=_mac(reply.get("mac") or info.get("mac")),
        state=state,
        model=str(info.get("DeviceType") or ""),
        serial=str(info.get("SerialNo") or ""),
        firmware=str(info.get("Version") or ""),
        netmask=usable_ipv4(address.get("SubnetMask")) or "",
        gateway=usable_ipv4(address.get("DefaultGateway")) or "",
        dhcp=bool(address.get("DhcpEnable")),
        http_port=_port(info.get("HttpPort")),
    )


@dataclass(frozen=True, slots=True)
class _Search:
    name: str
    group: str
    port: int
    probe: Callable[[], bytes]
    parse: Callable[[bytes], FoundDevice | None]
    # Hikvision answers to the whole group, so the group's port must be open.
    replies_to_group: bool


_SEARCHES: tuple[_Search, ...] = (
    _Search("SADP", _SADP_GROUP, _SADP_PORT, build_sadp_probe, parse_sadp_reply, True),
    _Search("DHIP", _DHIP_GROUP, _DHIP_PORT, build_dhip_probe, parse_dhip_reply, False),
)


def _open_socket(search: _Search, interface: str) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, _MULTICAST_TTL)
        local = socket.inet_aton(interface or "0.0.0.0")  # noqa: S104
        if search.replies_to_group:
            sock.bind(("", search.port))
            sock.setsockopt(
                socket.IPPROTO_IP,
                socket.IP_ADD_MEMBERSHIP,
                socket.inet_aton(search.group) + local,
            )
        else:
            sock.bind((interface, 0))
        if interface:
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, local)
        sock.setblocking(False)
        sock.sendto(search.probe(), (search.group, search.port))
    except OSError:
        sock.close()
        raise
    return sock


def search_vendor_devices(
    interfaces: Iterable[str], listen_seconds: float = 3.0
) -> list[FoundDevice]:
    """Ask every vendor search on every network adapter and collect answers."""
    selector = selectors.DefaultSelector()
    sockets: list[socket.socket] = []
    found: dict[tuple[str, str], FoundDevice] = {}
    try:
        for interface in interfaces:
            for search in _SEARCHES:
                try:
                    sock = _open_socket(search, interface)
                except OSError as err:
                    LOGGER.debug(
                        "%s search unavailable on %s: %s", search.name, interface, err
                    )
                    continue
                sockets.append(sock)
                selector.register(sock, selectors.EVENT_READ, search)
        deadline = time.monotonic() + listen_seconds
        while sockets and (remaining := deadline - time.monotonic()) > 0:
            for key, _ in selector.select(timeout=remaining):
                try:
                    data = key.fileobj.recv(_MAX_DATAGRAM)  # type: ignore[union-attr]
                except OSError:
                    continue
                device = key.data.parse(data)
                if device is not None:
                    found[(device.mac or device.serial, device.host)] = device
    finally:
        selector.close()
        for sock in sockets:
            with suppress(OSError):
                sock.close()
    return list(found.values())
