"""Tests for judging the network of this PC."""

from __future__ import annotations

import pytest

from tns.helpers import network_path
from tns.helpers.network_path import (
    Path,
    PathState,
    Route,
    judge_answers,
    look_at_path,
    read_ping,
)

GOOD = 0.003


def _every(seconds: float, stall: float) -> list[float | None]:
    """Return 30 s of answers with a stall that begins every so many seconds."""
    answers: list[float | None] = []
    for index in range(300):
        into = index * 0.1 % seconds
        answers.append(GOOD + max(stall - into, 0) if index >= 10 else GOOD)
    return answers


@pytest.mark.parametrize(
    ("answers", "state"),
    [
        ([], PathState.UNKNOWN),
        ([GOOD] * 20, PathState.UNKNOWN),
        # The router does not answer such questions
        ([None] * 300, PathState.UNKNOWN),
        ([GOOD] * 300, PathState.FINE),
        # Measured on 26 December: 1 s, again every 5.6 s
        (_every(5.6, 1.0), PathState.INTERRUPTED),
        (_every(15.0, 1.0), PathState.FINE),
        # A weak Wi-Fi at home while Windows searched for devices
        (_every(5.7, 0.2), PathState.FINE),
        # Some routers leave out one answer now and then
        (([GOOD] * 50 + [None]) * 6, PathState.FINE),
        ([0.3, 0.2] * 150, PathState.SLOW),
        ([GOOD, GOOD, None] * 100, PathState.SLOW),
    ],
)
def test_judge_answers(answers: list[float | None], state: PathState) -> None:
    """Only stalls that come again and again are an interrupted connection."""
    assert judge_answers(answers) is state


@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_look_at_path(monkeypatch: pytest.MonkeyPatch, platform: str) -> None:
    """The first station is asked, not the camera."""
    name = "windows" if platform == "win32" else "linux"
    asked = []

    def ask(address: str, seconds: float) -> list[float | None]:
        asked.append((address, seconds))
        return _every(5.6, 1.0)

    monkeypatch.setattr(network_path.sys, "platform", platform)
    monkeypatch.setattr(
        network_path, f"_{name}_route", lambda _address: Route("192.0.2.1", True)
    )
    monkeypatch.setattr(network_path, f"_ask_{name}", ask)
    assert look_at_path("198.51.100.7") == Path(PathState.INTERRUPTED, True)
    assert asked == [("192.0.2.1", network_path.WATCH_SECONDS)]


def test_nobody_can_tell(monkeypatch: pytest.MonkeyPatch) -> None:
    """A camera on this PC, an unknown name, and a system that refuses."""

    def refuse(_address: str) -> Route:
        raise OSError("refused")

    monkeypatch.setattr(network_path, "_windows_route", refuse)
    monkeypatch.setattr(network_path, "_linux_route", refuse)
    for host in ("127.0.0.5", "no-such-camera.invalid", "198.51.100.7"):
        assert look_at_path(host, 0.1) is None


def test_read_ping() -> None:
    """Questions without an answer are missing in the output."""
    output = (
        "PING 192.0.2.1 (192.0.2.1) 56(84) bytes of data.\n"
        "64 bytes from 192.0.2.1: icmp_seq=1 ttl=64 time=1.50 ms\n"
        "64 bytes from 192.0.2.1: icmp_seq=3 ttl=64 time=1020 ms\n"
    )
    assert read_ping(output, 4) == [0.0015, None, 1.02, None]
