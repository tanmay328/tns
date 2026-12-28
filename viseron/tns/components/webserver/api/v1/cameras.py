"""Cameras API Handler."""

from __future__ import annotations

import logging
import os
import re
from functools import partial
from http import HTTPStatus
from typing import TYPE_CHECKING, Any
from urllib.parse import quote, unquote, urlsplit

import requests
import voluptuous as vol
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap

from tns.components.go2rtc.const import COMPONENT as GO2RTC_COMPONENT
from tns.components.go2rtc.const import GO2RTC_API_URL
from tns.components.storage.orphaned_cameras import (
    OrphanedCameraError,
    OrphanedCameraUnavailableError,
    delete_orphaned_camera,
    get_orphaned_cameras,
)
from tns.components.webserver.api.handlers import BaseAPIHandler
from tns.components.webserver.auth import Role
from tns.components.webserver.permissions import LIVE_VIEW
from tns.const import CONFIG_PATH
from tns.helpers.camera_sources import (
    build_device_tree,
    collect_camera_hosts,
    load_camera_sources,
    record_camera_sources_safe,
    remove_camera_sources_safe,
    resolve_camera_source_types,
)
from tns.helpers.direct_undo import forget_snapshots, undoable_cameras
from tns.helpers.go2rtc_streams import (
    infer_substream_path,
    make_substream_id,
    with_time_limit,
)
from tns.helpers.notifications import (
    NOTIFICATIONS_SCHEMA,
    notifications_configured,
    set_notifications_paused,
)
from tns.helpers.onvif_discovery import (
    apply_onvif_camera_entries,
    parse_onvif_port,
    resolve_onvif_port,
)
from tns.helpers.recording_config import (
    VALID_RECORDING_FORMATS,
    apply_recording_defaults_to_camera,
    ensure_continuous_storage,
)
from tns.reload import reload_config, retry_camera_domains

if TYPE_CHECKING:
    from tns import TNS

LOGGER = logging.getLogger(__name__)

_CAMERA_ID_RE = re.compile(r"^[a-z0-9_]+$")

ADD_CAMERA_SCHEMA = vol.Schema(
    {
        vol.Required("identifier"): vol.All(str, vol.Length(min=1, max=64)),
        vol.Required("name"): vol.All(str, vol.Length(min=1, max=128)),
        vol.Required("host"): vol.All(str, vol.Length(min=1, max=255)),
        vol.Optional("port", default=554): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=65535)
        ),
        vol.Required("path"): vol.All(str, vol.Length(min=1, max=512)),
        vol.Optional("stream_format", default="rtsp"): vol.In(
            ["rtsp", "rtmp", "mjpeg"]
        ),
        vol.Optional("username", default=""): str,
        vol.Optional("password", default=""): str,
        vol.Optional("substream_path", default=""): str,
        vol.Optional("enable_go2rtc", default=True): bool,
        vol.Optional("motion_detector", default="none"): vol.In(
            ["none", "background_subtractor", "mog2", "onvif"]
        ),
        vol.Optional("enable_yolo", default=False): bool,
        vol.Optional("trigger_motion_recording", default=False): vol.Maybe(bool),
        vol.Optional("continuous_recording"): vol.Maybe(bool),
        vol.Optional("lookback"): vol.Maybe(
            vol.All(vol.Coerce(int), vol.Range(min=0, max=120))
        ),
        vol.Optional("idle_timeout"): vol.Maybe(
            vol.All(vol.Coerce(int), vol.Range(min=0, max=600))
        ),
        vol.Optional("create_event_clip"): vol.Maybe(bool),
        vol.Optional("recording_format"): vol.Maybe(vol.In(VALID_RECORDING_FORMATS)),
        vol.Optional("enable_onvif", default=True): bool,
        vol.Optional("onvif_port", default="auto"): vol.Any("auto", int, str),
        vol.Optional("onvif_username"): vol.Maybe(str),
        vol.Optional("onvif_password"): vol.Maybe(str),
    }
)


