"""ONVIF discovery, auto-port probing, profile extraction, and config helpers."""

from __future__ import annotations

import ipaddress
import logging
import os
import re
import socket
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from typing import Any
from urllib.parse import unquote, urlsplit, urlunsplit

import requests
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, TaggedScalar

try:
    from zeep.exceptions import Fault
except ImportError:
    Fault = None  # type: ignore[assignment, misc]

try:
    from onvif import (  # type: ignore[attr-defined]
        CacheMode,
        ONVIFClient,
        ONVIFDiscovery,
        ONVIFOperationException,
    )
except ImportError:
    CacheMode = None  # type: ignore[assignment, misc]
    ONVIFClient = None  # type: ignore[assignment, misc]
    ONVIFDiscovery = None  # type: ignore[assignment, misc]

    class ONVIFOperationException(Exception):  # type: ignore[no-redef]
        """Fallback exception when onvif-python is not installed."""


LOGGER = logging.getLogger(__name__)

DEFAULT_ONVIF_PORTS: tuple[int, ...] = (80, 8000, 8080, 8899)
_MAX_PORT = 65535
_MAX_NVR_CHANNELS = 64
_STREAM_ROLE_MAIN = 2
_STREAM_ROLE_NEUTRAL = 1
_STREAM_ROLE_SUB = 0
_CAMERA_ID_RE = re.compile(r"^[a-z0-9_]+$")
_HTTP_401_RE = re.compile(r"\b40[13]\b")
_SUB_WORD_RE = re.compile(r"(?:^|[^a-z])sub(?:\d*|[^a-z]|$)")
_SUB_ALT_WORD_RE = re.compile(
    r"(?:^|[^a-z])(?:third|minor|mobile)(?:stream|\d*|[^a-z]|$)"
)
_MAIN_WORD_RE = re.compile(r"(?:^|[^a-z])main(?:\d*|[^a-z]|$)")
_SUB_PATH_RE = re.compile(
    r"(?:"
    r"/s[1-9]\d*(?:/|$|\?)"
    r"|[?&]subtype=[1-9]\d*\b"
    r"|/streaming/channels/\d+0[2-9](?:/|$|\?)"
    r"|streamtype=sub\b"
    r"|_sub(?:/|$|\?)"
    r"|/sub(?:/|$|\?)"
    r"|/ch\d+/[1-9]\d*(?:/|$|\?)"
    r"|/stream[2-9]\d*(?:/|\?|$)"
    r")"
)
_MAIN_PATH_RE = re.compile(
    r"(?:"
    r"/s0(?:/|$|\?)"
    r"|[?&]subtype=0\b"
    r"|/streaming/channels/\d+01(?:/|$|\?)"
    r"|streamtype=main\b"
    r"|_main(?:/|$|\?)"
    r"|/main(?:/|$|\?)"
    r"|/ch\d+/0(?:/|$|\?)"
    r"|/stream1(?:/|\?|$)"
    r")"
)
_VSC_CHANNEL_NAME_RE = re.compile(r"(?:channel|chan|ch)[ _-]*(\d+)", re.IGNORECASE)
_TRAILING_DIGITS_RE = re.compile(r"(\d+)$")
_PATH_CHANNEL_RES: tuple[re.Pattern[str], ...] = (
    re.compile(r"/unicast/c(\d+)/", re.IGNORECASE),
    re.compile(r"[?&](?:channel|ch)=(\d+)", re.IGNORECASE),
    re.compile(r"/streaming/channels/(\d+)0\d(?:/|\?|$)", re.IGNORECASE),
    re.compile(r"/ch(?:id=)?(\d+)(?:/|&|\?|$)", re.IGNORECASE),
)
_SOURCE_TOKEN_CH_RE = re.compile(
    r"(?:video_?source|channel|ch|vs)[ _-]*(\d+)", re.IGNORECASE
)
_DIGITS_RE = re.compile(r"\d+")
_OSD_STRFTIME_RE = re.compile(r"%[YmdHMSyIpaAbB]")
_OSD_FORMAT_RE = re.compile(
    r"\b(?:"
    r"y{2,4}[-/.]m{1,2}[-/.]d{1,2}"
    r"|d{1,2}[-/.]m{1,2}[-/.]y{2,4}"
    r"|m{1,2}[-/.]d{1,2}[-/.]y{2,4}"
    r"|h{1,2}:m{2}(?::s{2})?"
    r")\b",
    re.IGNORECASE,
)
_OSD_NUMERIC_DATETIME_RES: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"^\d{4}[-/]\d{1,2}[-/]\d{1,2}(?:[\sT]+\d{1,2}:\d{2}(?::\d{2})?(?:\s*[ap]m)?)?$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^\d{1,2}[-/]\d{1,2}[-/]\d{2,4}(?:\s+\d{1,2}:\d{2}(?::\d{2})?(?:\s*[ap]m)?)?$",
        re.IGNORECASE,
    ),
    re.compile(r"^\d{1,2}:\d{2}(?::\d{2})?(?:\s*[ap]m)?$", re.IGNORECASE),
)
_UNSUPPORTED_OSD_PHRASES: tuple[str, ...] = (
    "actionnotsupported",
    "not implemented",
    "notimplemented",
    "methodnotfound",
    "not supported",
    "unsupported",
)
_AUTH_FAULT_SUBCODES: frozenset[str] = frozenset(
    {
        "NotAuthorized",
        "FailedAuthentication",
        "InvalidSecurity",
        "FailedCheck",
    }
)
_AUTH_ERROR_PHRASES: tuple[str, ...] = (
    "notauthorized",
    "not authorized",
    "unauthorized",
    "failedauthentication",
    "authentication failed",
    "invalidsecurity",
    "bad credentials",
    "invalid username",
    "invalid password",
)
_SCOPE_NAME_PREFIX = "onvif://www.onvif.org/name/"
_SCOPE_HARDWARE_PREFIX = "onvif://www.onvif.org/hardware/"
_SCOPE_LOCATION_PREFIX = "onvif://www.onvif.org/location/"


class OnvifDiscoveryError(Exception):
    """Base error for ONVIF discovery and probing operations."""


class OnvifAuthError(OnvifDiscoveryError):
    """Raised when ONVIF authentication fails (HTTP 401 or SOAP NotAuthorized)."""


class OnvifConnectionError(OnvifDiscoveryError):
    """Raised when an ONVIF device cannot be reached or fails SOAP transport."""


def _get_mem_cache_mode() -> Any:
    """Return CacheMode.MEM if onvif-python is installed."""
    return getattr(CacheMode, "MEM", None)


