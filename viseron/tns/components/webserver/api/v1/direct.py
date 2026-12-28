"""Direct camera connection API: bulk add, stream detection and NVR migration."""

from __future__ import annotations

import base64
import copy
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from http import HTTPStatus
from typing import TYPE_CHECKING, Any

import voluptuous as vol
from ruamel.yaml.comments import CommentedMap

from tns.components.go2rtc.const import COMPONENT as GO2RTC_COMPONENT
from tns.components.mog2 import CAMERA_SCHEMA as MOG2_CAMERA_SCHEMA
from tns.components.webserver.api.handlers import BaseAPIHandler
from tns.components.webserver.api.v1.cameras import (
    _apply_camera_credentials,
    _insert_camera_entry,
    _load_config,
    apply_saved_connections,
)
from tns.components.webserver.auth import Role
from tns.const import CONFIG_PATH
from tns.helpers.camera_sources import (
    VALID_CONNECTIONS,
    load_camera_sources,
    record_camera_sources_safe,
)
from tns.helpers.direct_cameras import (
    grab_preview_jpeg,
    locate_channel_cameras,
    lookup_neighbor_mac,
)
from tns.helpers.direct_undo import (
    fill_in_logins,
    forget_snapshots,
    load_snapshots,
    recorder_of,
    remember_snapshots,
)
from tns.helpers.go2rtc_streams import make_substream_id
from tns.helpers.nvr_presets import (
    MAX_BULK_CAMERAS,
    detect_camera_rtsp,
    probe_camera_stream,
)
from tns.helpers.onvif_discovery import (
    _atomic_write_yaml,
    _ensure_commented_map,
    apply_onvif_camera_entries,
    parse_onvif_port,
    resolve_onvif_port,
)
from tns.helpers.onvif_encoder import (
    _load_secrets_map,
    _resolve_secret_value,
    resolve_device_credentials_from_config,
)
from tns.helpers.recording_config import (
    EDGE_MOTION_ENGINE,
    PC_MOTION_ENGINE,
    VALID_MOTION_ENGINES,
    VALID_RECORDING_FORMATS,
)
from tns.reload import reload_config

if TYPE_CHECKING:
    from tns import TNS

LOGGER = logging.getLogger(__name__)

_WORKERS = 4
_CONFIG_WRITE_LOCK = threading.Lock()

# Original config of migrated cameras, so a migration can be undone exactly. It holds
# the recorder's login, which must not be copied to another file on disk. What is saved
# for undoing after a restart is therefore without it, see tns.helpers.direct_undo.
_UNDO_LOCK = threading.Lock()
_UNDO_SNAPSHOTS: dict[str, dict[str, Any]] = {}

_HOST = vol.All(str, str.strip, vol.Match(r"^[A-Za-z0-9._:\-\[\]]{1,255}$"))
_PORT = vol.All(vol.Coerce(int), vol.Range(min=1, max=65535))
_PATH = vol.All(str, str.strip, vol.Length(min=1, max=512))
_SUBSTREAM_PATH = vol.All(str, str.strip, vol.Length(max=512))
_DEVICE = vol.Maybe(vol.Schema({str: vol.Maybe(vol.Any(str, int))}))
_ONVIF_PORT = vol.Any("auto", int, str)

BULK_CAMERA_SCHEMA = vol.Schema(
    {
        vol.Required("identifier"): vol.All(str, vol.Length(min=1, max=64)),
        vol.Required("name"): vol.All(str, vol.Length(min=1, max=128)),
        vol.Required("host"): _HOST,
        vol.Optional("port", default=554): _PORT,
        vol.Required("path"): _PATH,
        vol.Optional("substream_path", default=""): _SUBSTREAM_PATH,
        vol.Optional("username", default=""): str,
        vol.Optional("password", default=""): str,
        vol.Optional("enable_onvif", default=True): bool,
        vol.Optional("onvif_port", default="auto"): _ONVIF_PORT,
        vol.Optional("connection", default="onvif"): vol.In(VALID_CONNECTIONS),
        vol.Optional("device"): _DEVICE,
    }
)

