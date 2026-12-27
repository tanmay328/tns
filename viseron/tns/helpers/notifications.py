"""Notification helpers."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Final

import voluptuous as vol

from tns.domains.camera.const import DOMAIN as CAMERA_DOMAIN
from tns.exceptions import DomainNotRegisteredError
from tns.helpers import utcnow

if TYPE_CHECKING:
    from tns import TNS
    from tns.domains.camera import AbstractCamera

LOGGER = logging.getLogger(__name__)

DATA_NOTIFICATION_CAMERAS: Final = "notification_cameras"
DATA_ALERT_CHANNELS: Final = "alert_channels"

# Sends the title and the text of an alert, and gets the rest of what is known
AlertSender = Callable[[str, str, dict[str, Any]], None]


def register_notification_cameras(
    vis: TNS, component: str, camera_identifiers: Iterable[str]
) -> None:
    """Register the cameras a notification component sends notifications for."""
    vis.data.setdefault(DATA_NOTIFICATION_CAMERAS, {})[component] = set(
        camera_identifiers
    )


def unregister_notification_cameras(vis: TNS, component: str) -> None:
    """Unregister the cameras of a notification component."""
    vis.data.get(DATA_NOTIFICATION_CAMERAS, {}).pop(component, None)


def register_alert_channel(vis: TNS, component: str, sender: AlertSender) -> None:
    """Offer a component as a place to send alerts to."""
    vis.data.setdefault(DATA_ALERT_CHANNELS, {})[component] = sender


def unregister_alert_channel(vis: TNS, component: str) -> None:
    """Withdraw a component that is unloaded."""
    vis.data.get(DATA_ALERT_CHANNELS, {}).pop(component, None)


def alert_channels(vis: TNS) -> list[str]:
    """Return the components that are set up and can send alerts."""
    return sorted(vis.data.get(DATA_ALERT_CHANNELS, {}))


def send_alert(
    vis: TNS, channels: Iterable[str], alert: dict[str, Any], title: str, message: str
) -> list[str]:
    """Send an alert to the chosen channels and return the ones that are set up.

    A service that does not answer must not delay the others, so all get a thread.
    """
    senders = vis.data.get(DATA_ALERT_CHANNELS, {})
    chosen = [channel for channel in channels if channel in senders]

    def send(channel: str) -> None:
        try:
            senders[channel](title, message, alert)
        except Exception:  # pylint: disable=broad-except
            LOGGER.exception("Could not send an alert with %s", channel)

    for channel in chosen:
        threading.Thread(
            target=send, args=(channel,), name=f"tns.alert.{channel}", daemon=True
        ).start()
    return chosen


def notifications_configured(vis: TNS, camera_identifier: str) -> bool:
    """Return if any notification component sends notifications for a camera."""
    return any(
        camera_identifier in camera_identifiers
        for camera_identifiers in vis.data.get(DATA_NOTIFICATION_CAMERAS, {}).values()
    )


def notifications_paused(vis: TNS, camera_identifier: str | None) -> bool:
    """Return if notifications for a camera are paused.

    Unknown cameras are never paused, so events without a camera still notify.
    """
    if camera_identifier is None:
        return False
    try:
        cameras = vis.get_registered_identifiers(CAMERA_DOMAIN)
    except DomainNotRegisteredError:
        return False
    camera = cameras.get(camera_identifier)
    if camera is None or not camera.notifications_paused:
        return False
    LOGGER.debug(f"Notifications for camera {camera_identifier} are paused, skipping")
    return True


def future_datetime(value: str) -> datetime:
    """Validate that value is a timezone aware ISO 8601 datetime in the future."""
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError) as error:
        raise vol.Invalid("Expected an ISO 8601 datetime") from error
    if parsed.tzinfo is None:
        raise vol.Invalid("Datetime must include a timezone")
    if parsed <= utcnow():
        raise vol.Invalid("Datetime must be in the future")
    return parsed


NOTIFICATIONS_SCHEMA = vol.Schema(
    vol.Any(
        {
            vol.Required("action"): vol.All(vol.Lower, "pause"),
            vol.Exclusive("duration", "pause_end"): vol.All(
                vol.Coerce(int), vol.Range(min=1)
            ),
            vol.Exclusive("until", "pause_end"): future_datetime,
        },
        {
            vol.Required("action"): vol.All(vol.Lower, "resume"),
        },
    )
)


def set_notifications_paused(camera: AbstractCamera, body: dict) -> None:
    """Pause or resume notifications for a camera from a request body."""
    if body["action"] == "resume":
        camera.resume_notifications()
        return
    until = body.get("until")
    if (duration := body.get("duration")) is not None:
        until = utcnow() + timedelta(seconds=duration)
    camera.pause_notifications(until)
