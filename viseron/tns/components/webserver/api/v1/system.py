"""System API handler."""

from __future__ import annotations

import asyncio
import logging
import os
import socket
import ssl
import time
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any

import httpcore  # noqa: F401  # httpx imports it on the first client; do it at startup, not on the event loop
import httpx
import psutil
from sqlalchemy import make_url

from tns.components.ffmpeg.const import (
    ENV_FFMPEG_PATH,
    ENV_HWACCEL_BACKEND,
    HWACCEL_PROFILES,
)
from tns.components.ffmpeg.hwaccel_probe import (
    get_global_hwaccel_fallback_reason,
    is_global_hwaccel_disabled,
    probe_host_hwaccel_backend,
)
from tns.components.go2rtc.const import COMPONENT as GO2RTC_COMPONENT, GO2RTC_API_PORT
from tns.components.storage.const import (
    COMPONENT as STORAGE_COMPONENT,
    ENV_POSTGRES_DATABASE_URL,
    get_pg_port,
)
from tns.components.webserver.api.handlers import BaseAPIHandler
from tns.components.webserver.auth import Role
from tns.components.webserver.permissions import LIVE_VIEW
from tns.components.webserver.const import COMPONENT as WEBSERVER_COMPONENT
from tns.components.yolo.object_detector import get_yolo_accelerator_info
from tns.const import CONFIG_DIR, DEFAULT_PORT, FAILED, LOADED, LOADING
from tns.domain_registry import DomainState
from tns.domains.camera.const import DOMAIN as CAMERA_DOMAIN
from tns.domains.camera.stream_health import DATA_STREAM_HEALTH, StreamHealthMonitor
from tns.domains.motion_detector.const import DOMAIN as MOTION_DETECTOR_DOMAIN
from tns.exceptions import DomainNotRegisteredError
from tns.helpers.go2rtc_streams import make_substream_id, strip_substream_suffix
from tns.helpers.platform import find_ffmpeg_binary, is_windows

if TYPE_CHECKING:
    from tns import TNS

LOGGER = logging.getLogger(__name__)

_BYTES_PER_GB = 1024**3
_SOCKET_TIMEOUT_SECONDS = 0.2
_GO2RTC_TIMEOUT_SECONDS = 1.0
# go2rtc runs on this PC and is asked without encryption. httpx would still load all
# certificates each time, which takes up to a second and holds up the web server.
_NO_CERTIFICATES = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
_STORAGE_WARNING_THRESHOLD = 85.0
_STORAGE_CRITICAL_THRESHOLD = 95.0
_RESOLUTION_PAIR_LEN = 2
_PROCESS_START_TIME = time.time()

# Prime psutil CPU baseline (interval=None is non-blocking)
psutil.cpu_percent(interval=None)


def _is_real_int(value: Any) -> bool:
    """Return True if value is an int (excluding bool)."""
    return isinstance(value, int) and not isinstance(value, bool)


def _is_real_number(value: Any) -> bool:
    """Return True if value is an int or float (excluding bool)."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _find_existing_path(candidate: str) -> str | None:
    """Return candidate if it exists, or its nearest existing ancestor."""
    if not candidate:
        return None
    current = os.path.abspath(candidate)
    while current:
        if os.path.exists(current):
            return current
        parent = os.path.dirname(current)
        if parent == current:
            break
        current = parent
    return None


def _extract_first_tier_path(tiers: Any) -> str | None:
    """Safely extract the first tier's path from a tier sequence."""
    if not isinstance(tiers, (list, tuple)) or not tiers:
        return None
    tier_path = getattr(tiers[0], "path", None)
    if isinstance(tier_path, str) and tier_path.strip():
        return tier_path.strip()
    return None


def _resolve_storage_path(vis: TNS | None) -> str:
    """Resolve the active surveillance storage path for disk telemetry."""
    candidates: list[str] = []

    if vis is not None:
        storage = vis.data.get(STORAGE_COMPONENT) or getattr(vis, "storage", None)
        if storage is not None:
            try:
                tier_path = _extract_first_tier_path(getattr(storage, "tiers", None))
                if not tier_path:
                    config = getattr(storage, "config", None)
                    recorder = getattr(config, "recorder", None)
                    tier_path = _extract_first_tier_path(
                        getattr(recorder, "tiers", None)
                    )
                if tier_path and not (os.name == "nt" and tier_path == "/"):
                    candidates.append(tier_path)
            except Exception as err:  # pylint: disable=broad-except
                LOGGER.debug("Could not inspect storage component tiers: %s", err)

    candidates.extend([CONFIG_DIR, os.getcwd(), os.path.abspath(os.sep)])

    for candidate in candidates:
        existing = _find_existing_path(candidate)
        if existing:
            return existing

    return os.path.abspath(os.sep)


def _collect_storage_metrics(storage_path: str) -> dict[str, Any]:
    """Collect disk capacity and utilization metrics for the storage partition."""
    resolved_path = storage_path
    try:
        usage = psutil.disk_usage(resolved_path)
    except OSError:
        resolved_path = os.path.abspath(os.sep)
        usage = psutil.disk_usage(resolved_path)

    drive = os.path.splitdrive(os.path.abspath(resolved_path))[0] or os.path.abspath(
        os.sep
    )
    percent = round(float(usage.percent), 1)
    if percent >= _STORAGE_CRITICAL_THRESHOLD:
        storage_status = "critical"
    elif percent >= _STORAGE_WARNING_THRESHOLD:
        storage_status = "warning"
    else:
        storage_status = "healthy"

    return {
        "path": resolved_path,
        "drive": drive,
        "total_gb": round(usage.total / _BYTES_PER_GB, 2),
        "used_gb": round(usage.used / _BYTES_PER_GB, 2),
        "free_gb": round(usage.free / _BYTES_PER_GB, 2),
        "percent": percent,
        "status": storage_status,
    }


