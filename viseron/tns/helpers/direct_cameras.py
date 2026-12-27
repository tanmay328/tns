"""Helpers for cameras TNS talks to directly, without a recorder in between."""

from __future__ import annotations

import ipaddress
import logging
import os
import re
import socket
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from typing import TYPE_CHECKING, Any

import psutil

from tns.helpers.camera_control import resolve_adapter
from tns.helpers.go2rtc_streams import build_stream_url
from tns.helpers.onvif_discovery import (
    DEFAULT_ONVIF_PORTS,
    DEFAULT_RTSP_PORT,
    _check_tcp_port_open,
    _PATH_CHANNEL_RES,
    normalize_mac,
)
from tns.helpers.platform import find_ffmpeg_binary
from tns.helpers.rtsp_throttle import acquire_host_slot

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

LOGGER = logging.getLogger(__name__)

_LINUX_ARP_PATH = "/proc/net/arp"
_ARP_TIMEOUT_SECONDS = 3
_MAC_TOKEN_RE = re.compile(r"\b[0-9a-fA-F]{2}(?:[:-][0-9a-fA-F]{2}){5}\b")
_IDENTIFIER_CHANNEL_RE = re.compile(r"_ch(\d+)$")
_PREVIEW_WIDTH = 480
_PREVIEW_TIMEOUT_SECONDS = 10
_REACHABILITY_WORKERS = 32
_REACHABILITY_RETRY_TIMEOUT = 2.0
_ADAPTER_TIMEOUT_SECONDS = 5.0


def lookup_neighbor_mac(host: str) -> str | None:
    """Return the MAC of a LAN neighbour from the OS ARP cache (best effort)."""
    try:
        address = str(ipaddress.IPv4Address(host.strip()))
    except ValueError:
        return None
    try:
        if sys.platform == "win32":
            completed = subprocess.run(  # noqa: S603
                ["arp", "-a", address],  # noqa: S607
                capture_output=True,
                text=True,
                errors="replace",
                timeout=_ARP_TIMEOUT_SECONDS,
                check=False,
            )
            lines = completed.stdout.splitlines()
        elif os.path.exists(_LINUX_ARP_PATH):
            with open(_LINUX_ARP_PATH, encoding="utf-8") as arp_file:
                lines = arp_file.read().splitlines()
        else:
            return None
    except (OSError, subprocess.SubprocessError) as err:
        LOGGER.debug("ARP lookup for %s failed: %s", address, err)
        return None
    for line in lines:
        columns = line.split()
        if columns and columns[0] == address:
            if match := _MAC_TOKEN_RE.search(line):
                return normalize_mac(match.group(0))
    return None


def is_on_local_subnet(host: str) -> bool:
    """Return True when ``host`` is inside a subnet of one of this PC's adapters."""
    try:
        address = ipaddress.IPv4Address(host)
    except ValueError:
        return False
    for addresses in psutil.net_if_addrs().values():
        for item in addresses:
            if item.family != socket.AF_INET or not item.netmask:
                continue
            try:
                network = ipaddress.IPv4Network(
                    f"{item.address}/{item.netmask}", strict=False
                )
            except ValueError:
                continue
            if not network.is_loopback and address in network:
                return True
    return False


def find_reachable_hosts(hosts: Iterable[str]) -> set[str]:
    """Return the hosts that accept a connection on a camera port.

    Hosts that miss the quick check get a second, longer one: on Wi-Fi or a busy
    PC a healthy camera can take over a second to accept a connection.
    """
    wanted = set(hosts)
    found = _hosts_answering(wanted, _check_tcp_port_open)
    return found | _hosts_answering(
        wanted - found,
        partial(_check_tcp_port_open, timeout=_REACHABILITY_RETRY_TIMEOUT),
    )


def _hosts_answering(
    hosts: set[str],
    check: Callable[[tuple[str, int]], tuple[str, int] | None],
) -> set[str]:
    """Return the hosts for which ``check`` succeeds on any camera port."""
    targets = [
        (host, port)
        for host in sorted(hosts)
        for port in (DEFAULT_RTSP_PORT, *DEFAULT_ONVIF_PORTS)
    ]
    if not targets:
        return set()
    with ThreadPoolExecutor(
        max_workers=min(len(targets), _REACHABILITY_WORKERS)
    ) as executor:
        return {res[0] for res in executor.map(check, targets) if res}


def recorder_channel_number(identifier: str, path: str) -> int | None:
    """Work out which recorder channel a configured camera points at."""
    for pattern in _PATH_CHANNEL_RES:
        if match := pattern.search(path):
            return int(match.group(1))
    match = _IDENTIFIER_CHANNEL_RE.search(identifier)
    return int(match.group(1)) if match else None


def locate_channel_cameras(
    host: str,
    cameras: Mapping[str, Mapping[str, Any]],
    *,
    username: str = "",
    password: str = "",
    http_port: int = 80,
) -> dict[str, Any]:
    """Ask a recorder which camera is behind each configured channel.

    ``cameras`` are the TNS cameras streaming from ``host``. Every one of them is
    returned, with a ``source_ip`` only when the recorder reports it, so the
    operator can pair the rest by hand.
    """
    adapter = resolve_adapter(
        host=host,
        username=username,
        password=password,
        http_port=http_port,
        timeout=_ADAPTER_TIMEOUT_SECONDS,
    )
    sources = adapter.list_channel_sources() if adapter is not None else {}
    reachable = find_reachable_hosts(source.ip for source in sources.values())

    channels = []
    for identifier, camera in cameras.items():
        number = recorder_channel_number(identifier, str(camera.get("path") or ""))
        source = sources.get(number) if number is not None else None
        channels.append(
            {
                "identifier": identifier,
                "name": str(camera.get("name") or identifier),
                "channel": number,
                "source_ip": source.ip if source else None,
                "model": source.model if source else None,
                "serial": source.serial if source else None,
                "reachable": bool(source and source.ip in reachable),
                "on_local_subnet": bool(source and is_on_local_subnet(source.ip)),
            }
        )
    channels.sort(key=lambda item: (item["channel"] or sys.maxsize, item["identifier"]))
    return {
        "host": host,
        "supported": bool(sources),
        "adapter": adapter.adapter_id if adapter is not None else None,
        "channels": channels,
    }


def grab_preview_jpeg(
    host: str,
    port: int,
    path: str,
    username: str = "",
    password: str = "",
) -> bytes | None:
    """Grab one small JPEG from a camera stream; nothing is written to disk."""
    cmd = [
        find_ffmpeg_binary() or "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-rtsp_transport",
        "tcp",
        "-i",
        build_stream_url("rtsp", host, port, path, username, password),
        "-frames:v",
        "1",
        "-vf",
        f"scale='min({_PREVIEW_WIDTH},iw)':-2",
        "-strict",
        "-1",
        "-f",
        "image2pipe",
        "-vcodec",
        "mjpeg",
        "-",
    ]
    try:
        with acquire_host_slot(host):
            completed = subprocess.run(  # noqa: S603
                cmd,
                check=False,
                capture_output=True,
                timeout=_PREVIEW_TIMEOUT_SECONDS,
            )
    except subprocess.TimeoutExpired:
        LOGGER.debug("Preview from %s timed out", host)
        return None
    except OSError as err:
        LOGGER.debug("Preview from %s failed: %s", host, err)
        return None
    if completed.returncode != 0 or not completed.stdout:
        return None
    return completed.stdout