def parse_onvif_port(port: int | str | None) -> int | None:
    """Parse an ONVIF port value into an integer port or ``None`` for auto-detect.

    Args:
        port: Explicit port integer/string, ``"auto"``, empty string, ``0``, or
            ``None``.

    Returns:
        Validated port integer in ``1..65535``, or ``None`` when auto-detection
        should be used.

    Raises:
        ValueError: If the port value is invalid or outside ``1..65535``.
        TypeError: If ``port`` has an unsupported type.
    """
    if port is None:
        return None
    if isinstance(port, bool):
        raise ValueError(f"Invalid ONVIF port: {port!r}")  # noqa: TRY004

    if isinstance(port, str):
        cleaned = port.strip()
        if not cleaned or cleaned.lower() == "auto":
            return None
        try:
            numeric = int(cleaned)
        except ValueError as err:
            raise ValueError(f"Invalid ONVIF port: {port!r}") from err
    elif isinstance(port, int):
        numeric = port
    else:
        raise TypeError(f"Invalid ONVIF port type: {type(port).__name__}")

    if numeric == 0:
        return None
    if numeric < 1 or numeric > _MAX_PORT:
        raise ValueError(f"ONVIF port out of range (1-{_MAX_PORT}): {numeric}")
    return numeric


def _unwrap_exception(err: BaseException) -> BaseException:
    """Return the underlying original_exception for ONVIFOperationException."""
    return getattr(err, "original_exception", err) or err


def _is_auth_error(err: BaseException) -> bool:
    """Return True if an exception represents an ONVIF/HTTP auth failure."""
    orig = _unwrap_exception(err)

    response = getattr(orig, "response", None) or getattr(err, "response", None)
    status_code = getattr(response, "status_code", None)
    if status_code in (401, 403):
        return True

    if Fault is not None and isinstance(orig, Fault):
        subcodes = getattr(orig, "subcodes", None) or []
        for subcode in subcodes:
            localname = getattr(subcode, "localname", None)
            if localname in _AUTH_FAULT_SUBCODES:
                return True
            sub_str = str(subcode)
            if any(token in sub_str for token in _AUTH_FAULT_SUBCODES):
                return True

    combined = f"{err} {orig}".lower()
    if _HTTP_401_RE.search(combined):
        return True
    return any(phrase in combined for phrase in _AUTH_ERROR_PHRASES)


def _is_connection_error(err: BaseException) -> bool:
    """Return True if an exception represents a transport/network failure."""
    if _is_auth_error(err):
        return False

    orig = _unwrap_exception(err)
    if isinstance(
        orig,
        (
            requests.exceptions.RequestException,
            OSError,
            TimeoutError,
            ConnectionError,
        ),
    ):
        return True

    text = f"{err} {orig}".lower()
    return any(
        token in text
        for token in (
            "protocol error",
            "connection refused",
            "timed out",
            "timeout",
            "max retries exceeded",
            "name or service not known",
            "getaddrinfo failed",
            "network is unreachable",
            "no route to host",
            "404",
        )
    )


def _probe_port_responsive(
    host: str,
    candidate_port: int,
    username: str,
    password: str,
    use_https: bool,
    timeout: float,
) -> bool:
    """Return True if an ONVIF endpoint appears responsive on ``candidate_port``."""
    if ONVIFClient is None:
        try:
            with socket.create_connection((host, candidate_port), timeout=timeout):
                return True
        except OSError:
            return False

    try:
        client = ONVIFClient(
            host,
            candidate_port,
            username or None,
            password or None,
            timeout=timeout,
            cache=_get_mem_cache_mode(),
            use_https=use_https,
            verify_ssl=False,
        )
    except Exception as err:  # pylint: disable=broad-except
        return _is_auth_error(err)

    if getattr(client, "services", None) or getattr(client, "capabilities", None):
        return True

    try:
        client.devicemgmt().GetDeviceInformation()
    except Exception as err:  # pylint: disable=broad-except
        return _is_auth_error(err)
    return True


def _find_responsive_ports(
    host: str,
    username: str = "",
    password: str = "",
    use_https: bool = False,
    timeout: float = 1.5,
) -> list[int]:
    """Probe ``DEFAULT_ONVIF_PORTS`` concurrently and return responsive ports."""
    with ThreadPoolExecutor(max_workers=len(DEFAULT_ONVIF_PORTS)) as pool:
        futures = {
            port: pool.submit(
                _probe_port_responsive,
                host,
                port,
                username,
                password,
                use_https,
                timeout,
            )
            for port in DEFAULT_ONVIF_PORTS
        }
        responsive: list[int] = []
        for port in DEFAULT_ONVIF_PORTS:
            try:
                if futures[port].result():
                    responsive.append(port)
            except Exception as err:  # pylint: disable=broad-except
                LOGGER.debug("Port probe error for %s:%s: %s", host, port, err)
        return responsive


def resolve_onvif_port(
    host: str,
    port: int | str | None = "auto",
    username: str = "",
    password: str = "",
    use_https: bool = False,
    timeout: float = 1.5,
) -> int:
    """Resolve an ONVIF port, probing common ports when ``port`` is ``"auto"``.

    Args:
        host: Target camera or NVR hostname/IP.
        port: Explicit port number, ``"auto"``, ``0``, or ``None``.
        username: Optional ONVIF username used while probing.
        password: Optional ONVIF password used while probing.
        use_https: Whether to probe over HTTPS.
        timeout: Per-port probe timeout in seconds.

    Returns:
        Resolved ONVIF port number, falling back to ``80`` if no candidate port
        responds during auto-detection.
    """
    explicit = parse_onvif_port(port)
    if explicit is not None:
        return explicit

    responsive = _find_responsive_ports(
        host=host,
        username=username,
        password=password,
        use_https=use_https,
        timeout=timeout,
    )
    return responsive[0] if responsive else DEFAULT_ONVIF_PORTS[0]


def _extract_scope_metadata(scopes: list[str]) -> tuple[str, str, str]:
    """Extract URL-decoded name, hardware, and location from ONVIF scopes."""
    name = ""
    hardware = ""
    location = ""
    for scope in scopes:
        if not isinstance(scope, str):
            continue
        lower = scope.lower()
        if not name and lower.startswith(_SCOPE_NAME_PREFIX):
            name = unquote(scope[len(_SCOPE_NAME_PREFIX) :]).strip()
        elif not hardware and lower.startswith(_SCOPE_HARDWARE_PREFIX):
            hardware = unquote(scope[len(_SCOPE_HARDWARE_PREFIX) :]).strip()
        elif not location and lower.startswith(_SCOPE_LOCATION_PREFIX):
            location = unquote(scope[len(_SCOPE_LOCATION_PREFIX) :]).strip()
    return name, hardware, location


def _discovery_sort_key(device: dict[str, Any]) -> tuple[int, int | str, int]:
    """Return sort key placing IPv4 numerically first, then IPv6, then hostnames."""
    host = str(device.get("host") or "").strip()
    port = int(device.get("port") or 0)
    cleaned_host = host.strip("[]")
    try:
        ip_obj = ipaddress.ip_address(cleaned_host)
    except ValueError:
        if "%" in cleaned_host:
            with suppress(ValueError):
                ip_obj = ipaddress.ip_address(cleaned_host.split("%", 1)[0])
                tier = 0 if isinstance(ip_obj, ipaddress.IPv4Address) else 1
                return (tier, int(ip_obj), port)
        return (2, host.lower(), port)

    tier = 0 if isinstance(ip_obj, ipaddress.IPv4Address) else 1
    return (tier, int(ip_obj), port)