def remove_cameras_from_config(config_path: str, identifiers: list[str]) -> list[str]:
    """Remove camera identifiers from every section of config.yaml.

    Args:
        config_path: Path to config.yaml.
        identifiers: Camera identifiers to remove.

    Returns:
        Identifiers that were found and removed in ``ffmpeg``-style camera maps.
    """
    if not os.path.isfile(config_path):
        return []
    yaml_rt = YAML(typ="rt")
    yaml_rt.preserve_quotes = True
    with open(config_path, encoding="utf-8") as cfg_file:
        data = yaml_rt.load(cfg_file)
    if not isinstance(data, dict):
        return []

    ids = set(identifiers)
    removed: set[str] = set()

    def _prune(mapping: Any, track: bool = False) -> bool:
        if not isinstance(mapping, dict):
            return False
        pruned_any = False
        for cam_id in list(mapping.keys()):
            if cam_id in ids:
                del mapping[cam_id]
                pruned_any = True
                if track:
                    removed.add(cam_id)
        return pruned_any

    for comp_name in list(data.keys()):
        comp_cfg = data[comp_name]
        if not isinstance(comp_cfg, dict):
            continue
        if comp_name == "nvr":
            if _prune(comp_cfg) and not comp_cfg:
                del data[comp_name]
            continue
        if comp_name == "go2rtc":
            streams = comp_cfg.get("streams")
            sub_ids = {make_substream_id(cam_id) for cam_id in ids}
            pruned_main = _prune(streams)
            pruned_sub = False
            if isinstance(streams, dict):
                for sub_id in list(streams.keys()):
                    if sub_id in sub_ids:
                        del streams[sub_id]
                        pruned_sub = True
            if (
                (pruned_main or pruned_sub)
                and isinstance(streams, dict)
                and not streams
            ):
                del comp_cfg["streams"]
            continue

        comp_pruned = False
        if _prune(comp_cfg.get("camera"), track=True):
            comp_pruned = True
            if isinstance(comp_cfg.get("camera"), dict) and not comp_cfg["camera"]:
                del comp_cfg["camera"]
        if _prune(comp_cfg.get("cameras")):
            comp_pruned = True
            if isinstance(comp_cfg.get("cameras"), dict) and not comp_cfg["cameras"]:
                del comp_cfg["cameras"]
        for domain_name in list(comp_cfg.keys()):
            domain_cfg = comp_cfg[domain_name]
            if isinstance(domain_cfg, dict) and _prune(domain_cfg.get("cameras")):
                comp_pruned = True
                if (
                    isinstance(domain_cfg.get("cameras"), dict)
                    and not domain_cfg["cameras"]
                ):
                    del comp_cfg[domain_name]
        if comp_pruned and not comp_cfg:
            del data[comp_name]

    with open(config_path, "w", encoding="utf-8") as cfg_file:
        yaml_rt.dump(data, cfg_file)
    return sorted(removed)


def _build_stream_url(
    stream_format: str,
    host: str,
    port: int,
    path: str,
    username: str,
    password: str,
) -> str:
    """Build a properly percent-encoded stream URL for go2rtc."""
    scheme = "http" if stream_format == "mjpeg" else stream_format
    norm_path = path if path.startswith("/") else f"/{path}"
    auth = ""
    if username:
        enc_user = quote(username, safe="")
        enc_pass = quote(password, safe="")
        auth = f"{enc_user}:{enc_pass}@" if password else f"{enc_user}@"
    return f"{scheme}://{auth}{host}:{port}{norm_path}"


UPDATE_CREDENTIALS_SCHEMA = vol.Schema(
    {
        vol.Optional("host"): vol.All(str, vol.Length(min=1, max=255)),
        vol.Optional("port"): vol.All(vol.Coerce(int), vol.Range(min=1, max=65535)),
        vol.Optional("path"): vol.All(str, vol.Length(min=1, max=512)),
        vol.Optional("substream_path"): str,
        vol.Optional("stream_format"): vol.In(["rtsp", "rtmp", "mjpeg"]),
        vol.Optional("username"): str,
        # Empty/missing password keeps the stored one.
        vol.Optional("password", default=""): str,
    }
)


def _load_config(config_path: str) -> tuple[YAML, CommentedMap]:
    yaml_rt = YAML(typ="rt")
    yaml_rt.preserve_quotes = True
    if os.path.isfile(config_path):
        with open(config_path, encoding="utf-8") as cfg_file:
            raw = yaml_rt.load(cfg_file)
    else:
        raw = None
    return yaml_rt, (raw if isinstance(raw, CommentedMap) else CommentedMap(raw or {}))


def _get_camera_credentials(config_path: str, identifier: str) -> dict[str, Any]:
    """Return editable connection details (never the password)."""
    _, data = _load_config(config_path)
    cam = (data.get("ffmpeg") or {}).get("camera", {}).get(identifier)
    if not isinstance(cam, dict):
        raise KeyError(identifier)
    sub = cam.get("substream")
    substream_path = str(sub.get("path", "") or "") if isinstance(sub, dict) else ""
    return {
        "identifier": identifier,
        "name": str(cam.get("name", identifier)),
        "host": str(cam.get("host", "")),
        "port": int(cam.get("port", 554)),
        "path": str(cam.get("path", "")),
        "substream_path": substream_path,
        "stream_format": str(cam.get("stream_format", "rtsp")),
        "username": str(cam.get("username", "") or ""),
        "has_password": bool(cam.get("password")),
    }


