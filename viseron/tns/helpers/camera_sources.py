"""Camera vs NVR/DVR source registry and fallback classification helper."""

from __future__ import annotations

import logging
import re
from collections import Counter
from typing import TYPE_CHECKING, Any, Literal

from tns.domains.camera.const import DOMAIN as CAMERA_DOMAIN
from tns.exceptions import DomainNotRegisteredError
from tns.helpers.storage import Storage, StorageReadError, StorageWriteError

if TYPE_CHECKING:
    from collections.abc import Mapping

    from tns import TNS

LOGGER = logging.getLogger(__name__)

SourceType = Literal["camera", "nvr"]

CAMERA_SOURCES_STORAGE_KEY = "camera_sources"
VALID_SOURCE_TYPES: tuple[SourceType, ...] = ("camera", "nvr")

_NVR_IDENTIFIER_RE = re.compile(r"_ch\d+$", re.IGNORECASE)
_NVR_NAME_RE = re.compile(r"\bch\s+\d+\b", re.IGNORECASE)
_SHARED_HOST_MIN_CAMERAS = 2

VALID_CONNECTIONS: tuple[str, ...] = ("onvif", "rtsp")
_DEVICE_KEYS: tuple[str, ...] = (
    "manufacturer",
    "model",
    "serial",
    "mac",
    "onvif_uuid",
    "firmware",
)
_MIGRATED_FROM_KEYS: tuple[str, ...] = (
    "nvr_name",
    "host",
    "port",
    "path",
    "substream_path",
)
_MAX_METADATA_LENGTH = 512


def _clean_text_map(raw: Any, allowed: tuple[str, ...]) -> dict[str, str]:
    """Keep only known, non-empty scalar values as bounded strings."""
    if not isinstance(raw, dict):
        return {}
    cleaned: dict[str, str] = {}
    for key in allowed:
        value = raw.get(key)
        if isinstance(value, bool) or not isinstance(value, (str, int)):
            continue
        text = str(value).strip()[:_MAX_METADATA_LENGTH]
        if text:
            cleaned[key] = text
    return cleaned


def _clean_entry(entry: Mapping[str, Any]) -> dict[str, Any]:
    """Return a sanitized registry entry; optional keys appear only when set."""
    source_type = entry.get("source_type")
    raw_nvr_name = entry.get("nvr_name")
    cleaned: dict[str, Any] = {
        "source_type": source_type,
        "nvr_name": (
            raw_nvr_name.strip()
            if source_type == "nvr"
            and isinstance(raw_nvr_name, str)
            and raw_nvr_name.strip()
            else None
        ),
    }
    if device := _clean_text_map(entry.get("device"), _DEVICE_KEYS):
        cleaned["device"] = device
    if entry.get("connection") in VALID_CONNECTIONS:
        cleaned["connection"] = entry["connection"]
    if migrated := _clean_text_map(entry.get("migrated_from"), _MIGRATED_FROM_KEYS):
        cleaned["migrated_from"] = migrated
    return cleaned


def load_camera_sources(vis: TNS | None = None) -> dict[str, dict[str, Any]]:
    """Load persisted camera source metadata from .tns/camera_sources."""
    store = Storage(vis, CAMERA_SOURCES_STORAGE_KEY)  # type: ignore[arg-type]
    try:
        raw = store.load()
    except (StorageReadError, OSError) as error:
        LOGGER.warning("Failed reading camera sources registry: %s", error)
        return {}
    if not isinstance(raw, dict):
        return {}

    cleaned: dict[str, dict[str, Any]] = {}
    for cam_id, entry in raw.items():
        if not isinstance(entry, dict):
            continue
        source_type = entry.get("source_type")
        if source_type not in VALID_SOURCE_TYPES:
            continue
        cleaned[str(cam_id)] = _clean_entry(entry)
    return cleaned