def discover_onvif_devices(
    timeout: float = 4.0,
    interface: str | None = None,
    search: str | None = None,
) -> list[dict[str, Any]]:
    """Discover ONVIF devices on the local network via WS-Discovery.

    Args:
        timeout: Discovery listen window in seconds.
        interface: Optional local network interface IP to bind.
        search: Optional case-insensitive filter matched against types/scopes.

    Returns:
        Deduplicated list of discovered ONVIF device metadata dicts sorted
        numerically by IP address and port.

    Raises:
        OnvifDiscoveryError: If ``onvif-python`` is not installed.
    """
    if ONVIFDiscovery is None:
        raise OnvifDiscoveryError(
            "Optional dependency 'onvif-python' is not installed"
        )

    discovery_timeout = max(1, int(round(timeout)))
    discovery = ONVIFDiscovery(timeout=discovery_timeout, interface=interface)
    raw_devices = discovery.discover(search=search) or []

    results: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    for dev in raw_devices:
        if not isinstance(dev, dict):
            continue
        host = str(dev.get("host") or "").strip()
        if not host:
            continue

        raw_port = dev.get("port")
        try:
            port = parse_onvif_port(raw_port) or 80
        except ValueError:
            port = 80

        key = (host, port)
        if key in seen:
            continue
        seen.add(key)

        scopes = [str(s) for s in (dev.get("scopes") or []) if s]
        types = [str(t) for t in (dev.get("types") or []) if t]
        xaddrs = [str(x) for x in (dev.get("xaddrs") or []) if x]
        services = [str(svc) for svc in (dev.get("services") or []) if svc]
        hostname = dev.get("hostname")
        hostname_str = str(hostname).strip() if hostname else None

        scope_name, hardware, location = _extract_scope_metadata(scopes)
        friendly_name = scope_name or hostname_str or hardware or host

        results.append(
            {
                "host": host,
                "port": port,
                "use_https": bool(dev.get("use_https", False)),
                "name": friendly_name,
                "hardware": hardware or None,
                "location": location or None,
                "hostname": hostname_str,
                "xaddrs": xaddrs,
                "scopes": scopes,
                "types": types,
                "services": services,
            }
        )

    results.sort(key=_discovery_sort_key)
    return results


def extract_rtsp_port(rtsp_url: str) -> int | None:
    """Extract a validated RTSP port from a stream URL, or None if absent.

    Args:
        rtsp_url: Full RTSP stream URI returned by an ONVIF device.

    Returns:
        Port integer in ``1..65535`` when explicitly present and valid, else
        ``None``.
    """
    if not isinstance(rtsp_url, str):
        return None
    stripped = rtsp_url.strip()
    if not stripped:
        return None

    parts = urlsplit(stripped)
    if not parts.scheme or not parts.netloc:
        return None

    try:
        port = parts.port
    except ValueError:
        return None

    if port is not None and 1 <= port <= _MAX_PORT:
        return port
    return None


def extract_rtsp_path(rtsp_url: str) -> str:
    """Extract normalized path and query string from an RTSP URL.

    Args:
        rtsp_url: Full RTSP stream URI returned by an ONVIF device.

    Returns:
        Normalized path (e.g. ``"/cam/realmonitor?channel=1&subtype=0"`` or
        ``"/"``), or ``""`` for empty or non-URL inputs.
    """
    if not isinstance(rtsp_url, str):
        return ""
    stripped = rtsp_url.strip()
    if not stripped:
        return ""

    parts = urlsplit(stripped)
    if not parts.scheme or not parts.netloc:
        return ""

    path = parts.path or "/"
    if not path.startswith("/"):
        path = f"/{path}"
    if parts.query:
        return f"{path}?{parts.query}"
    return path


def redact_rtsp_credentials(rtsp_url: str) -> str:
    """Strip embedded username/password credentials from an RTSP URL.

    Args:
        rtsp_url: Raw stream URI that may include ``user:pass@``.

    Returns:
        URI with any embedded credentials removed from the authority segment.
    """
    if not isinstance(rtsp_url, str):
        return ""
    stripped = rtsp_url.strip()
    if not stripped:
        return ""

    parts = urlsplit(stripped)
    if not parts.netloc or "@" not in parts.netloc:
        return stripped

    host_port = parts.netloc.rsplit("@", 1)[-1]
    return urlunsplit(
        (parts.scheme, host_port, parts.path, parts.query, parts.fragment)
    )


def _safe_int(value: Any) -> int | None:
    """Convert scalar value to int safely or return None."""
    if not isinstance(value, (int, float, str)) or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _safe_float(value: Any) -> float | None:
    """Convert scalar value to float safely or return None."""
    if not isinstance(value, (int, float, str)) or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _optional_str(value: Any) -> str | None:
    """Return stripped string for scalar string/numeric values, else None."""
    if isinstance(value, (str, int, float)) and not isinstance(value, bool):
        stripped = str(value).strip()
        return stripped or None
    return None


def _read_device_info(client: Any) -> dict[str, str | None]:
    """Query ONVIF GetDeviceInformation safely."""
    try:
        info = client.devicemgmt().GetDeviceInformation()
    except Exception as err:  # pylint: disable=broad-except
        if _is_auth_error(err):
            raise OnvifAuthError("ONVIF authentication failed") from err
        if _is_connection_error(err):
            raise OnvifConnectionError(f"ONVIF connection failed: {err}") from err
        LOGGER.debug("GetDeviceInformation unsupported or failed: %s", err)
        return {}

    if info is None:
        return {}
    return {
        key: _optional_str(getattr(info, attr, None))
        for key, attr in (
            ("manufacturer", "Manufacturer"),
            ("model", "Model"),
            ("firmware_version", "FirmwareVersion"),
            ("serial_number", "SerialNumber"),
            ("hardware_id", "HardwareId"),
        )
    }