def _update_camera_credentials(
    config_path: str, identifier: str, payload: dict[str, Any]
) -> dict[str, Any]:
    """Update camera connection details in config.yaml (comments preserved)."""
    yaml_rt, data = _load_config(config_path)
    result = _apply_camera_credentials(data, identifier, payload)
    with open(config_path, "w", encoding="utf-8") as cfg_file:
        yaml_rt.dump(data, cfg_file)
    return result


def _update_device_credentials(
    config_path: str, identifiers: list[str], payload: dict[str, Any]
) -> dict[str, Any]:
    """Apply one connection change to every channel of a device in one write.

    Channels missing from config are reported, never fatal, so one stale channel
    cannot block the change for the rest.
    """
    yaml_rt, data = _load_config(config_path)
    updated: list[dict[str, Any]] = []
    missing: list[str] = []
    for identifier in identifiers:
        try:
            updated.append(_apply_camera_credentials(data, identifier, payload))
        except KeyError:
            missing.append(identifier)
    if updated:
        with open(config_path, "w", encoding="utf-8") as cfg_file:
            yaml_rt.dump(data, cfg_file)
    return {"updated": updated, "missing": missing}


def _apply_camera_credentials(
    data: CommentedMap, identifier: str, payload: dict[str, Any]
) -> dict[str, Any]:
    """Mutate loaded config ``data`` with new connection details for one camera."""
    cam = (data.get("ffmpeg") or {}).get("camera", {}).get(identifier)
    if not isinstance(cam, dict):
        raise KeyError(identifier)

    for key in ("host", "port", "path", "stream_format"):
        if key in payload:
            value = payload[key]
            if key == "path":
                value = value.strip()
                value = value if value.startswith("/") else f"/{value}"
            elif key == "host":
                value = value.strip()
            cam[key] = value

    if "substream_path" in payload:
        raw_sub = str(payload["substream_path"] or "").strip()
        if raw_sub:
            norm_sub = raw_sub if raw_sub.startswith("/") else f"/{raw_sub}"
            sub_cfg = cam.get("substream")
            if not isinstance(sub_cfg, dict):
                sub_cfg = CommentedMap()
                cam["substream"] = sub_cfg
            sub_cfg["path"] = norm_sub
            if "port" not in sub_cfg:
                sub_cfg["port"] = int(cam.get("port", 554))
            if "stream_format" not in sub_cfg:
                sub_cfg["stream_format"] = str(cam.get("stream_format", "rtsp"))
        else:
            cam.pop("substream", None)

    streams = (data.get(GO2RTC_COMPONENT) or {}).get("streams") or {}
    existing_url = None
    if isinstance(streams.get(identifier), list) and streams[identifier]:
        existing_url = str(streams[identifier][0])

    if "username" in payload:
        username = payload["username"].strip()
        if username:
            cam["username"] = username
        else:
            cam.pop("username", None)
            cam.pop("password", None)
    username = str(cam.get("username", "") or "")

    new_password = payload.get("password", "")
    if new_password:
        cam["password"] = new_password
        password = new_password
    else:
        stored = cam.get("password")
        if isinstance(stored, str):
            password = stored
        elif existing_url:
            password = unquote(urlsplit(existing_url).password or "")
        else:
            password = ""

    go2rtc_cfg = None
    if identifier in streams:
        cam_format = str(cam.get("stream_format", "rtsp"))
        cam_host = str(cam["host"])
        cam_port = int(cam.get("port", 554))
        cam_path = str(cam["path"])
        streams[identifier] = [
            _build_stream_url(
                cam_format,
                cam_host,
                cam_port,
                cam_path,
                username,
                password,
            )
        ]
        sub_id = make_substream_id(identifier)
        sub_cfg_obj = cam.get("substream")
        explicit_sub_path = (
            str(sub_cfg_obj.get("path") or "").strip()
            if isinstance(sub_cfg_obj, dict)
            else ""
        )
        effective_sub_path = explicit_sub_path or (
            infer_substream_path(cam_path) if cam_format != "mjpeg" else ""
        )
        sub_url: str | None = None
        if effective_sub_path and effective_sub_path != cam_path:
            sub_port = (
                int(sub_cfg_obj.get("port", cam_port))
                if isinstance(sub_cfg_obj, dict)
                else cam_port
            )
            sub_format = (
                str(sub_cfg_obj.get("stream_format", cam_format))
                if isinstance(sub_cfg_obj, dict)
                else cam_format
            )
            sub_url = _build_stream_url(
                sub_format,
                cam_host,
                sub_port,
                effective_sub_path,
                username,
                password,
            )
            streams[sub_id] = [sub_url]
        elif sub_id in streams:
            del streams[sub_id]

        go2rtc_cfg = {
            "identifier": identifier,
            "url": streams[identifier][0],
            "sub_identifier": sub_id,
            "sub_url": sub_url,
            "config": dict(data[GO2RTC_COMPONENT]),
        }

    return {
        "identifier": identifier,
        "name": str(cam.get("name", identifier)),
        "go2rtc": go2rtc_cfg,
    }