BULK_ADD_SCHEMA = vol.Schema(
    {
        vol.Required("cameras"): vol.All(
            [BULK_CAMERA_SCHEMA], vol.Length(min=1, max=MAX_BULK_CAMERAS)
        ),
        vol.Optional("motion_detector", default="none"): vol.In(
            ["none", "background_subtractor", "mog2", "onvif"]
        ),
        vol.Optional("enable_yolo", default=False): bool,
        vol.Optional("trigger_motion_recording", default=False): vol.Maybe(bool),
        vol.Optional("continuous_recording"): vol.Maybe(bool),
        vol.Optional("recording_format"): vol.Maybe(vol.In(VALID_RECORDING_FORMATS)),
    }
)

DETECT_RTSP_SCHEMA = vol.Schema(
    {
        vol.Required("host"): _HOST,
        vol.Optional("port", default=554): _PORT,
        vol.Optional("username", default=""): str,
        vol.Optional("password", default=""): str,
        vol.Optional("brand", default=""): vol.All(str, vol.Length(max=128)),
        vol.Optional("path", default=""): _SUBSTREAM_PATH,
        vol.Optional("substream_path", default=""): _SUBSTREAM_PATH,
    }
)

# Either a camera TNS already has, or the address of one it does not.
PREVIEW_SCHEMA = vol.Schema(
    vol.Any(
        {vol.Required("identifier"): vol.Match(r"^[a-z0-9_]{1,64}$")},
        {
            vol.Required("host"): _HOST,
            vol.Optional("port", default=554): _PORT,
            vol.Required("path"): _PATH,
            vol.Optional("username", default=""): str,
            vol.Optional("password", default=""): str,
        },
    )
)

CHANNEL_SOURCES_SCHEMA = vol.Schema(
    {
        vol.Required("host"): _HOST,
        vol.Optional("http_port", default=80): _PORT,
    }
)

MIGRATE_SCHEMA = vol.Schema(
    {
        vol.Required("cameras"): vol.All(
            [
                vol.Schema(
                    {
                        vol.Required("identifier"): vol.Match(r"^[a-z0-9_]{1,64}$"),
                        vol.Required("host"): _HOST,
                        vol.Optional("port", default=554): _PORT,
                        vol.Required("path"): _PATH,
                        vol.Optional("substream_path", default=""): _SUBSTREAM_PATH,
                        vol.Optional("username", default=""): str,
                        vol.Optional("password", default=""): str,
                        vol.Optional("enable_onvif", default=True): bool,
                        vol.Optional("onvif_port", default="auto"): _ONVIF_PORT,
                        vol.Optional("connection", default="onvif"): vol.In(
                            VALID_CONNECTIONS
                        ),
                        vol.Optional("device"): _DEVICE,
                    }
                )
            ],
            vol.Length(min=1, max=MAX_BULK_CAMERAS),
        ),
    }
)

UNDO_SCHEMA = vol.Schema(
    {
        vol.Required("identifiers"): vol.All(
            [vol.Match(r"^[a-z0-9_]{1,64}$")],
            vol.Length(min=1, max=MAX_BULK_CAMERAS),
        ),
    }
)


def _camera_map(data: CommentedMap) -> dict[str, Any]:
    cameras = (data.get("ffmpeg") or {}).get("camera")
    return cameras if isinstance(cameras, dict) else {}


def _stream_key(host: Any, port: Any, path: Any) -> tuple[str, int, str]:
    return (
        str(host or "").strip().lower(),
        int(port or 554),
        "/" + str(path or "").strip().lstrip("/"),
    )


def _configured_streams(data: CommentedMap) -> dict[tuple[str, int, str], str]:
    """Map each configured (host, port, path) to its camera identifier."""
    return {
        _stream_key(cam.get("host"), cam.get("port"), cam.get("path")): str(cam_id)
        for cam_id, cam in _camera_map(data).items()
        if isinstance(cam, dict)
    }


