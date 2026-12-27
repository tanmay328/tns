"""Find out if the network of this PC is to blame when cameras lose video.

The first station on the way to the cameras, normally the router, is asked ten times a
second. If it always answers quickly, the network of this PC is fine.
"""

from __future__ import annotations

import ctypes
import logging
import os
import re
import socket
import statistics
import struct
import subprocess as sp
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from enum import Enum
from typing import TYPE_CHECKING, Final, NamedTuple

if TYPE_CHECKING:
    from collections.abc import Sequence

LOGGER = logging.getLogger(__name__)

WATCH_SECONDS: Final = 30.0
_PAUSE_SECONDS: Final = 0.1
_ANSWER_SECONDS: Final = 2.0
# Longer than a Wi-Fi card normally needs, also when it is busy
_LATE_SECONDS: Final = 0.25
_SLOW_SECONDS: Final = 0.15
_MIN_ANSWERS: Final = 50
# Some routers leave out answers, or do not answer at all
_MIN_ANSWERED_SHARE: Final = 0.5
_MAX_LOST_SHARE: Final = 0.2
# One question can get lost anywhere. A stall holds up everything for a moment.
_STALL_QUESTIONS: Final = 2
_INTERRUPTED_STALLS: Final = 3
_WIFI_INTERFACE: Final = 71
_LINUX_ANSWER_RE = re.compile(r"icmp_seq=(\d+) .*time=([\d.]+) ms")


class PathState(str, Enum):
    """What the answers of the first station say about the network of this PC."""

    UNKNOWN = "unknown"
    FINE = "fine"
    SLOW = "slow"
    # Everything stops for a moment, again and again
    INTERRUPTED = "interrupted"


class Route(NamedTuple):
    """The first station on the way to a camera."""

    address: str
    is_wifi: bool


class Path(NamedTuple):
    """The network of this PC on the way to the cameras."""

    state: PathState
    is_wifi: bool


def judge_answers(answers: Sequence[float | None]) -> PathState:
    """Judge answers to questions that were asked at even intervals.

    They are in seconds, and None if there was no answer.
    """
    answered = [seconds for seconds in answers if seconds is not None]
    if len(answers) < _MIN_ANSWERS or (
        len(answered) < len(answers) * _MIN_ANSWERED_SHARE
    ):
        return PathState.UNKNOWN
    stalls = run = 0
    for seconds in answers:
        run = run + 1 if seconds is None or seconds > _LATE_SECONDS else 0
        stalls += run == _STALL_QUESTIONS
    if (
        statistics.median(answered) > _SLOW_SECONDS
        or len(answered) < len(answers) * (1 - _MAX_LOST_SHARE)
    ):
        return PathState.SLOW
    if stalls >= _INTERRUPTED_STALLS:
        return PathState.INTERRUPTED
    return PathState.FINE


def look_at_path(host: str, seconds: float = WATCH_SECONDS) -> Path | None:
    """Watch the way to a camera for a while, None if nobody can tell."""
    try:
        address = socket.gethostbyname(host)
        if address.startswith("127."):
            return None
        if sys.platform == "win32":
            route = _windows_route(address)
            answers = _ask_windows(route.address, seconds)
        elif sys.platform == "linux":
            route = _linux_route(address)
            answers = _ask_linux(route.address, seconds)
        else:
            return None
    except (OSError, AttributeError, ValueError, sp.SubprocessError) as error:
        LOGGER.debug("Could not look at the way to %s: %s", host, error)
        return None
    state = judge_answers(answers)
    LOGGER.debug("The way to %s over %s is %s", host, route.address, state.value)
    return Path(state, route.is_wifi)


class _ForwardRow(ctypes.Structure):
    """The beginning of MIB_IPFORWARDROW of Windows."""

    _fields_ = (
        ("destination", ctypes.c_ulong),
        ("mask", ctypes.c_ulong),
        ("policy", ctypes.c_ulong),
        ("next_hop", ctypes.c_ulong),
        ("interface", ctypes.c_ulong),
        ("rest", ctypes.c_ulong * 9),
    )


