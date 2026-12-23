"""Operator PTZ for the live view (move, zoom, stop, presets, home).

Preset create/delete and PTZ configuration stay Super Admin only under
``/actions/onvif/ptz``. Here every role holding ``live.ptz`` may steer the
cameras assigned to it; a camera without ONVIF PTZ answers 404 without touching
any other camera.
"""

from __future__ import annotations

import logging
from http import HTTPStatus
from typing import TYPE_CHECKING, Any

import voluptuous as vol

from tns.components.onvif.const import COMPONENT as ONVIF_COMPONENT
from tns.components.onvif.utils import to_dict
from tns.components.webserver.api.handlers import BaseAPIHandler
from tns.components.webserver.permissions import LIVE_PTZ

if TYPE_CHECKING:
    from tns.components.onvif.ptz import PTZ

LOGGER = logging.getLogger(__name__)

CAMERA = r"(?P<camera_identifier>[A-Za-z0-9_]+)"
Velocity = vol.All(vol.Coerce(float), vol.Range(min=-1.0, max=1.0))
# A held button sends one move; the camera stops on its own if the release
# (stop) is lost, so an operator can never leave a camera spinning.
MAX_MOVE_SECONDS = 10.0
DEFAULT_MOVE_SECONDS = 1.0


class PtzAPIHandler(BaseAPIHandler):
    """Live-view PTZ for operators."""

    routes = [
        {
            "requires_permission": [LIVE_PTZ],
            "path_pattern": rf"/ptz/{CAMERA}/presets",
            "supported_methods": ["GET"],
            "method": "get_presets",
        },
        {
            "requires_permission": [LIVE_PTZ],
            "path_pattern": rf"/ptz/{CAMERA}/move",
            "supported_methods": ["POST"],
            "method": "post_move",
            "json_body_schema": vol.Schema(
                {
                    vol.Optional("pan", default=0.0): Velocity,
                    vol.Optional("tilt", default=0.0): Velocity,
                    vol.Optional("zoom", default=0.0): Velocity,
                    vol.Optional("seconds", default=DEFAULT_MOVE_SECONDS): vol.All(
                        vol.Coerce(float), vol.Range(min=0.0, max=MAX_MOVE_SECONDS)
                    ),
                }
            ),
        },
        {
            "requires_permission": [LIVE_PTZ],
            "path_pattern": rf"/ptz/{CAMERA}/stop",
            "supported_methods": ["POST"],
            "method": "post_stop",
        },
        {
            "requires_permission": [LIVE_PTZ],
            "path_pattern": rf"/ptz/{CAMERA}/preset",
            "supported_methods": ["POST"],
            "method": "post_goto_preset",
            "json_body_schema": vol.Schema(
                {vol.Required("token"): vol.All(str, vol.Length(min=1))}
            ),
        },
        {
            "requires_permission": [LIVE_PTZ],
            "path_pattern": rf"/ptz/{CAMERA}/home",
            "supported_methods": ["POST"],
            "method": "post_home",
        },
    ]

    def _ptz_service(self, camera_identifier: str) -> PTZ | None:
        """Return the camera's PTZ service, or answer 404 and return None."""
        if self._get_camera(camera_identifier) is None:
            self.response_error(
                HTTPStatus.NOT_FOUND, reason=f"Camera {camera_identifier} not found"
            )
            return None
        onvif = self._vis.data.get(ONVIF_COMPONENT)
        service = onvif.get_ptz_service(camera_identifier) if onvif else None
        if service is None:
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason=f"PTZ is not available for camera {camera_identifier}",
            )
            return None
        return service

    async def _run(self, camera_identifier: str, action: str, call: Any) -> Any:
        try:
            return await call
        except Exception as error:  # noqa: BLE001
            LOGGER.warning(
                "PTZ %s failed for camera %s: %s", action, camera_identifier, error
            )
            self.response_error(
                HTTPStatus.BAD_GATEWAY,
                reason=f"The camera rejected the PTZ {action} command",
            )
            return None

    async def get_presets(self, camera_identifier: str) -> None:
        """List the camera's presets (token and name only)."""
        service = self._ptz_service(camera_identifier)
        if service is None:
            return
        presets = await self._run(camera_identifier, "presets", service.get_presets())
        if self._finished:
            return
        items = to_dict(presets) if presets else []
        if isinstance(items, dict):
            items = [items]
        await self.response_success(
            response={
                "presets": [
                    {
                        "token": str(item.get("token") or item.get("_token") or ""),
                        "name": str(item.get("Name") or item.get("name") or ""),
                    }
                    for item in items
                    if isinstance(item, dict)
                    and (item.get("token") or item.get("_token"))
                ]
            }
        )

    async def post_move(self, camera_identifier: str) -> None:
        """Pan/tilt/zoom at the given velocities for up to ``seconds``."""
        service = self._ptz_service(camera_identifier)
        if service is None:
            return
        body = self.json_body
        result = await self._run(
            camera_identifier,
            "move",
            service.continuous_move(
                x_velocity=body["pan"],
                y_velocity=body["tilt"],
                zoom_velocity=body["zoom"],
                seconds=body["seconds"],
            ),
        )
        if not self._finished:
            await self.response_success(response={"success": bool(result)})

    async def post_stop(self, camera_identifier: str) -> None:
        """Stop movement (falls back to a zero move for cameras without Stop)."""
        service = self._ptz_service(camera_identifier)
        if service is None:
            return
        try:
            result = await service.stop()
        except Exception:  # noqa: BLE001
            result = False
        if not result:
            result = await self._run(
                camera_identifier, "stop", service.continuous_move(0.0, 0.0, 0.0, 1.0)
            )
        if not self._finished:
            await self.response_success(response={"success": bool(result)})

    async def post_goto_preset(self, camera_identifier: str) -> None:
        """Move to a stored preset."""
        service = self._ptz_service(camera_identifier)
        if service is None:
            return
        result = await self._run(
            camera_identifier, "preset", service.goto_preset(self.json_body["token"])
        )
        if not self._finished:
            await self.response_success(response={"success": bool(result)})

    async def post_home(self, camera_identifier: str) -> None:
        """Move to the home position."""
        service = self._ptz_service(camera_identifier)
        if service is None:
            return
        result = await self._run(
            camera_identifier, "home", service.goto_home_position()
        )
        if not self._finished:
            await self.response_success(response={"success": bool(result)})
