"""ONVIF Media v1/v2 video encoder inspection and substream optimization helpers."""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any, Literal

from tns.const import SECRETS_PATH
from tns.helpers.nvr_presets import MAX_CHANNEL_NUMBER
from tns.helpers.onvif_discovery import (
    DEFAULT_ONVIF_PORTS,
    ONVIFClient,
    OnvifAuthError,
    OnvifConnectionError,
    OnvifDiscoveryError,
    _STREAM_ROLE_MAIN,
    _STREAM_ROLE_SUB,
    _extract_channel_number,
    _get_mem_cache_mode,
    _is_auth_error,
    _is_connection_error,
    _load_rt_yaml,
    _optional_str,
    _read_device_info,
    _safe_float,
    _safe_int,
    _stream_role_score,
    parse_onvif_port,
    resolve_onvif_port,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

LOGGER = logging.getLogger(__name__)


class _SuppressCurrentThreadFilter(logging.Filter):
    """Filter out noisy third-party ONVIF probe logs for one thread only."""

    def __init__(self, thread_id: int) -> None:
        super().__init__()
        self._thread_id = thread_id

    def filter(self, record: logging.LogRecord) -> bool:
        return record.thread != self._thread_id


@contextmanager
def _suppress_onvif_probe_logs() -> Iterator[None]:
    """Suppress expected third-party onvif-python error logs during probes."""
    tid = threading.get_ident()
    log_filter = _SuppressCurrentThreadFilter(tid)
    loggers = [
        logging.getLogger("onvif.utils.service"),
        logging.getLogger("onvif.client"),
    ]
    for lgr in loggers:
        lgr.addFilter(log_filter)
    try:
        yield
    finally:
        for lgr in loggers:
            lgr.removeFilter(log_filter)


_SUB2_RE = re.compile(
    r"(?:substream[ _-]*[2-9]|/s[2-9](?:/|$)|third|minor|mobile)", re.IGNORECASE
)
_CHANNEL_NUM_RE = re.compile(r"(?:channel|chan|ch)[ _-]*(\d+)", re.IGNORECASE)
_DEFAULT_ENCODER_TIMEOUT = 10.0
_DEFAULT_TARGET_GOP_SECONDS = 1.0
_DEFAULT_MAX_SUBSTREAM_BITRATE_KBPS = 384
_DEFAULT_MAX_SUBSTREAM_WIDTH = 720
_WRITE_PACING_SECONDS = 0.15
# Empty Multicast IPv4Address crashes some embedded gSOAP servers; never bound.
_UNSPECIFIED_IPV4 = "0.0.0.0"  # noqa: S104

_TRANSPORT_ABORT_MARKERS: tuple[str, ...] = (
    "remotedisconnected",
    "connectionreseterror",
    "connection aborted",
    "forcibly closed",
    "remote end closed",
    "broken pipe",
    "10054",
)
_UNSUPPORTED_WRITE_MARKERS: tuple[str, ...] = (
    "actionnotsupported",
    "not implemented",
    "notimplemented",
    "methodnotfound",
    "not supported",
    "read-only",
    "readonly",
)


def _extract_attr(obj: Any, name: str, default: Any = None) -> Any:
    """Read an attribute or dict key cleanly from a Zeep/dict object."""
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _set_attr(obj: Any, name: str, value: Any) -> None:
    """Assign an attribute or dict key on a Zeep/dict object."""
    if isinstance(obj, dict):
        obj[name] = value
    else:
        setattr(obj, name, value)


def _is_transport_abort(err: BaseException) -> bool:
    """Return True when the device abruptly dropped/reset the HTTP connection."""
    if _is_connection_error(err):
        return True
    msg = str(err).lower()
    return any(marker in msg for marker in _TRANSPORT_ABORT_MARKERS)


def _classify_write_error(err: BaseException) -> tuple[str, str, bool]:
    """Return (error_code, user_friendly_message, should_abort_batch)."""
    raw = str(err)
    lower = raw.lower()
    if _is_transport_abort(err):
        return (
            "device_rejected_onvif_write",
            (
                "This NVR/device closed the connection on ONVIF "
                "SetVideoEncoderConfiguration. Its firmware appears to expose ONVIF "
                "encoder settings as read-only (common on multi-channel NVRs). "
                "Update Sub-Stream GOP (1-2s) & Bitrate (256-384 kbps) directly in "
                "the NVR's local/web encoding menu instead."
            ),
            True,
        )
    if _is_auth_error(err):
        return (
            "onvif_admin_required",
            (
                "Device rejected encoder write (NotAuthorized). Verify the ONVIF "
                "account has Administrator write privileges (e.g. Hikvision requires "
                "a dedicated ONVIF Admin user)."
            ),
            True,
        )
    if any(marker in lower for marker in _UNSUPPORTED_WRITE_MARKERS):
        return (
            "read_only_or_unsupported",
            (
                "Device reports SetVideoEncoderConfiguration is unsupported or "
                "read-only on this channel. Adjust encoding in the device's web UI."
            ),
            False,
        )
    return ("encoder_update_failed", raw, False)


def _classify_explicit_role(profile_name: str, profile_token: str) -> str | None:
    """Return explicit role ('main', 'sub', 'sub2') only when naming signals it."""
    combined = f"{profile_name} {profile_token}"
    if _SUB2_RE.search(combined):
        return "sub2"
    score = _stream_role_score(
        {"name": profile_name, "token": profile_token, "rtsp_path": ""}
    )
    if score == _STREAM_ROLE_SUB:
        return "sub"
    if score == _STREAM_ROLE_MAIN:
        return "main"
    return None


def _assign_channel_stream_roles(encoders: list[dict[str, Any]]) -> None:
    """Assign main/sub/sub2 per channel using explicit hints + resolution rank.

    Handles Hikvision (Profile_1/Profile_2), Axis, Tapo/VIGI, Xiongmai (000/001),
    and DVRs whose profile names do not include 'Main' or 'Sub'.
    """
    by_channel: dict[int, list[dict[str, Any]]] = {}
    for enc in encoders:
        by_channel.setdefault(int(enc["channel_index"]), []).append(enc)

    for group in by_channel.values():
        explicit_roles = {
            enc["encoder_token"]: _classify_explicit_role(
                enc["profile_name"], enc["profile_token"]
            )
            for enc in group
        }
        has_explicit_sub = any(role == "sub" for role in explicit_roles.values())
        if has_explicit_sub:
            for enc in group:
                role = explicit_roles[enc["encoder_token"]]
                enc["stream_role"] = role or "main"
            continue

        # Fallback: rank by pixel area then bitrate (largest = main, 2nd = sub)
        ranked = sorted(
            group,
            key=lambda e: (
                1 if explicit_roles[e["encoder_token"]] == "main" else 0,
                (e.get("width") or 0) * (e.get("height") or 0),
                e.get("bitrate_kbps") or 0,
                e.get("fps") or 0,
            ),
            reverse=True,
        )
        for rank_idx, enc in enumerate(ranked):
            explicit = explicit_roles[enc["encoder_token"]]
            if explicit == "sub2":
                enc["stream_role"] = "sub2"
            elif rank_idx == 0:
                enc["stream_role"] = "main"
            elif rank_idx == 1:
                enc["stream_role"] = "sub"
            else:
                enc["stream_role"] = "sub2"


def _parse_int_range(raw_range: Any) -> tuple[int | None, int | None]:
    """Parse an ONVIF IntRange object/dict into (min, max)."""
    if raw_range is None:
        return None, None
    return _safe_int(_extract_attr(raw_range, "Min")), _safe_int(
        _extract_attr(raw_range, "Max")
    )


def _parse_resolutions(raw_res: Any) -> list[dict[str, int]]:
    """Parse ONVIF ResolutionsAvailable (single object or list) into dicts."""
    if raw_res is None:
        return []
    items = raw_res if isinstance(raw_res, (list, tuple)) else [raw_res]
    seen: set[tuple[int, int]] = set()
    resolutions: list[dict[str, int]] = []
    for item in items:
        width = _safe_int(_extract_attr(item, "Width"))
        height = _safe_int(_extract_attr(item, "Height"))
        if (
            width
            and height
            and width > 0
            and height > 0
            and (width, height) not in seen
        ):
            seen.add((width, height))
            resolutions.append({"width": width, "height": height})
    resolutions.sort(key=lambda r: (r["width"] * r["height"], r["width"]))
    return resolutions


def _parse_encoder_options(raw_opts: Any, encoding: str | None) -> dict[str, Any]:
    """Normalize Media v1 or Media2 GetVideoEncoderConfigurationOptions."""
    if raw_opts is None:
        return {}

    # Media2 returns a list of VideoEncoder2ConfigurationOptions entries
    if isinstance(raw_opts, (list, tuple)):
        enc_upper = (encoding or "").upper()
        chosen = None
        for entry in raw_opts:
            entry_enc = str(_extract_attr(entry, "Encoding") or "").upper()
            if enc_upper and entry_enc == enc_upper:
                chosen = entry
                break
        if chosen is None and raw_opts:
            chosen = raw_opts[0]
        if chosen is None:
            return {}
        gov_min, gov_max = _parse_int_range(_extract_attr(chosen, "GovLengthRange"))
        bitrate_min, bitrate_max = _parse_int_range(
            _extract_attr(chosen, "BitrateRange")
        )
        fps_list = _extract_attr(chosen, "FrameRatesSupported") or []
        fps_vals = [
            int(round(val))
            for val in (
                fps_list if isinstance(fps_list, (list, tuple)) else [fps_list]
            )
            if _safe_float(val)
        ]
        resolutions = _parse_resolutions(_extract_attr(chosen, "ResolutionsAvailable"))
        return {
            "gov_min": gov_min,
            "gov_max": gov_max,
            "fps_min": min(fps_vals) if fps_vals else None,
            "fps_max": max(fps_vals) if fps_vals else None,
            "bitrate_min": bitrate_min,
            "bitrate_max": bitrate_max,
            "resolutions": resolutions,
        }

    enc_upper = (encoding or "").upper()
    codec_opts = None
    ext_codec_opts = None
    ext = _extract_attr(raw_opts, "Extension")

    if "H264" in enc_upper or "AVC" in enc_upper:
        codec_opts = _extract_attr(raw_opts, "H264")
        ext_codec_opts = _extract_attr(ext, "H264")
    elif "MPEG4" in enc_upper:
        codec_opts = _extract_attr(raw_opts, "MPEG4")
        ext_codec_opts = _extract_attr(ext, "MPEG4")
    elif "JPEG" in enc_upper:
        codec_opts = _extract_attr(raw_opts, "JPEG")
        ext_codec_opts = _extract_attr(ext, "JPEG")

    if codec_opts is None:
        codec_opts = _extract_attr(raw_opts, "H264") or _extract_attr(
            raw_opts, "MPEG4"
        )
    if ext_codec_opts is None and ext is not None:
        ext_codec_opts = _extract_attr(ext, "H264") or _extract_attr(ext, "MPEG4")

    gov_min, gov_max = _parse_int_range(
        _extract_attr(codec_opts, "GovLengthRange")
        or _extract_attr(ext_codec_opts, "GovLengthRange")
    )
    fps_min, fps_max = _parse_int_range(
        _extract_attr(codec_opts, "FrameRateRange")
        or _extract_attr(ext_codec_opts, "FrameRateRange")
    )
    bitrate_min, bitrate_max = _parse_int_range(
        _extract_attr(ext_codec_opts, "BitrateRange")
        or _extract_attr(codec_opts, "BitrateRange")
    )
    resolutions = _parse_resolutions(
        _extract_attr(codec_opts, "ResolutionsAvailable")
    )
    for ext_res in _parse_resolutions(
        _extract_attr(ext_codec_opts, "ResolutionsAvailable")
    ):
        if ext_res not in resolutions:
            resolutions.append(ext_res)
    resolutions.sort(key=lambda r: (r["width"] * r["height"], r["width"]))

    return {
        "gov_min": gov_min,
        "gov_max": gov_max,
        "fps_min": fps_min,
        "fps_max": fps_max,
        "bitrate_min": bitrate_min,
        "bitrate_max": bitrate_max,
        "resolutions": resolutions,
    }


def _extract_gov_length(vec: Any) -> int | None:
    """Extract GovLength (I-frame interval) from Media v1 or Media2 VEC."""
    top_gov = _safe_int(_extract_attr(vec, "GovLength"))
    if top_gov is not None:
        return top_gov
    h264 = _extract_attr(vec, "H264")
    if h264 is not None:
        gov = _safe_int(_extract_attr(h264, "GovLength"))
        if gov is not None:
            return gov
    mpeg4 = _extract_attr(vec, "MPEG4")
    if mpeg4 is not None:
        gov = _safe_int(_extract_attr(mpeg4, "GovLength"))
        if gov is not None:
            return gov
    return None


def _load_secrets_map(config_path: str) -> dict[str, Any]:
    """Load secrets.yaml adjacent to config_path (or SECRETS_PATH) safely."""
    candidates = []
    if config_path:
        candidates.append(os.path.join(os.path.dirname(config_path), "secrets.yaml"))
    if SECRETS_PATH and SECRETS_PATH not in candidates:
        candidates.append(SECRETS_PATH)
    for path in candidates:
        if path and os.path.isfile(path):
            try:
                _, data = _load_rt_yaml(path)
                if isinstance(data, dict):
                    return dict(data)
            except Exception:  # pylint: disable=broad-except
                LOGGER.debug("Failed loading secrets from %s", path, exc_info=True)
    return {}


def _resolve_secret_value(
    raw_value: Any, secrets_map: dict[str, Any] | None = None
) -> str:
    """Return plain string value, resolving !secret <key> tags server-side."""
    if raw_value is None:
        return ""
    if hasattr(raw_value, "tag") and hasattr(raw_value, "value"):
        tag_str = str(getattr(raw_value.tag, "value", raw_value.tag) or "")
        if tag_str == "!secret" and secrets_map:
            secret_key = str(raw_value.value or "").strip()
            resolved = secrets_map.get(secret_key)
            return "" if resolved is None else str(resolved)
        return ""
    return str(raw_value)


def _sanitize_vec_for_write(vec: Any) -> None:
    """Ensure Multicast address is non-null so embedded gSOAP servers don't crash."""
    multicast = _extract_attr(vec, "Multicast")
    if multicast is None:
        return
    addr = _extract_attr(multicast, "Address")
    if addr is None:
        return
    addr_type = str(_extract_attr(addr, "Type") or "").strip()
    if addr_type == "IPv4" and not _extract_attr(addr, "IPv4Address"):
        _set_attr(addr, "IPv4Address", _UNSPECIFIED_IPV4)
    elif addr_type == "IPv6" and not _extract_attr(addr, "IPv6Address"):
        _set_attr(addr, "IPv6Address", "::")


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _configured_onvif_targets(
    data: dict[str, Any], secrets_map: dict[str, Any]
) -> list[dict[str, Any]]:
    """Merge each configured camera with its saved ONVIF entry.

    ONVIF entries live under ``onvif.cameras.<id>`` (the ONVIF component's key)
    and carry port/login but no host, which belongs to the camera. The old
    singular ``onvif.camera`` is still read; ``cameras`` wins.
    """
    onvif_root = _mapping(data.get("onvif"))
    onvif_cams = {
        **_mapping(onvif_root.get("camera")),
        **_mapping(onvif_root.get("cameras")),
    }
    ffmpeg_cams = _mapping(_mapping(data.get("ffmpeg")).get("camera"))

    targets: list[dict[str, Any]] = []
    for cam_id in dict.fromkeys([*ffmpeg_cams.keys(), *onvif_cams.keys()]):
        ff_dict = _mapping(ffmpeg_cams.get(cam_id))
        onv_dict = _mapping(onvif_cams.get(cam_id))
        host = str(onv_dict.get("host") or ff_dict.get("host") or "").strip()
        if not host:
            continue
        raw_port = onv_dict.get("port")
        try:
            port = parse_onvif_port(raw_port) if raw_port is not None else None
        except (ValueError, TypeError):
            port = None
        targets.append(
            {
                "camera_id": str(cam_id),
                "name": str(ff_dict.get("name") or cam_id).strip() or str(cam_id),
                "host": host,
                "port": port,
                "use_https": bool(onv_dict.get("use_https", False)),
                "onvif_username": _resolve_secret_value(
                    onv_dict.get("username"), secrets_map
                ),
                "onvif_password": _resolve_secret_value(
                    onv_dict.get("password"), secrets_map
                ),
                "device_username": _resolve_secret_value(
                    ff_dict.get("username"), secrets_map
                ),
                "device_password": _resolve_secret_value(
                    ff_dict.get("password"), secrets_map
                ),
                "has_onvif_config": bool(onv_dict),
            }
        )
    return targets


def _load_onvif_targets(config_path: str) -> list[dict[str, Any]] | None:
    if not config_path or not os.path.isfile(config_path):
        return None
    try:
        _, data = _load_rt_yaml(config_path)
    except Exception:  # pylint: disable=broad-except
        LOGGER.debug("Failed loading config.yaml for ONVIF devices", exc_info=True)
        return None
    return _configured_onvif_targets(data, _load_secrets_map(config_path))


def list_onvif_devices_from_config(config_path: str) -> list[dict[str, Any]]:
    """Group configured cameras/NVRs from config.yaml into unique ONVIF targets."""
    targets = _load_onvif_targets(config_path)
    if not targets:
        return []

    ported_keys: dict[tuple[str, bool], set[int]] = {}
    for target in targets:
        if target["port"] is not None:
            ported_keys.setdefault(
                (target["host"], target["use_https"]), set()
            ).add(target["port"])

    grouped: dict[tuple[str, int | None, bool], dict[str, Any]] = {}
    for target in targets:
        port = target["port"]
        if port is None:
            # A channel without its own ONVIF entry belongs to the same
            # device as its host's channels that have one (one NVR, one row).
            host_ports = ported_keys.get((target["host"], target["use_https"]))
            if host_ports and len(host_ports) == 1:
                port = next(iter(host_ports))
        key = (target["host"], port, target["use_https"])
        has_login = bool(
            target["onvif_username"]
            or target["onvif_password"]
            or target["device_username"]
            or target["device_password"]
        )
        entry = grouped.get(key)
        if entry is None:
            entry = {
                "host": target["host"],
                "port": port,
                "use_https": target["use_https"],
                "camera_count": 0,
                "camera_ids": [],
                "camera_names": [],
                "has_credentials": False,
                "has_onvif_config": False,
            }
            grouped[key] = entry
        entry["camera_count"] += 1
        entry["camera_ids"].append(target["camera_id"])
        entry["camera_names"].append(target["name"])
        entry["has_credentials"] = entry["has_credentials"] or has_login
        entry["has_onvif_config"] = (
            entry["has_onvif_config"] or target["has_onvif_config"]
        )

    devices = list(grouped.values())
    devices.sort(key=lambda item: (-item["camera_count"], item["host"]))
    return devices


def resolve_device_credentials_from_config(
    config_path: str,
    host: str,
    target_port: int | None = None,
    *,
    login: Literal["device", "onvif"] = "device",
) -> tuple[str, str, int | None, bool]:
    """Look up stored username, password, ONVIF port, and use_https for host.

    ``login="onvif"`` prefers the saved ONVIF login (ONVIF calls); the default
    ``"device"`` prefers the camera's own login, which vendor HTTP APIs need
    (some brands keep ONVIF users separate from web users). Either falls back
    to the other when its own is empty.
    """
    targets = _load_onvif_targets(config_path)
    if not targets:
        return "", "", None, False

    target_host = host.strip().lower()
    order = ("onvif", "device") if login == "onvif" else ("device", "onvif")
    candidates: list[tuple[tuple[str, str, int | None, bool], bool]] = []
    for target in targets:
        if target["host"].lower() != target_host:
            continue
        username, password = "", ""
        for kind in order:
            if target[f"{kind}_username"] or target[f"{kind}_password"]:
                username = target[f"{kind}_username"]
                password = target[f"{kind}_password"]
                break
        candidate = (username, password, target["port"], target["use_https"])
        if target_port is not None and target["port"] == target_port:
            return candidate
        candidates.append((candidate, target["has_onvif_config"]))

    for candidate, has_onvif in candidates:
        if has_onvif:
            return candidate
    for candidate, _has_onvif in candidates:
        if candidate[0] or candidate[1]:
            return candidate
    return ("", "", None, False)


def _connect_onvif_media(
    host: str,
    port: int | str | None,
    username: str,
    password: str,
    use_https: bool,
    timeout: float,
) -> tuple[Any, Any, int]:
    """Connect to an ONVIF device and return (client, media_service, port)."""
    if ONVIFClient is None:
        raise OnvifDiscoveryError(
            "onvif-python is not installed in this Python environment"
        )

    parsed_port = parse_onvif_port(port)
    if parsed_port is not None:
        candidate_ports = [parsed_port]
    else:
        resolved = resolve_onvif_port(
            host, use_https=use_https, timeout=min(timeout, 3.0)
        )
        candidate_ports = (
            [resolved] if resolved is not None else list(DEFAULT_ONVIF_PORTS)
        )

    last_error: Exception | None = None
    for cand_port in candidate_ports:
        for http_digest in (False, True):
            if http_digest and not username and not password:
                continue
            try:
                with _suppress_onvif_probe_logs():
                    client = ONVIFClient(
                        host,
                        cand_port,
                        username or None,
                        password or None,
                        http_digest=http_digest,
                        timeout=timeout,
                        cache=_get_mem_cache_mode(),
                        use_https=use_https,
                        verify_ssl=False,
                    )
                    media = client.media()
            except Exception as err:  # pylint: disable=broad-except
                last_error = err
                if _is_auth_error(err):
                    if not http_digest and (username or password):
                        continue
                    raise OnvifAuthError(
                        "ONVIF authentication failed. Verify the username and password."
                    ) from err
                if _is_connection_error(err):
                    break
                raise OnvifConnectionError(
                    f"Failed connecting to ONVIF {host}:{cand_port}: {err}"
                ) from err
            else:
                return client, media, cand_port

    raise OnvifConnectionError(
        f"Unable to connect to ONVIF Media service at {host} "
        f"(check that ONVIF is enabled on the device): {last_error}"
    )


def _try_get_media2(client: Any) -> Any | None:
    """Return ONVIF Media2 (ver20) service handle if supported by the device."""
    media2_fn = getattr(client, "media2", None)
    if not callable(media2_fn):
        return None
    try:
        with _suppress_onvif_probe_logs():
            return media2_fn()
    except Exception:  # pylint: disable=broad-except
        return None


def _needs_substream_optimization(encoder: dict[str, Any]) -> bool:
    """Return True if a substream encoder would benefit from faster GOP/bitrate."""
    if encoder.get("stream_role") != "sub":
        return False
    target = compute_recommended_substream_target(encoder)
    return bool(target.get("changed"))


def compute_recommended_substream_target(
    encoder: dict[str, Any],
    *,
    target_gop_seconds: float = _DEFAULT_TARGET_GOP_SECONDS,
    max_bitrate_kbps: int = _DEFAULT_MAX_SUBSTREAM_BITRATE_KBPS,
    max_width: int = _DEFAULT_MAX_SUBSTREAM_WIDTH,
) -> dict[str, Any]:
    """Compute safe, vendor-clamped optimal substream encoder settings."""
    options = encoder.get("options") or {}
    cur_fps = _safe_int(encoder.get("fps")) or 15
    cur_bitrate = _safe_int(encoder.get("bitrate_kbps"))
    cur_gov = _safe_int(encoder.get("gov_length"))
    cur_width = _safe_int(encoder.get("width"))
    cur_height = _safe_int(encoder.get("height"))

    fps_min = _safe_int(options.get("fps_min"))
    fps_max = _safe_int(options.get("fps_max"))
    target_fps = cur_fps
    if fps_min is not None:
        target_fps = max(target_fps, fps_min)
    if fps_max is not None:
        target_fps = min(target_fps, fps_max)

    gov_min = _safe_int(options.get("gov_min"))
    gov_max = _safe_int(options.get("gov_max"))
    desired_gov = max(1, round(target_fps * max(0.5, target_gop_seconds)))
    if gov_min is not None:
        desired_gov = max(desired_gov, gov_min)
    if gov_max is not None:
        desired_gov = min(desired_gov, gov_max)

    target_gov = (
        min(cur_gov, desired_gov)
        if cur_gov is not None and cur_gov > 0
        else desired_gov
    )
    if gov_min is not None:
        target_gov = max(target_gov, gov_min)

    bitrate_min = _safe_int(options.get("bitrate_min"))
    bitrate_max = _safe_int(options.get("bitrate_max"))
    if cur_bitrate is not None and cur_bitrate > 0:
        target_bitrate = min(cur_bitrate, max_bitrate_kbps)
    else:
        target_bitrate = max_bitrate_kbps
    if bitrate_min is not None:
        target_bitrate = max(target_bitrate, bitrate_min)
    if bitrate_max is not None:
        target_bitrate = min(target_bitrate, bitrate_max)

    target_width = cur_width
    target_height = cur_height
    available_res = options.get("resolutions") or []
    if (
        cur_width is not None
        and cur_width > max_width
        and isinstance(available_res, list)
        and available_res
    ):
        fitting = [
            res
            for res in available_res
            if isinstance(res, dict)
            and (_safe_int(res.get("width")) or 0) <= max_width
            and (_safe_int(res.get("width")) or 0) > 0
            and (_safe_int(res.get("height")) or 0) > 0
        ]
        if fitting:
            best = max(fitting, key=lambda r: (r["width"] * r["height"], r["width"]))
            target_width = int(best["width"])
            target_height = int(best["height"])

    changed = (
        (cur_gov is not None and target_gov != cur_gov)
        or (cur_bitrate is not None and target_bitrate != cur_bitrate)
        or (
            target_width is not None
            and cur_width is not None
            and (target_width != cur_width or target_height != cur_height)
        )
    )

    return {
        "gov_length": target_gov,
        "bitrate_kbps": target_bitrate,
        "fps": target_fps,
        "width": target_width,
        "height": target_height,
        "changed": changed,
    }


def _extract_profile_encoder_tuple(
    profile: Any, is_media2: bool
) -> tuple[Any, Any, str, str]:
    """Extract (vec, vsc, profile_token, profile_name) for Media v1 or Media2."""
    profile_token = _optional_str(_extract_attr(profile, "token")) or ""
    profile_name = _optional_str(_extract_attr(profile, "Name")) or profile_token
    if is_media2:
        cfgs = _extract_attr(profile, "Configurations")
        vec = _extract_attr(cfgs, "VideoEncoder")
        vsc = _extract_attr(cfgs, "VideoSource")
    else:
        vec = _extract_attr(profile, "VideoEncoderConfiguration")
        vsc = _extract_attr(profile, "VideoSourceConfiguration")
    return vec, vsc, profile_token, profile_name


def get_onvif_encoder_configs(
    *,
    host: str,
    port: int | str | None = "auto",
    username: str = "",
    password: str = "",
    use_https: bool = False,
    timeout: float = _DEFAULT_ENCODER_TIMEOUT,
    include_options: bool = True,
) -> dict[str, Any]:
    """Fetch all ONVIF video encoder configurations (Media v1 with Media2 fallback)."""
    client, media, resolved_port = _connect_onvif_media(
        host=host,
        port=port,
        username=username,
        password=password,
        use_https=use_https,
        timeout=timeout,
    )
    with _suppress_onvif_probe_logs():
        try:
            device_info = _read_device_info(client)
        except OnvifConnectionError:
            device_info = {}

    is_media2 = False
    active_media = media
    profiles: list[Any] = []
    try:
        with _suppress_onvif_probe_logs():
            profiles = list(media.GetProfiles() or [])
    except Exception as err:  # pylint: disable=broad-except
        if _is_auth_error(err):
            raise OnvifAuthError("ONVIF authentication failed") from err
        LOGGER.debug("Media v1 GetProfiles failed on %s: %s", host, err)

    if not profiles:
        media2 = _try_get_media2(client)
        if media2 is not None:
            try:
                with _suppress_onvif_probe_logs():
                    profiles = list(media2.GetProfiles(Type="All") or [])
                if profiles:
                    is_media2 = True
                    active_media = media2
            except Exception as err:  # pylint: disable=broad-except
                if _is_auth_error(err):
                    raise OnvifAuthError("ONVIF authentication failed") from err
                raise OnvifConnectionError(
                    f"ONVIF GetProfiles failed on {host}:{resolved_port}: {err}"
                ) from err

    if not profiles:
        raise OnvifConnectionError(
            f"No ONVIF Media profiles returned by {host}:{resolved_port}"
        )

    encoders: list[dict[str, Any]] = []
    seen_tokens: set[str] = set()
    options_cache: dict[str, dict[str, Any]] = {}

    for idx, profile in enumerate(profiles):
        vec, vsc, raw_ptok, raw_pname = _extract_profile_encoder_tuple(
            profile, is_media2
        )
        if vec is None:
            continue
        vec_token = _optional_str(_extract_attr(vec, "token"))
        if not vec_token or vec_token in seen_tokens:
            continue
        seen_tokens.add(vec_token)

        profile_token = raw_ptok or f"p{idx + 1}"
        profile_name = raw_pname or profile_token
        encoder_name = _optional_str(_extract_attr(vec, "Name")) or vec_token
        encoding = _optional_str(_extract_attr(vec, "Encoding")) or "H264"

        res = _extract_attr(vec, "Resolution")
        width = _safe_int(_extract_attr(res, "Width"))
        height = _safe_int(_extract_attr(res, "Height"))

        rc = _extract_attr(vec, "RateControl")
        fps = _safe_int(_extract_attr(rc, "FrameRateLimit"))
        bitrate_kbps = _safe_int(_extract_attr(rc, "BitrateLimit"))
        encoding_interval = _safe_int(_extract_attr(rc, "EncodingInterval"))

        gov_length = _extract_gov_length(vec)
        quality = _safe_float(_extract_attr(vec, "Quality"))

        vsc_token = _optional_str(_extract_attr(vsc, "SourceToken"))
        vsc_name = _optional_str(_extract_attr(vsc, "Name"))
        channel_num: int | None = None
        ch_match = _CHANNEL_NUM_RE.search(f"{vsc_name or ''} {profile_name}")
        if ch_match:
            parsed_ch = int(ch_match.group(1))
            if 1 <= parsed_ch <= MAX_CHANNEL_NUMBER:
                channel_num = parsed_ch
        if channel_num is None:
            extracted_num, _ = _extract_channel_number(
                vsc_token or "",
                [
                    {
                        "name": profile_name,
                        "token": profile_token,
                        "rtsp_path": "",
                        "_video_source_name": vsc_name,
                    }
                ],
            )
            channel_num = extracted_num
        channel_index = int(channel_num) if channel_num is not None else idx + 1

        if (
            (width or 0) <= 0
            and (height or 0) <= 0
            and (fps or 0) <= 0
            and (bitrate_kbps or 0) <= 0
        ):
            continue

        keyframe_sec = (
            round(gov_length / fps, 2)
            if gov_length is not None and gov_length > 0 and fps is not None and fps > 0
            else None
        )

        encoders.append(
            {
                "profile_token": profile_token,
                "profile_name": profile_name,
                "encoder_token": vec_token,
                "encoder_name": encoder_name,
                "channel_index": channel_index,
                "stream_role": "main",
                "media_version": "v2" if is_media2 else "v1",
                "encoding": encoding,
                "width": width,
                "height": height,
                "fps": fps,
                "bitrate_kbps": bitrate_kbps,
                "encoding_interval": encoding_interval,
                "gov_length": gov_length,
                "keyframe_interval_sec": keyframe_sec,
                "quality": quality,
                "options": {},
            }
        )

    _assign_channel_stream_roles(encoders)

    for record in encoders:
        role = record["stream_role"]
        vec_token = record["encoder_token"]
        encoding = record["encoding"]
        opts: dict[str, Any] = {}
        if include_options and role in {"sub", "main"}:
            cache_key = (
                f"sub:{vec_token}" if role == "sub" else f"main:{encoding.upper()}"
            )
            if cache_key in options_cache:
                opts = options_cache[cache_key]
            else:
                try:
                    with _suppress_onvif_probe_logs():
                        raw_opts = active_media.GetVideoEncoderConfigurationOptions(
                            ConfigurationToken=vec_token,
                            ProfileToken=record["profile_token"],
                        )
                    opts = _parse_encoder_options(raw_opts, encoding)
                except Exception as err:  # pylint: disable=broad-except
                    LOGGER.debug(
                        "GetVideoEncoderConfigurationOptions failed for %s: %s",
                        vec_token,
                        err,
                    )
                    opts = {}
                options_cache[cache_key] = opts

        record["options"] = opts
        record["recommended"] = (
            compute_recommended_substream_target(record) if role == "sub" else None
        )
        record["needs_optimization"] = _needs_substream_optimization(record)

    role_order = {"sub": 0, "main": 1, "sub2": 2}
    encoders.sort(
        key=lambda item: (
            item["channel_index"],
            role_order.get(item["stream_role"], 3),
            item["profile_name"],
        )
    )

    substreams = [e for e in encoders if e["stream_role"] == "sub"]
    optimizable = [e for e in substreams if e["needs_optimization"]]

    return {
        "host": host,
        "resolved_port": resolved_port,
        "use_https": use_https,
        "media_version": "v2" if is_media2 else "v1",
        "device_info": device_info,
        "encoders": encoders,
        "substream_count": len(substreams),
        "optimizable_count": len(optimizable),
    }


def _collect_live_vec_objects(
    client: Any, media: Any
) -> tuple[dict[str, tuple[Any, bool]], Any | None]:
    """Fetch live Zeep VideoEncoderConfiguration objects from Media v1 and/or v2."""
    configs_by_token: dict[str, tuple[Any, bool]] = {}
    vec_list: list[Any] = []
    with _suppress_onvif_probe_logs():
        try:
            vec_list = list(media.GetVideoEncoderConfigurations() or [])
        except Exception:  # pylint: disable=broad-except
            vec_list = []
        if not vec_list:
            try:
                for prof in media.GetProfiles() or []:
                    vec = _extract_attr(prof, "VideoEncoderConfiguration")
                    if vec is not None:
                        vec_list.append(vec)
            except Exception:  # pylint: disable=broad-except
                pass

    for vec in vec_list:
        token = _optional_str(_extract_attr(vec, "token"))
        if token and token not in configs_by_token:
            configs_by_token[token] = (vec, False)

    media2: Any | None = None
    if not configs_by_token:
        media2 = _try_get_media2(client)
        if media2 is not None:
            with _suppress_onvif_probe_logs():
                try:
                    for vec2 in media2.GetVideoEncoderConfigurations() or []:
                        token = _optional_str(_extract_attr(vec2, "token"))
                        if token and token not in configs_by_token:
                            configs_by_token[token] = (vec2, True)
                except Exception:  # pylint: disable=broad-except
                    pass
    return configs_by_token, media2


def apply_onvif_encoder_updates(
    *,
    host: str,
    updates: list[dict[str, Any]],
    port: int | str | None = "auto",
    username: str = "",
    password: str = "",
    use_https: bool = False,
    timeout: float = _DEFAULT_ENCODER_TIMEOUT,
) -> dict[str, Any]:
    """Apply per-token encoder changes with transport circuit-breaker & pacing."""
    client, media, resolved_port = _connect_onvif_media(
        host=host,
        port=port,
        username=username,
        password=password,
        use_https=use_https,
        timeout=timeout,
    )

    configs_by_token, media2 = _collect_live_vec_objects(client, media)

    results: list[dict[str, Any]] = []
    updated_count = 0
    failed_count = 0
    aborted = False
    abort_reason: str | None = None
    abort_code: str | None = None

    for idx, item in enumerate(updates):
        token = str(item.get("encoder_token") or "").strip()
        if aborted:
            results.append(
                {
                    "encoder_token": token,
                    "ok": False,
                    "error_code": abort_code or "aborted",
                    "error": abort_reason or "Aborted after device connection drop",
                }
            )
            failed_count += 1
            continue

        if not token or token not in configs_by_token:
            failed_count += 1
            results.append(
                {
                    "encoder_token": token,
                    "ok": False,
                    "error_code": "token_not_found",
                    "error": (
                        f"Encoder configuration token '{token}' not found on device"
                    ),
                }
            )
            continue

        vec, is_media2_vec = configs_by_token[token]
        applied: dict[str, Any] = {}

        try:
            _sanitize_vec_for_write(vec)
            rc = _extract_attr(vec, "RateControl")
            if rc is not None:
                if item.get("fps") is not None:
                    fps_val = int(item["fps"])
                    _set_attr(rc, "FrameRateLimit", fps_val)
                    applied["fps"] = fps_val
                if item.get("bitrate_kbps") is not None:
                    bitrate_val = int(item["bitrate_kbps"])
                    _set_attr(rc, "BitrateLimit", bitrate_val)
                    applied["bitrate_kbps"] = bitrate_val

            res = _extract_attr(vec, "Resolution")
            if res is not None:
                if item.get("width") is not None and item.get("height") is not None:
                    w_val = int(item["width"])
                    h_val = int(item["height"])
                    _set_attr(res, "Width", w_val)
                    _set_attr(res, "Height", h_val)
                    applied["width"] = w_val
                    applied["height"] = h_val

            if item.get("gov_length") is not None:
                gov_val = int(item["gov_length"])
                h264 = _extract_attr(vec, "H264")
                mpeg4 = _extract_attr(vec, "MPEG4")
                if is_media2_vec or (
                    hasattr(vec, "GovLength")
                    or (isinstance(vec, dict) and "GovLength" in vec)
                ):
                    _set_attr(vec, "GovLength", gov_val)
                    applied["gov_length"] = gov_val
                elif h264 is not None:
                    _set_attr(h264, "GovLength", gov_val)
                    applied["gov_length"] = gov_val
                elif mpeg4 is not None:
                    _set_attr(mpeg4, "GovLength", gov_val)
                    applied["gov_length"] = gov_val

            with _suppress_onvif_probe_logs():
                if is_media2_vec and media2 is not None:
                    media2.SetVideoEncoderConfiguration(Configuration=vec)
                else:
                    media.SetVideoEncoderConfiguration(
                        Configuration=vec,
                        ForcePersistence=True,
                    )
            updated_count += 1
            results.append(
                {
                    "encoder_token": token,
                    "ok": True,
                    "applied": applied,
                }
            )
            if idx + 1 < len(updates) and _WRITE_PACING_SECONDS > 0:
                time.sleep(_WRITE_PACING_SECONDS)
        except Exception as err:  # pylint: disable=broad-except
            failed_count += 1
            err_code, friendly_msg, should_abort = _classify_write_error(err)
            LOGGER.warning(
                "ONVIF SetVideoEncoderConfiguration failed for %s (%s) [%s]: %s",
                host,
                token,
                err_code,
                err,
            )
            results.append(
                {
                    "encoder_token": token,
                    "ok": False,
                    "error_code": err_code,
                    "error": friendly_msg,
                }
            )
            if should_abort:
                aborted = True
                abort_code = err_code
                abort_reason = friendly_msg

    return {
        "host": host,
        "resolved_port": resolved_port,
        "updated_count": updated_count,
        "failed_count": failed_count,
        "aborted": aborted,
        "abort_reason": abort_reason,
        "results": results,
    }


def optimize_onvif_substreams(
    *,
    host: str,
    port: int | str | None = "auto",
    username: str = "",
    password: str = "",
    use_https: bool = False,
    timeout: float = _DEFAULT_ENCODER_TIMEOUT,
    target_gop_seconds: float = _DEFAULT_TARGET_GOP_SECONDS,
    max_bitrate_kbps: int = _DEFAULT_MAX_SUBSTREAM_BITRATE_KBPS,
    max_width: int = _DEFAULT_MAX_SUBSTREAM_WIDTH,
    encoder_tokens: list[str] | None = None,
) -> dict[str, Any]:
    """One-click optimize all active ONVIF substream encoders for fast grid load."""
    snapshot = get_onvif_encoder_configs(
        host=host,
        port=port,
        username=username,
        password=password,
        use_https=use_https,
        timeout=timeout,
        include_options=True,
    )
    allowed = {str(t).strip() for t in encoder_tokens} if encoder_tokens else None

    updates: list[dict[str, Any]] = []
    skipped_count = 0

    for enc in snapshot["encoders"]:
        if enc.get("stream_role") != "sub":
            continue
        token = str(enc.get("encoder_token") or "")
        if allowed is not None and token not in allowed:
            continue

        target = compute_recommended_substream_target(
            enc,
            target_gop_seconds=target_gop_seconds,
            max_bitrate_kbps=max_bitrate_kbps,
            max_width=max_width,
        )
        if not target["changed"]:
            skipped_count += 1
            continue

        update_payload: dict[str, Any] = {
            "encoder_token": token,
            "gov_length": target["gov_length"],
            "bitrate_kbps": target["bitrate_kbps"],
            "fps": target["fps"],
        }
        if target["width"] and target["height"]:
            update_payload["width"] = target["width"]
            update_payload["height"] = target["height"]
        updates.append(update_payload)

    if not updates:
        return {
            "host": host,
            "resolved_port": snapshot["resolved_port"],
            "optimized_count": 0,
            "skipped_count": skipped_count,
            "failed_count": 0,
            "aborted": False,
            "abort_reason": None,
            "results": [],
        }

    apply_res = apply_onvif_encoder_updates(
        host=host,
        updates=updates,
        port=snapshot["resolved_port"],
        username=username,
        password=password,
        use_https=use_https,
        timeout=timeout,
    )
    return {
        "host": host,
        "resolved_port": apply_res["resolved_port"],
        "optimized_count": apply_res["updated_count"],
        "skipped_count": skipped_count,
        "failed_count": apply_res["failed_count"],
        "aborted": apply_res["aborted"],
        "abort_reason": apply_res["abort_reason"],
        "results": apply_res["results"],
    }
