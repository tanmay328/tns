"""Keep the Wi-Fi of this PC on its channel while cameras record.

A Wi-Fi card leaves its channel whenever Windows looks for networks, or for devices
such as wireless displays and printers. Nothing gets through then, all cameras stall.
Windows has a mode for programs that receive video, in which it holds back. It ends by
itself when the program ends.
"""

from __future__ import annotations

import ctypes
import logging
import sys
from typing import Any, Final

LOGGER = logging.getLogger(__name__)

_CLIENT_VERSION: Final = 2
_CONNECTED: Final = 1
# wlan_intf_opcode_background_scan_enabled and wlan_intf_opcode_media_streaming_mode
_BACKGROUND_SCAN: Final = 2
_MEDIA_STREAMING: Final = 3


class _InterfaceInfo(ctypes.Structure):
    """WLAN_INTERFACE_INFO of Windows."""

    _fields_ = (
        ("guid", ctypes.c_ubyte * 16),
        ("description", ctypes.c_wchar * 256),
        ("state", ctypes.c_uint),
    )


class _InterfaceList(ctypes.Structure):
    """WLAN_INTERFACE_INFO_LIST of Windows, for as many interfaces as there are."""

    _fields_ = (
        ("count", ctypes.c_ulong),
        ("index", ctypes.c_ulong),
        ("interfaces", _InterfaceInfo * 1),
    )


class SteadyWifi:
    """Ask Windows for the mode for video streams. Does nothing without Wi-Fi."""

    def __init__(self) -> None:
        self._wlanapi: Any = None
        self._handle: ctypes.c_void_p | None = None
        self._steady: set[bytes] = set()
        self._refused = False

    @property
    def held(self) -> bool:
        """Return if the mode is on for at least one Wi-Fi card."""
        return bool(self._steady)

    def hold(self, wanted: bool) -> None:
        """Ask for it, also for a Wi-Fi card that was connected since, or let go."""
        if sys.platform != "win32" or self._refused:
            return
        try:
            if wanted:
                self._hold_connected()
            elif self._handle is not None:
                # Windows forgets the mode together with whoever asked for it
                self._wlanapi.WlanCloseHandle(self._handle, None)
                self._handle = None
                self._steady.clear()
        except (OSError, AttributeError) as error:
            # Without a Wi-Fi card, its service does not run
            LOGGER.debug("The Wi-Fi can not be kept steady: %s", error)
            self._refused = self._handle is None

    def _hold_connected(self) -> None:
        if self._handle is None:
            self._open()
        connected = self._connected()
        for guid in connected - self._steady:
            for option, value in ((_MEDIA_STREAMING, 1), (_BACKGROUND_SCAN, 0)):
                error = self._set(guid, option, value)
                if error:
                    LOGGER.debug("Windows refused Wi-Fi option %s: %s", option, error)
                elif option == _MEDIA_STREAMING:
                    self._steady.add(guid)
                    LOGGER.info("The Wi-Fi of this PC is kept steady for the cameras")
        self._steady &= connected

    def _open(self) -> None:
        self._wlanapi = ctypes.WinDLL("wlanapi")  # type: ignore[attr-defined]
        handle, version = ctypes.c_void_p(), ctypes.c_ulong()
        error = self._wlanapi.WlanOpenHandle(
            _CLIENT_VERSION, None, ctypes.byref(version), ctypes.byref(handle)
        )
        if error:
            raise OSError(f"error {error}")
        self._handle = handle

    def _connected(self) -> set[bytes]:
        """Return the Wi-Fi cards that are connected right now."""
        found = ctypes.POINTER(_InterfaceList)()
        error = self._wlanapi.WlanEnumInterfaces(
            self._handle, None, ctypes.byref(found)
        )
        if error:
            raise OSError(f"error {error}")
        try:
            interfaces = ctypes.cast(
                ctypes.byref(found.contents.interfaces),
                ctypes.POINTER(_InterfaceInfo * found.contents.count),
            ).contents
            return {bytes(card.guid) for card in interfaces if card.state == _CONNECTED}
        finally:
            self._wlanapi.WlanFreeMemory(found)

    def _set(self, guid: bytes, option: int, value: int) -> int:
        setting = ctypes.c_int(value)
        return self._wlanapi.WlanSetInterface(
            self._handle,
            (ctypes.c_ubyte * 16)(*guid),
            option,
            ctypes.sizeof(setting),
            ctypes.byref(setting),
            None,
        )