def _prepare_camera(camera: dict[str, Any]) -> dict[str, Any]:
    """Resolve what needs the network (ONVIF port, MAC) before config is locked."""
    prepared = dict(camera)
    device = {k: v for k, v in (camera.get("device") or {}).items() if v}
    if not device.get("mac") and (mac := lookup_neighbor_mac(camera["host"])):
        device["mac"] = mac
    prepared["device"] = device
    if camera["enable_onvif"]:
        try:
            explicit_port = parse_onvif_port(camera["onvif_port"])
        except (TypeError, ValueError):
            return prepared  # Rejected with a reason when the entry is written.
        if explicit_port is None:
            prepared["onvif_port"] = resolve_onvif_port(
                camera["host"],
                port="auto",
                username=camera["username"],
                password=camera["password"],
            )
    return prepared


def _prepare_cameras(cameras: list[dict[str, Any]]) -> list[dict[str, Any]]:
    with ThreadPoolExecutor(max_workers=min(_WORKERS, len(cameras))) as pool:
        return list(pool.map(_prepare_camera, cameras))


def _source_entry(camera: dict[str, Any]) -> dict[str, Any]:
    return {
        "source_type": "camera",
        "connection": camera["connection"],
        "device": camera["device"],
    }


def _add_cameras_to_config(
    config_path: str, payload: dict[str, Any], vis: TNS | None = None
) -> dict[str, Any]:
    """Add many direct cameras in one save; a bad one is skipped, not fatal."""
    shared = {key: value for key, value in payload.items() if key != "cameras"}
    cameras = _prepare_cameras(payload["cameras"])

    added: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    sources: dict[str, dict[str, Any]] = {}
    with _CONFIG_WRITE_LOCK:
        yaml_rt, data = _load_config(config_path)
        streams = _configured_streams(data)
        for camera in cameras:
            key = _stream_key(camera["host"], camera["port"], camera["path"])
            reason = f"Already added as '{streams[key]}'" if key in streams else None
            result: dict[str, Any] = {}
            if reason is None:
                try:
                    result = _insert_camera_entry(data, {**shared, **camera}, vis)
                except (ValueError, FileExistsError) as error:
                    reason = str(error)
            if reason is not None:
                skipped.append(
                    {
                        "identifier": camera["identifier"],
                        "name": camera["name"],
                        "host": camera["host"],
                        "reason": reason,
                    }
                )
                continue
            streams[key] = result["identifier"]
            sources[result["identifier"]] = _source_entry(camera)
            added.append(
                {
                    "identifier": result["identifier"],
                    "name": result["name"],
                    "host": camera["host"],
                }
            )
        if added:
            _atomic_write_yaml(yaml_rt, data, config_path)
    record_camera_sources_safe(vis, sources)
    return {"added": added, "skipped": skipped}


_CONNECTION_KEYS = (
    "host",
    "port",
    "path",
    "stream_format",
    "substream",
    "username",
    "password",
)


def _node(data: CommentedMap, keys: tuple[str, ...]) -> dict[str, Any] | None:
    current: Any = data
    for key in keys:
        current = current.get(key) if isinstance(current, dict) else None
    return current if isinstance(current, dict) else None


def _motion_path(engine: str, identifier: str) -> tuple[str, ...]:
    return (engine, "motion_detector", "cameras", identifier)


def _uses_device_events(data: CommentedMap, identifier: str) -> bool:
    path = _motion_path(EDGE_MOTION_ENGINE, identifier)
    return identifier in (_node(data, path[:-1]) or {})


def _connection_paths(data: CommentedMap, identifier: str) -> list[tuple[str, ...]]:
    """List every config location that holds a camera's connection."""
    # Events of the recorder belong to the connection, and moving the camera may
    # replace them. An analysis on this PC does not depend on it.
    engines = (
        VALID_MOTION_ENGINES
        if _uses_device_events(data, identifier)
        else (EDGE_MOTION_ENGINE,)
    )
    return [
        *(("ffmpeg", "camera", identifier, key) for key in _CONNECTION_KEYS),
        ("onvif", "cameras", identifier),
        *(_motion_path(engine, identifier) for engine in engines),
        (GO2RTC_COMPONENT, "streams", identifier),
        (GO2RTC_COMPONENT, "streams", make_substream_id(identifier)),
    ]


