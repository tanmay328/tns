"""Decide which camera records its sub stream while a connection is too slow.

Pure logic: no I/O, no threads, and the clock is passed in. The camera domain feeds it
(``tns.domains.camera.stream_health``).

Cameras are switched one at a time, so that no more quality is given up than needed.
Whether the connection has recovered can only be found out by trying. So one camera at a
time returns to its main stream after a while. If that is too much, it goes back, and
all cameras on that connection wait longer before the next try.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, NamedTuple

from tns.helpers.stream_health import (
    COMPLETE_RATIO,
    POOR_AFTER_SECONDS,
    WINDOW_SECONDS,
    Cause,
    Quality,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from tns.helpers.stream_health import Diagnosis, QualitySnapshot

RETURN_AFTER_SECONDS = 600.0
MAX_RETURN_AFTER_SECONDS = 7200.0
# Time a camera needs to connect to its other stream.
CONNECT_SECONDS = 30.0

_SLOW_CONNECTION = frozenset(
    {
        Cause.CAMERA,
        Cause.CAMERA_OR_NETWORK,
        Cause.HOST,
        Cause.HOST_OR_NETWORK,
        Cause.NETWORK,
        Cause.BEHIND_ROUTER,
        # Not when the Wi-Fi is interrupted. Less data would get stuck all the same.
    }
)


@dataclass(frozen=True)
class RecordedCamera:
    """What must be known about a camera to choose the stream to record."""

    identifier: str
    host: str | None
    # The user wants it, and the camera has a sub stream
    allowed: bool
    on_sub_stream: bool
    quality: QualitySnapshot
    # What arrives of the recorded stream, if that is known
    mbps: float | None = None


class Switch(NamedTuple):
    """One camera that should record its other stream now."""

    identifier: str
    to_sub_stream: bool
    # The sub stream is given up because nothing came from it
    sub_stream_fails: bool = False


@dataclass
class _History:
    # When the connection of the camera was last known to be too slow
    trouble_at: float
    return_after: float = RETURN_AFTER_SECONDS
    returned_at: float | None = None
    needed_mbps: float = 0.0
    # When something of the sub stream was last saved since the switch to it
    delivered_at: float | None = None
    unusable_until: float = 0.0


def _is_affected(camera: RecordedCamera, diagnosis: Diagnosis | None) -> bool:
    """Return if a camera uses the connection that is too slow.

    When it is not certain that the network of this PC is to blame, cameras elsewhere
    are left alone. Otherwise one bad camera could keep all others from returning.
    """
    if diagnosis is None:
        return False
    return (
        diagnosis.cause is Cause.NETWORK
        or camera.identifier in diagnosis.cameras
        or (camera.host is not None and camera.host in diagnosis.hosts)
    )


def _is_losing(camera: RecordedCamera) -> bool:
    """Return if video is being lost right now, and not only until a while ago.

    A camera that sends nothing at all is off, and its sub stream would be as well.
    """
    quality = camera.quality
    return (
        quality.quality is Quality.POOR
        and quality.expected_fps is not None
        and quality.saved_fps is not None
        and quality.saved_fps < quality.expected_fps * COMPLETE_RATIO
        and (quality.saved_fps > 0 or bool(camera.mbps))
    )


def _needed_mbps(camera: RecordedCamera) -> float:
    """Return what the main stream would need if all of it arrived."""
    quality = camera.quality
    if not camera.mbps or not quality.saved_fps or not quality.expected_fps:
        return camera.mbps or 0.0
    return camera.mbps * max(1.0, quality.expected_fps / quality.saved_fps)


class SubStreamFallback:
    """Keep track of the switched cameras and choose the next one."""

    def __init__(self) -> None:
        self._history: dict[str, _History] = {}
        # Every switch must show its effect before the next one is chosen
        self._relieve_at = 0.0
        self._return_at = 0.0

    def has_recent_return(self, now: float) -> bool:
        """Return if it is not certain yet that all main streams fit again."""
        return any(
            history.returned_at is not None
            and now - history.returned_at < RETURN_AFTER_SECONDS
            for history in self._history.values()
        )

    def next_switch(
        self,
        cameras: Iterable[RecordedCamera],
        diagnosis: Diagnosis | None,
        now: float,
    ) -> Switch | None:
        """Return the camera to switch now, or None to leave everything as it is."""
        cameras = list(cameras)
        self._follow(cameras, diagnosis, now)
        for camera in cameras:
            if not camera.on_sub_stream:
                continue
            if not camera.allowed:
                return Switch(camera.identifier, to_sub_stream=False)
            if self._sub_stream_fails(camera, now):
                return self._give_up_sub_stream(camera, now)

        if now >= self._relieve_at and (
            camera := self._camera_to_relieve(cameras, diagnosis, now)
        ):
            return self._switch_to_sub_stream(camera, cameras, diagnosis, now)
        if now >= self._return_at and (camera := self._camera_to_return(cameras, now)):
            return self._switch_to_main_stream(camera, now)
        return None

    def _follow(
        self,
        cameras: Sequence[RecordedCamera],
        diagnosis: Diagnosis | None,
        now: float,
    ) -> None:
        """Note what is seen of every camera, and forget those that are gone."""
        self._history = {
            camera.identifier: self._history.get(camera.identifier, _History(now))
            for camera in cameras
        }
        for camera in cameras:
            history = self._history[camera.identifier]
            if _is_affected(camera, diagnosis):
                history.trouble_at = now
            if camera.on_sub_stream and camera.quality.saved_fps:
                history.delivered_at = now

    def _sub_stream_fails(self, camera: RecordedCamera, now: float) -> bool:
        """Return if the main stream is worth another try.

        A camera whose sub stream did work is probably off. It stays there for a while,
        or a short interruption of the network would undo all switches.
        """
        if camera.quality.saved_fps != 0:
            return False
        delivered_at = self._history[camera.identifier].delivered_at
        return delivered_at is None or now - delivered_at >= RETURN_AFTER_SECONDS

    def _give_up_sub_stream(self, camera: RecordedCamera, now: float) -> Switch:
        history = self._history[camera.identifier]
        if history.delivered_at is None:
            history.unusable_until = now + MAX_RETURN_AFTER_SECONDS
        history.returned_at = None
        self._wait_for_effect_of_return(now)
        return Switch(camera.identifier, to_sub_stream=False, sub_stream_fails=True)

    def _camera_to_relieve(
        self,
        cameras: Sequence[RecordedCamera],
        diagnosis: Diagnosis | None,
        now: float,
    ) -> RecordedCamera | None:
        if diagnosis is None or diagnosis.cause not in _SLOW_CONNECTION:
            return None
        losing = [camera for camera in cameras if _is_losing(camera)]
        if not losing:
            return None
        candidates = [
            camera
            for camera in losing
            if camera.allowed
            and not camera.on_sub_stream
            and now >= self._history[camera.identifier].unusable_until
        ]
        return self._failed_return(cameras, losing, diagnosis, now) or max(
            candidates, key=_needed_mbps, default=None
        )

    def _failed_return(
        self,
        cameras: Sequence[RecordedCamera],
        losing: Sequence[RecordedCamera],
        diagnosis: Diagnosis,
        now: float,
    ) -> RecordedCamera | None:
        """Return the camera whose return was too much for the connection.

        It does not have to be one of those that lose video.
        """
        returned = {
            camera.identifier: returned_at
            for camera in cameras
            if camera.allowed
            and not camera.on_sub_stream
            and (returned_at := self._recent_return(camera, now)) is not None
            and (len(diagnosis.hosts) > 1 or _is_affected(camera, diagnosis))
            and any((other.quality.since or 0.0) > returned_at for other in losing)
        }
        return max(
            (camera for camera in cameras if camera.identifier in returned),
            key=lambda camera: returned[camera.identifier],
            default=None,
        )

    def _recent_return(self, camera: RecordedCamera, now: float) -> float | None:
        returned_at = self._history[camera.identifier].returned_at
        if returned_at is None or now - returned_at >= RETURN_AFTER_SECONDS:
            return None
        return returned_at

    def _switch_to_sub_stream(
        self,
        camera: RecordedCamera,
        cameras: Sequence[RecordedCamera],
        diagnosis: Diagnosis | None,
        now: float,
    ) -> Switch:
        history = self._history[camera.identifier]
        # Cameras that wait for the same connection learn from each other
        waiting = [
            self._history[other.identifier]
            for other in cameras
            if other.on_sub_stream and _is_affected(other, diagnosis)
        ]
        return_after = max(
            [RETURN_AFTER_SECONDS, *(other.return_after for other in waiting)]
        )
        if self._recent_return(camera, now) is not None:
            return_after = max(return_after, 2 * history.return_after)
        for switched in (history, *waiting):
            switched.return_after = min(return_after, MAX_RETURN_AFTER_SECONDS)

        history.returned_at = None
        history.delivered_at = None
        history.trouble_at = now
        history.needed_mbps = _needed_mbps(camera)
        # By then the figures of the other cameras hold no video from before the switch
        self._relieve_at = now + CONNECT_SECONDS + WINDOW_SECONDS
        self._return_at = max(self._return_at, self._relieve_at)
        return Switch(camera.identifier, to_sub_stream=True)

    def _camera_to_return(
        self, cameras: Sequence[RecordedCamera], now: float
    ) -> RecordedCamera | None:
        """Return the camera whose main stream fits most easily."""
        ready = [
            camera
            for camera in cameras
            if camera.on_sub_stream
            and camera.quality.quality is Quality.OK
            and now - self._history[camera.identifier].trouble_at
            >= self._history[camera.identifier].return_after
        ]
        return min(
            ready,
            key=lambda camera: self._history[camera.identifier].needed_mbps,
            default=None,
        )

    def _switch_to_main_stream(self, camera: RecordedCamera, now: float) -> Switch:
        self._history[camera.identifier].returned_at = now
        self._wait_for_effect_of_return(now)
        return Switch(camera.identifier, to_sub_stream=False)

    def _wait_for_effect_of_return(self, now: float) -> None:
        """Let no other camera return before it is known if this one was too much."""
        self._return_at = (
            now + CONNECT_SECONDS + 2 * WINDOW_SECONDS + POOR_AFTER_SECONDS
        )