def _push_go2rtc_stream(info: dict[str, Any]) -> None:
    """Hot-replace one camera's go2rtc stream (and substream) via its API."""
    requests.put(
        f"{GO2RTC_API_URL}/api/streams",
        params={"name": info["identifier"], "src": with_time_limit(info["url"])},
        timeout=5,
    )
    sub_id = info.get("sub_identifier")
    sub_url = info.get("sub_url")
    if sub_id and sub_url:
        requests.put(
            f"{GO2RTC_API_URL}/api/streams",
            params={"name": sub_id, "src": with_time_limit(sub_url)},
            timeout=5,
        )
    elif sub_id:
        requests.delete(
            f"{GO2RTC_API_URL}/api/streams",
            params={"src": sub_id},
            timeout=5,
        )


UPDATE_DEVICE_CREDENTIALS_SCHEMA = vol.Schema(
    {
        vol.Required("host"): vol.All(str, vol.Length(min=1, max=255)),
        vol.Optional("new_host"): vol.All(str, vol.Length(min=1, max=255)),
        vol.Optional("port"): vol.All(vol.Coerce(int), vol.Range(min=1, max=65535)),
        vol.Optional("username"): str,
        # Empty/missing password keeps each channel's stored one.
        vol.Optional("password", default=""): str,
    }
)


def _ensure_map(parent: CommentedMap, key: str) -> CommentedMap:
    """Ensure parent[key] is a mutable mapping and return it."""
    existing = parent.get(key)
    if not isinstance(existing, dict):
        new_map = CommentedMap()
        parent[key] = new_map
        return new_map
    return existing


def _insert_camera_entry(
    data: CommentedMap, payload: dict[str, Any], vis: TNS | None = None
) -> dict[str, Any]:
    """Insert a new camera into loaded config ``data`` (no file access).

    Raises before touching ``data`` when the camera is invalid or a duplicate,
    so a bulk caller can skip it and carry on with the rest.
    """
    identifier = payload["identifier"].strip().lower()
    if not _CAMERA_ID_RE.match(identifier):
        raise ValueError(
            "Camera identifier must contain only lowercase letters, digits, "
            "and underscores"
        )

    enable_onvif = bool(payload.get("enable_onvif", True))
    raw_onvif_port = payload.get("onvif_port", "auto")
    try:
        parse_onvif_port(raw_onvif_port)
    except TypeError as err:
        raise ValueError(str(err)) from err

    ffmpeg_cfg = _ensure_map(data, "ffmpeg")
    cameras_cfg = _ensure_map(ffmpeg_cfg, "camera")
    if identifier in cameras_cfg:
        raise FileExistsError(f"Camera '{identifier}' already exists in configuration")

    path = payload["path"].strip()
    if not path.startswith("/"):
        path = f"/{path}"

    stream_format = payload.get("stream_format", "rtsp")
    host = payload["host"].strip()
    port = int(payload.get("port", 554))
    username = payload.get("username", "").strip()
    password = payload.get("password", "")
    substream_path = payload.get("substream_path", "").strip()

    cam_entry = CommentedMap()
    cam_entry["name"] = payload["name"].strip()
    cam_entry["host"] = host
    cam_entry["port"] = port
    cam_entry["path"] = path
    if username:
        cam_entry["username"] = username
    if password:
        cam_entry["password"] = password
    cam_entry["stream_format"] = stream_format

    if substream_path:
        norm_sub = (
            substream_path if substream_path.startswith("/") else f"/{substream_path}"
        )
        sub_entry = CommentedMap()
        sub_entry["path"] = norm_sub
        sub_entry["port"] = port
        sub_entry["stream_format"] = stream_format
        cam_entry["substream"] = sub_entry

    cameras_cfg[identifier] = cam_entry

    nvr_cfg = _ensure_map(data, "nvr")
    nvr_cfg[identifier] = CommentedMap()

    motion_detector = payload.get("motion_detector", "none")
    effective_motion = (
        "mog2" if (motion_detector == "onvif" and not enable_onvif) else motion_detector
    )
    md_cam = None
    if effective_motion in ("background_subtractor", "mog2", "onvif"):
        md_root = _ensure_map(data, effective_motion)
        md_domain = _ensure_map(md_root, "motion_detector")
        md_cams = _ensure_map(md_domain, "cameras")
        md_cam = CommentedMap()
        md_cams[identifier] = md_cam

    enable_yolo = bool(payload.get("enable_yolo", False))
    yolo_domain = None
    yolo_cam = None
    if enable_yolo:
        yolo_root = _ensure_map(data, "yolo")
        yolo_domain = _ensure_map(yolo_root, "object_detector")
        yolo_cams = _ensure_map(yolo_domain, "cameras")
        yolo_cam = CommentedMap()
        yolo_cams[identifier] = yolo_cam

    apply_recording_defaults_to_camera(
        vis=vis,
        payload=payload,
        cam_entry=cam_entry,
        motion_detector=effective_motion,
        enable_yolo=enable_yolo,
        md_cam=md_cam,
        yolo_domain=yolo_domain,
        yolo_cam=yolo_cam,
    )
    if payload.get("continuous_recording") is None:
        rec_cfg = cam_entry.get("recorder")
        if not isinstance(rec_cfg, dict):
            rec_cfg = CommentedMap()
            cam_entry["recorder"] = rec_cfg
        if "continuous_recording" not in rec_cfg:
            rec_cfg["continuous_recording"] = False
    ensure_continuous_storage(vis, data, cam_entry)

    go2rtc_streams_updated = None
    if payload.get("enable_go2rtc", True):
        go2rtc_root = _ensure_map(data, "go2rtc")
        streams_cfg = _ensure_map(go2rtc_root, "streams")
        streams_cfg[identifier] = [
            _build_stream_url(stream_format, host, port, path, username, password)
        ]
        go2rtc_sub_path = (
            (substream_path if substream_path.startswith("/") else f"/{substream_path}")
            if substream_path
            else (infer_substream_path(path) if stream_format != "mjpeg" else "")
        )
        if go2rtc_sub_path and go2rtc_sub_path != path:
            streams_cfg[make_substream_id(identifier)] = [
                _build_stream_url(
                    stream_format, host, port, go2rtc_sub_path, username, password
                )
            ]
        go2rtc_streams_updated = dict(go2rtc_root)

    resolved_onvif_port: int | None = None
    if enable_onvif:
        raw_onvif_user = payload.get("onvif_username")
        onvif_username = (
            raw_onvif_user.strip()
            if isinstance(raw_onvif_user, str) and raw_onvif_user.strip()
            else username
        )
        raw_onvif_pass = payload.get("onvif_password")
        onvif_password = (
            raw_onvif_pass
            if isinstance(raw_onvif_pass, str) and raw_onvif_pass != ""
            else password
        )
        resolved_onvif_port = resolve_onvif_port(
            host,
            port=raw_onvif_port,
            username=onvif_username,
            password=onvif_password,
        )
        apply_onvif_camera_entries(
            data,
            [
                {
                    "identifier": identifier,
                    "port": resolved_onvif_port,
                    "username": onvif_username,
                    "password": onvif_password,
                }
            ],
            overwrite=True,
        )

    return {
        "identifier": identifier,
        "name": cam_entry["name"],
        "go2rtc_config": go2rtc_streams_updated,
        "onvif_enabled": enable_onvif,
        "onvif_port": resolved_onvif_port,
    }