def _snapshot_camera(
    data: CommentedMap, identifier: str
) -> dict[tuple[str, ...], tuple[bool, Any]]:
    """Copy a camera's connection only; its other settings may change later."""
    snapshot: dict[tuple[str, ...], tuple[bool, Any]] = {}
    for path in _connection_paths(data, identifier):
        node = _node(data, path[:-1]) or {}
        snapshot[path] = (path[-1] in node, copy.deepcopy(node.get(path[-1])))
    return snapshot


def _remove_and_prune(data: CommentedMap, path: tuple[str, ...]) -> None:
    """Delete an entry, then any parent block it leaves empty."""
    node = _node(data, path[:-1])
    if node is None or path[-1] not in node:
        return
    del node[path[-1]]
    if not node and len(path) > 1:
        _remove_and_prune(data, path[:-1])


def _restore_camera(
    data: CommentedMap, snapshot: dict[tuple[str, ...], tuple[bool, Any]]
) -> None:
    for path, (existed, value) in snapshot.items():
        if not existed:
            _remove_and_prune(data, path)
            continue
        node: Any = data
        for key in path[:-1]:
            if not isinstance(node.get(key), dict):
                node[key] = CommentedMap()
            node = node[key]
        node[path[-1]] = copy.deepcopy(value)


def _point_camera_at(data: CommentedMap, camera: dict[str, Any]) -> dict[str, Any]:
    """Switch one configured camera to a direct connection, keeping its ID."""
    identifier = camera["identifier"]
    entry = _camera_map(data)[identifier]
    # Clear the recorder's login and substream first: anything left behind would
    # be reused for the camera, including sending it the recorder's password.
    entry.pop("substream", None)
    entry["password"] = ""
    result = _apply_camera_credentials(
        data,
        identifier,
        {
            "host": camera["host"],
            "port": camera["port"],
            "path": camera["path"],
            "substream_path": camera["substream_path"],
            "stream_format": "rtsp",
            "username": camera["username"],
            "password": camera["password"],
        },
    )
    if not entry.get("password"):
        entry.pop("password", None)

    device_events = _uses_device_events(data, identifier)
    motion = _node(data, _motion_path(EDGE_MOTION_ENGINE, identifier)) or {}
    if motion:
        motion.pop("channel_token", None)
    if camera["enable_onvif"]:
        apply_onvif_camera_entries(
            data,
            [
                {
                    "identifier": identifier,
                    "port": camera["onvif_port"],
                    "username": camera["username"],
                    "password": camera["password"],
                }
            ],
            overwrite=True,
        )
    else:
        # Without ONVIF the camera cannot report motion, so this PC looks for it.
        _remove_and_prune(data, _motion_path(EDGE_MOTION_ENGINE, identifier))
        _remove_and_prune(data, ("onvif", "cameras", identifier))
        if device_events:
            understood = {str(key) for key in MOG2_CAMERA_SCHEMA.schema}
            node: Any = data
            for key in _motion_path(PC_MOTION_ENGINE, identifier)[:-1]:
                node = _ensure_commented_map(node, key)
            node[identifier] = CommentedMap(
                (key, value) for key, value in motion.items() if key in understood
            )
    result["motion_on_this_pc"] = device_events and not camera["enable_onvif"]
    return result


def _check_stream(camera: dict[str, Any]) -> str | None:
    """Return why a camera's stream cannot be used, or None when it plays."""
    probed = probe_camera_stream(
        camera["host"],
        camera["port"],
        camera["path"],
        camera["username"],
        camera["password"],
    )
    if probed["status"] == "online":
        return None
    return probed["error"] or "The camera's stream did not play"


