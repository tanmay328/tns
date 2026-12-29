"""Recording settings, directory browser, camera overrides, and playback API."""

from __future__ import annotations

import dataclasses
import json
import logging
import os
import re
from http import HTTPStatus
from typing import TYPE_CHECKING, Any

import voluptuous as vol

from tns.components.storage.const import TIER_SUBCATEGORY_SEGMENTS
from tns.components.detr.object_detector import trigger_warmup
from tns.components.webserver.api.handlers import BaseAPIHandler
from tns.components.webserver.auth import Role
from tns.components.webserver.permissions import PLAYBACK_VIEW
from tns.components.yolo.const import (
    DEFAULT_CPU_THREADS,
    DEFAULT_INFERENCE_CONCURRENCY,
)
from tns.components.yolo.object_detector import trigger_yolo_warmup
from tns.const import CONFIG_PATH
from tns.domains.camera.const import DOMAIN as CAMERA_DOMAIN
from tns.exceptions import DomainNotRegisteredError
from tns.helpers.ai_info import ai_status
from tns.helpers.ai_models import is_free_model
from tns.helpers.filesystem_browser import (
    browse_directory,
    create_directory_safe,
    open_native_directory_dialog,
    open_native_directory_in_explorer,
)
from tns.helpers.platform import get_default_data_dir
from tns.helpers.recording_config import (
    ALLOWED_PLAYBACK_SPEEDS,
    ALLOWED_PLAYBACK_TABS,
    SLOW_NETWORK_ACTIONS,
    ai_models_for_page,
    get_playback_summary,
    get_recording_settings,
    get_slow_network_settings,
    measure_ai_models,
    save_playback_settings,
    save_slow_network_settings,
    update_camera_recording_override,
    update_recording_settings,
)
from tns.helpers.recording_space import recording_space
from tns.helpers.schema_serializer import json_safe
from tns.reload import reload_config

if TYPE_CHECKING:
    from collections.abc import Callable

    from tns import TNS

LOGGER = logging.getLogger(__name__)


def _non_bool_int(min_value: int = 0) -> Callable[[Any], int]:
    """Return a Voluptuous validator accepting non-boolean integers >= min_value."""

    def _validate(value: Any) -> int:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise vol.Invalid("Value must be an integer")
        if isinstance(value, float) and not value.is_integer():
            raise vol.Invalid("Value must be an integer")
        int_val = int(value)
        if int_val < min_value:
            raise vol.Invalid(f"Value must be >= {min_value}")
        return int_val

    return _validate


