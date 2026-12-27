"""Tests for keeping the Wi-Fi steady while cameras record."""

from __future__ import annotations

import ctypes
import sys
from typing import Any

import pytest

from tns.helpers import wifi
from tns.helpers.wifi import SteadyWifi


class _Windows:
    """The Wi-Fi interface of Windows, with any number of cards."""

    def __init__(self, *states: int, open_error: int = 0, set_error: int = 0) -> None:
        self.states = list(states)
        self.open_error = open_error
        self.set_error = set_error
        self.options: list[tuple[int, int, int]] = []
        self.closed = 0

    def WlanOpenHandle(self, _version, _reserved, _negotiated, handle) -> int:  # noqa: N802
        handle._obj.value = 7
        return self.open_error

    def WlanEnumInterfaces(self, _handle, _reserved, found) -> int:  # noqa: N802
        cards = len(self.states)

        class Cards(ctypes.Structure):
            _fields_ = (
                ("count", ctypes.c_ulong),
                ("index", ctypes.c_ulong),
                ("interfaces", wifi._InterfaceInfo * max(cards, 1)),
            )

        self._cards = Cards(cards, 0)
        for number, state in enumerate(self.states):
            self._cards.interfaces[number].guid[0] = number
            self._cards.interfaces[number].state = state
        found._obj.contents = ctypes.cast(
            ctypes.pointer(self._cards), ctypes.POINTER(wifi._InterfaceList)
        ).contents
        return 0

    def WlanFreeMemory(self, _memory: Any) -> None:  # noqa: N802
        pass

    def WlanSetInterface(self, _handle, guid, option, _size, value, _reserved) -> int:  # noqa: N802
        self.options.append((guid[0], option, value._obj.value))
        return self.set_error

    def WlanCloseHandle(self, _handle, _reserved) -> int:  # noqa: N802
        self.closed += 1
        return 0


@pytest.fixture(name="use")
def use_fixture(monkeypatch: pytest.MonkeyPatch):
    """Return a function that installs a pretended Windows."""

    def use(windows: _Windows) -> _Windows:
        monkeypatch.setattr(wifi.sys, "platform", "win32")
        monkeypatch.setattr(
            wifi.ctypes, "WinDLL", lambda _name: windows, raising=False
        )
        return windows

    return use


def test_only_connected_cards_and_only_once(use) -> None:
    """A card that is connected later gets it too."""
    windows = use(_Windows(1, 4))
    steady = SteadyWifi()
    steady.hold(True)
    assert windows.options == [(0, 3, 1), (0, 2, 0)]
    steady.hold(True)
    assert len(windows.options) == 2
    windows.states[1] = 1
    steady.hold(True)
    assert windows.options[2:] == [(1, 3, 1), (1, 2, 0)]
    assert steady.held

    steady.hold(False)
    assert (steady.held, windows.closed) == (False, 1)
    steady.hold(True)
    assert len(windows.options) == 8


@pytest.mark.parametrize(
    ("windows", "attempts"),
    [
        # No Wi-Fi card, one without a connection, and one that refuses
        (_Windows(), 0),
        (_Windows(4), 0),
        (_Windows(1, set_error=5), 4),
        # Without a Wi-Fi card its service does not run at all
        (_Windows(1, open_error=1062), 0),
    ],
)
def test_nothing_to_hold_is_no_problem(use, windows: _Windows, attempts: int) -> None:
    """TNS works the same with a cable."""
    use(windows)
    steady = SteadyWifi()
    steady.hold(True)
    steady.hold(True)
    assert not steady.held
    assert len(windows.options) == attempts
    steady.hold(False)


def test_linux_is_left_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    """There is no such mode."""
    monkeypatch.setattr(wifi.sys, "platform", "linux")
    steady = SteadyWifi()
    steady.hold(True)
    assert not steady.held


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_real_windows_accepts_it() -> None:
    """With or without a Wi-Fi card, nothing fails."""
    steady = SteadyWifi()
    steady.hold(True)
    steady.hold(False)
    assert not steady.held