def _migrate_cameras(
    config_path: str, cameras: list[dict[str, Any]], vis: TNS | None = None
) -> dict[str, Any]:
    """Move recorder channels to direct connections in one save.

    Each camera is checked on its own first, and one that does not play keeps
    its recorder connection.
    """
    with ThreadPoolExecutor(max_workers=min(_WORKERS, len(cameras))) as pool:
        errors = list(pool.map(_check_stream, cameras))
    playable = [
        cam for cam, error in zip(cameras, errors, strict=True) if error is None
    ]
    failed = [
        {"identifier": cam["identifier"], "reason": error}
        for cam, error in zip(cameras, errors, strict=True)
        if error is not None
    ]
    if not playable:
        return {"migrated": [], "failed": failed, "results": []}
    prepared = _prepare_cameras(playable)

    migrated: list[dict[str, Any]] = []
    results: list[dict[str, Any]] = []
    sources: dict[str, dict[str, Any]] = {}
    snapshots: dict[str, dict[str, Any]] = {}
    stored = load_camera_sources(vis)
    with _CONFIG_WRITE_LOCK:
        yaml_rt, data = _load_config(config_path)
        streams = _configured_streams(data)
        for camera in prepared:
            identifier = camera["identifier"]
            entry = _camera_map(data).get(identifier)
            key = _stream_key(camera["host"], camera["port"], camera["path"])
            reason = None
            if not isinstance(entry, dict):
                reason = "Camera is no longer configured"
            elif identifier in snapshots:
                reason = "Camera is listed twice"
            elif key in streams:
                reason = f"This camera is already used by '{streams[key]}'"
            else:
                try:
                    if camera["enable_onvif"]:
                        parse_onvif_port(camera["onvif_port"])
                except (TypeError, ValueError) as error:
                    reason = str(error)
            if reason:
                failed.append({"identifier": identifier, "reason": reason})
                continue

            previous = stored.get(identifier) or {}
            old_sub = entry.get("substream")
            sources[identifier] = {
                **_source_entry(camera),
                "migrated_from": {
                    "nvr_name": previous.get("nvr_name"),
                    "host": str(entry.get("host") or ""),
                    "port": str(entry.get("port") or ""),
                    "path": str(entry.get("path") or ""),
                    "substream_path": (
                        str(old_sub.get("path") or "")
                        if isinstance(old_sub, dict)
                        else ""
                    ),
                },
            }
            snapshots[identifier] = {
                "nodes": _snapshot_camera(data, identifier),
                "source": previous,
                "target": key,
            }
            result = _point_camera_at(data, camera)
            results.append(result)
            streams[key] = identifier
            migrated.append(
                {
                    "identifier": identifier,
                    "name": str(entry.get("name") or identifier),
                    "host": camera["host"],
                    "motion_on_this_pc": result["motion_on_this_pc"],
                }
            )
        if migrated:
            _atomic_write_yaml(yaml_rt, data, config_path)
    record_camera_sources_safe(vis, sources)
    with _UNDO_LOCK:
        _UNDO_SNAPSHOTS.update(snapshots)
        remember_snapshots(vis, snapshots, _load_secrets_map(config_path))
    return {"migrated": migrated, "failed": failed, "results": results}


