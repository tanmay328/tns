"""NVR / DVR Bulk Import & Channel Probe API Handler."""

from __future__ import annotations

import logging
import os
import re
from http import HTTPStatus
from typing import TYPE_CHECKING, Any

import voluptuous as vol
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap

from tns.components.webserver.api.handlers import BaseAPIHandler
from tns.components.webserver.auth import Role
from tns.const import CONFIG_PATH
from tns.helpers.camera_sources import record_camera_sources_safe
from tns.helpers.go2rtc_streams import (
    build_stream_url,
    infer_substream_path,
    make_substream_id,
)
from tns.helpers.nvr_presets import (
    MAX_BULK_CAMERAS,
    MAX_CHANNEL_NUMBER,
    NVR_BRAND_PRESETS,
    NVR_PRESETS_BY_ID,
    make_channel_identifier,
    probe_nvr_channels,
    render_channel_path,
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
from tns.reload import reload_config

if TYPE_CHECKING:
    from tns import TNS

LOGGER = logging.getLogger(__name__)

_CAMERA_ID_RE = re.compile(r"^[a-z0-9_]+$")

PROBE_NVR_SCHEMA = vol.Schema(
    {
        vol.Required("host"): vol.All(str, vol.Length(min=1, max=255)),
        vol.Optional("port", default=554): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=65535)
        ),
        vol.Optional("stream_format", default="rtsp"): vol.In(
            ["rtsp", "rtmp", "mjpeg"]
        ),
        vol.Optional("path_template", default=""): vol.All(str, vol.Length(max=512)),
        vol.Optional("channel_paths"): vol.Maybe(
            vol.Schema({vol.Any(int, str): vol.All(str, vol.Length(min=1, max=512))})
        ),
        vol.Optional("username", default=""): str,
        vol.Optional("password", default=""): str,
        vol.Required("channels"): vol.All(
            [vol.All(vol.Coerce(int), vol.Range(min=1, max=MAX_CHANNEL_NUMBER))],
            vol.Length(min=1, max=MAX_BULK_CAMERAS),
        ),
        vol.Optional("timeout_seconds", default=5.0): vol.All(
            vol.Coerce(float), vol.Range(min=1.0, max=15.0)
        ),
    }
)

BULK_NVR_CHANNEL_SCHEMA = vol.Schema(
    {
        vol.Required("channel"): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=MAX_CHANNEL_NUMBER)
        ),
        vol.Optional("name", default=""): str,
        vol.Optional("identifier", default=""): str,
        vol.Optional("path", default=""): str,
        vol.Optional("substream_path", default=""): str,
        vol.Optional("port"): vol.Maybe(
            vol.All(vol.Coerce(int), vol.Range(min=1, max=65535))
        ),
    }
)

BULK_NVR_SCHEMA = vol.Schema(
    {
        vol.Required("nvr_name"): vol.All(str, vol.Length(min=1, max=96)),
        vol.Optional("identifier_prefix", default=""): str,
        vol.Optional("brand", default="custom"): str,
        vol.Required("host"): vol.All(str, vol.Length(min=1, max=255)),
        vol.Optional("port", default=554): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=65535)
        ),
        vol.Optional("stream_format", default="rtsp"): vol.In(
            ["rtsp", "rtmp", "mjpeg"]
        ),
        vol.Optional("path_template", default=""): vol.All(str, vol.Length(max=512)),
        vol.Optional("substream_path_template", default=""): str,
        vol.Optional("use_substream"): bool,
        vol.Optional("username", default=""): str,
        vol.Optional("password", default=""): str,
        vol.Required("channels"): vol.All(
            [BULK_NVR_CHANNEL_SCHEMA],
            vol.Length(min=1, max=MAX_BULK_CAMERAS),
        ),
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


def _normalize_rtsp_path(raw_path: str) -> str:
    """Ensure a non-empty RTSP path starts with a leading '/'."""
    stripped = raw_path.strip()
    if not stripped:
        return ""
    return stripped if stripped.startswith("/") else f"/{stripped}"