def _extract_profile_record(
    profile: Any,
    stream_uri: str,
    *,
    is_media2: bool = False,
) -> dict[str, Any]:
    """Normalize a Media v1 or Media2 profile object into a plain dict."""
    token = _optional_str(getattr(profile, "token", None)) or ""
    name = _optional_str(getattr(profile, "Name", None)) or token

    if is_media2:
        configs = getattr(profile, "Configurations", None)
        vsc = getattr(configs, "VideoSource", None)
        vec = getattr(configs, "VideoEncoder", None)
        ptz_cfg = getattr(configs, "PTZ", None)
    else:
        vsc = getattr(profile, "VideoSourceConfiguration", None)
        vec = getattr(profile, "VideoEncoderConfiguration", None)
        ptz_cfg = getattr(profile, "PTZConfiguration", None)

    video_source_token = _optional_str(getattr(vsc, "SourceToken", None))
    video_source_config_token = _optional_str(getattr(vsc, "token", None))
    video_source_name = _optional_str(getattr(vsc, "Name", None))
    encoding = _optional_str(getattr(vec, "Encoding", None))
    resolution = getattr(vec, "Resolution", None)
    width = _safe_int(getattr(resolution, "Width", None))
    height = _safe_int(getattr(resolution, "Height", None))
    rate_control = getattr(vec, "RateControl", None)
    fps = _safe_float(getattr(rate_control, "FrameRateLimit", None))
    bitrate = _safe_int(getattr(rate_control, "BitrateLimit", None))

    redacted_url = redact_rtsp_credentials(stream_uri)
    rtsp_path = extract_rtsp_path(stream_uri)
    rtsp_port = extract_rtsp_port(stream_uri)

    return {
        "token": token,
        "name": name,
        "video_source_token": video_source_token,
        "encoding": encoding,
        "width": width,
        "height": height,
        "fps": fps,
        "bitrate": bitrate,
        "has_ptz": ptz_cfg is not None,
        "rtsp_url": redacted_url,
        "rtsp_path": rtsp_path,
        "rtsp_port": rtsp_port,
        "_vsc_config_token": video_source_config_token,
        "_video_source_name": video_source_name,
        "_is_media2": is_media2,
    }


def _stream_role_score(profile: dict[str, Any]) -> int:
    """Score explicit stream role hints: Main (2), Neutral (1), or Sub (0)."""
    name = str(profile.get("name") or "").lower()
    token = str(profile.get("token") or "").lower()
    path = str(profile.get("rtsp_path") or "").lower()
    label_text = f"{name} {token}".strip()

    if (
        "substream" in label_text
        or "sub_stream" in label_text
        or "sub-stream" in label_text
        or _SUB_WORD_RE.search(label_text)
        or _SUB_ALT_WORD_RE.search(label_text)
        or (path and _SUB_PATH_RE.search(path))
    ):
        return _STREAM_ROLE_SUB

    if (
        "mainstream" in label_text
        or "main_stream" in label_text
        or "main-stream" in label_text
        or _MAIN_WORD_RE.search(label_text)
        or (path and _MAIN_PATH_RE.search(path))
    ):
        return _STREAM_ROLE_MAIN

    return _STREAM_ROLE_NEUTRAL


def _profile_rank_key(profile: dict[str, Any]) -> tuple[int, int, int, int, float]:
    """Return descending sort key prioritizing streamable Main/higher-res profiles."""
    pixels = (profile.get("width") or 0) * (profile.get("height") or 0)
    return (
        1 if profile.get("rtsp_path") else 0,
        _stream_role_score(profile),
        pixels,
        profile.get("bitrate") or 0,
        profile.get("fps") or 0.0,
    )


def _profile_is_configured(profile: dict[str, Any]) -> bool:
    """Return True if a profile has real video geometry, bitrate, or frame rate."""
    width = profile.get("width") or 0
    height = profile.get("height") or 0
    bitrate = profile.get("bitrate") or 0
    fps = profile.get("fps") or 0.0
    return (width > 0 and height > 0) or bitrate > 0 or fps > 0