def _undo_migration(
    config_path: str, identifiers: list[str], vis: TNS | None = None
) -> dict[str, Any]:
    """Put cameras back on their recorder exactly as they were configured."""
    with _UNDO_LOCK:
        snapshots = {
            cam_id: _UNDO_SNAPSHOTS[cam_id]
            for cam_id in identifiers
            if cam_id in _UNDO_SNAPSHOTS
        }
        saved = load_snapshots(vis, set(identifiers) - set(snapshots))
    snapshots |= saved
    failed = [
        {
            "identifier": cam_id,
            "reason": "Undo is no longer available for this camera",
        }
        for cam_id in identifiers
        if cam_id not in snapshots
    ]
    restored: list[str] = []
    results: list[dict[str, Any]] = []
    with _CONFIG_WRITE_LOCK:
        yaml_rt, data = _load_config(config_path)
        for cam_id, snapshot in snapshots.items():
            entry = _camera_map(data).get(cam_id)
            if not isinstance(entry, dict) or snapshot["target"] != _stream_key(
                entry.get("host"), entry.get("port"), entry.get("path")
            ):
                failed.append(
                    {
                        "identifier": cam_id,
                        "reason": "Camera was changed or removed after the move",
                    }
                )
                continue
            nodes = snapshot["nodes"]
            if cam_id in saved:
                nodes = fill_in_logins(
                    snapshot, cam_id, _camera_map(data), _load_secrets_map(config_path)
                )
            if nodes is None:
                failed.append(
                    {
                        "identifier": cam_id,
                        "reason": (
                            "TNS no longer knows the login of recorder "
                            f"{recorder_of(snapshot, cam_id)}. Add one of its "
                            "channels again, then move this camera back"
                        ),
                    }
                )
                continue
            _restore_camera(data, nodes)
            restored.append(cam_id)
        for cam_id in restored:
            streams = _node(data, (GO2RTC_COMPONENT, "streams")) or {}
            main = streams.get(cam_id)
            if not isinstance(main, list) or not main:
                continue
            sub_id = make_substream_id(cam_id)
            sub = streams.get(sub_id)
            results.append(
                {
                    "go2rtc": {
                        "identifier": cam_id,
                        "url": str(main[0]),
                        "sub_identifier": sub_id,
                        "sub_url": str(sub[0])
                        if isinstance(sub, list) and sub
                        else None,
                        "config": dict(data[GO2RTC_COMPONENT]),
                    }
                }
            )
        if restored:
            _atomic_write_yaml(yaml_rt, data, config_path)
    record_camera_sources_safe(
        vis,
        {
            cam_id: snapshots[cam_id]["source"] or {"source_type": "nvr"}
            for cam_id in restored
        },
    )
    with _UNDO_LOCK:
        for cam_id in restored:
            _UNDO_SNAPSHOTS.pop(cam_id, None)
        if restored:
            forget_snapshots(vis, restored)
    return {"restored": restored, "failed": failed, "results": results}


def _locate_channels(config_path: str, host: str, http_port: int) -> dict[str, Any]:
    _, data = _load_config(config_path)
    cameras = {
        str(cam_id): cam
        for cam_id, cam in _camera_map(data).items()
        if isinstance(cam, dict)
        and str(cam.get("host") or "").strip().lower() == host.lower()
    }
    if not cameras:
        raise KeyError(host)
    username, password, _port, _https = resolve_device_credentials_from_config(
        config_path, host
    )
    return locate_channel_cameras(
        host, cameras, username=username, password=password, http_port=http_port
    )


def _grab_configured_preview(config_path: str, identifier: str) -> bytes | None:
    """Grab a still through a camera's current connection.

    The regular snapshot endpoint has nothing to return for an idle camera.
    """
    _, data = _load_config(config_path)
    entry = _camera_map(data).get(identifier)
    if not isinstance(entry, dict) or entry.get("stream_format", "rtsp") != "rtsp":
        return None
    substream = entry.get("substream")
    stream = substream if isinstance(substream, dict) else entry
    secrets = _load_secrets_map(config_path)
    return grab_preview_jpeg(
        str(entry.get("host") or ""),
        int(stream.get("port") or entry.get("port") or 554),
        str(stream.get("path") or entry.get("path") or ""),
        _resolve_secret_value(entry.get("username"), secrets),
        _resolve_secret_value(entry.get("password"), secrets),
    )