def _collect_host_metrics(now: float) -> dict[str, Any]:
    """Collect host CPU, memory, and uptime metrics."""
    cpu_percent = round(float(psutil.cpu_percent(interval=None)), 1)
    cpu_count = psutil.cpu_count(logical=True) or 1
    vm = psutil.virtual_memory()
    boot_time = float(psutil.boot_time())
    host_uptime_seconds = max(0, int(now - boot_time))

    try:
        process_create_time = float(psutil.Process(os.getpid()).create_time())
    except (psutil.Error, OSError):
        process_create_time = _PROCESS_START_TIME
    process_uptime_seconds = max(0, int(now - process_create_time))

    return {
        "cpu_percent": cpu_percent,
        "cpu_count": cpu_count,
        "memory": {
            "total_gb": round(vm.total / _BYTES_PER_GB, 2),
            "used_gb": round(vm.used / _BYTES_PER_GB, 2),
            "available_gb": round(vm.available / _BYTES_PER_GB, 2),
            "free_gb": round(vm.free / _BYTES_PER_GB, 2),
            "percent": round(float(vm.percent), 1),
        },
        "uptime_seconds": host_uptime_seconds,
        "process_uptime_seconds": process_uptime_seconds,
        "boot_time": int(boot_time),
    }


def _check_tcp_port(
    port: int,
    host: str = "127.0.0.1",
    timeout: float = _SOCKET_TIMEOUT_SECONDS,
) -> tuple[bool, float | None]:
    """Perform a quick TCP socket liveness check for host:port."""
    start = time.perf_counter()
    if host in {"127.0.0.1", "localhost", "::1"}:
        for family, target_host in (
            (socket.AF_INET, "127.0.0.1"),
            (socket.AF_INET6, "::1"),
        ):
            try:
                with socket.socket(family, socket.SOCK_STREAM) as sock:
                    sock.settimeout(timeout)
                    if sock.connect_ex((target_host, port)) == 0:
                        latency_ms = round((time.perf_counter() - start) * 1000, 2)
                        return True, latency_ms
            except OSError:
                continue
        return False, None

    try:
        with socket.create_connection((host, port), timeout=timeout):
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            return True, latency_ms
    except OSError:
        return False, None


def _is_go2rtc_configured(vis: TNS | None) -> bool:
    """Return True if the go2rtc component is loaded, loading, failed, or configured."""
    if vis is None:
        return False
    vis_data = getattr(vis, "data", None)
    if isinstance(vis_data, dict):
        if vis_data.get(GO2RTC_COMPONENT) is not None:
            return True
        for bucket in (LOADED, LOADING, FAILED):
            bucket_map = vis_data.get(bucket)
            if isinstance(bucket_map, dict) and GO2RTC_COMPONENT in bucket_map:
                return True
    vis_config = getattr(vis, "config", None)
    return isinstance(vis_config, dict) and GO2RTC_COMPONENT in vis_config


def _resolve_webserver_port(vis: TNS | None) -> int:
    """Resolve the active Tornado webserver listening port."""
    if vis is not None:
        vis_data = getattr(vis, "data", None)
        webserver = (
            vis_data.get(WEBSERVER_COMPONENT) if isinstance(vis_data, dict) else None
        )
        if webserver is not None:
            raw_port = getattr(webserver, "_port", None)
            if _is_real_int(raw_port):
                return int(raw_port)
            prop_port = getattr(webserver, "port", None)
            if _is_real_int(prop_port):
                return int(prop_port)
    return DEFAULT_PORT


def _resolve_postgresql_target(vis: TNS | None) -> tuple[str, int, bool]:
    """Resolve active PostgreSQL host, port, and external DB indicator."""
    env_url = os.getenv(ENV_POSTGRES_DATABASE_URL, "").strip()
    if env_url:
        try:
            parsed = make_url(env_url)
            pg_host = parsed.host or "127.0.0.1"
            pg_port = int(parsed.port or 5432)
            return pg_host, pg_port, True
        except Exception as err:  # pylint: disable=broad-except
            LOGGER.debug("Could not parse %s: %s", ENV_POSTGRES_DATABASE_URL, err)

    if vis is not None:
        vis_data = getattr(vis, "data", None)
        storage = (
            vis_data.get(STORAGE_COMPONENT) if isinstance(vis_data, dict) else None
        )
        if storage is not None:
            pg_mgr = getattr(storage, "_postgres_manager", None)
            mgr_port = getattr(pg_mgr, "_port", None) if pg_mgr is not None else None
            if _is_real_int(mgr_port):
                return "127.0.0.1", int(mgr_port), False

    return "127.0.0.1", int(get_pg_port()), False