def _windows_route(address: str) -> Route:
    iphlpapi = ctypes.WinDLL("iphlpapi")  # type: ignore[attr-defined]

    def best(destination: str) -> tuple[str, int]:
        row = _ForwardRow()
        error = iphlpapi.GetBestRoute(_to_number(destination), 0, ctypes.byref(row))
        if error:
            raise OSError(f"No route to {destination}: error {error}")
        return socket.inet_ntoa(struct.pack("<L", row.next_hop)), row.interface

    station, interface = best(address)
    if station in _own_addresses() or station == "0.0.0.0":  # noqa: S104
        # The camera is in the same network, so the router is only next to the way
        try:
            router, router_interface = best(_ELSEWHERE)
        except OSError:
            router, router_interface = address, interface
        station = router if router_interface == interface else address
    luid = ctypes.c_ulonglong()
    iphlpapi.ConvertInterfaceIndexToLuid(interface, ctypes.byref(luid))
    return Route(station, luid.value >> 48 == _WIFI_INTERFACE)


# Reserved for documentation, so it always takes the way out of the own network
_ELSEWHERE: Final = "192.0.2.1"


def _own_addresses() -> set[str]:
    return set(socket.gethostbyname_ex(socket.gethostname())[2])


def _to_number(address: str) -> int:
    return struct.unpack("<L", socket.inet_aton(address))[0]


def _ask_windows(address: str, seconds: float) -> list[float | None]:
    """Ask without waiting for the answers, because a stall holds up several."""
    iphlpapi = ctypes.WinDLL("iphlpapi")  # type: ignore[attr-defined]
    iphlpapi.IcmpCreateFile.restype = ctypes.c_void_p
    iphlpapi.IcmpSendEcho.argtypes = [
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.c_char_p,
        ctypes.c_ushort,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.c_ulong,
    ]
    number, data = _to_number(address), b"TNS"

    def ask() -> float | None:
        handle = ctypes.c_void_p(iphlpapi.IcmpCreateFile())
        reply = ctypes.create_string_buffer(256)
        started = time.perf_counter()
        try:
            answers = iphlpapi.IcmpSendEcho(
                handle,
                number,
                data,
                len(data),
                None,
                reply,
                len(reply),
                int(_ANSWER_SECONDS * 1000),
            )
            return time.perf_counter() - started if answers else None
        finally:
            iphlpapi.IcmpCloseHandle(handle)

    workers = int(_ANSWER_SECONDS / _PAUSE_SECONDS) + 1
    with ThreadPoolExecutor(workers, thread_name_prefix="tns_network_path") as pool:
        questions = []
        for _ in range(int(seconds / _PAUSE_SECONDS)):
            questions.append(pool.submit(ask))
            time.sleep(_PAUSE_SECONDS)
        return [question.result() for question in questions]


def _linux_route(address: str) -> Route:
    result = sp.run(
        ["ip", "-4", "route", "get", address],
        capture_output=True,
        text=True,
        check=True,
        timeout=_ANSWER_SECONDS,
    )
    words = result.stdout.split()
    device = words[words.index("dev") + 1]
    station = address
    if "via" in words:
        station = words[words.index("via") + 1]
    else:
        with open("/proc/net/route", encoding="utf-8") as table:
            for line in table.read().splitlines()[1:]:
                name, destination, router = line.split()[:3]
                if name == device and int(destination, 16) == 0:
                    station = socket.inet_ntoa(struct.pack("<L", int(router, 16)))
    return Route(station, os.path.isdir(f"/sys/class/net/{device}/wireless"))


def _ask_linux(address: str, seconds: float) -> list[float | None]:
    # Without special rights, five questions a second are allowed
    pause = 2 * _PAUSE_SECONDS
    result = sp.run(
        ["ping", "-n", "-i", str(pause), "-w", str(int(seconds)), address],
        capture_output=True,
        text=True,
        check=False,
        timeout=seconds + _ANSWER_SECONDS,
    )
    return read_ping(result.stdout, int(seconds / pause))


def read_ping(output: str, asked: int) -> list[float | None]:
    """Return the answers in the output of ``ping`` on Linux."""
    found = {
        int(number): float(milliseconds) / 1000
        for number, milliseconds in _LINUX_ANSWER_RE.findall(output)
    }
    return [found.get(number) for number in range(1, asked + 1)]