def _add_camera_to_config(
    config_path: str, payload: dict[str, Any], vis: TNS | None = None
) -> dict[str, Any]:
    """Insert a new camera into config.yaml preserving comments and !secret tags."""
    yaml_rt, data = _load_config(config_path)
    result = _insert_camera_entry(data, payload, vis)

    config_dir = os.path.dirname(config_path)
    if config_dir:
        os.makedirs(config_dir, exist_ok=True)
    with open(config_path, "w", encoding="utf-8") as cfg_file:
        yaml_rt.dump(data, cfg_file)

    record_camera_sources_safe(
        vis,
        {result["identifier"]: {"source_type": "camera", "nvr_name": None}},
    )
    return result


def refresh_saved_streams(vis: TNS, results: list[dict[str, Any]]) -> None:
    """Hot-replace only these cameras' go2rtc streams; no go2rtc restart."""
    infos = [res["go2rtc"] for res in results if res.get("go2rtc") is not None]
    if not infos:
        return
    go2rtc = vis.data.get(GO2RTC_COMPONENT)
    if go2rtc is not None and hasattr(go2rtc, "_config"):
        go2rtc._config[GO2RTC_COMPONENT] = infos[-1]["config"]
        go2rtc._create_config()
    for info in infos:
        try:
            _push_go2rtc_stream(info)
        except requests.RequestException as error:
            LOGGER.warning("go2rtc update failed for %s: %s", info["identifier"], error)


async def apply_saved_connections(
    handler: BaseAPIHandler, vis: TNS, results: list[dict[str, Any]]
) -> None:
    """Hot-replace go2rtc streams for saved cameras, then reload config once."""
    try:
        await handler.run_in_executor(refresh_saved_streams, vis, results)
    except Exception as error:  # pylint: disable=broad-except
        LOGGER.warning("Credentials saved, but go2rtc update failed: %s", error)

    try:
        await handler.run_in_executor(reload_config, vis)
    except Exception as error:  # pylint: disable=broad-except
        LOGGER.warning("Credentials saved, but config reload failed: %s", error)