def _select_main_and_substream(
    ranked_profiles: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Select recommended main and substream profiles from a ranked list."""
    streamable = [p for p in ranked_profiles if p.get("rtsp_path")]
    candidates = streamable or ranked_profiles
    if not candidates:
        return None, None

    main_prof = candidates[0]
    if len(candidates) <= 1:
        return main_prof, None

    main_pixels = (main_prof.get("width") or 0) * (main_prof.get("height") or 0)
    main_path = main_prof.get("rtsp_path")
    distinct_candidates = [
        c for c in candidates[1:] if c.get("rtsp_path") != main_path
    ]

    # Prefer a distinct-path profile with valid, strictly lower resolution.
    # Avoid selecting unconfigured 0x0 / 0fps / 0kbps slots (e.g. disabled SubStream2)
    # ahead of an active configured SubStream1.
    for candidate in distinct_candidates:
        cand_pixels = (candidate.get("width") or 0) * (candidate.get("height") or 0)
        if cand_pixels > 0 and (main_pixels == 0 or cand_pixels < main_pixels):
            return main_prof, candidate

    # Next prefer any distinct-path profile that is actively configured (e.g. SubStream1
    # matching MainStream resolution at a lower bitrate) over unconfigured 0x0 slots.
    for candidate in distinct_candidates:
        if _profile_is_configured(candidate):
            return main_prof, candidate

    # Fall back to the next distinct-path profile or second profile.
    if distinct_candidates:
        return main_prof, distinct_candidates[0]

    return main_prof, candidates[1]


def _collect_profiles_from_client(client: Any) -> list[dict[str, Any]]:
    """Fetch profiles and RTSP URIs via Media v1 with Media2 fallback."""
    records: list[dict[str, Any]] = []
    media1_error: Exception | None = None

    try:
        media = client.media()
        raw_profiles = media.GetProfiles() or []
        for profile in raw_profiles:
            token = _optional_str(getattr(profile, "token", None)) or ""
            if not token:
                continue
            stream_uri = ""
            try:
                uri_resp = media.GetStreamUri(
                    StreamSetup={
                        "Stream": "RTP-Unicast",
                        "Transport": {"Protocol": "RTSP"},
                    },
                    ProfileToken=token,
                )
                stream_uri = _optional_str(getattr(uri_resp, "Uri", None)) or ""
            except Exception as err:  # pylint: disable=broad-except
                if _is_auth_error(err):
                    raise OnvifAuthError("ONVIF authentication failed") from err
                LOGGER.debug("GetStreamUri failed for profile %s: %s", token, err)
            records.append(
                _extract_profile_record(profile, stream_uri, is_media2=False)
            )
    except OnvifAuthError:
        raise
    except Exception as err:  # pylint: disable=broad-except
        if _is_auth_error(err):
            raise OnvifAuthError("ONVIF authentication failed") from err
        if _is_connection_error(err):
            raise OnvifConnectionError(f"ONVIF connection failed: {err}") from err
        media1_error = err
        LOGGER.debug("Media v1 probing failed, checking Media2 fallback: %s", err)

    if records:
        return records

    # Media2 fallback (ver20) when Media v1 is unavailable or returned no profiles.
    try:
        media2 = client.media2()
        raw_profiles2 = media2.GetProfiles(Type="All") or []
        for profile in raw_profiles2:
            token = _optional_str(getattr(profile, "token", None)) or ""
            if not token:
                continue
            stream_uri = ""
            try:
                uri_resp = media2.GetStreamUri(Protocol="RTSP", ProfileToken=token)
                stream_uri = _optional_str(getattr(uri_resp, "Uri", None)) or ""
            except Exception as err:  # pylint: disable=broad-except
                if _is_auth_error(err):
                    raise OnvifAuthError("ONVIF authentication failed") from err
                LOGGER.debug("Media2 GetStreamUri failed for %s: %s", token, err)
            records.append(
                _extract_profile_record(profile, stream_uri, is_media2=True)
            )
    except OnvifAuthError:
        raise
    except Exception as err:  # pylint: disable=broad-except
        if _is_auth_error(err):
            raise OnvifAuthError("ONVIF authentication failed") from err
        if _is_connection_error(err):
            raise OnvifConnectionError(f"ONVIF connection failed: {err}") from err
        if media1_error is not None:
            raise OnvifConnectionError(
                f"Failed probing ONVIF Media profiles: {media1_error}"
            ) from media1_error

    return records


def _is_timestamp_like_osd(text: str) -> bool:
    """Return True if an OSD string looks like a date/time format or timestamp."""
    stripped = text.strip()
    if not stripped:
        return True
    if _OSD_STRFTIME_RE.search(stripped) or _OSD_FORMAT_RE.search(stripped):
        return True
    return any(pattern.match(stripped) for pattern in _OSD_NUMERIC_DATETIME_RES)


def _extract_osd_vsc_ref(osd: Any) -> str | None:
    """Extract optional VideoSourceConfigurationToken reference from an OSD."""
    ref = getattr(osd, "VideoSourceConfigurationToken", None)
    if ref is None:
        return None
    direct = _optional_str(ref)
    if direct is not None:
        return direct
    return _optional_str(getattr(ref, "_value_1", None)) or _optional_str(
        getattr(ref, "token", None)
    )


def _extract_osd_text(
    osd: Any,
    target_vsc_token: str,
    *,
    allow_non_foreign_vsc_ref: bool = False,
    other_vsc_tokens: frozenset[str] = frozenset(),
) -> str | None:
    """Extract a valid non-timestamp channel label from a single ONVIF OSD."""
    osd_type = (_optional_str(getattr(osd, "Type", None)) or "").lower()
    if osd_type == "image":
        return None

    osd_vsc_ref = _extract_osd_vsc_ref(osd)
    if osd_vsc_ref is not None and osd_vsc_ref != target_vsc_token:
        if not allow_non_foreign_vsc_ref or osd_vsc_ref in other_vsc_tokens:
            return None

    text_obj = getattr(osd, "TextString", None)
    if text_obj is not None:
        text_type = (_optional_str(getattr(text_obj, "Type", None)) or "").lower()
        if text_type in {"date", "time", "dateandtime"}:
            return None
        candidate = _optional_str(getattr(text_obj, "PlainText", None))
        if candidate is None:
            candidate = _optional_str(getattr(osd, "PlainText", None))
    else:
        candidate = _optional_str(getattr(osd, "PlainText", None))

    if not candidate or _is_timestamp_like_osd(candidate):
        return None
    return candidate


def _is_unsupported_osd_fault(err: BaseException) -> bool:
    """Return True when GetOSDs error indicates the action is unsupported."""
    orig = _unwrap_exception(err)
    combined = f"{err} {orig}".lower()
    return any(phrase in combined for phrase in _UNSUPPORTED_OSD_PHRASES)


def _fetch_osd_names(
    media_client: Any,
    vsc_tokens: list[str],
) -> dict[str, str | None]:
    """Query GetOSDs once per unique VideoSourceConfiguration.token safely."""
    unique_tokens = list(dict.fromkeys(tok for tok in vsc_tokens if tok))
    if not unique_tokens or media_client is None:
        return {}

    get_osds = getattr(media_client, "GetOSDs", None)
    if not callable(get_osds):
        return {}

    unique_token_set = frozenset(unique_tokens)
    osd_names: dict[str, str | None] = {}
    for vsc_token in unique_tokens:
        try:
            raw_osds = get_osds(ConfigurationToken=vsc_token)
        except Exception as err:  # pylint: disable=broad-except
            LOGGER.debug("GetOSDs failed for VSC token %s: %s", vsc_token, err)
            if _is_unsupported_osd_fault(err):
                break
            continue

        if isinstance(raw_osds, (list, tuple)):
            osd_items = raw_osds
        else:
            wrapped = getattr(raw_osds, "OSDs", None)
            if not isinstance(wrapped, (list, tuple)):
                wrapped = getattr(raw_osds, "OSD", None)
            osd_items = wrapped if isinstance(wrapped, (list, tuple)) else ()

        # Pass 1: exact VSC token match (or omitted VSC ref).
        # Pass 2: scoped GetOSDs fallback for NVRs (e.g. CP Plus) that echo the
        # OSD's own token into VideoSourceConfigurationToken instead of the VSC token,
        # while still rejecting OSDs belonging to another channel's VSC token.
        other_tokens = unique_token_set - {vsc_token}
        for allow_fallback in (False, True):
            matched_label: str | None = None
            for osd in osd_items:
                label = _extract_osd_text(
                    osd,
                    vsc_token,
                    allow_non_foreign_vsc_ref=allow_fallback,
                    other_vsc_tokens=other_tokens,
                )
                if label is not None:
                    matched_label = label
                    break
            if matched_label is not None:
                osd_names[vsc_token] = matched_label
                break

    return osd_names


def _extract_channel_number(
    source_token: str,
    group_profiles: list[dict[str, Any]],
) -> tuple[int | None, tuple[int, tuple[int, ...], str]]:
    """Extract explicit 1..64 channel number and deterministic sort key."""
    # 1. VideoSourceConfiguration.Name (e.g., VideoSourceConfig_Channel1..16)
    for prof in group_profiles:
        vsc_name = _optional_str(
            prof.get("_video_source_name") or prof.get("video_source_name")
        )
        if not vsc_name:
            continue
        match = _VSC_CHANNEL_NAME_RE.search(vsc_name)
        if match:
            num = int(match.group(1))
            if 1 <= num <= _MAX_NVR_CHANNELS:
                return num, (0, (num,), source_token.lower())
        trailing = _TRAILING_DIGITS_RE.search(vsc_name)
        if trailing:
            num = int(trailing.group(1))
            if 1 <= num <= _MAX_NVR_CHANNELS:
                return num, (0, (num,), source_token.lower())

    # 2. RTSP path across profiles in this channel group
    for prof in group_profiles:
        rtsp_path = str(prof.get("rtsp_path") or "")
        if not rtsp_path:
            continue
        for pattern in _PATH_CHANNEL_RES:
            match = pattern.search(rtsp_path)
            if match:
                num = int(match.group(1))
                if 1 <= num <= _MAX_NVR_CHANNELS:
                    return num, (0, (num,), source_token.lower())

    # 3. SourceToken (e.g., VideoSource_1, vs_2, or numeric 00100..01600)
    if source_token and source_token != "__default__":
        match = _SOURCE_TOKEN_CH_RE.search(source_token)
        if match:
            num = int(match.group(1))
            if 1 <= num <= _MAX_NVR_CHANNELS:
                return num, (0, (num,), source_token.lower())
        digit_tokens = tuple(int(tok) for tok in _DIGITS_RE.findall(source_token))
        if digit_tokens:
            return None, (1, digit_tokens, source_token.lower())
        return None, (2, (), source_token.lower())

    return None, (2, (), "")


def _build_channel_groups(
    profiles: list[dict[str, Any]],
    osd_names_by_vsc: dict[str, str | None] | None = None,
) -> list[dict[str, Any]]:
    """Group profiles by ``video_source_token``, sort naturally, and rank channels."""
    has_real_sources = any(p.get("video_source_token") for p in profiles)
    filtered_profiles = (
        [p for p in profiles if p.get("video_source_token")]
        if has_real_sources
        else list(profiles)
    )

    groups: dict[str, list[dict[str, Any]]] = {}
    for prof in filtered_profiles:
        key = prof.get("video_source_token") or "__default__"
        groups.setdefault(key, []).append(prof)

    grouped_entries: list[
        tuple[
            tuple[int, tuple[int, ...], str],
            int,
            int | None,
            str,
            list[dict[str, Any]],
        ]
    ] = []
    for orig_idx, (source_token, group_profiles) in enumerate(groups.items()):
        explicit_num, sort_key = _extract_channel_number(source_token, group_profiles)
        grouped_entries.append(
            (sort_key, orig_idx, explicit_num, source_token, group_profiles)
        )

    grouped_entries.sort(key=lambda item: (item[0], item[1]))

    explicit_nums = [item[2] for item in grouped_entries]
    use_explicit_indices = (
        bool(grouped_entries)
        and all(num is not None for num in explicit_nums)
        and len(set(explicit_nums)) == len(grouped_entries)
        and (len(grouped_entries) > 1 or explicit_nums[0] == 1)
    )

    osd_lookup = osd_names_by_vsc or {}
    channels: list[dict[str, Any]] = []
    for seq_idx, (_sort_key, _orig_idx, explicit_num, source_token, group_profiles) in (
        enumerate(grouped_entries, start=1)
    ):
        channel_index = (
            explicit_num if use_explicit_indices and explicit_num else seq_idx
        )
        ranked = sorted(group_profiles, key=_profile_rank_key, reverse=True)
        main_prof, sub_prof = _select_main_and_substream(ranked)

        vsc_config_token = next(
            (
                tok
                for tok in (
                    _optional_str(
                        p.get("_vsc_config_token")
                        or p.get("video_source_config_token")
                    )
                    for p in group_profiles
                )
                if tok
            ),
            None,
        )
        osd_key = vsc_config_token or (
            None if source_token == "__default__" else source_token
        )
        channel_name = osd_lookup.get(osd_key) if osd_key else None

        channels.append(
            {
                "video_source_token": (
                    None if source_token == "__default__" else source_token
                ),
                "channel_index": channel_index,
                "channel_name": channel_name,
                "rtsp_port": main_prof.get("rtsp_port") if main_prof else None,
                "main_profile": main_prof["token"] if main_prof else None,
                "substream_profile": sub_prof["token"] if sub_prof else None,
                "main_path": main_prof["rtsp_path"] if main_prof else "",
                "substream_path": sub_prof["rtsp_path"] if sub_prof else "",
                "profiles": ranked,
            }
        )
    return channels


def _probe_single_port(
    host: str,
    port: int,
    username: str,
    password: str,
    use_https: bool,
    timeout: float,
) -> dict[str, Any]:
    """Probe ONVIF profiles on one explicit port, retrying with HTTP Digest."""

    def _run_probe(*, http_digest: bool) -> dict[str, Any]:
        try:
            client = ONVIFClient(
                host,
                port,
                username or None,
                password or None,
                http_digest=http_digest,
                timeout=timeout,
                cache=_get_mem_cache_mode(),
                use_https=use_https,
                verify_ssl=False,
            )
        except Exception as err:  # pylint: disable=broad-except
            if _is_auth_error(err):
                raise OnvifAuthError("ONVIF authentication failed") from err
            raise OnvifConnectionError(
                f"Failed connecting to ONVIF {host}:{port}: {err}"
            ) from err

        device_info = _read_device_info(client)
        profiles = _collect_profiles_from_client(client)
        has_real_sources = any(p.get("video_source_token") for p in profiles)
        real_profiles = (
            [p for p in profiles if p.get("video_source_token")]
            if has_real_sources
            else profiles
        )

        osd_names: dict[str, str | None] = {}
        is_media2_result = bool(real_profiles) and all(
            bool(p.get("_is_media2")) for p in real_profiles
        )
        vsc_tokens = [
            str(p["_vsc_config_token"])
            for p in real_profiles
            if p.get("_vsc_config_token")
        ]
        if vsc_tokens and not is_media2_result:
            try:
                media_client = client.media()
            except Exception as err:  # pylint: disable=broad-except
                LOGGER.debug("Skipping GetOSDs because media() failed: %s", err)
                media_client = None
            osd_names = _fetch_osd_names(media_client, vsc_tokens)

        channels = _build_channel_groups(real_profiles, osd_names_by_vsc=osd_names)
        ranked_profiles = sorted(real_profiles, key=_profile_rank_key, reverse=True)

        for prof in profiles:
            for private_key in [k for k in prof if k.startswith("_")]:
                prof.pop(private_key, None)

        if channels:
            chosen_channel = next(
                (ch for ch in channels if ch.get("main_path")),
                channels[0],
            )
            rec_main_profile = chosen_channel["main_profile"]
            rec_sub_profile = chosen_channel["substream_profile"]
            rec_main_path = chosen_channel["main_path"]
            rec_sub_path = chosen_channel["substream_path"]
            rec_rtsp_port = chosen_channel.get("rtsp_port")
        else:
            rec_main, rec_sub = _select_main_and_substream(ranked_profiles)
            rec_main_profile = rec_main["token"] if rec_main else None
            rec_sub_profile = rec_sub["token"] if rec_sub else None
            rec_main_path = rec_main["rtsp_path"] if rec_main else ""
            rec_sub_path = rec_sub["rtsp_path"] if rec_sub else ""
            rec_rtsp_port = rec_main.get("rtsp_port") if rec_main else None

        return {
            "host": host,
            "resolved_port": port,
            "use_https": use_https,
            "device_info": device_info,
            "ptz_supported": any(p.get("has_ptz") for p in ranked_profiles),
            "profiles": ranked_profiles,
            "channels": channels,
            "recommended_main_profile": rec_main_profile,
            "recommended_substream_profile": rec_sub_profile,
            "recommended_main_path": rec_main_path,
            "recommended_substream_path": rec_sub_path,
            "recommended_rtsp_port": rec_rtsp_port,
        }

    try:
        return _run_probe(http_digest=False)
    except OnvifAuthError:
        if not username and not password:
            raise
        return _run_probe(http_digest=True)


def probe_onvif_profiles(
    host: str,
    port: int | str | None = "auto",
    username: str = "",
    password: str = "",
    use_https: bool = False,
    timeout: float = 5.0,
) -> dict[str, Any]:
    """Probe ONVIF device info, media profiles, and RTSP URIs.

    Args:
        host: Target camera or NVR IP/hostname.
        port: Explicit ONVIF port or ``"auto"`` to probe ``DEFAULT_ONVIF_PORTS``.
        username: Optional ONVIF username.
        password: Optional ONVIF password.
        use_https: Whether to connect over HTTPS.
        timeout: Connection/operation timeout in seconds.

    Returns:
        Dictionary containing ``host``, ``resolved_port``, ``use_https``,
        ``device_info``, ``ptz_supported``, ``profiles``, ``channels``,
        ``recommended_main_profile``, ``recommended_substream_profile``,
        ``recommended_main_path``, ``recommended_substream_path``, and
        ``recommended_rtsp_port``.

    Raises:
        OnvifDiscoveryError: If ``onvif-python`` is not installed.
        OnvifAuthError: If ONVIF credentials are rejected.
        OnvifConnectionError: If no ONVIF endpoint is reachable.
    """
    if ONVIFClient is None:
        raise OnvifDiscoveryError(
            "Optional dependency 'onvif-python' is not installed"
        )

    explicit_port = parse_onvif_port(port)
    if explicit_port is not None:
        candidate_ports = [explicit_port]
    else:
        candidate_ports = _find_responsive_ports(
            host=host,
            username=username,
            password=password,
            use_https=use_https,
            timeout=min(timeout, 2.0),
        )
        if not candidate_ports:
            raise OnvifConnectionError(
                f"No responsive ONVIF ports found on {host} "
                f"(checked {DEFAULT_ONVIF_PORTS})"
            )

    last_conn_error: OnvifConnectionError | None = None
    for candidate in candidate_ports:
        try:
            return _probe_single_port(
                host=host,
                port=candidate,
                username=username,
                password=password,
                use_https=use_https,
                timeout=timeout,
            )
        except OnvifAuthError:
            raise
        except OnvifConnectionError as err:
            last_conn_error = err

    if last_conn_error is not None:
        raise last_conn_error
    raise OnvifConnectionError(f"Could not probe ONVIF device at {host}")


def _ensure_commented_map(parent: Any, key: str) -> CommentedMap:
    """Ensure ``parent[key]`` is a mutable mapping and return it."""
    existing = parent.get(key)
    if not isinstance(existing, dict):
        new_map = CommentedMap()
        parent[key] = new_map
        return new_map
    return existing


def _clone_yaml_value(value: Any) -> Any:
    """Clone ``TaggedScalar`` (e.g. ``!secret``) without creating YAML anchors."""
    if isinstance(value, TaggedScalar):
        return TaggedScalar(value=value.value, style=value.style, tag=value.tag)
    return value


def _populate_onvif_camera_map(
    target: CommentedMap, entry: dict[str, Any], *, overwrite: bool
) -> None:
    """Populate a camera entry under ``onvif.cameras`` preserving sub-keys."""
    if overwrite or "port" not in target or target.get("port") is None:
        port_val = entry.get("port")
        parsed = parse_onvif_port(port_val) if port_val is not None else 80
        target["port"] = parsed or 80

    for cred_key in ("username", "password"):
        if cred_key in entry:
            raw_val = entry[cred_key]
            if isinstance(raw_val, TaggedScalar) or (
                raw_val is not None and str(raw_val) != ""
            ):
                target[cred_key] = _clone_yaml_value(raw_val)
            elif overwrite:
                target.pop(cred_key, None)

    for opt_key in ("use_https", "verify_ssl", "timeout", "auto_config", "wsdl_dir"):
        if opt_key in entry and entry[opt_key] is not None:
            target[opt_key] = entry[opt_key]


def apply_onvif_camera_entries(
    config: Any,
    entries: list[dict[str, Any]],
    *,
    overwrite: bool = True,
) -> tuple[list[str], list[str]]:
    """Mutate a loaded ``ruamel.yaml`` root mapping with ONVIF camera entries.

    Args:
        config: Loaded ``ruamel.yaml`` root dict/``CommentedMap``.
        entries: List of camera dicts with ``identifier``, ``port``, optional
            ``username``, ``password``, ``use_https``, ``verify_ssl``,
            ``timeout``, and ``auto_config``.
        overwrite: Whether to update entries that already exist under
            ``onvif.cameras``.

    Returns:
        Tuple ``(added, updated)`` containing camera identifiers newly inserted
        and existing identifiers updated.
    """
    if not isinstance(config, dict) or not entries:
        return [], []

    onvif_root = _ensure_commented_map(config, "onvif")
    cameras_map = _ensure_commented_map(onvif_root, "cameras")

    added: list[str] = []
    updated: list[str] = []

    for entry in entries:
        cam_id = str(entry.get("identifier") or "").strip().lower()
        if not cam_id or not _CAMERA_ID_RE.match(cam_id):
            continue

        existing = cameras_map.get(cam_id)
        if cam_id in cameras_map and isinstance(existing, dict):
            if not overwrite:
                continue
            _populate_onvif_camera_map(existing, entry, overwrite=True)
            updated.append(cam_id)
            continue

        cam_map = CommentedMap()
        _populate_onvif_camera_map(cam_map, entry, overwrite=True)
        cameras_map[cam_id] = cam_map
        if cam_id in cameras_map and existing is not None:
            updated.append(cam_id)
        else:
            added.append(cam_id)

    return added, updated


def _load_rt_yaml(config_path: str) -> tuple[YAML, CommentedMap]:
    """Load ``config_path`` using ``ruamel.yaml`` round-trip mode."""
    yaml_rt = YAML(typ="rt")
    yaml_rt.preserve_quotes = True
    if os.path.isfile(config_path):
        with open(config_path, encoding="utf-8") as cfg_file:
            raw = yaml_rt.load(cfg_file)
        data = raw if isinstance(raw, CommentedMap) else CommentedMap(raw or {})
    else:
        data = CommentedMap()
    return yaml_rt, data


def _atomic_write_yaml(yaml_rt: YAML, data: Any, config_path: str) -> None:
    """Atomically dump YAML data to ``config_path`` using ``os.replace``."""
    config_dir = os.path.dirname(os.path.abspath(config_path))
    if config_dir:
        os.makedirs(config_dir, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(
        prefix=".onvif_cfg_", suffix=".tmp", dir=config_dir or None
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as tmp_file:
            yaml_rt.dump(data, tmp_file)
        os.replace(tmp_path, config_path)
    except Exception:
        if os.path.exists(tmp_path):
            with suppress(OSError):
                os.remove(tmp_path)
        raise


def upsert_onvif_cameras_in_config(
    config_path: str,
    entries: list[dict[str, Any]],
    *,
    overwrite: bool = True,
) -> dict[str, Any]:
    """Insert or update ONVIF camera entries in ``config.yaml`` safely.

    Args:
        config_path: Filesystem path to ``config.yaml``.
        entries: ONVIF camera configuration dicts to apply.
        overwrite: Whether existing ``onvif.cameras`` entries should be updated.

    Returns:
        Summary dictionary with ``added``, ``updated``, and ``skipped`` lists.
    """
    yaml_rt, data = _load_rt_yaml(config_path)

    candidate_ids: list[str] = []
    for entry in entries:
        cam_id = str(entry.get("identifier") or "").strip().lower()
        if cam_id and _CAMERA_ID_RE.match(cam_id):
            candidate_ids.append(cam_id)

    added, updated = apply_onvif_camera_entries(data, entries, overwrite=overwrite)
    applied_set = set(added) | set(updated)
    skipped = [cid for cid in candidate_ids if cid not in applied_set]

    if added or updated:
        _atomic_write_yaml(yaml_rt, data, config_path)

    return {
        "added": added,
        "updated": updated,
        "skipped": skipped,
    }


def _collect_configured_cameras(data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Collect configured camera dictionaries across all camera components."""
    discovered: dict[str, dict[str, Any]] = {}
    for comp_cfg in data.values():
        if not isinstance(comp_cfg, dict):
            continue
        cam_map = comp_cfg.get("camera")
        if not isinstance(cam_map, dict):
            continue
        for cam_id, cam_cfg in cam_map.items():
            if cam_id not in discovered and isinstance(cam_cfg, dict):
                discovered[str(cam_id)] = cam_cfg
    return discovered


def _extract_host_for_camera(
    cam_id: str, cam_cfg: dict[str, Any], data: dict[str, Any]
) -> Any:
    """Extract camera host from camera config or go2rtc stream URL."""
    raw_host = cam_cfg.get("host")
    if raw_host:
        return raw_host

    raw_url = cam_cfg.get("url")
    if isinstance(raw_url, str) and raw_url.strip():
        parsed = urlsplit(raw_url.strip())
        if parsed.hostname:
            return parsed.hostname

    streams = (data.get("go2rtc") or {}).get("streams") or {}
    stream_val = streams.get(cam_id)
    if isinstance(stream_val, list) and stream_val:
        stream_val = stream_val[0]
    if isinstance(stream_val, str) and stream_val.strip():
        parsed = urlsplit(stream_val.strip())
        if parsed.hostname:
            return parsed.hostname
    return None


def enable_onvif_for_existing_cameras(
    config_path: str,
    *,
    probe_ports: bool = True,
) -> dict[str, Any]:
    """Auto-enable ONVIF in ``config.yaml`` for all configured cameras missing it.

    Preserves YAML comments and ``!secret`` tags without leaking secrets or
    creating YAML anchors.

    Args:
        config_path: Path to ``config.yaml``.
        probe_ports: Whether to auto-probe ``DEFAULT_ONVIF_PORTS`` for missing
            cameras.

    Returns:
        Summary dictionary ``{"added", "skipped", "failed", "total_configured"}``.
    """
    if not os.path.isfile(config_path):
        return {
            "added": [],
            "skipped": [],
            "failed": [],
            "total_configured": 0,
        }

    yaml_rt, data = _load_rt_yaml(config_path)
    configured_cameras = _collect_configured_cameras(data)
    if not configured_cameras:
        existing_onvif = (data.get("onvif") or {}).get("cameras") or {}
        total = len(existing_onvif) if isinstance(existing_onvif, dict) else 0
        return {
            "added": [],
            "skipped": [],
            "failed": [],
            "total_configured": total,
        }

    existing_onvif_root = data.get("onvif")
    existing_onvif_cams: dict[str, Any] = {}
    if isinstance(existing_onvif_root, dict) and isinstance(
        existing_onvif_root.get("cameras"), dict
    ):
        existing_onvif_cams = existing_onvif_root["cameras"]

    added: list[str] = []
    skipped: list[str] = []
    failed: list[dict[str, str]] = []
    changed = False

    onvif_cams_target: CommentedMap | None = (
        existing_onvif_cams
        if isinstance(existing_onvif_cams, CommentedMap)
        else None
    )

    def _get_target_map() -> CommentedMap:
        nonlocal onvif_cams_target
        if onvif_cams_target is None:
            onvif_root = _ensure_commented_map(data, "onvif")
            onvif_cams_target = _ensure_commented_map(onvif_root, "cameras")
        return onvif_cams_target

    for cam_id, cam_cfg in configured_cameras.items():
        if cam_id in existing_onvif_cams:
            existing_entry = existing_onvif_cams[cam_id]
            if isinstance(existing_entry, dict) and (
                "port" not in existing_entry or existing_entry.get("port") is None
            ):
                raw_host = _extract_host_for_camera(cam_id, cam_cfg, data)
                port_val = DEFAULT_ONVIF_PORTS[0]
                if probe_ports and raw_host and not isinstance(raw_host, TaggedScalar):
                    raw_u = cam_cfg.get("username")
                    raw_p = cam_cfg.get("password")
                    probe_u = (
                        ""
                        if isinstance(raw_u, TaggedScalar) or raw_u is None
                        else str(raw_u)
                    )
                    probe_p = (
                        ""
                        if isinstance(raw_p, TaggedScalar) or raw_p is None
                        else str(raw_p)
                    )
                    port_val = resolve_onvif_port(
                        str(raw_host),
                        "auto",
                        username=probe_u,
                        password=probe_p,
                    )
                existing_entry["port"] = port_val
                changed = True
            skipped.append(cam_id)
            continue

        raw_host = _extract_host_for_camera(cam_id, cam_cfg, data)
        if not raw_host:
            failed.append({"identifier": cam_id, "reason": "Missing camera host"})
            continue

        raw_user = cam_cfg.get("username")
        raw_pass = cam_cfg.get("password")
        probe_user = (
            ""
            if isinstance(raw_user, TaggedScalar) or raw_user is None
            else str(raw_user)
        )
        probe_pass = (
            ""
            if isinstance(raw_pass, TaggedScalar) or raw_pass is None
            else str(raw_pass)
        )

        resolved_port = DEFAULT_ONVIF_PORTS[0]
        if probe_ports and not isinstance(raw_host, TaggedScalar):
            try:
                resolved_port = resolve_onvif_port(
                    str(raw_host),
                    "auto",
                    username=probe_user,
                    password=probe_pass,
                )
            except Exception as err:  # pylint: disable=broad-except
                LOGGER.warning(
                    "ONVIF port probing failed for %s (%s): %s",
                    cam_id,
                    raw_host,
                    err,
                )
                failed.append({"identifier": cam_id, "reason": str(err)})
                continue

        new_entry = CommentedMap()
        new_entry["port"] = resolved_port
        if isinstance(raw_user, TaggedScalar) or (
            raw_user is not None and str(raw_user) != ""
        ):
            new_entry["username"] = _clone_yaml_value(raw_user)
        if isinstance(raw_pass, TaggedScalar) or (
            raw_pass is not None and str(raw_pass) != ""
        ):
            new_entry["password"] = _clone_yaml_value(raw_pass)

        _get_target_map()[cam_id] = new_entry
        added.append(cam_id)
        changed = True

    if changed:
        _atomic_write_yaml(yaml_rt, data, config_path)

    final_cams = (data.get("onvif") or {}).get("cameras") or {}
    total_configured = len(final_cams) if isinstance(final_cams, dict) else 0

    return {
        "added": added,
        "skipped": skipped,
        "failed": failed,
        "total_configured": total_configured,
    }