def _validate_playback_speed(value: Any) -> int | float:
    """Validate playback speed against ALLOWED_PLAYBACK_SPEEDS, rejecting bools."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise vol.Invalid(
            f"default_playback_speed must be one of {ALLOWED_PLAYBACK_SPEEDS}"
        )
    for allowed in ALLOWED_PLAYBACK_SPEEDS:
        if float(value) == float(allowed):
            return allowed
    raise vol.Invalid(
        f"default_playback_speed must be one of {ALLOWED_PLAYBACK_SPEEDS}"
    )


CREATE_DIRECTORY_SCHEMA = vol.Schema(
    {
        vol.Required("parent_path"): vol.All(str, vol.Length(min=1, max=1024)),
        vol.Required("folder_name"): vol.All(str, vol.Length(min=1, max=255)),
    }
)

PLAYBACK_SETTINGS_SCHEMA = vol.Schema(
    {
        vol.Optional("default_tab"): vol.All(
            str,
            lambda val: val.strip().lower(),
            vol.In(ALLOWED_PLAYBACK_TABS),
        ),
        vol.Optional("default_playback_speed"): _validate_playback_speed,
        vol.Optional("lookback_adjust"): bool,
        vol.Optional("group_cameras"): bool,
        vol.Optional("show_mode_banner"): bool,
    }
)

_COMMON_PROFILE_FIELDS = {
    vol.Optional("mode"): vol.Maybe(str),
    vol.Optional("mode_label"): vol.Maybe(str),
    vol.Optional("recording_format"): vol.Maybe(str),
    vol.Optional("recorder"): dict,
    vol.Optional("continuous_recording"): vol.Maybe(bool),
    vol.Optional("lookback"): vol.Maybe(_non_bool_int(min_value=0)),
    vol.Optional("idle_timeout"): vol.Maybe(_non_bool_int(min_value=0)),
    vol.Optional("max_recording_time"): vol.Maybe(_non_bool_int(min_value=0)),
    vol.Optional("create_event_clip"): vol.Maybe(bool),
    vol.Optional("save_thumbnail"): vol.Maybe(bool),
    vol.Optional("motion_detector"): dict,
    vol.Optional("yolo"): dict,
    vol.Optional("analytics"): dict,
    vol.Optional("schedule"): dict,
}

COMPUTE_SETTINGS_SCHEMA = vol.Schema(
    {
        vol.Optional("apply_recommended"): bool,
        vol.Optional("prefs"): dict,
        vol.Optional("global_ai_device"): vol.Maybe(str),
        vol.Optional("ffmpeg_hwaccel"): vol.Maybe(str),
        vol.Optional("components"): dict,
    }
)

RECORDING_SETTINGS_SCHEMA = vol.Schema(
    {
        **_COMMON_PROFILE_FIELDS,
        vol.Optional("apply_to_all_cameras"): bool,
        vol.Optional("preserve_camera_analytics"): bool,
        vol.Optional("storage"): dict,
        vol.Optional("recorder_path"): str,
        vol.Optional("snapshots_path"): str,
        vol.Optional("sync_snapshots_path"): bool,
        vol.Optional("snapshots_same_as_recorder"): bool,
        vol.Optional("playback"): PLAYBACK_SETTINGS_SCHEMA,
        vol.Optional("compute"): COMPUTE_SETTINGS_SCHEMA,
    }
)

BROWSE_NATIVE_DIRECTORY_SCHEMA = vol.Schema(
    {
        vol.Optional("initial_dir"): vol.Maybe(str),
        vol.Optional("path"): vol.Maybe(str),
    }
)

OPEN_NATIVE_DIRECTORY_SCHEMA = vol.Schema(
    {
        vol.Optional("camera_identifier"): vol.Maybe(str),
        vol.Optional("path"): vol.Maybe(str),
    }
)

_CAMERA_ID_RE = re.compile(r"^[A-Za-z0-9_]+$")

SLOW_NETWORK_SCHEMA = vol.Schema(
    {
        vol.Optional("action"): vol.In(SLOW_NETWORK_ACTIONS),
        vol.Optional("full_quality"): [vol.All(str, vol.Match(_CAMERA_ID_RE))],
    }
)

CAMERA_RECORDING_SCHEMA = vol.Schema(
    {
        **_COMMON_PROFILE_FIELDS,
        vol.Optional("reset_to_defaults"): bool,
    }
)

YOLO_WARMUP_SCHEMA = vol.Schema(
    {
        vol.Optional("model_path"): vol.Maybe(str),
        vol.Optional("device"): vol.Maybe(str),
    }
)


def _get_current_storage_path(vis: TNS, config_path: str) -> str | None:
    """Return configured recorder path safely for directory picker quick paths."""
    try:
        settings = get_recording_settings(vis, config_path)
    except (OSError, ValueError, TypeError, KeyError):
        return None
    storage = settings.get("storage")
    if isinstance(storage, dict):
        rec_path = storage.get("recorder_path")
        return str(rec_path) if rec_path else None
    return None


def _resolve_open_native_target(
    vis: TNS,
    config_path: str,
    camera_identifier: str | None,
    requested_path: str | None,
) -> str:
    """Resolve the target directory for POST /recording/directories/open-native."""
    if camera_identifier:
        recorder_path = os.path.normpath(
            _get_current_storage_path(vis, config_path) or get_default_data_dir()
        )
        camera_segments_dir = os.path.join(
            recorder_path, TIER_SUBCATEGORY_SEGMENTS, camera_identifier
        )
        if os.path.isdir(camera_segments_dir):
            return camera_segments_dir
        return recorder_path

    if requested_path:
        return requested_path

    return os.path.normpath(
        _get_current_storage_path(vis, config_path) or get_default_data_dir()
    )


def _format_reload_errors_text(errors: list[Any]) -> str:
    """Join reload error messages into a readable summary string."""
    messages = [
        str(err.get("message"))
        for err in errors
        if isinstance(err, dict) and err.get("message")
    ]
    return "; ".join(messages) if messages else "Config reload failed"


class RecordingAPIHandler(BaseAPIHandler):
    """Handler for recording configuration, filesystem browser, and playback APIs."""

    routes = [
        {
            "path_pattern": r"/recording/directories/browse-native",
            "supported_methods": ["POST"],
            "method": "post_browse_native_directory_endpoint",
            "requires_role": [Role.ADMIN],
        },
        {
            "requires_role": [Role.ADMIN],
            "path_pattern": r"/recording/directories/open-native",
            "supported_methods": ["POST"],
            "method": "post_open_native_directory_endpoint",
        },
        {
            "path_pattern": r"/recording/directories/create",
            "supported_methods": ["POST"],
            "method": "post_create_directory_endpoint",
            "requires_role": [Role.ADMIN],
            "json_body_schema": CREATE_DIRECTORY_SCHEMA,
        },
        {
            "path_pattern": r"/recording/directories",
            "supported_methods": ["GET"],
            "method": "get_directories_endpoint",
            "requires_role": [Role.ADMIN],
            "request_arguments_schema": vol.Schema({vol.Optional("path"): str}),
        },
        {
            "path_pattern": r"/recording/settings",
            "supported_methods": ["GET"],
            "method": "get_settings_endpoint",
            "requires_role": [Role.ADMIN],
        },
        {
            "path_pattern": r"/recording/settings",
            "supported_methods": ["PUT"],
            "method": "put_settings_endpoint",
            "requires_role": [Role.ADMIN],
            "json_body_schema": RECORDING_SETTINGS_SCHEMA,
        },
        {
            "path_pattern": r"/recording/cameras/(?P<camera_identifier>[A-Za-z0-9_]+)",
            "supported_methods": ["PUT"],
            "method": "put_camera_recording_endpoint",
            "requires_role": [Role.ADMIN],
            "json_body_schema": CAMERA_RECORDING_SCHEMA,
        },
        {
            "requires_permission": [PLAYBACK_VIEW],
            "path_pattern": r"/recording/playback",
            "supported_methods": ["GET"],
            "method": "get_playback_endpoint",
        },
        {
            "path_pattern": r"/recording/playback",
            "supported_methods": ["PUT"],
            "method": "put_playback_endpoint",
            "requires_role": [Role.ADMIN],
            "json_body_schema": PLAYBACK_SETTINGS_SCHEMA,
        },
        {
            "path_pattern": r"/recording/space",
            "supported_methods": ["GET"],
            "method": "get_space_endpoint",
            "requires_role": [Role.ADMIN],
        },
        {
            "path_pattern": r"/recording/slow_network",
            "supported_methods": ["GET"],
            "method": "get_slow_network_endpoint",
            "requires_role": [Role.ADMIN],
        },
        {
            "path_pattern": r"/recording/slow_network",
            "supported_methods": ["PUT"],
            "method": "put_slow_network_endpoint",
            "requires_role": [Role.ADMIN],
            "json_body_schema": SLOW_NETWORK_SCHEMA,
        },
        {
            "path_pattern": r"/recording/yolo/warmup",
            "supported_methods": ["POST"],
            "method": "post_yolo_warmup_endpoint",
            "requires_role": [Role.ADMIN],
            "json_body_schema": YOLO_WARMUP_SCHEMA,
        },
        {
            "path_pattern": r"/recording/yolo/status",
            "supported_methods": ["GET"],
            "method": "get_yolo_status_endpoint",
            "requires_role": [Role.ADMIN],
        },
        {
            "path_pattern": r"/recording/ai/models",
            "supported_methods": ["GET"],
            "method": "get_ai_models_endpoint",
            "requires_role": [Role.ADMIN],
        },
        {
            "path_pattern": r"/recording/ai/measure",
            "supported_methods": ["POST"],
            "method": "post_ai_measure_endpoint",
            "requires_role": [Role.ADMIN],
        },
    ]

    def _browse_with_current_storage(self, path: str | None) -> dict[str, Any]:
        """Browse filesystem path including current storage quick-access entry."""
        current_storage_path = _get_current_storage_path(self._vis, CONFIG_PATH)
        return browse_directory(path, current_storage_path=current_storage_path)

    async def _reload_and_extract(self) -> tuple[bool, bool, list[Any]]:
        """Reload configuration and return (success, restart_required, errors)."""
        reload_result = await self.run_in_executor(reload_config, self._vis)
        raw_errors = getattr(reload_result, "errors", None)
        if isinstance(raw_errors, list):
            errors = json_safe(
                [
                    dataclasses.asdict(err) if dataclasses.is_dataclass(err) else err
                    for err in raw_errors
                ]
            )
        else:
            errors = []
        success = getattr(reload_result, "success", True) is not False
        restart_required = getattr(reload_result, "restart_required", False) is True
        return success, restart_required, errors

    async def get_directories_endpoint(self) -> None:
        """Browse server directories and mounted drives/roots."""
        path = self.request_arguments.get("path")
        try:
            result = await self.run_in_executor(self._browse_with_current_storage, path)
        except (ValueError, NotADirectoryError) as error:
            self.response_error(HTTPStatus.BAD_REQUEST, reason=str(error))
            return
        except FileNotFoundError as error:
            self.response_error(HTTPStatus.NOT_FOUND, reason=str(error))
            return
        except PermissionError as error:
            self.response_error(HTTPStatus.FORBIDDEN, reason=str(error))
            return
        except OSError as error:
            LOGGER.error("Failed browsing directory '%s': %s", path, error)
            self.response_error(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                reason="Failed to browse directory",
            )
            return

        await self.response_success(response=result)

    async def post_create_directory_endpoint(self) -> None:
        """Create a subdirectory safely under parent_path."""
        try:
            result = await self.run_in_executor(
                create_directory_safe,
                self.json_body["parent_path"],
                self.json_body["folder_name"],
            )
        except (ValueError, NotADirectoryError) as error:
            self.response_error(HTTPStatus.BAD_REQUEST, reason=str(error))
            return
        except FileNotFoundError as error:
            self.response_error(HTTPStatus.NOT_FOUND, reason=str(error))
            return
        except PermissionError as error:
            self.response_error(HTTPStatus.FORBIDDEN, reason=str(error))
            return
        except OSError as error:
            LOGGER.error("Failed creating directory: %s", error, exc_info=True)
            self.response_error(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                reason="Failed to create directory",
            )
            return

        await self.response_success(status=HTTPStatus.CREATED, response=result)

    async def post_browse_native_directory_endpoint(self) -> None:
        """Open the host OS native folder picker dialog for recording storage."""
        initial_dir: str | None = None
        raw_body = (self.request.body or b"").strip()
        if raw_body:
            try:
                parsed = json.loads(raw_body)
            except json.JSONDecodeError:
                self.response_error(
                    HTTPStatus.BAD_REQUEST,
                    reason="Invalid JSON in request body",
                )
                return
            try:
                validated = BROWSE_NATIVE_DIRECTORY_SCHEMA(parsed)
            except vol.Invalid as error:
                self.response_error(HTTPStatus.BAD_REQUEST, reason=str(error))
                return
            initial_dir = validated.get("initial_dir") or validated.get("path")

        if not initial_dir:
            initial_dir = await self.run_in_executor(
                _get_current_storage_path, self._vis, CONFIG_PATH
            )

        try:
            result = await self.run_in_executor(
                open_native_directory_dialog, initial_dir
            )
        except ValueError as error:
            self.response_error(HTTPStatus.BAD_REQUEST, reason=str(error))
            return
        except OSError as error:
            LOGGER.error("Failed opening native folder picker: %s", error)
            self.response_error(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                reason="Failed to open native folder picker",
            )
            return

        await self.response_success(response=result)

    async def post_open_native_directory_endpoint(self) -> None:
        """Open the recordings folder (or camera subfolder) in the host OS explorer."""
        camera_identifier: str | None = None
        requested_path: str | None = None

        raw_body = (self.request.body or b"").strip()
        if raw_body:
            try:
                parsed = json.loads(raw_body)
            except json.JSONDecodeError:
                self.response_error(
                    HTTPStatus.BAD_REQUEST,
                    reason="Invalid JSON in request body",
                )
                return
            try:
                validated = OPEN_NATIVE_DIRECTORY_SCHEMA(parsed)
            except vol.Invalid as error:
                self.response_error(HTTPStatus.BAD_REQUEST, reason=str(error))
                return

            raw_cam = validated.get("camera_identifier")
            if isinstance(raw_cam, str) and raw_cam.strip():
                camera_identifier = raw_cam.strip()
            raw_path = validated.get("path")
            if isinstance(raw_path, str) and raw_path.strip():
                requested_path = raw_path.strip()

        is_admin = not self.current_user or self.current_user.role == Role.ADMIN

        if camera_identifier is not None:
            if not _CAMERA_ID_RE.match(camera_identifier):
                self.response_error(
                    HTTPStatus.BAD_REQUEST,
                    reason=f"Invalid camera_identifier '{camera_identifier}'",
                )
                return
            if (
                not is_admin
                and self.current_user is not None
                and self.current_user.assigned_cameras is not None
                and camera_identifier not in self.current_user.assigned_cameras
            ):
                self.response_error(
                    HTTPStatus.FORBIDDEN,
                    reason=f"Access denied for camera '{camera_identifier}'",
                )
                return
        elif requested_path is not None and not is_admin:
            self.response_error(
                HTTPStatus.FORBIDDEN,
                reason="Only admins can open arbitrary directory paths",
            )
            return

        target_dir = await self.run_in_executor(
            _resolve_open_native_target,
            self._vis,
            CONFIG_PATH,
            camera_identifier,
            requested_path,
        )

        try:
            result = await self.run_in_executor(
                open_native_directory_in_explorer, target_dir
            )
        except ValueError as error:
            self.response_error(HTTPStatus.BAD_REQUEST, reason=str(error))
            return
        except OSError as error:
            LOGGER.error("Failed opening native file explorer: %s", error)
            self.response_error(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                reason="Failed to open native file explorer",
            )
            return

        await self.response_success(response=result)

    async def get_settings_endpoint(self) -> None:
        """Return active recording modes, storage tiers, per-camera config, playback."""
        try:
            settings = await self.run_in_executor(
                get_recording_settings, self._vis, CONFIG_PATH
            )
        except OSError as error:
            LOGGER.error("Failed loading recording settings: %s", error, exc_info=True)
            self.response_error(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                reason="Failed to read recording settings",
            )
            return
        await self.response_success(response=settings)

    async def put_settings_endpoint(self) -> None:
        """Validate, save, and reload global recording and storage settings."""
        try:
            update_result = await self.run_in_executor(
                update_recording_settings,
                self._vis,
                CONFIG_PATH,
                self.json_body,
            )
        except (ValueError, TypeError, KeyError) as error:
            self.response_error(HTTPStatus.BAD_REQUEST, reason=str(error))
            return
        except OSError as error:
            LOGGER.error("Failed saving recording settings: %s", error, exc_info=True)
            self.response_error(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                reason="Failed writing recording configuration",
            )
            return

        reload_success, reload_restart, reload_errors = await self._reload_and_extract()
        restart_required = bool(reload_restart or update_result["storage_changed"])

        if not reload_success:
            await self.response_success(
                status=HTTPStatus.BAD_REQUEST,
                response={
                    "status": HTTPStatus.BAD_REQUEST,
                    "success": False,
                    "restart_required": restart_required,
                    "storage_changed": update_result["storage_changed"],
                    "settings": update_result["settings"],
                    "errors": reload_errors,
                    "error": _format_reload_errors_text(reload_errors),
                },
            )
            return

        await self.response_success(
            response={
                "success": True,
                "restart_required": restart_required,
                "storage_changed": update_result["storage_changed"],
                "settings": update_result["settings"],
                "errors": reload_errors,
            }
        )

    async def put_camera_recording_endpoint(self, camera_identifier: str) -> None:
        """Update and hot-reload recording overrides for a single camera."""
        try:
            update_result = await self.run_in_executor(
                update_camera_recording_override,
                self._vis,
                CONFIG_PATH,
                camera_identifier,
                self.json_body,
            )
        except KeyError:
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason=f"Camera '{camera_identifier}' not found in configuration",
            )
            return
        except (ValueError, TypeError) as error:
            self.response_error(HTTPStatus.BAD_REQUEST, reason=str(error))
            return
        except OSError as error:
            LOGGER.error(
                "Failed saving camera recording settings for %s: %s",
                camera_identifier,
                error,
                exc_info=True,
            )
            self.response_error(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                reason="Failed writing camera recording configuration",
            )
            return

        reload_success, reload_restart, reload_errors = await self._reload_and_extract()
        restart_required = bool(
            reload_restart or update_result.get("restart_required", False)
        )

        if not reload_success:
            await self.response_success(
                status=HTTPStatus.BAD_REQUEST,
                response={
                    "status": HTTPStatus.BAD_REQUEST,
                    "success": False,
                    "camera_identifier": update_result["camera_identifier"],
                    "camera": update_result["camera"],
                    "restart_required": restart_required,
                    "storage_continuous_enabled": update_result[
                        "storage_continuous_enabled"
                    ],
                    "settings": update_result["settings"],
                    "errors": reload_errors,
                    "error": _format_reload_errors_text(reload_errors),
                },
            )
            return

        await self.response_success(
            response={
                "success": True,
                "camera_identifier": update_result["camera_identifier"],
                "camera": update_result["camera"],
                "restart_required": restart_required,
                "storage_continuous_enabled": update_result[
                    "storage_continuous_enabled"
                ],
                "settings": update_result["settings"],
                "errors": reload_errors,
            }
        )

    async def get_playback_endpoint(self) -> None:
        """Return playback defaults and sanitized recording mode/retention summary."""
        try:
            summary_payload = await self.run_in_executor(
                get_playback_summary, self._vis, CONFIG_PATH
            )
        except OSError as error:
            LOGGER.error("Failed loading playback summary: %s", error, exc_info=True)
            self.response_error(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                reason="Failed to read playback settings",
            )
            return
        await self.response_success(response=summary_payload)

    async def put_playback_endpoint(self) -> None:
        """Save playback defaults without triggering config reload or restart."""
        try:
            await self.run_in_executor(
                save_playback_settings, self._vis, self.json_body
            )
            summary_payload = await self.run_in_executor(
                get_playback_summary, self._vis, CONFIG_PATH
            )
        except (ValueError, TypeError) as error:
            self.response_error(HTTPStatus.BAD_REQUEST, reason=str(error))
            return
        except OSError as error:
            LOGGER.error("Failed saving playback settings: %s", error, exc_info=True)
            self.response_error(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                reason="Failed writing playback settings",
            )
            return

        await self.response_success(
            response={
                "success": True,
                "playback": summary_payload["playback"],
                "summary": summary_payload["summary"],
                "restart_required": False,
            }
        )

    def _slow_network_response(self, settings: dict[str, Any]) -> dict[str, Any]:
        """Add which cameras can not follow the settings."""
        try:
            cameras = self._vis.get_registered_identifiers(CAMERA_DOMAIN)
        except DomainNotRegisteredError:
            cameras = {}
        return {
            **settings,
            "without_sub_stream": sorted(
                identifier
                for identifier, camera in cameras.items()
                if not camera.can_record_sub_stream
            ),
        }

    async def get_slow_network_endpoint(self) -> None:
        """Return what happens when the network is too slow for the main streams."""
        settings = await self.run_in_executor(get_slow_network_settings, self._vis)
        await self.response_success(response=self._slow_network_response(settings))

    async def put_slow_network_endpoint(self) -> None:
        """Save what to do when the network is too slow. It applies at once."""
        try:
            settings = await self.run_in_executor(
                save_slow_network_settings, self._vis, self.json_body
            )
        except OSError as error:
            LOGGER.error("Failed saving slow network settings: %s", error)
            self.response_error(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                reason="Failed writing slow network settings",
            )
            return
        await self.response_success(response=self._slow_network_response(settings))

    async def get_space_endpoint(self) -> None:
        """Return what an estimate of the space for 24/7 recordings needs."""
        space = await self.run_in_executor(recording_space, self._vis, CONFIG_PATH)
        await self.response_success(response=space)

    def _start_yolo_warmup(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Resolve model/device defaults and trigger background YOLO warmup."""
        settings = get_recording_settings(self._vis, CONFIG_PATH)
        yolo_cfg = settings.get("yolo") or {}
        raw_model = payload.get("model_path")
        model_path = (
            raw_model.strip()
            if isinstance(raw_model, str) and raw_model.strip()
            else yolo_cfg.get("model_path")
        )
        raw_device = payload.get("device")
        device = (
            raw_device.strip()
            if isinstance(raw_device, str) and raw_device.strip()
            else yolo_cfg.get("device")
        )
        if not device:
            compute_prefs = (settings.get("compute") or {}).get("prefs") or {}
            yolo_pref = (compute_prefs.get("components") or {}).get("yolo") or {}
            pref_dev = yolo_pref.get("device")
            if isinstance(pref_dev, str) and pref_dev.strip() and pref_dev != "inherit":
                device = pref_dev.strip()
            elif isinstance(compute_prefs.get("global_ai_device"), str):
                device = compute_prefs["global_ai_device"].strip() or None

        if is_free_model(model_path):
            return trigger_warmup(model_path, device, yolo_cfg.get("cpu_threads"))
        return trigger_yolo_warmup(
            self._vis,
            model_path=model_path,
            device=device,
            inference_concurrency=int(
                yolo_cfg.get("inference_concurrency") or DEFAULT_INFERENCE_CONCURRENCY
            ),
            cpu_threads=yolo_cfg.get("cpu_threads") or DEFAULT_CPU_THREADS,
        )

    async def post_yolo_warmup_endpoint(self) -> None:
        """Start background YOLO warmup immediately when YOLO is enabled in Settings."""
        status_payload = await self.run_in_executor(
            self._start_yolo_warmup, self.json_body
        )
        await self.response_success(response=status_payload)

    async def get_yolo_status_endpoint(self) -> None:
        """Return live YOLO model warmup and active pool state."""
        status_payload = await self.run_in_executor(ai_status, self._vis)
        await self.response_success(response=status_payload)

    async def get_ai_models_endpoint(self) -> None:
        """Return the AI models, and how many cameras each can handle on this PC."""
        models = await self.run_in_executor(ai_models_for_page, self._vis, CONFIG_PATH)
        await self.response_success(response=models)

    async def post_ai_measure_endpoint(self) -> None:
        """Try all AI models on this PC in the background."""
        await self.run_in_executor(measure_ai_models, self._vis, CONFIG_PATH)
        models = await self.run_in_executor(ai_models_for_page, self._vis, CONFIG_PATH)
        await self.response_success(response=models, status=HTTPStatus.ACCEPTED)