def record_camera_sources(
    vis: TNS | None,
    entries: Mapping[str, Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Persist one or more camera source entries atomically."""
    if not entries:
        return load_camera_sources(vis)

    current = load_camera_sources(vis)
    updated = dict(current)
    for cam_id, entry in entries.items():
        clean_id = str(cam_id).strip()
        if not clean_id:
            continue
        source_type = entry.get("source_type")
        if source_type not in VALID_SOURCE_TYPES:
            raise ValueError(
                f"Invalid source_type '{source_type}'; expected one of "
                f"{VALID_SOURCE_TYPES}"
            )
        updated[clean_id] = _clean_entry(entry)

    store = Storage(vis, CAMERA_SOURCES_STORAGE_KEY)  # type: ignore[arg-type]
    store.save(updated)
    return updated


def record_camera_source(
    vis: TNS | None,
    identifier: str,
    source_type: SourceType,
    nvr_name: str | None = None,
) -> dict[str, Any]:
    """Persist source metadata for a single camera identifier."""
    updated = record_camera_sources(
        vis,
        {
            identifier: {
                "source_type": source_type,
                "nvr_name": nvr_name,
            }
        },
    )
    return updated[identifier.strip()]


def record_camera_sources_safe(
    vis: TNS | None,
    entries: Mapping[str, Mapping[str, Any]],
) -> None:
    """Persist camera sources, logging a warning if storage is unwritable."""
    try:
        record_camera_sources(vis, entries)
    except (StorageWriteError, OSError) as error:
        LOGGER.warning("Failed persisting camera source metadata: %s", error)


def remove_camera_sources_safe(vis: TNS | None, identifiers: list[str]) -> None:
    """Drop persisted source metadata for removed cameras (best effort)."""
    if not identifiers:
        return
    try:
        current = load_camera_sources(vis)
        remaining = {k: v for k, v in current.items() if k not in set(identifiers)}
        if len(remaining) != len(current):
            Storage(vis, CAMERA_SOURCES_STORAGE_KEY).save(remaining)  # type: ignore[arg-type]
    except (StorageWriteError, OSError) as error:
        LOGGER.warning("Failed pruning camera source metadata: %s", error)


def _extract_camera_name_and_host(camera: Any) -> tuple[str, str]:
    """Safely extract (name, normalized_host) from a camera object or dict."""
    name = ""
    host = ""
    if isinstance(camera, dict):
        raw_name = camera.get("name")
        if isinstance(raw_name, str):
            name = raw_name.strip()
        raw_host = camera.get("host")
        if not isinstance(raw_host, str):
            nested_cfg = camera.get("config")
            if isinstance(nested_cfg, dict):
                raw_host = nested_cfg.get("host")
        if isinstance(raw_host, str):
            host = raw_host.strip().lower()
        return name, host

    raw_name = getattr(camera, "name", None)
    if isinstance(raw_name, str):
        name = raw_name.strip()

    cfg = getattr(camera, "config", None)
    if isinstance(cfg, dict):
        raw_host = cfg.get("host")
        if isinstance(raw_host, str):
            host = raw_host.strip().lower()
    return name, host


def _collect_known_camera_hosts(
    vis: TNS | None,
    cameras_dict: Mapping[str, Any],
) -> dict[str, str]:
    """Collect normalized host IPs/hostnames for all active, failed, and given cams."""
    known_hosts: dict[str, str] = {}

    if vis is not None:
        get_reg = getattr(vis, "get_registered_identifiers", None)
        if callable(get_reg):
            try:
                registered = get_reg(CAMERA_DOMAIN)
            except (DomainNotRegisteredError, AttributeError):
                registered = {}
            if isinstance(registered, dict):
                for cam_id, cam in registered.items():
                    _, host = _extract_camera_name_and_host(cam)
                    if host:
                        known_hosts[str(cam_id)] = host

        registry = getattr(vis, "domain_registry", None)
        get_failed = getattr(registry, "get_failed", None)
        if callable(get_failed):
            try:
                failed_entries = get_failed(CAMERA_DOMAIN)
            except (DomainNotRegisteredError, AttributeError):
                failed_entries = {}
            if isinstance(failed_entries, dict):
                for cam_id, entry in failed_entries.items():
                    err_inst = getattr(entry, "error_instance", None)
                    if err_inst is not None:
                        _, host = _extract_camera_name_and_host(err_inst)
                        if host:
                            known_hosts[str(cam_id)] = host

    for cam_id, cam in cameras_dict.items():
        _, host = _extract_camera_name_and_host(cam)
        if host:
            known_hosts[str(cam_id)] = host

    return known_hosts


def collect_camera_hosts(
    vis: TNS | None, cameras_dict: Mapping[str, Any] | None = None
) -> dict[str, str]:
    """Return ``{camera_id: normalized_host}`` for active and failed cameras."""
    return _collect_known_camera_hosts(vis, cameras_dict or {})


def resolve_camera_source_types(
    vis: TNS | None,
    cameras_dict: Mapping[str, Any] | None,
) -> dict[str, SourceType]:
    """Resolve source_type ('camera' or 'nvr') for each camera in cameras_dict."""
    if not cameras_dict:
        return {}

    stored = load_camera_sources(vis)
    known_hosts = _collect_known_camera_hosts(vis, cameras_dict)
    host_counts = Counter(host for host in known_hosts.values() if host)

    resolved: dict[str, SourceType] = {}
    for raw_id, cam in cameras_dict.items():
        cam_id = str(raw_id)
        stored_entry = stored.get(cam_id)
        if (
            isinstance(stored_entry, dict)
            and stored_entry.get("source_type") in VALID_SOURCE_TYPES
        ):
            resolved[cam_id] = stored_entry["source_type"]
            continue

        cam_name, cam_host = _extract_camera_name_and_host(cam)
        effective_host = cam_host or known_hosts.get(cam_id, "")
        is_nvr = (
            bool(_NVR_IDENTIFIER_RE.search(cam_id))
            or (bool(cam_name) and bool(_NVR_NAME_RE.search(cam_name)))
            or (
                bool(effective_host)
                and host_counts[effective_host] >= _SHARED_HOST_MIN_CAMERAS
            )
        )
        resolved[cam_id] = "nvr" if is_nvr else "camera"

    return resolved


ChannelStatus = Literal["online", "idle", "offline", "failed"]
DeviceStatus = Literal["online", "degraded", "offline"]


def _channel_status(cam: Mapping[str, Any], failed: bool) -> ChannelStatus:
    if failed:
        return "failed"
    if cam.get("connected"):
        return "online"
    if cam.get("view_first_idle"):
        return "idle"
    return "offline"


def _device_status(counts: Mapping[str, int]) -> DeviceStatus:
    healthy = counts["online"] + counts["idle"]
    if counts["total"] and healthy == counts["total"]:
        return "online"
    if healthy == 0:
        return "offline"
    return "degraded"


def build_device_tree(
    cameras: Mapping[str, Mapping[str, Any]] | None,
    failed_cameras: Mapping[str, Mapping[str, Any]] | None,
    hosts: Mapping[str, str],
    stored_sources: Mapping[str, Mapping[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Group serialized cameras into physical devices.

    Channels tagged ``source_type == "nvr"`` that share a host become one NVR/DVR
    device; everything else is a standalone device of one channel. An NVR channel
    with no known host still gets its own device so it never disappears.
    """
    stored_sources = stored_sources or {}
    entries: list[tuple[str, Mapping[str, Any], bool]] = [
        (str(cam_id), cam, False) for cam_id, cam in (cameras or {}).items()
    ]
    entries += [
        (str(cam_id), cam, True) for cam_id, cam in (failed_cameras or {}).items()
    ]

    devices: dict[str, dict[str, Any]] = {}
    for cam_id, cam, is_failed in sorted(entries, key=lambda item: item[0]):
        host = hosts.get(cam_id, "")
        is_nvr = cam.get("source_type") == "nvr"
        if is_nvr and host:
            device_id = f"nvr:{host}"
        else:
            device_id = f"{'nvr' if is_nvr else 'camera'}:{cam_id}"
        device = devices.get(device_id)
        if device is None:
            stored = stored_sources.get(cam_id) or {}
            nvr_name = stored.get("nvr_name") if isinstance(stored, dict) else None
            device = {
                "id": device_id,
                "role": "nvr" if is_nvr else "standalone",
                "host": host,
                "name": (
                    str(nvr_name).strip()
                    if is_nvr and isinstance(nvr_name, str) and nvr_name.strip()
                    else (host if is_nvr and host else str(cam.get("name") or cam_id))
                ),
                "channels": [],
                "counts": {
                    "total": 0,
                    "online": 0,
                    "idle": 0,
                    "offline": 0,
                    "failed": 0,
                },
            }
            if not is_nvr and isinstance(stored, dict):
                info = _clean_entry(stored)
                device["info"] = info.get("device", {})
                device["connection"] = info.get("connection")
                device["migrated_from"] = info.get("migrated_from")
            devices[device_id] = device
        status = _channel_status(cam, is_failed)
        device["channels"].append(
            {
                "identifier": cam_id,
                "name": str(cam.get("name") or cam_id),
                "status": status,
            }
        )
        device["counts"]["total"] += 1
        device["counts"][status] += 1

    result = []
    for device in devices.values():
        device["status"] = _device_status(device["counts"])
        result.append(device)
    result.sort(key=lambda dev: (dev["role"] != "nvr", dev["name"].lower(), dev["id"]))
    return result