class DirectAPIHandler(BaseAPIHandler):
    """Handler for cameras connected directly, without an NVR / DVR."""

    routes = [
        {
            "path_pattern": r"/direct/bulk",
            "supported_methods": ["POST"],
            "method": "post_bulk_endpoint",
            "requires_role": [Role.ADMIN],
            "json_body_schema": BULK_ADD_SCHEMA,
        },
        {
            "path_pattern": r"/direct/detect-rtsp",
            "supported_methods": ["POST"],
            "method": "post_detect_rtsp_endpoint",
            "requires_role": [Role.ADMIN],
            "json_body_schema": DETECT_RTSP_SCHEMA,
        },
        {
            "path_pattern": r"/direct/preview",
            "supported_methods": ["POST"],
            "method": "post_preview_endpoint",
            "requires_role": [Role.ADMIN],
            "json_body_schema": PREVIEW_SCHEMA,
        },
        {
            "path_pattern": r"/direct/channel-sources",
            "supported_methods": ["POST"],
            "method": "post_channel_sources_endpoint",
            "requires_role": [Role.ADMIN],
            "json_body_schema": CHANNEL_SOURCES_SCHEMA,
        },
        {
            "path_pattern": r"/direct/migrate",
            "supported_methods": ["POST"],
            "method": "post_migrate_endpoint",
            "requires_role": [Role.ADMIN],
            "json_body_schema": MIGRATE_SCHEMA,
        },
        {
            "path_pattern": r"/direct/migrate/undo",
            "supported_methods": ["POST"],
            "method": "post_undo_endpoint",
            "requires_role": [Role.ADMIN],
            "json_body_schema": UNDO_SCHEMA,
        },
    ]

    def _config_write_failed(self, error: OSError) -> None:
        LOGGER.error("Failed saving camera config: %s", error)
        self.response_error(
            HTTPStatus.INTERNAL_SERVER_ERROR,
            reason="Failed writing camera configuration",
        )

    async def post_bulk_endpoint(self) -> None:
        """Add many direct cameras in one save and one reload."""
        try:
            result = await self.run_in_executor(
                _add_cameras_to_config, CONFIG_PATH, self.json_body, self._vis
            )
        except OSError as error:
            self._config_write_failed(error)
            return
        if result["added"]:
            try:
                await self.run_in_executor(reload_config, self._vis)
            except Exception as error:  # pylint: disable=broad-except
                LOGGER.warning("Cameras saved, but config reload failed: %s", error)
        await self.response_success(
            status=HTTPStatus.CREATED if result["added"] else HTTPStatus.OK,
            response=result,
        )

    async def post_detect_rtsp_endpoint(self) -> None:
        """Find a playable RTSP path on a camera without usable ONVIF."""
        body = self.json_body
        result = await self.run_in_executor(
            lambda: detect_camera_rtsp(
                body["host"],
                body["port"],
                body["username"].strip(),
                body["password"],
                brand_hint=body["brand"],
                path=body["path"],
                substream_path=body["substream_path"],
            )
        )
        await self.response_success(response=result)

    async def post_preview_endpoint(self) -> None:
        """Return one still from a camera, whether or not it is added yet."""
        body = self.json_body
        if "identifier" in body:
            jpeg = await self.run_in_executor(
                _grab_configured_preview,
                CONFIG_PATH,
                body["identifier"],
                pool="media_api",
            )
        else:
            jpeg = await self.run_in_executor(
                grab_preview_jpeg,
                body["host"],
                body["port"],
                body["path"],
                body["username"].strip(),
                body["password"],
                pool="media_api",
            )
        image = (
            f"data:image/jpeg;base64,{base64.b64encode(jpeg).decode()}"
            if jpeg
            else None
        )
        await self.response_success(response={"image": image})

    async def post_channel_sources_endpoint(self) -> None:
        """List the cameras behind each configured channel of a recorder."""
        host = self.json_body["host"]
        try:
            result = await self.run_in_executor(
                _locate_channels, CONFIG_PATH, host, self.json_body["http_port"]
            )
        except KeyError:
            self.response_error(
                HTTPStatus.NOT_FOUND, reason=f"No channels found for device '{host}'"
            )
            return
        await self.response_success(response=result)

    async def post_migrate_endpoint(self) -> None:
        """Move recorder channels to direct camera connections."""
        try:
            result = await self.run_in_executor(
                _migrate_cameras, CONFIG_PATH, self.json_body["cameras"], self._vis
            )
        except OSError as error:
            self._config_write_failed(error)
            return
        results = result.pop("results")
        if result["migrated"]:
            await apply_saved_connections(self, self._vis, results)
        await self.response_success(response=result)

    async def post_undo_endpoint(self) -> None:
        """Put migrated cameras back on their recorder."""
        try:
            result = await self.run_in_executor(
                _undo_migration, CONFIG_PATH, self.json_body["identifiers"], self._vis
            )
        except OSError as error:
            self._config_write_failed(error)
            return
        results = result.pop("results")
        if result["restored"]:
            await apply_saved_connections(self, self._vis, results)
        await self.response_success(response=result)