class CamerasAPIHandler(BaseAPIHandler):
    """Handler for API calls related to cameras."""

    routes = [
        {
            "requires_permission": [LIVE_VIEW],
            "path_pattern": r"/cameras",
            "supported_methods": ["GET"],
            "method": "get_cameras_endpoint",
        },
        {
            "path_pattern": r"/cameras",
            "supported_methods": ["POST"],
            "method": "post_cameras_endpoint",
            "requires_role": [Role.ADMIN],
            "json_body_schema": ADD_CAMERA_SCHEMA,
        },
        # Device routes must precede /cameras/<id>/credentials, which would
        # otherwise capture "devices" as a camera identifier.
        {
            "requires_role": [Role.ADMIN],
            "path_pattern": r"/cameras/devices",
            "supported_methods": ["GET"],
            "method": "get_devices_endpoint",
        },
        {
            "path_pattern": r"/cameras/devices/credentials",
            "supported_methods": ["PUT"],
            "method": "put_device_credentials_endpoint",
            "requires_role": [Role.ADMIN],
            "json_body_schema": UPDATE_DEVICE_CREDENTIALS_SCHEMA,
        },
        {
            "path_pattern": (
                r"/cameras/(?P<camera_identifier>[A-Za-z0-9_]+)/credentials"
            ),
            "supported_methods": ["GET"],
            "method": "get_credentials_endpoint",
            "requires_role": [Role.ADMIN],
        },
        {
            "path_pattern": (
                r"/cameras/(?P<camera_identifier>[A-Za-z0-9_]+)/credentials"
            ),
            "supported_methods": ["PUT"],
            "method": "put_credentials_endpoint",
            "requires_role": [Role.ADMIN],
            "json_body_schema": UPDATE_CREDENTIALS_SCHEMA,
        },
        {
            "path_pattern": r"/cameras/retry",
            "supported_methods": ["POST"],
            "method": "post_retry_all_cameras_endpoint",
            "requires_role": [Role.ADMIN],
        },
        {
            "path_pattern": r"/cameras/(?P<camera_identifier>[A-Za-z0-9_]+)/retry",
            "supported_methods": ["POST"],
            "method": "post_retry_camera_endpoint",
            "requires_role": [Role.ADMIN],
            "request_arguments_schema": vol.Schema(
                {vol.Optional("automatic", default=False): vol.Boolean()}
            ),
        },
        {
            "requires_permission": [LIVE_VIEW],
            "path_pattern": r"/cameras/failed",
            "supported_methods": ["GET"],
            "method": "get_failed_cameras_endpoint",
        },
        {
            "path_pattern": r"/cameras/orphaned",
            "supported_methods": ["GET"],
            "method": "get_orphaned_cameras_endpoint",
            "requires_role": [Role.ADMIN],
        },
        {
            "path_pattern": r"/cameras/orphaned/(?P<camera_identifier>[A-Za-z0-9_]+)",
            "supported_methods": ["DELETE"],
            "method": "delete_orphaned_camera_endpoint",
            "requires_role": [Role.ADMIN],
        },
        {
            "path_pattern": r"/cameras/remove",
            "supported_methods": ["DELETE"],
            "method": "remove_cameras_endpoint",
            "requires_role": [Role.ADMIN],
            "request_arguments_schema": vol.Schema(
                {vol.Required("identifiers"): vol.All(str, vol.Length(min=1))}
            ),
        },
        {
            "path_pattern": r"/cameras/notifications",
            "supported_methods": ["POST"],
            "method": "post_notifications_endpoint",
            "requires_role": [Role.ADMIN],
            "json_body_schema": NOTIFICATIONS_SCHEMA,
        },
    ]

    async def _attach_source_types(
        self, cameras: dict[str, Any] | None
    ) -> dict[str, dict[str, Any]]:
        """Serialize cameras and attach source_type without mutating camera objects."""
        if not cameras:
            return {}
        source_types = await self.run_in_executor(
            resolve_camera_source_types, self._vis, cameras
        )
        serialized: dict[str, dict[str, Any]] = {}
        for cam_id, camera in cameras.items():
            if hasattr(camera, "as_dict"):
                cam_dict = dict(camera.as_dict())
            elif isinstance(camera, dict):
                cam_dict = dict(camera)
            else:
                cam_dict = {}
            cam_dict["source_type"] = source_types.get(cam_id, "camera")
            serialized[cam_id] = cam_dict
        return serialized

    async def get_cameras_endpoint(self) -> None:
        """Return cameras."""
        response = await self._attach_source_types(self._get_cameras())
        await self.response_success(response=response)

    async def post_cameras_endpoint(self) -> None:
        """Add a new camera to config.yaml, refresh go2rtc, and reload config."""
        try:
            result = await self.run_in_executor(
                _add_camera_to_config, CONFIG_PATH, self.json_body, self._vis
            )
        except ValueError as error:
            self.response_error(HTTPStatus.BAD_REQUEST, reason=str(error))
            return
        except FileExistsError as error:
            self.response_error(HTTPStatus.CONFLICT, reason=str(error))
            return
        except OSError as error:
            LOGGER.error("Failed saving camera config: %s", error, exc_info=True)
            self.response_error(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                reason="Failed writing camera configuration",
            )
            return

        try:
            await self.run_in_executor(reload_config, self._vis)
        except Exception as error:  # pylint: disable=broad-except
            LOGGER.warning("Camera saved, but config reload failed: %s", error)

        await self.response_success(
            status=HTTPStatus.CREATED,
            response={
                "identifier": result["identifier"],
                "name": result["name"],
                "onvif_enabled": result["onvif_enabled"],
                "onvif_port": result["onvif_port"],
                "message": f"Camera '{result['name']}' added successfully",
            },
        )

    async def get_credentials_endpoint(self, camera_identifier: str) -> None:
        """Return editable connection details for a camera."""
        try:
            details = await self.run_in_executor(
                _get_camera_credentials, CONFIG_PATH, camera_identifier
            )
        except KeyError:
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason=f"Camera '{camera_identifier}' not found in configuration",
            )
            return
        await self.response_success(response=details)

    async def put_credentials_endpoint(self, camera_identifier: str) -> None:
        """Update camera credentials in config.yaml and apply them."""
        try:
            result = await self.run_in_executor(
                _update_camera_credentials,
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
        except OSError as error:
            LOGGER.error("Failed saving camera config: %s", error, exc_info=True)
            self.response_error(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                reason="Failed writing camera configuration",
            )
            return

        await self._apply_saved_credentials([result])

        await self.response_success(
            response={
                "identifier": result["identifier"],
                "name": result["name"],
                "message": f"Credentials for '{result['name']}' updated",
            }
        )

    async def _apply_saved_credentials(self, results: list[dict[str, Any]]) -> None:
        """Hot-replace go2rtc streams for saved cameras, then reload config once."""
        await apply_saved_connections(self, self._vis, results)

    async def get_devices_endpoint(self) -> None:
        """Return cameras grouped into physical devices (NVR/DVR -> channels)."""
        cameras = self._get_cameras() or {}
        failed = self._get_failed_cameras() or {}
        serialized = await self._attach_source_types(cameras)
        serialized_failed = await self._attach_source_types(failed)

        def _build() -> list[dict[str, Any]]:
            tree = build_device_tree(
                serialized,
                serialized_failed,
                collect_camera_hosts(self._vis, cameras),
                load_camera_sources(self._vis),
            )
            undoable = undoable_cameras(self._vis)
            for device in tree:
                if device["role"] == "standalone":
                    device["can_move_back"] = (
                        device["channels"][0]["identifier"] in undoable
                    )
            return tree

        devices = await self.run_in_executor(_build)
        await self.response_success(response={"devices": devices})

    async def put_device_credentials_endpoint(self) -> None:
        """Apply one credential/address change to every channel of an NVR/DVR."""
        body = dict(self.json_body)
        host = body.pop("host").strip().lower()
        if "new_host" in body:
            body["host"] = body.pop("new_host")

        cameras = self._get_cameras() or {}
        hosts = await self.run_in_executor(collect_camera_hosts, self._vis, cameras)
        identifiers = sorted(
            cam_id for cam_id, cam_host in hosts.items() if cam_host == host
        )
        if not identifiers:
            self.response_error(
                HTTPStatus.NOT_FOUND, reason=f"No channels found for device '{host}'"
            )
            return

        try:
            result = await self.run_in_executor(
                _update_device_credentials, CONFIG_PATH, identifiers, body
            )
        except OSError as error:
            LOGGER.error("Failed saving device config: %s", error, exc_info=True)
            self.response_error(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                reason="Failed writing camera configuration",
            )
            return

        if result["updated"]:
            await self._apply_saved_credentials(result["updated"])

        updated_ids = [res["identifier"] for res in result["updated"]]
        await self.response_success(
            response={
                "host": host,
                "updated": updated_ids,
                "missing": result["missing"],
                "message": f"Updated {len(updated_ids)} channel(s) on {host}",
            }
        )

    async def post_retry_all_cameras_endpoint(self) -> None:
        """Retry connections for all offline, stopped, or failed cameras."""
        try:
            result = await self.run_in_executor(retry_camera_domains, self._vis, None)
        except Exception as error:  # pylint: disable=broad-except
            LOGGER.error("Failed retrying cameras: %s", error, exc_info=True)
            self.response_error(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                reason="Failed retrying camera connections",
            )
            return

        retried = result["retried"]
        count = len(retried)
        message = (
            "All cameras are already connected"
            if count == 0
            else f"Retrying connection for {count} camera{'s' if count != 1 else ''}"
        )
        await self.response_success(
            response={"retried": retried, "count": count, "message": message}
        )

    async def post_retry_camera_endpoint(self, camera_identifier: str) -> None:
        """Retry connection for a single camera."""
        self.audit_as(skip=bool(self.request_arguments["automatic"]))
        try:
            result = await self.run_in_executor(
                partial(
                    retry_camera_domains,
                    self._vis,
                    [camera_identifier],
                    automatic=bool(self.request_arguments["automatic"]),
                )
            )
        except Exception as error:  # pylint: disable=broad-except
            LOGGER.error(
                "Failed retrying camera %s: %s",
                camera_identifier,
                error,
                exc_info=True,
            )
            self.response_error(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                reason=f"Failed retrying camera {camera_identifier}",
            )
            return

        if camera_identifier in result["missing"]:
            self.response_error(
                HTTPStatus.NOT_FOUND,
                reason=f"Camera '{camera_identifier}' not found",
            )
            return

        await self.response_success(
            response={
                "identifier": camera_identifier,
                "retried": result["retried"],
                "message": f"Retrying connection for '{camera_identifier}'",
            }
        )

    async def get_failed_cameras_endpoint(self) -> None:
        """Return failed cameras."""
        response = await self._attach_source_types(self._get_failed_cameras())
        await self.response_success(response=response)

    async def post_notifications_endpoint(self) -> None:
        """Pause or resume notifications for the cameras the user can access."""
        for camera in (self._get_cameras() or {}).values():
            if not notifications_configured(self._vis, camera.identifier):
                continue
            await self.run_in_executor(set_notifications_paused, camera, self.json_body)
        await self.response_success()

    async def get_orphaned_cameras_endpoint(self) -> None:
        """Return stored data for cameras that are no longer configured."""
        try:
            orphaned = await self.run_in_executor(
                get_orphaned_cameras, self._vis, self._storage
            )
        except OrphanedCameraUnavailableError as error:
            self.response_error(HTTPStatus.SERVICE_UNAVAILABLE, reason=str(error))
            return

        await self.response_success(
            response={"cameras": [camera.as_dict() for camera in orphaned]}
        )

    async def remove_cameras_endpoint(self) -> None:
        """Remove one or more cameras / NVR channels from config.yaml."""
        raw = str(self.request_arguments["identifiers"])
        identifiers = [
            item.strip() for item in raw.split(",") if _CAMERA_ID_RE.match(item.strip())
        ]
        if not identifiers:
            self.response_error(
                HTTPStatus.BAD_REQUEST, reason="No valid camera identifiers"
            )
            return

        try:
            removed = await self.run_in_executor(
                remove_cameras_from_config, CONFIG_PATH, identifiers
            )
        except OSError as error:
            LOGGER.error("Failed removing cameras: %s", error, exc_info=True)
            self.response_error(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                reason="Failed writing configuration",
            )
            return

        await self.run_in_executor(remove_camera_sources_safe, self._vis, identifiers)
        await self.run_in_executor(forget_snapshots, self._vis, identifiers)

        # Drop any lifecycle controllers for the removed cameras so no stale
        # state leaks after a hot-remove (missing controllers are ignored).
        manager = getattr(self._vis, "camera_lifecycle", None)
        if manager is not None:
            for identifier in identifiers:
                try:
                    manager.remove(identifier)
                except Exception as error:  # pylint: disable=broad-except
                    LOGGER.debug(
                        "Lifecycle remove for %s failed: %s", identifier, error
                    )

        try:
            await self.run_in_executor(reload_config, self._vis)
        except Exception as error:  # pylint: disable=broad-except
            LOGGER.warning("Cameras removed, but config reload failed: %s", error)

        await self.response_success(
            response={"removed": removed, "requested": identifiers}
        )

    async def delete_orphaned_camera_endpoint(self, camera_identifier: str) -> None:
        """Delete all stored data for a camera that is no longer configured."""
        try:
            deleted = await self.run_in_executor(
                delete_orphaned_camera, self._vis, self._storage, camera_identifier
            )
        except OrphanedCameraUnavailableError as error:
            self.response_error(HTTPStatus.SERVICE_UNAVAILABLE, reason=str(error))
            return
        except OrphanedCameraError as error:
            self.response_error(HTTPStatus.BAD_REQUEST, reason=str(error))
            return
        except OSError as error:
            LOGGER.error(
                f"Failed to delete orphaned camera {camera_identifier}: {error}",
                exc_info=True,
            )
            self.response_error(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                reason=f"Failed to delete camera {camera_identifier}",
            )
            return

        await self.response_success(response=deleted.as_dict())
