"""Ask a device whether it is there before its streams are checked.

A device is an address and a port: a camera, or a recorder with all its channels. An
FFprobe that nobody answers takes its whole time limit, and only a few may run per
host, so without this question one recorder that is off holds up everything.
"""

from __future__ import annotations

import logging
import math
import socket
import threading
import time
from contextlib import contextmanager
from typing import TYPE_CHECKING, Final
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from collections.abc import Iterator

LOGGER = logging.getLogger(__name__)

# A healthy camera on a busy Wi-Fi can take over a second to accept a connection
CONNECT_TIMEOUT: Final = 5.0
# Channels of a recorder ask within moments of each other
ANSWER_IS_FRESH_FOR: Final = 3.0
ASK_AGAIN_AFTER: Final = 10.0

# A refused stream fails in moments, an unanswered one only after a long time
SLOW_FAILURE_AFTER: Final = 3.0
# Channels that start together also end together. Without this, the first ones to end
# would hand their places on before the last one is counted.
SLOW_SO_FAR_AFTER: Final = 10.0
SLOW_CHANNELS_FOR_SILENT: Final = 3
FORGET_SLOW_FAILURE_AFTER: Final = 60.0
TURN_DOWN_AGAIN_AFTER: Final = 120.0
SILENT_RETRY_AFTER: Final = 5.0

_TCP_SCHEMES: Final = frozenset({"rtsp", "rtsps", "rtmp", "rtmps", "http", "https"})


class Device:
    """What is known about one address and port."""

    def __init__(self, host: str, port: int) -> None:
        self.host = host
        self.port = port
        self._ask_lock = threading.Lock()
        self._asked_at = -math.inf
        self._answered = True
        self._channels_lock = threading.Lock()
        self._running_since: dict[str, float] = {}
        self._slow_failures: dict[str, float] = {}
        self._turned_down: dict[str, float] = {}

    def answers(self) -> bool:
        """Return whether the device accepts connections.

        Everybody who asks at the same time waits for one connection.
        """
        with self._ask_lock:
            if time.monotonic() - self._asked_at < ANSWER_IS_FRESH_FOR:
                return self._answered
            try:
                with socket.create_connection(
                    (self.host, self.port), timeout=CONNECT_TIMEOUT
                ):
                    self._answered = True
            except OSError as error:
                LOGGER.debug("%s:%s does not answer: %s", self.host, self.port, error)
                self._answered = False
            except ValueError:
                # Not an address this check understands, so FFprobe has to decide
                self._answered = True
            self._asked_at = time.monotonic()
            return self._answered

    def turns_down(self, camera_identifier: str) -> bool:
        """Return whether a channel should step back, because nothing is delivered.

        Each channel steps back only once and is then checked for real. Otherwise
        empty channels could keep a working one from ever being tried.
        """
        now = time.monotonic()
        with self._channels_lock:
            slow = {
                channel
                for channel, failed_at in self._slow_failures.items()
                if now - failed_at < FORGET_SLOW_FAILURE_AFTER
            } | {
                channel
                for channel, since in self._running_since.items()
                if now - since >= SLOW_SO_FAR_AFTER
            }
            if len(slow) < SLOW_CHANNELS_FOR_SILENT:
                return False
            turned_down_at = self._turned_down.get(camera_identifier, -math.inf)
            if now - turned_down_at < TURN_DOWN_AGAIN_AFTER:
                return False
            self._turned_down[camera_identifier] = now
            return True

    @contextmanager
    def checking(self, camera_identifier: str) -> Iterator[None]:
        """Remember how the check of a stream ends."""
        start = time.monotonic()
        with self._channels_lock:
            self._running_since[camera_identifier] = start
        worked = False
        try:
            yield
            worked = True
        finally:
            now = time.monotonic()
            with self._channels_lock:
                self._running_since.pop(camera_identifier, None)
                if worked:
                    self._slow_failures.clear()
                    self._turned_down.clear()
                elif now - start >= SLOW_FAILURE_AFTER:
                    self._slow_failures[camera_identifier] = now


_DEVICES: dict[tuple[str, int], Device] = {}
_DEVICES_LOCK = threading.Lock()


def get_device(stream_url: str) -> Device | None:
    """Return the device behind a stream, or None if it can not be asked."""
    try:
        parts = urlsplit(stream_url)
        host, port = parts.hostname, parts.port
    except ValueError:
        return None
    if parts.scheme not in _TCP_SCHEMES or not host or not port:
        return None
    with _DEVICES_LOCK:
        return _DEVICES.setdefault((host, port), Device(host, port))