def _probe_service(service: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Probe a single native TNS service TCP target and format its status payload."""
    port = int(service["port"])
    host = str(service.get("host", "127.0.0.1"))
    configured = bool(service.get("configured", True))

    if not configured:
        return service["id"], {
            "name": service["name"],
            "host": host,
            "port": port,
            "status": "not_configured",
            "online": False,
            "configured": False,
            "latency_ms": None,
        }

    online, latency_ms = _check_tcp_port(port, host=host)
    payload: dict[str, Any] = {
        "name": service["name"],
        "host": host,
        "port": port,
        "status": "online" if online else "offline",
        "online": online,
        "configured": True,
        "latency_ms": latency_ms,
    }
    if "external" in service:
        payload["external"] = bool(service["external"])
    return service["id"], payload


def _collect_service_statuses(vis: TNS | None) -> dict[str, dict[str, Any]]:
    """Check TCP liveness for native TNS webserver, go2rtc, and PostgreSQL."""
    webserver_port = _resolve_webserver_port(vis)
    go2rtc_configured = _is_go2rtc_configured(vis)
    pg_host, pg_port, pg_external = _resolve_postgresql_target(vis)

    targets: tuple[dict[str, Any], ...] = (
        {
            "id": "webserver",
            "name": "TNS Web Server",
            "host": "127.0.0.1",
            "port": webserver_port,
            "configured": True,
        },
        {
            "id": "go2rtc",
            "name": "go2rtc Streamer",
            "host": "127.0.0.1",
            "port": int(GO2RTC_API_PORT),
            "configured": go2rtc_configured,
        },
        {
            "id": "postgresql",
            "name": "PostgreSQL",
            "host": pg_host,
            "port": pg_port,
            "configured": True,
            "external": pg_external,
        },
    )

    with ThreadPoolExecutor(max_workers=len(targets)) as executor:
        results = list(executor.map(_probe_service, targets))
    return dict(results)


def _parse_go2rtc_streams_response(
    response: httpx.Response,
) -> tuple[dict[str, Any] | None, str | None]:
    """Validate and decode JSON response from go2rtc /api/streams."""
    response.raise_for_status()
    payload = response.json()
    if isinstance(payload, dict):
        return payload, None
    return None, "Unexpected response format from go2rtc"


async def _fetch_go2rtc_streams(
    port: int | None = None,
    timeout: float = _GO2RTC_TIMEOUT_SECONDS,
) -> tuple[dict[str, Any] | None, str | None]:
    """Asynchronously fetch live stream statistics from go2rtc."""
    api_port = int(port if port is not None else GO2RTC_API_PORT)
    url = f"http://127.0.0.1:{api_port}/api/streams"
    try:
        async with httpx.AsyncClient(
            timeout=timeout, verify=_NO_CERTIFICATES, trust_env=False
        ) as client:
            response = await client.get(url)
            return _parse_go2rtc_streams_response(response)
    except (httpx.HTTPError, ValueError) as err:
        LOGGER.debug("Failed to fetch go2rtc stream stats from %s: %s", url, err)
        return None, str(err)


def _fetch_go2rtc_streams_sync(
    port: int | None = None,
    timeout: float = _GO2RTC_TIMEOUT_SECONDS,
) -> tuple[dict[str, Any] | None, str | None]:
    """Synchronously fetch live stream statistics from go2rtc."""
    api_port = int(port if port is not None else GO2RTC_API_PORT)
    url = f"http://127.0.0.1:{api_port}/api/streams"
    try:
        response = httpx.get(
            url, timeout=timeout, verify=_NO_CERTIFICATES, trust_env=False
        )
        return _parse_go2rtc_streams_response(response)
    except (httpx.HTTPError, ValueError) as err:
        LOGGER.debug("Failed to fetch go2rtc stream stats from %s: %s", url, err)
        return None, str(err)


def _extract_source_type_from_url(raw_url: Any) -> str | None:
    """Extract normalized protocol/source type from a stream URL."""
    if not isinstance(raw_url, str) or not raw_url.strip():
        return None
    cleaned = raw_url.strip()
    if "://" in cleaned:
        return cleaned.split("://", 1)[0].lower() or None
    if ":" in cleaned:
        return cleaned.split(":", 1)[0].lower() or None
    return None


def _extract_source_type_from_producer(producer: dict[str, Any]) -> str | None:
    """Determine source type from a go2rtc producer payload without leaking URLs."""
    format_name = producer.get("format_name")
    if isinstance(format_name, str) and format_name.strip():
        return format_name.strip().lower()

    protocol = producer.get("protocol")
    if isinstance(protocol, str) and protocol.strip():
        return protocol.strip().split("+", 1)[0].lower()

    return _extract_source_type_from_url(producer.get("url") or producer.get("source"))


def _parse_go2rtc_stream(stream_info: Any) -> dict[str, Any]:
    """Parse producer and consumer telemetry for a single go2rtc stream entry."""
    if not isinstance(stream_info, dict):
        return {
            "stream_registered": False,
            "consumers": 0,
            "active_producers": 0,
            "configured_producers": 0,
            "producer_status": "unavailable",
            "source_type": None,
            "bytes_recv": 0,
            "codecs": [],
            "error": None,
        }

    producers_raw = stream_info.get("producers")
    consumers_raw = stream_info.get("consumers")
    producers = producers_raw if isinstance(producers_raw, list) else []
    consumers = len(consumers_raw) if isinstance(consumers_raw, list) else 0

    active_producers = 0
    configured_producers = len(producers)
    any_error = False
    any_reconnecting = False
    first_error: str | None = None
    source_type: str | None = None
    bytes_recv = 0
    codecs: list[str] = []

    for prod in producers:
        if not isinstance(prod, dict):
            continue

        if source_type is None:
            source_type = _extract_source_type_from_producer(prod)

        prod_error = prod.get("error")
        prod_status = str(prod.get("status", "")).strip().lower()
        has_error = bool(prod_error) or prod_status in {"error", "failed", "offline"}
        is_reconnecting = (
            bool(prod.get("reconnecting")) or prod_status == "reconnecting"
        )

        raw_bytes = prod.get("bytes_recv") or 0
        if _is_real_number(raw_bytes) and raw_bytes > 0:
            bytes_recv += int(raw_bytes)

        receivers = prod.get("receivers")
        has_receivers = isinstance(receivers, list) and len(receivers) > 0
        if isinstance(receivers, list):
            for recv in receivers:
                if not isinstance(recv, dict):
                    continue
                codec = recv.get("codec")
                if isinstance(codec, dict):
                    codec_name = codec.get("codec_name")
                    if isinstance(codec_name, str) and codec_name not in codecs:
                        codecs.append(codec_name)

        has_medias = isinstance(prod.get("medias"), list) and len(prod["medias"]) > 0
        is_active = (
            not has_error
            and not is_reconnecting
            and (
                has_receivers
                or has_medias
                or (_is_real_number(raw_bytes) and raw_bytes > 0)
                or bool(prod.get("remote_addr"))
                or prod.get("id") is not None
                or prod.get("connected") is True
                or prod_status == "connected"
            )
        )

        if is_active:
            active_producers += 1
        if has_error:
            any_error = True
            if first_error is None:
                first_error = (
                    str(prod_error) if prod_error else f"Producer {prod_status}"
                )
        if is_reconnecting:
            any_reconnecting = True

    if active_producers > 0 and not any_error:
        producer_status = "connected"
    elif any_error:
        producer_status = "error"
    elif any_reconnecting or (
        consumers > 0 and configured_producers > 0 and active_producers == 0
    ):
        producer_status = "reconnecting"
    elif configured_producers > 0:
        producer_status = "idle"
    else:
        producer_status = "unavailable"

    return {
        "stream_registered": True,
        "consumers": consumers,
        "active_producers": active_producers,
        "configured_producers": configured_producers,
        "producer_status": producer_status,
        "source_type": source_type,
        "bytes_recv": bytes_recv,
        "codecs": codecs,
        "error": first_error,
    }


def _read_field(obj: Any, key: str, default: Any = None) -> Any:
    """Read an attribute or dict key safely."""
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _extract_camera_source_type(
    config: Any,
    component_name: str | None,
) -> str | None:
    """Derive camera source type from camera config or component name."""
    if isinstance(config, dict):
        protocol = config.get("protocol")
        if isinstance(protocol, str) and protocol.strip():
            return protocol.strip().lower()
        stream_url = config.get("url")
        if isinstance(stream_url, str):
            url_scheme = _extract_source_type_from_url(stream_url)
            if url_scheme:
                return url_scheme
        if config.get("host"):
            return "rtsp"
    if isinstance(component_name, str) and component_name.strip():
        return component_name.strip().lower()
    return None


def _extract_camera_resolution(
    camera_obj: Any,
    config: Any,
) -> tuple[int | None, int | None]:
    """Extract width and height from a camera object or config."""
    resolution = _read_field(camera_obj, "resolution", None)
    if (
        isinstance(resolution, (tuple, list))
        and len(resolution) == _RESOLUTION_PAIR_LEN
        and _is_real_number(resolution[0])
        and _is_real_number(resolution[1])
    ):
        return int(resolution[0]), int(resolution[1])

    width = _read_field(camera_obj, "width", None)
    height = _read_field(camera_obj, "height", None)
    if _is_real_number(width) and _is_real_number(height):
        return int(width), int(height)

    if isinstance(config, dict):
        cfg_w = config.get("width")
        cfg_h = config.get("height")
        if _is_real_number(cfg_w) and _is_real_number(cfg_h):
            return int(cfg_w), int(cfg_h)

    return None, None


def _extract_camera_fps(camera_obj: Any, config: Any) -> float | None:
    """Extract stream FPS from a camera object or config."""
    for attr in ("output_fps", "fps"):
        value = _read_field(camera_obj, attr, None)
        if _is_real_number(value):
            return round(float(value), 2)

    stream = _read_field(camera_obj, "stream", None)
    if stream is not None:
        for attr in ("output_fps", "fps"):
            value = _read_field(stream, attr, None)
            if _is_real_number(value):
                return round(float(value), 2)

    if isinstance(config, dict):
        cfg_fps = config.get("fps")
        if _is_real_number(cfg_fps):
            return round(float(cfg_fps), 2)

    return None


def _build_tns_camera_record(
    identifier: str,
    camera_obj: Any,
    *,
    state: str,
    component_name: str | None = None,
    entry_config: Any = None,
    error: str | None = None,
) -> dict[str, Any]:
    """Normalize a TNS camera domain object or dict into a telemetry record."""
    raw_config = _read_field(camera_obj, "config", None)
    config = raw_config if isinstance(raw_config, dict) else entry_config
    raw_name = _read_field(camera_obj, "name", None)
    name = (
        raw_name
        if isinstance(raw_name, str) and raw_name.strip()
        else (config.get("name") if isinstance(config, dict) else None) or identifier
    )
    is_loaded = state == DomainState.LOADED.value
    raw_connected = _read_field(camera_obj, "connected", False)
    connected = (
        (raw_connected if isinstance(raw_connected, bool) else bool(raw_connected))
        if is_loaded
        else False
    )
    raw_is_on = _read_field(camera_obj, "is_on", True)
    is_on = (raw_is_on if isinstance(raw_is_on, bool) else True) if is_loaded else False
    raw_is_recording = _read_field(camera_obj, "is_recording", False)
    is_recording = (
        (raw_is_recording if isinstance(raw_is_recording, bool) else False)
        if is_loaded
        else False
    )
    raw_live = _read_field(camera_obj, "live_stream_available", False)
    live_stream_available = (
        (raw_live if isinstance(raw_live, bool) else False) if is_loaded else False
    )
    raw_view_first_idle = _read_field(camera_obj, "view_first_idle", False)
    view_first_idle = (raw_view_first_idle is True) if is_loaded else False
    raw_retrying = _read_field(camera_obj, "retrying", False)
    reconnecting = state in {
        DomainState.RETRYING.value,
        DomainState.LOADING.value,
    } or (raw_retrying is True)
    raw_error = error if error is not None else _read_field(camera_obj, "error", None)
    cam_error = raw_error if isinstance(raw_error, str) and raw_error else None
    width, height = _extract_camera_resolution(camera_obj, config)
    fps = _extract_camera_fps(camera_obj, config) if is_loaded else None
    raw_decode_mode = _read_field(camera_obj, "decode_mode", None)
    decode_mode = (
        raw_decode_mode.strip()
        if is_loaded and isinstance(raw_decode_mode, str) and raw_decode_mode.strip()
        else "idle"
    )

    return {
        "identifier": identifier,
        "name": str(name),
        "state": state,
        "component": component_name,
        "source_type": _extract_camera_source_type(config, component_name),
        "connected": connected,
        "is_on": is_on,
        "is_recording": is_recording,
        "view_first_idle": view_first_idle,
        "live_stream_available": live_stream_available,
        "reconnecting": reconnecting,
        "decode_mode": decode_mode,
        "records_camera_times": is_loaded
        and _read_field(camera_obj, "records_camera_times", False) is True,
        "width": width,
        "height": height,
        "fps": fps,
        "error": cam_error,
    }


def _resolve_camera_motion_backend(vis: TNS | None, identifier: str) -> str:
    """Resolve active motion detector backend for a camera."""
    if vis is None:
        return "none"

    registry = getattr(vis, "domain_registry", None)
    if registry is not None:
        try:
            entry = registry.get(MOTION_DETECTOR_DOMAIN, identifier)
        except Exception:  # pylint: disable=broad-except
            entry = None
        if entry is not None:
            state_val = (
                entry.state.value
                if isinstance(entry.state, DomainState)
                else str(entry.state)
            )
            instance = entry.instance if state_val == DomainState.LOADED.value else None
            active = _read_field(instance, "active_motion_backend", None)
            if isinstance(active, str) and active.strip():
                normalized = active.strip()
                return "none" if normalized == "onvif_unsupported" else normalized
            comp_name = getattr(entry, "component_name", None)
            if (
                state_val in {DomainState.LOADED.value, DomainState.LOADING.value}
                and isinstance(comp_name, str)
                and comp_name.strip()
            ):
                return comp_name.strip()

    try:
        md_obj = vis.get_registered_domain(MOTION_DETECTOR_DOMAIN, identifier)
    except (DomainNotRegisteredError, AttributeError):
        md_obj = None

    if md_obj is not None:
        active = _read_field(md_obj, "active_motion_backend", None)
        if isinstance(active, str) and active.strip():
            normalized = active.strip()
            return "none" if normalized == "onvif_unsupported" else normalized
        comp_name = _read_field(md_obj, "_component", None) or _read_field(
            md_obj, "component_name", None
        )
        if isinstance(comp_name, str) and comp_name.strip():
            return comp_name.strip()

    return "none"


def _collect_tns_cameras(vis: TNS | None) -> dict[str, dict[str, Any]]:
    """Collect all configured, loaded, and failed cameras from TNS."""
    cameras: dict[str, dict[str, Any]] = {}
    if vis is None:
        return cameras

    registry = getattr(vis, "domain_registry", None)
    if registry is not None:
        try:
            for identifier in registry.get_identifiers(CAMERA_DOMAIN):
                entry = registry.get(CAMERA_DOMAIN, identifier)
                if entry is None:
                    continue
                state_val = (
                    entry.state.value
                    if isinstance(entry.state, DomainState)
                    else str(entry.state)
                )
                target_obj = (
                    entry.instance
                    if state_val == DomainState.LOADED.value
                    and entry.instance is not None
                    else entry.error_instance
                )
                cameras[identifier] = _build_tns_camera_record(
                    identifier,
                    target_obj,
                    state=state_val,
                    component_name=getattr(entry, "component_name", None),
                    entry_config=getattr(entry, "config", None),
                    error=getattr(entry, "error", None),
                )
        except Exception as err:  # pylint: disable=broad-except
            LOGGER.debug("Could not inspect domain_registry cameras: %s", err)

    try:
        registered = vis.get_registered_identifiers(CAMERA_DOMAIN)
        if isinstance(registered, dict):
            for identifier, cam_obj in registered.items():
                if identifier not in cameras:
                    cameras[identifier] = _build_tns_camera_record(
                        identifier,
                        cam_obj,
                        state=DomainState.LOADED.value,
                    )
    except (DomainNotRegisteredError, AttributeError):
        pass

    vis_data = getattr(vis, "data", None)
    if isinstance(vis_data, dict):
        domains_map = vis_data.get("domains")
        if isinstance(domains_map, dict):
            domain_cameras = domains_map.get(CAMERA_DOMAIN)
            if isinstance(domain_cameras, dict):
                for identifier, cam_obj in domain_cameras.items():
                    if identifier not in cameras:
                        cameras[identifier] = _build_tns_camera_record(
                            identifier,
                            cam_obj,
                            state=DomainState.LOADED.value,
                        )

    return cameras


def _resolve_camera_health_status(
    tns_cam: dict[str, Any] | None,
    stream_stats: dict[str, Any],
    *,
    go2rtc_configured: bool,
) -> tuple[str, bool, bool, str | None]:
    """Correlate TNS camera state with optional go2rtc producer telemetry."""
    producer_status = stream_stats["producer_status"]
    active_producers = stream_stats["active_producers"]
    go2rtc_error = stream_stats["error"]

    if tns_cam is None:
        if producer_status == "connected":
            return "online", True, False, None
        if producer_status == "reconnecting":
            return "degraded", False, True, go2rtc_error
        return "offline", False, False, go2rtc_error

    cam_state = tns_cam["state"]
    cam_connected = tns_cam["connected"]
    cam_is_on = tns_cam["is_on"]
    cam_reconnecting = tns_cam["reconnecting"]
    cam_error = tns_cam["error"] or go2rtc_error

    if cam_state == DomainState.LOADED.value:
        if not cam_is_on:
            if active_producers > 0:
                return "degraded", True, False, cam_error
            return "offline", False, False, cam_error
        if cam_connected:
            if stream_stats["stream_registered"]:
                if producer_status in {"connected", "idle"}:
                    return "online", True, False, None
                return "degraded", True, producer_status == "reconnecting", cam_error
            if go2rtc_configured and tns_cam["live_stream_available"]:
                return "degraded", True, False, cam_error
            return "online", True, False, None
        if active_producers > 0 or producer_status == "reconnecting":
            return "degraded", active_producers > 0, True, cam_error
        return "offline", False, False, cam_error

    if cam_state in {DomainState.RETRYING.value, DomainState.LOADING.value}:
        return "degraded", active_producers > 0, True, cam_error

    if active_producers > 0:
        return "degraded", True, False, cam_error
    return "offline", False, cam_reconnecting, cam_error


def _merge_substream_go2rtc_stats(
    main_stats: dict[str, Any], sub_stats: dict[str, Any]
) -> dict[str, Any]:
    """Roll companion ``<id>__sub`` live stream telemetry into the parent camera."""
    if not sub_stats.get("stream_registered"):
        return main_stats

    statuses = {main_stats["producer_status"], sub_stats["producer_status"]}
    if "connected" in statuses:
        producer_status = "connected"
    elif "reconnecting" in statuses:
        producer_status = "reconnecting"
    elif "idle" in statuses:
        producer_status = "idle"
    else:
        producer_status = main_stats["producer_status"]

    merged_codecs = list(dict.fromkeys([*main_stats["codecs"], *sub_stats["codecs"]]))
    return {
        "stream_registered": (
            main_stats["stream_registered"] or sub_stats["stream_registered"]
        ),
        "consumers": main_stats["consumers"] + sub_stats["consumers"],
        "active_producers": (
            main_stats["active_producers"] + sub_stats["active_producers"]
        ),
        "configured_producers": max(
            main_stats["configured_producers"], sub_stats["configured_producers"]
        ),
        "producer_status": producer_status,
        "source_type": main_stats["source_type"] or sub_stats["source_type"],
        "bytes_recv": main_stats["bytes_recv"] + sub_stats["bytes_recv"],
        "codecs": merged_codecs,
        "error": (
            None
            if producer_status == "connected"
            else (main_stats["error"] or sub_stats["error"])
        ),
    }


def _stream_health_monitor(vis: TNS | None) -> StreamHealthMonitor:
    """Return the monitor of this instance, or an empty one while there is none."""
    monitor = getattr(vis, "data", {}).get(DATA_STREAM_HEALTH)
    if isinstance(monitor, StreamHealthMonitor):
        return monitor
    return StreamHealthMonitor(vis)


def _collect_camera_health(
    vis: TNS | None,
    go2rtc_streams: dict[str, Any] | None,
    go2rtc_error: str | None = None,
    allowed_camera_ids: set[str] | None = None,
    *,
    go2rtc_configured: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Aggregate per-camera stream telemetry from TNS and optional go2rtc."""
    tns_cameras = _collect_tns_cameras(vis)
    streams_map = go2rtc_streams if isinstance(go2rtc_streams, dict) else {}

    ordered_ids = list(tns_cameras.keys())
    for stream_id in sorted(streams_map.keys()):
        if stream_id in tns_cameras:
            continue
        base_id, is_sub = strip_substream_suffix(stream_id)
        if is_sub and (base_id in tns_cameras or base_id in streams_map):
            continue
        ordered_ids.append(stream_id)

    if allowed_camera_ids is not None:
        ordered_ids = [cid for cid in ordered_ids if cid in allowed_camera_ids]

    quality = _stream_health_monitor(vis)
    cameras: list[dict[str, Any]] = []
    for identifier in ordered_ids:
        tns_cam = tns_cameras.get(identifier)
        stream_stats = _merge_substream_go2rtc_stats(
            _parse_go2rtc_stream(streams_map.get(identifier)),
            _parse_go2rtc_stream(streams_map.get(make_substream_id(identifier))),
        )
        status, connected, reconnecting, error = _resolve_camera_health_status(
            tns_cam,
            stream_stats,
            go2rtc_configured=go2rtc_configured,
        )

        producer_status = stream_stats["producer_status"]
        if (
            tns_cam is not None
            and tns_cam["reconnecting"]
            and producer_status == "idle"
        ):
            producer_status = "reconnecting"

        if error is None and status == "degraded" and go2rtc_configured:
            if go2rtc_streams is None and go2rtc_error:
                error = f"go2rtc unreachable: {go2rtc_error}"
            elif (
                tns_cam is not None
                and tns_cam["live_stream_available"]
                and not stream_stats["stream_registered"]
            ):
                error = "Stream not registered in go2rtc"

        source_type = (
            stream_stats["source_type"]
            or (tns_cam["source_type"] if tns_cam else None)
            or "go2rtc"
        )
        name = tns_cam["name"] if tns_cam else identifier
        codecs = stream_stats["codecs"]
        live_stream_available = stream_stats["stream_registered"] or (
            tns_cam["live_stream_available"] if tns_cam else False
        )
        decode_mode = tns_cam["decode_mode"] if tns_cam else "idle"
        motion_backend = _resolve_camera_motion_backend(vis, identifier)

        cameras.append(
            {
                "identifier": identifier,
                "name": name,
                "status": status,
                "producer_status": producer_status,
                "consumers": stream_stats["consumers"],
                "active_consumers": stream_stats["consumers"],
                "active_producers": stream_stats["active_producers"],
                "configured_producers": stream_stats["configured_producers"],
                "source_type": source_type,
                "component": tns_cam["component"] if tns_cam else "go2rtc",
                "connected": connected,
                "reconnecting": reconnecting,
                "is_on": tns_cam["is_on"] if tns_cam else connected,
                "is_recording": tns_cam["is_recording"] if tns_cam else False,
                "view_first_idle": tns_cam["view_first_idle"] if tns_cam else False,
                "live_stream_available": live_stream_available,
                "decode_mode": decode_mode,
                "records_camera_times": bool(
                    tns_cam and tns_cam["records_camera_times"]
                ),
                "motion_backend": motion_backend,
                "bytes_recv": stream_stats["bytes_recv"],
                "codecs": codecs,
                "codec": codecs[0] if codecs else None,
                "width": tns_cam["width"] if tns_cam else None,
                "height": tns_cam["height"] if tns_cam else None,
                "fps": tns_cam["fps"] if tns_cam else None,
                "error": error,
                **quality.camera_details(identifier),
            }
        )

    summary = {
        "total": len(cameras),
        "online": sum(1 for cam in cameras if cam["status"] == "online"),
        "offline": sum(1 for cam in cameras if cam["status"] == "offline"),
        "degraded": sum(1 for cam in cameras if cam["status"] == "degraded"),
        "reconnecting": sum(1 for cam in cameras if cam["reconnecting"]),
        "total_consumers": sum(cam["consumers"] for cam in cameras),
        "go2rtc_reachable": go2rtc_streams is not None,
        "go2rtc_error": go2rtc_error,
    }
    return cameras, summary


def _resolve_hwaccel_backend(vis: TNS | None) -> str:
    """Resolve active or cached FFmpeg hwaccel backend without blocking."""
    if is_global_hwaccel_disabled():
        return "cpu"

    for cam in _collect_tns_cameras(vis).values():
        mode = cam.get("decode_mode")
        if isinstance(mode, str) and mode.startswith("hw:"):
            backend = mode.split(":", 1)[1].strip()
            if backend:
                return backend

    env_backend = os.getenv(ENV_HWACCEL_BACKEND, "").strip().lower()
    if env_backend in ("cpu", "none"):
        return "cpu"
    if env_backend == "vaapi":
        if not is_windows() and os.path.exists("/dev/dri/renderD128"):
            return "vaapi"
        return "cpu"
    if env_backend in HWACCEL_PROFILES:
        return env_backend

    cache_info_fn = getattr(probe_host_hwaccel_backend, "cache_info", None)
    if callable(cache_info_fn):
        try:
            info = cache_info_fn()
            currsize = getattr(info, "currsize", 0)
            if isinstance(currsize, int) and currsize > 0:
                ffmpeg_bin = (
                    os.getenv(ENV_FFMPEG_PATH) or find_ffmpeg_binary() or "ffmpeg"
                )
                return probe_host_hwaccel_backend(ffmpeg_bin)
        except Exception:  # pylint: disable=broad-except
            pass
    elif callable(probe_host_hwaccel_backend):
        # Allow direct monkeypatching in unit tests with plain callables.
        try:
            ffmpeg_bin = os.getenv(ENV_FFMPEG_PATH) or find_ffmpeg_binary() or "ffmpeg"
            probed = probe_host_hwaccel_backend(ffmpeg_bin)
            if isinstance(probed, str) and probed.strip():
                return probed.strip()
        except Exception:  # pylint: disable=broad-except
            pass

    return "cpu"


def _collect_hardware_telemetry(vis: TNS | None) -> dict[str, Any]:
    """Collect hardware decode, global fallback, AI runtime, and reader counts."""
    tns_cameras = _collect_tns_cameras(vis)
    active_frame_readers = sum(
        1
        for cam in tns_cameras.values()
        if cam.get("decode_mode", "idle") not in ("idle", "recording_only")
    )
    yolo_info = get_yolo_accelerator_info()
    return {
        "hwaccel_backend": _resolve_hwaccel_backend(vis),
        "global_hwaccel_fallback": is_global_hwaccel_disabled(),
        "global_hwaccel_fallback_reason": get_global_hwaccel_fallback_reason(),
        "ai_accelerator": yolo_info["ai_accelerator"],
        "cuda_available": bool(yolo_info["cuda_available"]),
        "openvino_available": bool(yolo_info["openvino_available"]),
        "cuda_device_count": yolo_info.get("cuda_device_count"),
        "cuda_device_name": yolo_info.get("cuda_device_name"),
        "recommended_ai_device": yolo_info.get("device"),
        "ai_device_name": yolo_info.get("device_name"),
        "inference_devices": yolo_info.get("inference_devices", []),
        "active_frame_readers": active_frame_readers,
    }


def _collect_core_health(vis: TNS | None) -> dict[str, Any]:
    """Collect host hardware metrics, disk capacity, and native service statuses."""
    now = time.time()
    storage_path = _resolve_storage_path(vis)
    host = _collect_host_metrics(now)
    storage = _collect_storage_metrics(storage_path)
    services = _collect_service_statuses(vis)
    hardware = _collect_hardware_telemetry(vis)
    return {
        "now": now,
        "host": host,
        "storage": storage,
        "services": services,
        "hardware": hardware,
    }


def _collect_camera_lifecycle(vis: TNS | None) -> dict[str, Any]:
    """Return per-camera lifecycle + attachment health, or ``{}`` when absent.

    Read-only and cheap: reads cached ``AttachmentHealth`` records under the
    manager lock. Never probes cameras, touches the DB, or blocks the IOLoop,
    and never raises (degrades to ``{}`` on a minimal boot / in tests).
    """
    manager = getattr(vis, "camera_lifecycle", None)
    if manager is None or not hasattr(manager, "snapshot_all"):
        return {}
    try:
        return manager.snapshot_all()
    except Exception:  # noqa: BLE001
        return {}


def _assemble_system_health(
    vis: TNS | None,
    core_health: dict[str, Any],
    go2rtc_streams: dict[str, Any] | None,
    go2rtc_error: str | None = None,
    allowed_camera_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Combine core system metrics with correlated camera stream telemetry."""
    host = core_health["host"]
    storage = core_health["storage"]
    services = core_health["services"]
    hardware = core_health.get("hardware") or _collect_hardware_telemetry(vis)
    now = core_health["now"]
    go2rtc_configured = bool(services.get("go2rtc", {}).get("configured", False))

    cameras, camera_summary = _collect_camera_health(
        vis,
        go2rtc_streams,
        go2rtc_error=go2rtc_error,
        allowed_camera_ids=allowed_camera_ids,
        go2rtc_configured=go2rtc_configured,
    )

    configured_services = [
        svc for svc in services.values() if svc.get("configured", True)
    ]
    all_services_online = all(svc["online"] for svc in configured_services)
    if storage["status"] == "critical":
        overall_status = "critical"
    elif not all_services_online:
        overall_status = "degraded"
    else:
        overall_status = "healthy"

    return {
        "status": overall_status,
        "host": host,
        "storage": storage,
        "services": services,
        "hardware": hardware,
        "cameras": cameras,
        "camera_summary": camera_summary,
        "camera_lifecycle": _collect_camera_lifecycle(vis),
        "recording_quality": _stream_health_monitor(vis).summary(
            allowed_camera_ids, with_hosts=True
        ),
        "timestamp": round(now, 3),
    }


def _collect_system_health(
    vis: TNS | None,
    *,
    allowed_camera_ids: set[str] | None = None,
    go2rtc_streams: dict[str, Any] | None = None,
    go2rtc_error: str | None = None,
) -> dict[str, Any]:
    """Collect full host, storage, native service, and camera health telemetry."""
    core_health = _collect_core_health(vis)
    go2rtc_svc = core_health["services"].get("go2rtc", {})
    if (
        go2rtc_svc.get("configured", False)
        and go2rtc_streams is None
        and go2rtc_error is None
    ):
        go2rtc_streams, go2rtc_error = _fetch_go2rtc_streams_sync(
            port=go2rtc_svc.get("port")
        )
    return _assemble_system_health(
        vis,
        core_health,
        go2rtc_streams,
        go2rtc_error=go2rtc_error,
        allowed_camera_ids=allowed_camera_ids,
    )


class SystemAPIHandler(BaseAPIHandler):
    """Handler for API calls related to the system."""

    routes = [
        {
            "requires_role": [Role.ADMIN],
            "path_pattern": r"/system/dispatched_events",
            "supported_methods": ["GET"],
            "method": "get_dispatched_events",
        },
        {
            "requires_role": [Role.ADMIN],
            "path_pattern": r"/system/health",
            "supported_methods": ["GET"],
            "method": "get_system_health",
        },
        {
            "requires_role": [Role.ADMIN],
            "path_pattern": r"/health",
            "supported_methods": ["GET"],
            "method": "get_system_health",
        },
        {
            "requires_permission": [LIVE_VIEW],
            "path_pattern": r"/system/recording_quality",
            "supported_methods": ["GET"],
            "method": "get_recording_quality",
        },
    ]

    def _get_allowed_camera_ids(self) -> set[str] | None:
        """Return camera identifiers permitted for current_user, or None for all."""
        if (
            not self.current_user
            or self.current_user.assigned_cameras is None
            or self.current_user.role == Role.ADMIN
        ):
            return None
        return set(self.current_user.assigned_cameras)

    async def get_dispatched_events(self) -> None:
        """Return dispatched events."""
        await self.response_success(
            response={"events": sorted(self._vis.dispatched_events)},
        )

    async def get_recording_quality(self) -> None:
        """Return which cameras of the user lose video, and why.

        Addresses are left out, they are on the health page for administrators.
        """
        await self.response_success(
            response=_stream_health_monitor(self._vis).summary(
                self._get_allowed_camera_ids()
            )
        )

    async def get_system_health(self) -> None:
        """Return host metrics, storage capacity, native services, and camera health."""
        allowed_camera_ids = self._get_allowed_camera_ids()
        go2rtc_configured = _is_go2rtc_configured(self._vis)

        if go2rtc_configured:
            core_health, (go2rtc_streams, go2rtc_error) = await asyncio.gather(
                self.run_in_executor(_collect_core_health, self._vis),
                _fetch_go2rtc_streams(int(GO2RTC_API_PORT)),
            )
        else:
            core_health = await self.run_in_executor(_collect_core_health, self._vis)
            go2rtc_streams, go2rtc_error = None, None

        health = await self.run_in_executor(
            _assemble_system_health,
            self._vis,
            core_health,
            go2rtc_streams,
            go2rtc_error,
            allowed_camera_ids,
        )
        await self.response_success(response=health)
