"""ONVIF PullPoint-driven external motion detector with automatic MOG2 fallback."""

from __future__ import annotations

import logging
import threading
import time
from typing import TYPE_CHECKING, Any

import cv2
import numpy as np
import voluptuous as vol

from tns.components.mog2.const import (
    DEFAULT_DETECT_SHADOWS,
    DEFAULT_HISTORY,
    DEFAULT_LEARNING_RATE,
    DEFAULT_THRESHOLD,
)
from tns.domains.motion_detector import (
    CAMERA_SCHEMA_EXTERNAL,
    CONFIG_CAMERAS,
    AbstractMotionDetectorExternal,
)
from tns.domains.motion_detector.const import (
    CONFIG_AREA,
    CONFIG_FPS,
    DEFAULT_AREA,
    DEFAULT_FPS,
    DEFAULT_HEIGHT,
    DEFAULT_WIDTH,
    DESC_AREA,
    DESC_CAMERAS,
    DESC_FPS,
)
from tns.domains.motion_detector.contours import Contours
from tns.helpers.schemas import FLOAT_MIN_ZERO_MAX_ONE, FLOAT_POSITIVE
from tns.helpers.validators import CameraIdentifier, CoerceNoneToDict, Maybe

from .const import (
    COMPONENT,
    CONFIG_CHANNEL_TOKEN,
    CONFIG_FALLBACK_TO_MOG2,
    CONFIG_HOST,
    CONFIG_MOTION_DETECTOR,
    DEFAULT_FALLBACK_TO_MOG2,
    DESC_CHANNEL_TOKEN,
    DESC_FALLBACK_TO_MOG2,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from tns import Event, TNS
    from tns.domains.camera import EventFrameBytesData

LOGGER = logging.getLogger(__name__)

_MOG2_LEASE_OWNER = "onvif_mog2_fallback"
_ERODE_ITERATIONS = 1
_DILATE_ITERATIONS = 4

CAMERA_SCHEMA = CAMERA_SCHEMA_EXTERNAL.extend(
    {
        vol.Optional(
            CONFIG_FALLBACK_TO_MOG2,
            default=DEFAULT_FALLBACK_TO_MOG2,
            description=DESC_FALLBACK_TO_MOG2,
        ): bool,
        vol.Optional(
            CONFIG_CHANNEL_TOKEN,
            description=DESC_CHANNEL_TOKEN,
        ): Maybe(str),
        vol.Optional(
            CONFIG_FPS,
            default=DEFAULT_FPS,
            description=DESC_FPS,
        ): FLOAT_POSITIVE,
        vol.Optional(
            CONFIG_AREA,
            default=DEFAULT_AREA,
            description=DESC_AREA,
        ): FLOAT_MIN_ZERO_MAX_ONE,
    }
)

MOTION_DETECTOR_SCHEMA = vol.Schema(
    {
        vol.Required(CONFIG_CAMERAS, description=DESC_CAMERAS): {
            CameraIdentifier(): vol.All(CoerceNoneToDict(), CAMERA_SCHEMA),
        },
    }
)


def setup(vis: TNS, config: dict[str, Any], identifier: str) -> bool:
    """Set up the ONVIF motion_detector domain."""
    ONVIFMotionDetector(vis, config[CONFIG_MOTION_DETECTOR], identifier)
    return True


class ONVIFMotionDetector(AbstractMotionDetectorExternal):
    """Motion detector driven by shared ONVIF PullPoint events with MOG2 fallback."""

    def __init__(
        self, vis: TNS, config: dict[str, Any], camera_identifier: str
    ) -> None:
        super().__init__(vis, COMPONENT, config, camera_identifier)
        camera_config = config[CONFIG_CAMERAS][camera_identifier]
        self._fallback_to_mog2: bool = bool(
            camera_config.get(CONFIG_FALLBACK_TO_MOG2, DEFAULT_FALLBACK_TO_MOG2)
        )
        raw_token = camera_config.get(CONFIG_CHANNEL_TOKEN)
        self._channel_token: str | None = (
            str(raw_token).strip() if isinstance(raw_token, str) and raw_token else None
        )
        self._fallback_fps: float = float(camera_config.get(CONFIG_FPS, DEFAULT_FPS))
        self._area: float = float(camera_config.get(CONFIG_AREA, DEFAULT_AREA))

        self._active_motion_backend: str = "onvif"
        self._unloaded: bool = False
        self._stands_in: bool = False
        self._fallback_lock = threading.Lock()
        self._fallback_unsub: Callable[[], None] | None = None
        self._bgsmog: cv2.BackgroundSubtractorMOG2 | None = None
        self._fallback_first_frame: bool = True
        self._last_fallback_ts: float = 0.0
        self._empty_mat = np.ones((3, 3), np.uint8)
        self._fallback_resolution = (DEFAULT_WIDTH, DEFAULT_HEIGHT)
        self._motion_callbacks: list[Callable[[bool], None]] = []

        self._onvif = vis.data.get(COMPONENT)
        if self._onvif is not None and callable(
            getattr(self._onvif, "subscribe_motion_detector", None)
        ):
            self._onvif.subscribe_motion_detector(
                camera_identifier=camera_identifier,
                camera=self._camera,
                callback=self._on_onvif_motion,
                on_unsupported=self._on_onvif_unsupported,
                channel_token=self._channel_token,
            )
        else:
            self._on_onvif_unsupported("ONVIF controller is not initialized")

    @property
    def active_motion_backend(self) -> str:
        """Return active backend: 'onvif', 'mog2_fallback', or 'onvif_unsupported'."""
        return self._active_motion_backend

    def register_state_listener(
        self, callback: Callable[[bool], None]
    ) -> Callable[[], None]:
        """Register direct motion state listener (used to wake NVR immediately)."""
        self._motion_callbacks.append(callback)

        def _unsubscribe() -> None:
            if callback in self._motion_callbacks:
                self._motion_callbacks.remove(callback)

        return _unsubscribe

    def set_motion_detected(
        self,
        detected: bool,
        shared_frame: Any = None,
        contours: Contours | None = None,
    ) -> None:
        """Update motion state and notify direct wake listeners."""
        super().set_motion_detected(detected, shared_frame, contours)
        for callback in list(self._motion_callbacks):
            try:
                callback(detected)
            except Exception as err:  # pylint: disable=broad-exception-caught
                self._logger.debug("Error in motion wake callback: %s", err)

    def _on_onvif_motion(self, detected: bool) -> None:
        """Receive parsed motion state from HostPullPointSubscriber."""
        if self._unloaded:
            return
        self._leave_fallback()
        self.set_motion_detected(detected)

    def _leave_fallback(self) -> None:
        """Rely on the camera's events again, now that one has arrived."""
        with self._fallback_lock:
            if self._unloaded or not self._stands_in:
                return
            self._stands_in = False
            unsub = self._fallback_unsub
            self._fallback_unsub = None
            self._bgsmog = None
            self._active_motion_backend = "onvif"

        LOGGER.info(
            "Camera %s reports motion itself, local MOG2 motion detection stopped",
            self._camera_identifier,
        )
        if callable(unsub):
            unsub()
            release = getattr(self._camera, "release_frame_reader", None)
            if callable(release):
                release(_MOG2_LEASE_OWNER)

    def _resolve_host_label(self) -> str:
        """Return readable host label for logging."""
        cam_cfg = getattr(self._camera, "config", None)
        if isinstance(cam_cfg, dict) and cam_cfg.get(CONFIG_HOST):
            return str(cam_cfg[CONFIG_HOST])
        return "unknown"

    def _on_onvif_unsupported(self, reason: str) -> None:
        """Look for motion on this PC until the camera sends its next event."""
        with self._fallback_lock:
            if self._unloaded or self._stands_in:
                return
            self._stands_in = True

            host_label = self._resolve_host_label()
            if not self._fallback_to_mog2:
                self._active_motion_backend = "onvif_unsupported"
                LOGGER.warning(
                    "Camera %s on %s sends no motion events (%s); "
                    "fallback_to_mog2 is disabled",
                    self._camera_identifier,
                    host_label,
                    reason,
                )
            else:
                self._start_mog2(host_label, reason)

        # The event that ends a motion may never come
        self.set_motion_detected(False)
        if not self._fallback_to_mog2:
            return

        acquire = getattr(self._camera, "acquire_frame_reader", None)
        if callable(acquire):
            acquire(_MOG2_LEASE_OWNER)

    def _start_mog2(self, host_label: str, reason: str) -> None:
        """Prepare the local motion detection; the caller holds the lock."""
        LOGGER.info(
            "Camera %s on %s sends no motion events (%s); "
            "this PC looks for motion until it does",
            self._camera_identifier,
            host_label,
            reason,
        )
        self._bgsmog = cv2.createBackgroundSubtractorMOG2(
            DEFAULT_HISTORY,
            DEFAULT_THRESHOLD,
            DEFAULT_DETECT_SHADOWS,
        )
        self._fallback_first_frame = True
        self._last_fallback_ts = 0.0
        self._fallback_unsub = self._vis.listen_event(
            self._camera.frame_bytes_topic,
            self._on_fallback_frame,
        )
        self._active_motion_backend = "mog2_fallback"

    def _on_fallback_frame(self, event_data: Event[EventFrameBytesData]) -> None:
        """Run rate-limited in-process MOG2 on camera frames during fallback."""
        if self._unloaded or self._active_motion_backend != "mog2_fallback":
            return

        shared_frame = getattr(getattr(event_data, "data", None), "shared_frame", None)
        if shared_frame is None:
            return

        min_interval = 1.0 / max(self._fallback_fps, 0.1)
        with self._fallback_lock:
            if (
                self._unloaded
                or self._active_motion_backend != "mog2_fallback"
                or self._bgsmog is None
            ):
                return
            now = time.monotonic()
            if (
                self._last_fallback_ts > 0.0
                and (now - self._last_fallback_ts) < min_interval
            ):
                return
            self._last_fallback_ts = now

            decoded_gray = self._camera.shared_frames.get_decoded_frame_gray(
                shared_frame
            )
            resized = cv2.resize(
                decoded_gray,
                self._fallback_resolution,
                interpolation=cv2.INTER_LINEAR,
            )
            if self._fallback_first_frame:
                self._fallback_first_frame = False
                self._bgsmog.apply(resized, learningRate=1.0)
                contours = Contours([], self._fallback_resolution)
            else:
                fgmask = self._bgsmog.apply(
                    resized,
                    learningRate=DEFAULT_LEARNING_RATE,
                )
                fgmask = cv2.erode(
                    fgmask, self._empty_mat, iterations=_ERODE_ITERATIONS
                )
                fgmask = cv2.dilate(
                    fgmask, self._empty_mat, iterations=_DILATE_ITERATIONS
                )
                raw_contours = cv2.findContours(
                    fgmask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
                )[0]
                contours = Contours(raw_contours, self._fallback_resolution)

        if not self._stands_in:
            return
        detected = bool(contours.max_area > self._area)
        self.set_motion_detected(
            detected,
            shared_frame=shared_frame,
            contours=contours,
        )

    def unload(self) -> None:
        """Unsubscribe ONVIF/fallback listeners and release any frame_reader lease."""
        was_fallback = False
        with self._fallback_lock:
            self._unloaded = True
            was_fallback = self._active_motion_backend == "mog2_fallback"
            unsub = self._fallback_unsub
            self._fallback_unsub = None
            self._bgsmog = None

        if callable(unsub):
            unsub()

        if self._onvif is not None and callable(
            getattr(self._onvif, "unsubscribe_motion_detector", None)
        ):
            self._onvif.unsubscribe_motion_detector(self._camera_identifier)

        if was_fallback:
            release = getattr(self._camera, "release_frame_reader", None)
            if callable(release):
                release(_MOG2_LEASE_OWNER, cooldown_sec=0.0)

        super().unload()