def _ensure_map(parent: CommentedMap, key: str) -> CommentedMap:
    """Ensure parent[key] is a mutable mapping and return it."""
    existing = parent.get(key)
    if not isinstance(existing, dict):
        new_map = CommentedMap()
        parent[key] = new_map
        return new_map
    return existing


def _add_nvr_channels_to_config(
    config_path: str, payload: dict[str, Any], vis: TNS | None = None
) -> dict[str, Any]:
    """Write multiple NVR/DVR channels into config.yaml in a single atomic save."""
    enable_onvif = bool(payload.get("enable_onvif", True))
    raw_onvif_port = payload.get("onvif_port", "auto")
    try:
        parse_onvif_port(raw_onvif_port)
    except TypeError as err:
        raise ValueError(str(err)) from err

    yaml_rt = YAML(typ="rt")
    yaml_rt.preserve_quotes = True

    if os.path.isfile(config_path):
        with open(config_path, encoding="utf-8") as cfg_file:
            raw = yaml_rt.load(cfg_file)
        data = raw if isinstance(raw, CommentedMap) else CommentedMap(raw or {})
    else:
        data = CommentedMap()

    ffmpeg_cfg = _ensure_map(data, "ffmpeg")
    cameras_cfg = _ensure_map(ffmpeg_cfg, "camera")
    nvr_cfg = _ensure_map(data, "nvr")

    nvr_name = payload["nvr_name"].strip()
    prefix = (payload.get("identifier_prefix") or nvr_name).strip()
    host = payload["host"].strip()
    port = int(payload.get("port", 554))
    stream_format = payload.get("stream_format", "rtsp")
    path_template = (payload.get("path_template") or "").strip()
    if not path_template:
        for ch_spec in payload["channels"]:
            ch_num = int(ch_spec["channel"])
            explicit_main = _normalize_rtsp_path(str(ch_spec.get("path") or ""))
            if not explicit_main:
                raise ValueError(
                    f"Channel {ch_num} requires an explicit 'path' when "
                    "'path_template' is omitted"
                )
    sub_template = (payload.get("substream_path_template") or "").strip()
    brand_id = str(payload.get("brand") or "").strip().lower()
    if (
        not sub_template
        and path_template
        and brand_id in NVR_PRESETS_BY_ID
        and brand_id != "custom"
    ):
        sub_template = str(
            NVR_PRESETS_BY_ID[brand_id].get("sub_path_template") or ""
        ).strip()
    use_substream_explicit_false = (
        "use_substream" in payload and payload["use_substream"] is False
    )
    use_substream = bool(payload.get("use_substream", bool(sub_template)))
    username = (payload.get("username") or "").strip()
    password = payload.get("password") or ""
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
    motion_detector = payload.get("motion_detector", "none")
    effective_motion = (
        "mog2" if (motion_detector == "onvif" and not enable_onvif) else motion_detector
    )
    enable_yolo = bool(payload.get("enable_yolo", False))
    enable_go2rtc = bool(payload.get("enable_go2rtc", True))

    md_cams = None
    if effective_motion in ("background_subtractor", "mog2", "onvif"):
        md_root = _ensure_map(data, effective_motion)
        md_domain = _ensure_map(md_root, "motion_detector")
        md_cams = _ensure_map(md_domain, "cameras")

    yolo_domain = None
    yolo_cams = None
    if enable_yolo:
        yolo_root = _ensure_map(data, "yolo")
        yolo_domain = _ensure_map(yolo_root, "object_detector")
        yolo_cams = _ensure_map(yolo_domain, "cameras")

    streams_cfg = None
    if enable_go2rtc:
        go2rtc_root = _ensure_map(data, "go2rtc")
        streams_cfg = _ensure_map(go2rtc_root, "streams")

    added: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []

    for ch_spec in payload["channels"]:
        channel_num = int(ch_spec["channel"])
        raw_id = (ch_spec.get("identifier") or "").strip().lower()
        identifier = raw_id if raw_id else make_channel_identifier(prefix, channel_num)
        if not _CAMERA_ID_RE.match(identifier):
            skipped.append(
                {
                    "channel": channel_num,
                    "identifier": identifier,
                    "reason": "Invalid identifier format",
                }
            )
            continue

        if identifier in cameras_cfg:
            skipped.append(
                {
                    "channel": channel_num,
                    "identifier": identifier,
                    "reason": f"Camera '{identifier}' already exists",
                }
            )
            continue

        display_name = (ch_spec.get("name") or "").strip() or (
            f"{nvr_name} Ch {channel_num}"
        )
        explicit_main = _normalize_rtsp_path(str(ch_spec.get("path") or ""))
        main_path = (
            explicit_main
            if explicit_main
            else render_channel_path(path_template, channel_num)
        )
        raw_ch_port = ch_spec.get("port")
        ch_port = int(raw_ch_port) if raw_ch_port else port

        cam_entry = CommentedMap()
        cam_entry["name"] = display_name
        cam_entry["host"] = host
        cam_entry["port"] = ch_port
        cam_entry["path"] = main_path
        if username:
            cam_entry["username"] = username
        if password:
            cam_entry["password"] = password
        cam_entry["stream_format"] = stream_format

        explicit_sub = _normalize_rtsp_path(str(ch_spec.get("substream_path") or ""))
        sub_path = ""
        if not use_substream_explicit_false:
            if explicit_sub:
                sub_path = explicit_sub
            elif use_substream and sub_template:
                sub_path = render_channel_path(sub_template, channel_num)
        if sub_path:
            sub_entry = CommentedMap()
            sub_entry["path"] = sub_path
            sub_entry["port"] = ch_port
            sub_entry["stream_format"] = stream_format
            cam_entry["substream"] = sub_entry

        cameras_cfg[identifier] = cam_entry
        nvr_cfg[identifier] = CommentedMap()

        md_cam = None
        if md_cams is not None:
            md_cam = CommentedMap()
            md_cams[identifier] = md_cam

        yolo_cam = None
        if yolo_cams is not None:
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

        if streams_cfg is not None:
            streams_cfg[identifier] = [
                build_stream_url(
                    stream_format, host, ch_port, main_path, username, password
                )
            ]
            go2rtc_sub_path = sub_path or (
                infer_substream_path(main_path)
                if not use_substream_explicit_false and stream_format != "mjpeg"
                else ""
            )
            if go2rtc_sub_path and go2rtc_sub_path != main_path:
                streams_cfg[make_substream_id(identifier)] = [
                    build_stream_url(
                        stream_format,
                        host,
                        ch_port,
                        go2rtc_sub_path,
                        username,
                        password,
                    )
                ]

        added.append(
            {
                "channel": channel_num,
                "identifier": identifier,
                "name": display_name,
                "path": main_path,
            }
        )

    if not added:
        raise FileExistsError(
            "No new NVR channels were added (all selected camera IDs already exist)"
        )

    resolved_onvif_port: int | None = None
    if enable_onvif:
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
                    "identifier": item["identifier"],
                    "port": resolved_onvif_port,
                    "username": onvif_username,
                    "password": onvif_password,
                }
                for item in added
            ],
            overwrite=True,
        )

    config_dir = os.path.dirname(config_path)
    if config_dir:
        os.makedirs(config_dir, exist_ok=True)
    with open(config_path, "w", encoding="utf-8") as cfg_file:
        yaml_rt.dump(data, cfg_file)

    record_camera_sources_safe(
        vis,
        {
            item["identifier"]: {
                "source_type": "nvr",
                "nvr_name": nvr_name,
            }
            for item in added
        },
    )

    return {
        "nvr_name": nvr_name,
        "added": added,
        "skipped": skipped,
        "onvif_enabled": enable_onvif,
        "onvif_port": resolved_onvif_port,
    }


