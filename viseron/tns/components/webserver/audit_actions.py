"""What the activity log says about every request that changes something.

Every route with POST, PUT or DELETE is listed here, or explicitly not recorded. A test
fails for routes that are missing, so nothing new can happen unseen.
"""

from __future__ import annotations

import datetime
import logging
from dataclasses import dataclass
from http import HTTPStatus
from typing import TYPE_CHECKING, Any, Final

from tns.domains.camera.const import DOMAIN as CAMERA_DOMAIN
from tns.exceptions import DomainNotRegisteredError
from tns.helpers.audit_log import (
    RESULT_FAILED,
    RESULT_OK,
    RESULT_REFUSED,
    AuditEntry,
    get_audit_log,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

    from tns import TNS
    from tns.components.webserver.auth import User
    from tns.components.webserver.request_handler import TNSRequestHandler

LOGGER = logging.getLogger(__name__)

SIGN_IN: Final = "sign_in"
WATCH: Final = "watch"
DOWNLOAD: Final = "download"
DELETE: Final = "delete"
LOCK: Final = "lock"
CAMERA: Final = "camera"
USER: Final = "user"
SETTINGS: Final = "settings"
SYSTEM: Final = "system"
ACTIONS: Final = (
    SIGN_IN,
    WATCH,
    DOWNLOAD,
    DELETE,
    LOCK,
    CAMERA,
    USER,
    SETTINGS,
    SYSTEM,
)
_MAX_TARGET: Final = 300


@dataclass(frozen=True)
class Request:
    """The parts of a request that say what it is about."""

    vis: TNS
    path: Mapping[str, Any]
    arguments: Mapping[str, Any]
    body: Any
    auth: Any

    def get(self, name: str) -> Any:
        """Return a value from the path, the arguments or the body."""
        for source in (self.path, self.arguments, self.body):
            if hasattr(source, "get") and source.get(name) is not None:
                return source.get(name)
        return None


@dataclass(frozen=True)
class Audited:
    """How a request is described. ``target`` must only return harmless values."""

    action: str
    description: str
    target: Callable[[Request], str] | None = None


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def format_period(start: Any, end: Any) -> str:
    """Return a period in the time of this PC."""
    if not _is_number(start):
        return ""
    try:
        first = datetime.datetime.fromtimestamp(start)
        last = datetime.datetime.fromtimestamp(end) if _is_number(end) else None
    except (OverflowError, OSError, ValueError):
        return ""
    text = first.strftime("%Y-%m-%d %H:%M:%S")
    if last is None:
        return f"from {text}"
    same_day = first.date() == last.date()
    return f"{text} to {last.strftime('%H:%M:%S' if same_day else '%Y-%m-%d %H:%M:%S')}"


def _time(request: Request, name: str) -> float | None:
    """Return a time. A request that was refused at once still has it as text."""
    try:
        return float(request.get(name))
    except (TypeError, ValueError):
        return None


def _period(request: Request) -> str:
    period = format_period(
        _time(request, "start_timestamp"), _time(request, "end_timestamp")
    )
    return period or str(request.get("date") or "")


def _lock(request: Request) -> str:
    parts = (_period(request), str(request.get("reason") or "").strip())
    return ": ".join(part for part in parts if part)


def _recording(request: Request) -> str:
    if number := request.get("recording_id"):
        return f"recording {number}"
    return _period(request) or "all recordings"


def _all_or_some(request: Request) -> str:
    return "" if request.get("camera_identifiers") else "all cameras"


def _changed(request: Request) -> str:
    """Name what was changed, without the values."""
    if not isinstance(request.body, dict):
        return ""
    return ", ".join(sorted(str(name).replace("_", " ") for name in request.body))


def _value(*names: str) -> Callable[[Request], str]:
    def target(request: Request) -> str:
        found = (request.get(name) for name in names)
        return ", ".join(str(value) for value in found if value not in (None, ""))

    return target


def _user(request: Request) -> str:
    users = getattr(request.auth, "users", None) or {}
    user = users.get(request.get("user_id"))
    return getattr(user, "username", None) or str(request.get("username") or "")


def _hosts(request: Request) -> str:
    cameras = request.get("cameras")
    return ", ".join(
        str(camera.get("host") or camera.get("ip"))
        for camera in (cameras if isinstance(cameras, list) else [])
        if isinstance(camera, dict) and (camera.get("host") or camera.get("ip"))
    )


_LIVE_VIEW = None
_ONLY_LOOKS = None
_NOT_BY_A_PERSON = None

API_ACTIONS: Final[dict[tuple[str, str], Audited | None]] = {
    ("Alerts", "put_settings"): Audited(SETTINGS, "Changed the alerts", _changed),
    ("Alerts", "post_test"): Audited(SETTINGS, "Sent a test alert"),
    ("Alerts", "post_dismiss"): Audited(SYSTEM, "Dismissed an alert"),
    ("Audit", "put_settings"): Audited(
        SETTINGS, "Changed how long the activity log is kept", _value("keep_days")
    ),
    ("Audit", "export"): Audited(DOWNLOAD, "Downloaded the activity log"),
    ("Auth", "auth_create"): Audited(USER, "Added a user", _user),
    ("Auth", "auth_delete"): Audited(USER, "Deleted a user", _user),
    ("Auth", "auth_login"): Audited(SIGN_IN, "Signed in"),
    ("Auth", "auth_logout"): Audited(SIGN_IN, "Signed out"),
    ("Auth", "auth_token"): _NOT_BY_A_PERSON,
    ("Auth", "auth_admin_change_password"): Audited(
        USER, "Set a new password for a user", _user
    ),
    ("Auth", "auth_update_user"): Audited(USER, "Changed a user", _user),
    ("Auth", "auth_access_request"): Audited(USER, "Asked for access"),
    ("Auth", "auth_approve_access_request"): Audited(
        USER, "Approved an access request"
    ),
    ("Auth", "auth_reject_access_request"): Audited(USER, "Rejected an access request"),
    ("Camera", "post_snapshot_cache"): _NOT_BY_A_PERSON,
    ("Camera", "post_save_picture"): Audited(DOWNLOAD, "Saved a live picture"),
    ("Camera", "post_start_camera"): Audited(CAMERA, "Switched a camera on"),
    ("Camera", "post_stop_camera"): Audited(CAMERA, "Switched a camera off"),
    ("Camera", "post_manual_recording"): Audited(
        CAMERA, "Manual recording", _value("action")
    ),
    ("Camera", "post_notifications"): Audited(CAMERA, "Changed the notifications"),
    ("Cameras", "post_cameras_endpoint"): Audited(CAMERA, "Added a camera"),
    ("Cameras", "put_device_credentials_endpoint"): Audited(
        CAMERA, "Changed the saved login of a device", _value("host")
    ),
    ("Cameras", "put_credentials_endpoint"): Audited(
        CAMERA, "Changed the saved login of a camera"
    ),
    ("Cameras", "post_retry_all_cameras_endpoint"): Audited(
        CAMERA, "Restarted the connection", _all_or_some
    ),
    ("Cameras", "post_retry_camera_endpoint"): Audited(
        CAMERA, "Restarted the connection"
    ),
    ("Cameras", "delete_orphaned_camera_endpoint"): Audited(
        DELETE, "Deleted all data of a removed camera"
    ),
    ("Cameras", "remove_cameras_endpoint"): Audited(CAMERA, "Removed cameras"),
    ("Cameras", "post_notifications_endpoint"): Audited(
        CAMERA, "Changed the notifications", _all_or_some
    ),
    ("Components", "update_component"): Audited(
        SETTINGS, "Changed a component", _value("component_name")
    ),
    ("Compreface", "update_subjects"): _NOT_BY_A_PERSON,
    ("Direct", "post_bulk_endpoint"): Audited(CAMERA, "Added cameras", _hosts),
    ("Direct", "post_detect_rtsp_endpoint"): _ONLY_LOOKS,
    ("Direct", "post_preview_endpoint"): _ONLY_LOOKS,
    ("Direct", "post_channel_sources_endpoint"): _ONLY_LOOKS,
    ("Direct", "post_migrate_endpoint"): Audited(
        CAMERA, "Moved cameras to a direct connection", _hosts
    ),
    ("Direct", "post_undo_endpoint"): Audited(
        CAMERA, "Moved cameras back to their recorder"
    ),
    ("Events", "post_events_amount_multiple"): _ONLY_LOOKS,
    ("Events", "post_events_dates_of_interest"): _ONLY_LOOKS,
    ("Hls", "get_recording_hls_playlist"): Audited(
        WATCH, "Watched recordings", _recording
    ),
    ("Hls", "get_hls_playlist_time_period"): Audited(
        WATCH, "Watched recordings", _period
    ),
    ("Locks", "post_lock"): Audited(LOCK, "Locked recordings", _lock),
    ("Locks", "delete_lock"): Audited(
        LOCK, "Unlocked recordings", lambda request: f"lock {request.get('lock_id')}"
    ),
    ("Nvr", "post_probe_endpoint"): _ONLY_LOOKS,
    ("Nvr", "post_bulk_endpoint"): Audited(
        CAMERA, "Added a recorder", _value("nvr_name", "host")
    ),
    ("Onboarding", "onboarding"): Audited(USER, "Created the first user", _user),
    ("Onvif", "discover"): _ONLY_LOOKS,
    ("Onvif", "get_profiles"): _ONLY_LOOKS,
    ("Onvif", "enable_all"): Audited(CAMERA, "Enabled ONVIF for all cameras"),
    ("Onvif", "get_encoders"): _ONLY_LOOKS,
    ("Onvif", "update_encoders"): Audited(
        CAMERA, "Changed the video settings of a device", _value("host")
    ),
    ("Onvif", "optimize_substreams"): Audited(CAMERA, "Optimized the sub streams"),
    ("Onvif", "optimize_substreams_native"): Audited(
        CAMERA, "Optimized the sub streams", _value("host")
    ),
    ("Profile", "put_profile_preferences"): _NOT_BY_A_PERSON,
    ("Profile", "put_profile_display_name"): Audited(USER, "Changed the own name"),
    ("Profile", "post_profile_access_tokens"): Audited(USER, "Created an access token"),
    ("Profile", "delete_profile_access_token"): Audited(
        USER, "Deleted an access token"
    ),
    ("Profile", "post_profile_revoke_all"): Audited(
        SIGN_IN, "Signed out on all devices"
    ),
    ("Proof", "post_check"): _ONLY_LOOKS,
    ("Provision", "post_scan_endpoint"): _ONLY_LOOKS,
    ("Provision", "post_find_moved_endpoint"): _ONLY_LOOKS,
    ("Provision", "post_activate_endpoint"): Audited(
        CAMERA, "Set the first password of cameras", _hosts
    ),
    ("Provision", "post_password_endpoint"): Audited(
        CAMERA, "Changed the password of cameras"
    ),
    ("Provision", "post_network_endpoint"): Audited(
        CAMERA, "Changed the address of cameras", _hosts
    ),
    ("Provision", "post_time_endpoint"): Audited(CAMERA, "Set the clock of cameras"),
    ("Provision", "post_adopt_endpoint"): Audited(
        CAMERA, "Took over the new address of cameras", _hosts
    ),
    ("Ptz", "post_move"): _LIVE_VIEW,
    ("Ptz", "post_stop"): _LIVE_VIEW,
    ("Ptz", "post_goto_preset"): _LIVE_VIEW,
    ("Ptz", "post_home"): _LIVE_VIEW,
    ("Recording", "post_browse_native_directory_endpoint"): _ONLY_LOOKS,
    ("Recording", "post_open_native_directory_endpoint"): Audited(
        SYSTEM, "Opened a recording folder on the TNS computer"
    ),
    ("Recording", "post_create_directory_endpoint"): Audited(
        SETTINGS, "Created a folder", _value("path")
    ),
    ("Recording", "put_settings_endpoint"): Audited(
        SETTINGS, "Changed the recording settings", _changed
    ),
    ("Recording", "put_camera_recording_endpoint"): Audited(
        SETTINGS, "Changed the recording settings of a camera", _changed
    ),
    ("Recording", "put_playback_endpoint"): Audited(
        SETTINGS, "Changed the playback settings", _changed
    ),
    ("Recording", "put_slow_network_endpoint"): Audited(
        SETTINGS, "Changed what happens on a slow network", _changed
    ),
    ("Recording", "post_yolo_warmup_endpoint"): _NOT_BY_A_PERSON,
    # Only measures, and changes nothing
    ("Recording", "post_ai_measure_endpoint"): _NOT_BY_A_PERSON,
    ("Recordings", "delete_all_recordings"): Audited(
        DELETE, "Deleted all recordings", _all_or_some
    ),
    ("Recordings", "delete_continuous_recordings_camera"): Audited(
        DELETE, "Deleted continuous recordings", _recording
    ),
    ("Recordings", "delete_recording"): Audited(
        DELETE, "Deleted recordings", _recording
    ),
    ("Recordings", "download_continuous_recording"): Audited(
        DOWNLOAD, "Downloaded a recording", _period
    ),
    ("Recordings", "export_tns_video"): Audited(
        DOWNLOAD, "Exported a recording as TNS Video", _period
    ),
    ("Recordings", "export_recording_tns_video"): Audited(
        DOWNLOAD, "Exported a recording as TNS Video", _recording
    ),
    ("Recordings", "reset_people_counter_api"): Audited(
        DELETE, "Reset the people counter"
    ),
    ("Timelapse", "get_timelapse_frames"): Audited(WATCH, "Watched a timelapse"),
    ("Tune", "update_camera_tune"): Audited(SETTINGS, "Tuned a camera"),
    # Named by the file that is fetched, see DownloadToken
    ("Download", "download"): Audited(DOWNLOAD, "Downloaded a file"),
}
for _kind, _name in (
    ("Device", "the device settings"),
    ("Imaging", "the picture settings"),
    ("Media", "the stream settings"),
    ("Ptz", "the PTZ settings"),
):
    for _method in ("put", "post", "delete"):
        if (_kind, _method) == ("Imaging", "delete"):
            continue
        API_ACTIONS[f"ActionsOnvif{_kind}", f"{_method}_onvif_{_kind.lower()}"] = (
            Audited(CAMERA, f"Changed {_name} of a camera", _value("action"))
        )

WEBSOCKET_ACTIONS: Final[dict[str, Audited]] = {
    "save_config": Audited(SETTINGS, "Saved config.yaml"),
    "reload_config": Audited(SETTINGS, "Reloaded config.yaml"),
    "restart_tns": Audited(SYSTEM, "Restarted TNS"),
}


WATCHED_FILE: Final = Audited(WATCH, "Watched recordings")


def find_action(handler: object, method: str | None) -> Audited | None:
    """Return how the log describes what a handler does."""
    name = type(handler).__name__.removesuffix("APIHandler")
    return API_ACTIONS.get((name, method or ""))


def camera_names(vis: TNS, identifiers: Iterable[Any]) -> dict[str, str]:
    """Return the names of cameras, or their identifiers if TNS does not know them."""
    try:
        known: dict[str, Any] = dict(vis.get_registered_identifiers(CAMERA_DOMAIN))
    except DomainNotRegisteredError:
        known = {}
    for identifier, entry in vis.domain_registry.get_failed(CAMERA_DOMAIN).items():
        known.setdefault(identifier, entry.error_instance)
    names = {}
    for value in identifiers:
        identifier = str(value)
        name = getattr(known.get(identifier), "name", None)
        names[identifier] = name if isinstance(name, str) else identifier
    return names


def _cameras_of(request: Request) -> dict[str, str]:
    found: dict[str, str] = {}
    if identifier := request.get("camera_identifier"):
        found |= camera_names(request.vis, [identifier])
    for name in ("camera_identifiers", "identifiers", "cameras"):
        values = request.get(name)
        if isinstance(values, str):
            values = [item.strip() for item in values.split(",") if item.strip()]
        if isinstance(values, dict):
            values = list(values)
        for value in values if isinstance(values, (list, tuple)) else ():
            if isinstance(value, str):
                found |= camera_names(request.vis, [value])
            elif isinstance(value, dict) and value.get("identifier"):
                identifier = str(value["identifier"])
                given = value.get("name")
                found[identifier] = (
                    given
                    if isinstance(given, str) and given
                    else camera_names(request.vis, [identifier])[identifier]
                )
    # A single new camera is named in its own body
    if not found and isinstance(request.body, dict) and request.body.get("identifier"):
        identifier = str(request.body["identifier"])
        found[identifier] = str(request.body.get("name") or identifier)
    return found


def addresses(handler: TNSRequestHandler) -> tuple[str | None, str | None]:
    """Return where a request comes from, and where a proxy says that it comes from."""
    context = getattr(handler.request.connection, "context", None)
    address = getattr(context, "address", None)
    peer = address[0] if isinstance(address, tuple) and address else None
    claimed = handler.request.remote_ip
    if not isinstance(peer, str):
        return claimed, None
    return peer, claimed if claimed != peer else None


def describe_request(
    vis: TNS,
    audited: Audited,
    *,
    path: Mapping[str, Any],
    arguments: Mapping[str, Any],
    body: Any,
    auth: Any,
) -> tuple[str, dict[str, str]]:
    """Return what a request is about, and its cameras by identifier."""
    request = Request(vis, path, arguments, body, auth)
    target = audited.target(request) if audited.target else ""
    return target[:_MAX_TARGET], _cameras_of(request)


def result_of(status: int) -> str:
    """Return how a request ended."""
    if status < HTTPStatus.BAD_REQUEST:
        return RESULT_OK
    if status in (HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN):
        return RESULT_REFUSED
    return RESULT_FAILED


def record(
    handler: TNSRequestHandler,
    vis: TNS,
    audited: Audited,
    *,
    user: User | None,
    target: str = "",
    cameras: dict[str, str] | None = None,
    result: str = RESULT_OK,
    description: str | None = None,
) -> None:
    """Add an entry. Never raises, because the action itself matters more."""
    try:
        log = get_audit_log(vis)
        if log is None:
            return
        address, forwarded_for = addresses(handler)
        entry = AuditEntry(
            action=audited.action,
            description=description or audited.description,
            user_name=user.username if user else None,
            user_role=user.role.value if user else None,
            address=address,
            forwarded_for=forwarded_for,
            target=target,
            cameras=cameras or {},
            result=result,
        )
        if audited.action == WATCH and result == RESULT_OK:
            log.record_watching(entry)
        else:
            log.record(entry)
    except Exception:  # pylint: disable=broad-except
        LOGGER.exception("Could not add to the activity log")
