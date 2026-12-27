"""Alerts API handler."""

from __future__ import annotations

import logging
from http import HTTPStatus
from typing import TYPE_CHECKING, Any, cast

import voluptuous as vol

from tns.components.webserver.api.handlers import BaseAPIHandler
from tns.components.webserver.auth import Role
from tns.components.webserver.permissions import LIVE_VIEW
from tns.helpers.alert_monitor import DATA_ALERT_MONITOR, as_dict
from tns.helpers.alerts import CAMERA_KINDS
from tns.helpers.notifications import alert_channels, send_alert
from tns.helpers.recording_config import (
    DISK_ACTIONS,
    MAX_DISK_RESERVE_GB,
    OFFLINE_SECONDS,
    get_alert_settings,
    save_alert_settings,
)

if TYPE_CHECKING:
    from tns.helpers.alert_monitor import AlertMonitor

LOGGER = logging.getLogger(__name__)

MAX_ALERTS = 200

SETTINGS_SCHEMA = vol.Schema(
    {
        vol.Optional("offline_after_seconds"): vol.All(
            int, vol.Range(min=OFFLINE_SECONDS[0], max=OFFLINE_SECONDS[1])
        ),
        vol.Optional("channels"): [str],
        vol.Optional("disk_action"): vol.In(DISK_ACTIONS),
        vol.Optional("disk_reserve_gb"): vol.Maybe(
            vol.All(vol.Any(int, float), vol.Range(min=1, max=MAX_DISK_RESERVE_GB))
        ),
    }
)


class AlertsAPIHandler(BaseAPIHandler):
    """Handler for API calls related to alerts."""

    routes = [
        {
            "requires_permission": [LIVE_VIEW],
            "path_pattern": r"/alerts",
            "supported_methods": ["GET"],
            "method": "get_alerts",
            "request_arguments_schema": vol.Schema(
                {
                    vol.Optional("limit", default=50): vol.All(
                        vol.Coerce(int), vol.Range(min=1, max=MAX_ALERTS)
                    ),
                }
            ),
        },
        {
            "requires_role": [Role.ADMIN],
            "path_pattern": r"/alerts/settings",
            "supported_methods": ["GET"],
            "method": "get_settings",
        },
        {
            "requires_role": [Role.ADMIN],
            "path_pattern": r"/alerts/settings",
            "supported_methods": ["PUT"],
            "method": "put_settings",
            "json_body_schema": SETTINGS_SCHEMA,
        },
        {
            "requires_role": [Role.ADMIN],
            "path_pattern": r"/alerts/test",
            "supported_methods": ["POST"],
            "method": "post_test",
        },
        {
            "requires_role": [Role.ADMIN],
            "path_pattern": r"/alerts/(?P<alert_id>[0-9]+)/dismiss",
            "supported_methods": ["POST"],
            "method": "post_dismiss",
        },
    ]

    async def get_alerts(self) -> None:
        """Return the open alerts and the newest ones that are over.

        Only administrators can do something about a full drive. Others see the
        cameras that they may see.
        """
        monitor = cast("AlertMonitor | None", self._vis.data.get(DATA_ALERT_MONITOR))
        limit = cast("int", self.request_arguments["limit"])
        allowed: set[str] | None = None
        is_admin = not self.current_user or self.current_user.role == Role.ADMIN
        if not is_admin and self.current_user.assigned_cameras is not None:
            allowed = set(self.current_user.assigned_cameras)
        alerts = (
            await self.run_in_executor(monitor.recent, MAX_ALERTS) if monitor else []
        )
        visible = [
            as_dict(alert, allowed)
            for alert in alerts
            if is_admin
            or (
                alert.kind in CAMERA_KINDS
                and (allowed is None or not allowed.isdisjoint(alert.subjects))
            )
        ]
        await self.response_success(response={"alerts": visible[:limit]})

    async def post_dismiss(self, alert_id: str) -> None:
        """Close an alert that only tells what happened."""
        monitor = cast("AlertMonitor | None", self._vis.data.get(DATA_ALERT_MONITOR))
        if monitor is None or not await self.run_in_executor(
            monitor.dismiss, int(alert_id)
        ):
            self.response_error(HTTPStatus.NOT_FOUND, reason="No such alert is open")
            return
        await self.response_success()

    def _settings_response(self, settings: dict[str, Any]) -> dict[str, Any]:
        """Add the channels that can be used."""
        return {**settings, "available_channels": alert_channels(self._vis)}

    async def get_settings(self) -> None:
        """Return when and where alerts are sent."""
        settings = await self.run_in_executor(get_alert_settings, self._vis)
        await self.response_success(response=self._settings_response(settings))

    async def put_settings(self) -> None:
        """Save when and where alerts are sent. It applies at once."""
        try:
            settings = await self.run_in_executor(
                save_alert_settings, self._vis, self.json_body
            )
        except OSError as error:
            LOGGER.error("Failed saving the alert settings: %s", error)
            self.response_error(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                reason="Failed writing the alert settings",
            )
            return
        await self.response_success(response=self._settings_response(settings))

    async def post_test(self) -> None:
        """Send a test message to all channels that are switched on."""
        settings = await self.run_in_executor(get_alert_settings, self._vis)
        sent = send_alert(
            self._vis,
            settings["channels"],
            {"kind": "test"},
            "Test alert",
            "TNS can reach you here when a camera fails or a drive gets full.",
        )
        await self.response_success(response={"channels": sent})