class NvrAPIHandler(BaseAPIHandler):
    """Handler for multi-vendor NVR/DVR presets, probing, and bulk channel import."""

    routes = [
        {
            "path_pattern": r"/nvr/presets",
            "supported_methods": ["GET"],
            "method": "get_presets_endpoint",
            "requires_role": [Role.ADMIN],
        },
        {
            "path_pattern": r"/nvr/probe",
            "supported_methods": ["POST"],
            "method": "post_probe_endpoint",
            "requires_role": [Role.ADMIN],
            "json_body_schema": PROBE_NVR_SCHEMA,
        },
        {
            "path_pattern": r"/nvr/bulk",
            "supported_methods": ["POST"],
            "method": "post_bulk_endpoint",
            "requires_role": [Role.ADMIN],
            "json_body_schema": BULK_NVR_SCHEMA,
        },
    ]

    async def get_presets_endpoint(self) -> None:
        """Return multi-vendor NVR/DVR stream templates."""
        await self.response_success(response={"presets": NVR_BRAND_PRESETS})

    async def post_probe_endpoint(self) -> None:
        """Concurrently probe selected NVR channels via ffprobe."""
        body = self.json_body
        path_template = (body.get("path_template") or "").strip()
        raw_channel_paths = body.get("channel_paths") or {}
        normalized_paths: dict[int, str] = {}
        for raw_key, raw_val in raw_channel_paths.items():
            if isinstance(raw_key, bool):
                self.response_error(
                    HTTPStatus.BAD_REQUEST,
                    reason=f"Invalid channel number in channel_paths: {raw_key!r}",
                )
                return
            try:
                ch_num = int(raw_key)
            except (TypeError, ValueError):
                self.response_error(
                    HTTPStatus.BAD_REQUEST,
                    reason=f"Invalid channel number in channel_paths: {raw_key!r}",
                )
                return
            if ch_num < 1 or ch_num > MAX_CHANNEL_NUMBER:
                self.response_error(
                    HTTPStatus.BAD_REQUEST,
                    reason=(
                        "Channel number out of range "
                        f"(1-{MAX_CHANNEL_NUMBER}): {ch_num}"
                    ),
                )
                return
            cleaned_val = str(raw_val).strip()
            if not cleaned_val:
                self.response_error(
                    HTTPStatus.BAD_REQUEST,
                    reason=f"Channel {ch_num} path in channel_paths cannot be empty",
                )
                return
            normalized_paths[ch_num] = _normalize_rtsp_path(cleaned_val)

        if not path_template and any(
            int(ch) not in normalized_paths for ch in body["channels"]
        ):
            self.response_error(
                HTTPStatus.BAD_REQUEST,
                reason=(
                    "Either 'path_template' or explicit 'channel_paths' for every "
                    "channel is required"
                ),
            )
            return

        result = await self.run_in_executor(
            lambda: probe_nvr_channels(
                host=body["host"].strip(),
                port=int(body.get("port", 554)),
                stream_format=body.get("stream_format", "rtsp"),
                path_template=path_template,
                channel_paths=normalized_paths,
                username=(body.get("username") or "").strip(),
                password=body.get("password") or "",
                channels=body["channels"],
                timeout_seconds=float(body.get("timeout_seconds", 5.0)),
            )
        )
        await self.response_success(response=result)

    async def post_bulk_endpoint(self) -> None:
        """Bulk-add NVR/DVR channels to config.yaml and hot-reload cleanly."""
        try:
            result = await self.run_in_executor(
                _add_nvr_channels_to_config, CONFIG_PATH, self.json_body, self._vis
            )
        except ValueError as error:
            self.response_error(HTTPStatus.BAD_REQUEST, reason=str(error))
            return
        except FileExistsError as error:
            self.response_error(HTTPStatus.CONFLICT, reason=str(error))
            return
        except OSError as error:
            LOGGER.error("Failed saving NVR bulk config: %s", error, exc_info=True)
            self.response_error(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                reason="Failed writing NVR configuration",
            )
            return

        try:
            await self.run_in_executor(reload_config, self._vis)
        except Exception as error:  # pylint: disable=broad-except
            LOGGER.warning("NVR channels saved, but config reload failed: %s", error)

        count = len(result["added"])
        skipped_count = len(result["skipped"])
        suffix = f" ({skipped_count} skipped)" if skipped_count else ""
        await self.response_success(
            status=HTTPStatus.CREATED,
            response={
                **result,
                "message": (
                    f"Added {count} channel{'s' if count != 1 else ''} from "
                    f"'{result['nvr_name']}'{suffix}"
                ),
            },
        )
