"""Camera API Handler."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from http import HTTPStatus
from typing import TYPE_CHECKING

import cv2
import httpx
import imutils
import numpy as np
import voluptuous as vol

from tns.components.storage.models import TriggerTypes
from tns.components.webserver.api.handlers import BaseAPIHandler
from tns.components.webserver.auth import Role
from tns.components.webserver.permissions import LIVE_SNAPSHOT, LIVE_VIEW
from tns.domains.camera.const import (
    AUTHENTICATION_BASIC,
    AUTHENTICATION_DIGEST,
    CONFIG_AUTHENTICATION,
    CONFIG_PASSWORD,
    CONFIG_URL,
    CONFIG_USE_LAST_SNAPSHOT_ON_ERROR,
    CONFIG_USERNAME,
)
from tns.domains.camera.recorder import ManualRecording
from tns.helpers.notifications import (
    NOTIFICATIONS_SCHEMA,
    set_notifications_paused,
)
from tns.helpers.validators import request_argument_bool

if TYPE_CHECKING:
    from tns.domains.camera import AbstractCamera

LOGGER = logging.getLogger(__name__)
_MAX_SNAPSHOT_CACHE_BYTES = 2 * 1024 * 1024
_JPEG_SOI_MAGIC = b"\xff\xd8"
_PICTURE_TIME_HEADER = "X-Picture-Time"
# Pictures of cameras that only record are made one after the other, and only while
# somebody looks at their cards.
_RECORDED_PICTURES = ThreadPoolExecutor(1, thread_name_prefix="tns.recorded_picture")
_RECORDED_PICTURE_SECONDS = 120.0
_FIRST_PICTURE_RETRY_SECONDS = 8.0


def _encode_resized_jpeg(
    img_bytes: bytes, width: int | None, height: int | None
) -> bytes | None:
    """Decode JPEG bytes, optionally resize, and re-encode to JPEG."""
    img_array = np.asarray(bytearray(img_bytes), dtype=np.uint8)
    img = cv2.imdecode(img_array, -1)
    if img is None:
        return None
    if width and height:
        img = cv2.resize(img, (width, height), interpolation=cv2.INTER_AREA)
    elif width or height:
        img = imutils.resize(img, width, height)

    ret, jpg = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 100])
    if ret:
        return jpg.tobytes()
    return None


class CameraAPIHandler(BaseAPIHandler):
    """Handler for API calls related to a camera."""

    camera_snapshots: dict[str, bytes | None] = {}
    recorded_picture_due: dict[str, float] = {}

    routes = [
        {
            "requires_permission": [LIVE_VIEW],
            "path_pattern": (
                r"/camera/(?P<camera_identifier>[A-Za-z0-9_]+)/snapshot/cache"
            ),
            "supported_methods": ["POST"],
            "method": "post_snapshot_cache",
        },
        {
            "requires_permission": [LIVE_SNAPSHOT],
            "path_pattern": (
                r"/camera/(?P<camera_identifier>[A-Za-z0-9_]+)/snapshot/save"
            ),
            "supported_methods": ["POST"],
            "method": "post_save_picture",
        },
        {
            "requires_auth": False,
            "requires_camera_token": True,
            "path_pattern": r"/camera/(?P<camera_identifier>[A-Za-z0-9_]+)/snapshot",
            "supported_methods": ["GET"],
            "method": "get_snapshot",
            "request_arguments_schema": vol.Schema(
                {
                    vol.Optional("rand", default=None): vol.Maybe(str),
                    vol.Optional("width", default=None): vol.Maybe(vol.Coerce(int)),
                    vol.Optional("height", default=None): vol.Maybe(vol.Coerce(int)),
                    vol.Optional("hd", default=False): request_argument_bool,
                    vol.Optional("access_token", default=None): vol.Maybe(str),
                },
            ),
        },
        {
            "requires_permission": [LIVE_VIEW],
            "path_pattern": r"/camera/(?P<camera_identifier>[A-Za-z0-9_]+)",
            "supported_methods": ["GET"],
            "method": "get_camera_endpoint",
            "request_arguments_schema": vol.Schema(
                {
                    vol.Optional("failed", default=False): request_argument_bool,
                },
            ),
        },
        {
            "requires_role": [Role.ADMIN],
            "path_pattern": r"/camera/(?P<camera_identifier>[A-Za-z0-9_]+)/start",
            "supported_methods": ["POST"],
            "method": "post_start_camera",
        },
        {
            "requires_role": [Role.ADMIN],
            "path_pattern": r"/camera/(?P<camera_identifier>[A-Za-z0-9_]+)/stop",
            "supported_methods": ["POST"],
            "method": "post_stop_camera",
        },
        {
            "requires_role": [Role.ADMIN],
            "path_pattern": (
                r"/camera/(?P<camera_identifier>[A-Za-z0-9_]+)/manual_recording"
            ),
            "supported_methods": ["POST"],
            "method": "post_manual_recording",
            "json_body_schema": vol.Schema(
                vol.Any(
                    {
                        vol.Required("action"): vol.All(vol.Lower, "start"),
                        vol.Optional("duration"): vol.All(
                            vol.Coerce(int), vol.Range(min=1)
                        ),
                    },
                    {
                        vol.Required("action"): vol.All(vol.Lower, "stop"),
                    },
                )
            ),
        },
        {
            "requires_role": [Role.ADMIN],
            "path_pattern": (
                r"/camera/(?P<camera_identifier>[A-Za-z0-9_]+)/notifications"
            ),
            "supported_methods": ["POST"],
            "method": "post_notifications",
            "json_body_schema": NOTIFICATIONS_SCHEMA,
        },
    ]

    def _get_auth(
        self, camera: AbstractCamera
    ) -> httpx.DigestAuth | httpx.BasicAuth | None:
        """Return auth for camera."""
        if (
            camera.still_image
            and camera.still_image[CONFIG_USERNAME]
            and camera.still_image[CONFIG_PASSWORD]
        ):
            if camera.still_image[CONFIG_AUTHENTICATION] == AUTHENTICATION_DIGEST:
                return httpx.DigestAuth(
                    camera.still_image[CONFIG_USERNAME],
                    camera.still_image[CONFIG_PASSWORD],
                )
            if camera.still_image[CONFIG_AUTHENTICATION] == AUTHENTICATION_BASIC:
                return httpx.BasicAuth(
                    camera.still_image[CONFIG_USERNAME],
                    camera.still_image[CONFIG_PASSWORD],
                )
        return None

    def _snapshot_from_url(self, camera: AbstractCamera) -> bytes | None:
        """Return snapshot from camera url."""
        auth = self._get_auth(camera)
        response = httpx.get(
            camera.still_image[CONFIG_URL],
            auth=auth,
        )
        if response.status_code == HTTPStatus.OK.value:
            return _encode_resized_jpeg(
                response.content,
                self.request_arguments["width"],
                self.request_arguments["height"],
            )

        LOGGER.error(
            "Failed to retrieve the image from the camera. Status code: %s",
            response.status_code,
        )
        return None

    def _load_cached_snapshot(
        self, camera: AbstractCamera, camera_identifier: str
    ) -> bytes | None:
        """Load cached JPEG bytes from disk or memory without spawning subprocesses."""
        jpg: bytes | None = None
        get_path = getattr(camera, "get_cached_snapshot_path", None)
        cache_path = get_path() if callable(get_path) else None
        if isinstance(cache_path, str) and cache_path and os.path.isfile(cache_path):
            with open(cache_path, "rb") as snapshot_file:
                jpg = snapshot_file.read() or None
        if jpg is None:
            jpg = CameraAPIHandler.camera_snapshots.get(camera_identifier, None)
        if jpg is None:
            return None

        width = self.request_arguments.get("width")
        height = self.request_arguments.get("height")
        if width or height:
            return _encode_resized_jpeg(jpg, width, height)
        return jpg

    async def _update_recorded_picture(self, camera: AbstractCamera) -> None:
        """Make a new picture from the recordings now and then; wait for the first."""
        identifier = camera.identifier
        now = time.monotonic()
        if now < self.recorded_picture_due.get(identifier, 0.0):
            return
        first = await self.run_in_executor(camera.cached_snapshot_time) is None
        self.recorded_picture_due[identifier] = now + (
            _FIRST_PICTURE_RETRY_SECONDS if first else _RECORDED_PICTURE_SECONDS
        )
        update = asyncio.get_running_loop().run_in_executor(
            _RECORDED_PICTURES, camera.cache_recorded_picture
        )
        if first:
            await update

    async def _cached_picture_headers(self, camera: AbstractCamera) -> dict[str, str]:
        """Return headers that tell the age of a cached picture."""
        headers = {"Content-Type": "image/jpeg"}
        taken_at = await self.run_in_executor(camera.cached_snapshot_time)
        if isinstance(taken_at, float):
            headers[_PICTURE_TIME_HEADER] = str(int(taken_at))
        return headers

    def _snapshot_from_memory(self, camera: AbstractCamera) -> bytes | None:
        """Return snapshot from camera memory."""
        current_frame = camera.current_frame
        if current_frame:
            _ret, jpg = camera.get_snapshot(
                current_frame,
                self.request_arguments["width"],
                self.request_arguments["height"],
            )
            return jpg
        return None

    def _snapshot_hd(self, camera: AbstractCamera) -> bytes | None:
        """Return latest mainstream HD still as JPEG (no downscale)."""
        grab = getattr(camera, "grab_mainstream_still", None)
        frame = grab() if callable(grab) else None
        if frame is None:
            return None
        ret, jpg = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 100])
        if not ret:
            return None
        data = jpg.tobytes()
        # Seed clean cache so later HD failures don't blank the tripwire UI.
        cache_fn = getattr(camera, "cache_latest_snapshot", None)
        if callable(cache_fn):
            try:
                cache_fn(data)
            except Exception:  # pylint: disable=broad-except
                pass
        return data

    def _snapshot_clean_memory(self, camera: AbstractCamera) -> bytes | None:
        """Return a clean (non-annotated) JPEG from the live decoded frame."""
        current_frame = camera.current_frame
        if not current_frame:
            return None
        _ret, jpg = camera.get_snapshot(current_frame, None, None)
        return jpg

    async def get_snapshot(self, camera_identifier: str) -> None:
        """Return camera snapshot."""
        camera = await self.run_in_executor(self._get_camera, camera_identifier)
        if not camera:
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason=f"Camera {camera_identifier} not found",
            )
            return

        want_hd = bool(self.request_arguments.get("hd"))
        no_cache_headers = (
            {
                "Content-Type": "image/jpeg",
                "Cache-Control": "no-store, no-cache, must-revalidate",
                "Pragma": "no-cache",
            }
            if want_hd
            else {"Content-Type": "image/jpeg"}
        )

        if getattr(camera, "view_first_idle", False) is True and not want_hd:
            jpg = await self.run_in_executor(
                self._load_cached_snapshot, camera, camera_identifier
            )
            if jpg is None:
                self.response_error(
                    HTTPStatus.NOT_FOUND,
                    reason="No cached snapshot available",
                )
                return
            await self.response_success(
                response=jpg, headers=await self._cached_picture_headers(camera)
            )
            return

        jpg = None
        try:
            if want_hd:
                jpg = await self.run_in_executor(self._snapshot_hd, camera)
                if jpg is None and camera.still_image_configured:
                    # Full-res still URL if mainstream grab unavailable.
                    width = self.request_arguments.get("width")
                    height = self.request_arguments.get("height")
                    self.request_arguments["width"] = None
                    self.request_arguments["height"] = None
                    try:
                        jpg = await self.run_in_executor(
                            self._snapshot_from_url, camera
                        )
                    finally:
                        self.request_arguments["width"] = width
                        self.request_arguments["height"] = height
                if jpg is None:
                    # Clean on-disk cache (never object_detector annotated stills).
                    jpg = await self.run_in_executor(
                        self._load_cached_snapshot, camera, camera_identifier
                    )
                    if jpg is not None:
                        get_path = getattr(camera, "get_cached_snapshot_path", None)
                        _cache = get_path() if callable(get_path) else None
                        if isinstance(
                            _cache, str
                        ) and "object_detector" in _cache.replace("\\", "/"):
                            jpg = None
                if jpg is None:
                    # Last resort: live decoded frame (clean, may be SD).
                    jpg = await self.run_in_executor(
                        self._snapshot_clean_memory, camera
                    )
            elif camera.still_image_configured:
                jpg = await self.run_in_executor(self._snapshot_from_url, camera)
            else:
                jpg = await self.run_in_executor(self._snapshot_from_memory, camera)
                if jpg is None:
                    if getattr(camera, "is_recording_only", False) is True:
                        await self._update_recorded_picture(camera)
                    no_cache_headers = await self._cached_picture_headers(camera)
                    jpg = await self.run_in_executor(
                        self._load_cached_snapshot, camera, camera_identifier
                    )
                    if jpg is None:
                        self.response_error(
                            HTTPStatus.NOT_FOUND,
                            reason="No cached snapshot available",
                        )
                        return
        except Exception:  # pylint: disable=broad-except
            LOGGER.exception(
                f"Error fetching camera snapshot for camera {camera_identifier}"
            )
            if camera.still_image[CONFIG_USE_LAST_SNAPSHOT_ON_ERROR]:
                jpg = CameraAPIHandler.camera_snapshots.get(camera_identifier, None)
        else:
            if camera.still_image[CONFIG_USE_LAST_SNAPSHOT_ON_ERROR]:
                CameraAPIHandler.camera_snapshots[camera_identifier] = jpg

        if jpg is None:
            self.response_error(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                reason="Could not fetch camera snapshot",
            )
            return

        await self.response_success(response=jpg, headers=no_cache_headers)
        return

    async def post_snapshot_cache(self, camera_identifier: str) -> None:
        """Persist browser-captured preview JPEG for View-First idle cards."""
        camera = await self.run_in_executor(self._get_camera, camera_identifier)
        if not camera:
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason=f"Camera {camera_identifier} not found",
            )
            return

        body = self.request.body or b""
        if len(body) > _MAX_SNAPSHOT_CACHE_BYTES:
            self.response_error(
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                reason="Snapshot exceeds 2 MiB limit",
            )
            return

        if len(body) < len(_JPEG_SOI_MAGIC) or body[:2] != _JPEG_SOI_MAGIC:
            self.response_error(
                HTTPStatus.BAD_REQUEST,
                reason="Snapshot payload must be a valid JPEG image",
            )
            return

        await self.run_in_executor(camera.cache_latest_snapshot, body)
        CameraAPIHandler.camera_snapshots[camera_identifier] = body
        await self.response_success(
            response={"success": True, "cached": True, "bytes": len(body)}
        )

    async def post_save_picture(self, camera_identifier: str) -> None:
        """Allow a user to save the picture they see, and note it in the log.

        The browser has the picture already. It is the one the user wants, not one
        that is taken a moment later.
        """
        camera = await self.run_in_executor(
            lambda: self._get_camera(camera_identifier, failed=True)
        )
        if not camera:
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason=f"Camera {camera_identifier} not found",
            )
            return
        taken_at = time.strftime("%Y-%m-%d_%H-%M-%S")
        name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", camera.name).strip(" ._")
        await self.response_success(
            response={"filename": f"{name or camera_identifier}_{taken_at}.jpg"}
        )

    async def get_camera_endpoint(self, camera_identifier: str) -> None:
        """Return camera."""
        camera = self._get_camera(
            camera_identifier, failed=self.request_arguments["failed"]
        )
        if not camera:
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason=f"Camera {camera_identifier} not found",
            )
            return

        await self.response_success(response=camera.as_dict())
        return

    async def post_start_camera(self, camera_identifier: str) -> None:
        """Start camera."""
        camera = self._get_camera(camera_identifier, failed=False)
        if not camera:
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason=f"Camera {camera_identifier} not found",
            )
            return

        nvr = self.get_nvr(camera_identifier)
        if not nvr:
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason=f"NVR for camera {camera_identifier} not found",
            )
            return

        if camera.is_on:
            await self.response_success()
            return

        await self.run_in_executor(camera.start_camera)
        await self.response_success()
        return

    async def post_stop_camera(self, camera_identifier: str) -> None:
        """Stop camera."""
        camera = self._get_camera(camera_identifier, failed=False)
        if not camera:
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason=f"Camera {camera_identifier} not found",
            )
            return

        nvr = self.get_nvr(camera_identifier)
        if not nvr:
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason=f"NVR for camera {camera_identifier} not found",
            )
            return

        if not camera.is_on:
            await self.response_success()
            return

        await self.run_in_executor(camera.stop_camera)
        await self.response_success()
        return

    async def post_manual_recording(self, camera_identifier: str) -> None:
        """Start/stop manual recording."""
        camera = self._get_camera(camera_identifier, failed=False)
        if not camera:
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason=f"Camera {camera_identifier} not found",
            )
            return None

        nvr = self.get_nvr(camera_identifier)
        if not nvr:
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason=f"NVR for camera {camera_identifier} not found",
            )
            return None

        if not camera.is_on or not camera.connected:
            self.response_error(
                HTTPStatus.BAD_REQUEST,
                reason="Camera is off or disconnected",
            )
            return None

        async def wait_for_recording_start(timeout: int = 5) -> bool:
            """Wait for recording to start."""
            start_time = time.time()
            while True:
                if time.time() - start_time > timeout:
                    return False

                if (
                    nvr.camera.is_recording
                    and nvr.camera.recorder.active_recording
                    and (
                        nvr.camera.recorder.active_recording.trigger_type
                        == TriggerTypes.MANUAL
                    )
                ):
                    return True
                await asyncio.sleep(0.1)

        async def wait_for_recording_stop(timeout: int = 5) -> bool:
            """Wait for recording to stop."""
            start_time = time.time()
            while True:
                if time.time() - start_time > timeout:
                    return False

                if not nvr.camera.is_recording:
                    return True
                await asyncio.sleep(0.1)

        action = self.json_body["action"]
        if action == "start":
            duration = self.json_body.get("duration", None)
            manual_recording = ManualRecording(duration=duration)
            await self.run_in_executor(nvr.start_manual_recording, manual_recording)
            if await wait_for_recording_start():
                await self.response_success()
                return None
            return self.response_error(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                reason="Failed to start manual recording",
            )

        if action == "stop":
            await self.run_in_executor(nvr.stop_manual_recording)
            if await wait_for_recording_stop():
                await self.response_success()
                return None
            return self.response_error(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                reason="Failed to stop manual recording",
            )

        self.response_error(
            HTTPStatus.BAD_REQUEST,
            reason="Invalid action specified",
        )
        return None

    async def post_notifications(self, camera_identifier: str) -> None:
        """Pause or resume notifications for a camera."""
        camera = self._get_camera(camera_identifier, failed=False)
        if not camera:
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason=f"Camera {camera_identifier} not found",
            )
            return

        await self.run_in_executor(set_notifications_paused, camera, self.json_body)
        await self.response_success()
