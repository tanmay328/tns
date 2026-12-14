"""Cached global FFmpeg hardware decode probe and circuit breaker."""

from __future__ import annotations

import functools
import logging
import os
import subprocess as sp
import threading
import time
from dataclasses import dataclass

from tns.helpers.platform import is_windows

from .const import ENV_HWACCEL_BACKEND, HWACCEL_PROFILES

LOGGER = logging.getLogger(__name__)

_PROBE_TOTAL_TIMEOUT_SECONDS = 2.5
_PROBE_MIN_REMAINING_SECONDS = 0.05
_LINUX_VAAPI_DEVICE = "/dev/dri/renderD128"

# Minimal 64x64 1-frame H.264 baseline Annex B bitstream (SPS + PPS + black IDR)
# used to validate real FFmpeg hardware decoding + NV12 download in memory
# without requiring libx264 or temporary files.
_PROBE_H264_FRAME = (
    b"\x00\x00\x00\x01gB\xc0\n\xda\x10\x9b\x01\x10\x00\x00\x03\x00\x10\x00\x00"
    b"\x03\x03(\xf1\x22j\x00\x00\x00\x01h\xce\x0f\xc8\x00\x00\x01e\x88\x84:\x26"
    b"(\x00\t\x02\xc9\xc9\xc9\xd7]u\xd7]u\xd7]u\xe0"
)

_HWACCEL_STDERR_FAILURE_MARKERS = (
    "device creation failed",
    "cannot load",
    "could not dynamically load",
    "failed setup for format",
    "hwaccel initialisation returned error",
    "no device available",
    "failed to initialise",
)

_GLOBAL_HWACCEL_FALLBACK_EVENT = threading.Event()
_GLOBAL_FALLBACK_LOCK = threading.Lock()
_GLOBAL_FALLBACK_STATE: dict[str, str | None] = {"reason": None}
_PROBE_LOCK = threading.Lock()


@dataclass(frozen=True)
class HwaccelResolution:
    """Resolved hardware acceleration settings for a stream."""

    backend: str
    hwaccel_args: list[str]
    auto_probed: bool


def is_global_hwaccel_disabled() -> bool:
    """Return True if the process-wide hardware decode circuit breaker tripped."""
    return _GLOBAL_HWACCEL_FALLBACK_EVENT.is_set()


def get_global_hwaccel_fallback_reason() -> str | None:
    """Return the recorded reason if global hwaccel fallback tripped."""
    with _GLOBAL_FALLBACK_LOCK:
        return _GLOBAL_FALLBACK_STATE["reason"]


def trigger_global_hwaccel_fallback(
    camera_identifier: str, backend: str, reason: str
) -> bool:
    """Trip the process-wide CPU fallback circuit breaker on the first failure."""
    with _GLOBAL_FALLBACK_LOCK:
        if _GLOBAL_HWACCEL_FALLBACK_EVENT.is_set():
            return False
        _GLOBAL_FALLBACK_STATE["reason"] = reason
        _GLOBAL_HWACCEL_FALLBACK_EVENT.set()
    LOGGER.warning(
        "Hardware decode (%s) failed on camera %s (%s); "
        "falling back to CPU software decode for ALL cameras",
        backend,
        camera_identifier,
        reason,
    )
    return True


def reset_global_hwaccel_state() -> None:
    """Reset the global hwaccel circuit breaker and cached probe state."""
    with _GLOBAL_FALLBACK_LOCK:
        _GLOBAL_HWACCEL_FALLBACK_EVENT.clear()
        _GLOBAL_FALLBACK_STATE["reason"] = None
    probe_host_hwaccel_backend.cache_clear()


def _linux_vaapi_device_accessible() -> bool:
    """Return True when the Linux VA-API render node exists and is accessible."""
    return os.path.exists(_LINUX_VAAPI_DEVICE) and os.access(
        _LINUX_VAAPI_DEVICE, os.R_OK | os.W_OK
    )


def _decode_stderr(raw_stderr: bytes | str | None) -> str:
    """Safely convert subprocess stderr into a lowercase string."""
    if isinstance(raw_stderr, bytes):
        return raw_stderr.decode("utf-8", errors="replace").lower()
    if isinstance(raw_stderr, str):
        return raw_stderr.lower()
    return ""


def _probe_backend_supported(
    ffmpeg_binary: str, backend: str, timeout: float
) -> tuple[bool, bool]:
    """Probe one hwaccel backend with a single synthetic H.264 decode.

    Returns (supported, fatal_binary_error).
    """
    hwaccel_args = HWACCEL_PROFILES.get(backend)
    if not hwaccel_args:
        return False, False

    command = [
        ffmpeg_binary,
        "-hide_banner",
        "-loglevel",
        "error",
        *hwaccel_args,
        "-f",
        "h264",
        "-i",
        "pipe:0",
        "-frames:v",
        "1",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "nv12",
        "pipe:1",
    ]
    try:
        result = sp.run(
            command,
            input=_PROBE_H264_FRAME,
            capture_output=True,
            check=False,
            timeout=timeout,
        )
    except FileNotFoundError:
        LOGGER.debug("FFmpeg binary %r not found during hwaccel probe", ffmpeg_binary)
        return False, True
    except (OSError, sp.SubprocessError) as error:
        LOGGER.debug("Hardware decode probe failed for %s: %s", backend, error)
        return False, False

    if result.returncode != 0:
        return False, False

    stderr_text = _decode_stderr(result.stderr)
    if any(marker in stderr_text for marker in _HWACCEL_STDERR_FAILURE_MARKERS):
        LOGGER.debug(
            "Hardware decode probe for %s emitted fallback warning: %s",
            backend,
            stderr_text.strip(),
        )
        return False, False

    return True, False


@functools.lru_cache(maxsize=1)
def _probe_host_hwaccel_backend_cached(ffmpeg_binary: str) -> str:
    """Run the cached global FFmpeg hardware decode capability probe."""
    candidates: list[str]
    if is_windows():
        candidates = ["cuda", "d3d11va"]
    else:
        candidates = ["cuda"]
        if _linux_vaapi_device_accessible():
            candidates.append("vaapi")

    deadline = time.monotonic() + _PROBE_TOTAL_TIMEOUT_SECONDS
    for backend in candidates:
        remaining = deadline - time.monotonic()
        if remaining <= _PROBE_MIN_REMAINING_SECONDS:
            break
        supported, fatal = _probe_backend_supported(ffmpeg_binary, backend, remaining)
        if fatal:
            return "cpu"
        if supported:
            LOGGER.info("Auto-detected FFmpeg hardware decode backend: %s", backend)
            return backend

    LOGGER.info("No working FFmpeg hardware decode backend detected; using CPU")
    return "cpu"


def probe_host_hwaccel_backend(ffmpeg_binary: str) -> str:
    """Probe the host FFmpeg binary once globally and return the best backend."""
    normalized = ffmpeg_binary or "ffmpeg"
    with _PROBE_LOCK:
        return _probe_host_hwaccel_backend_cached(normalized)


probe_host_hwaccel_backend.cache_clear = (  # type: ignore[attr-defined]
    _probe_host_hwaccel_backend_cached.cache_clear
)
probe_host_hwaccel_backend.cache_info = (  # type: ignore[attr-defined]
    _probe_host_hwaccel_backend_cached.cache_info
)


def _extract_backend_from_hwaccel_args(hwaccel_args: list[str]) -> str:
    """Extract a readable backend identifier from explicit hwaccel_args."""
    for idx, arg in enumerate(hwaccel_args):
        if arg == "-hwaccel" and idx + 1 < len(hwaccel_args):
            value = str(hwaccel_args[idx + 1]).strip().lower()
            if value:
                return value
    return "custom"


def resolve_effective_hwaccel(
    ffmpeg_binary: str, configured_hwaccel_args: list[str] | None
) -> HwaccelResolution:
    """Resolve effective hardware decode backend and FFmpeg args."""
    if configured_hwaccel_args:
        explicit_args = [str(arg) for arg in configured_hwaccel_args]
        return HwaccelResolution(
            backend=_extract_backend_from_hwaccel_args(explicit_args),
            hwaccel_args=explicit_args,
            auto_probed=False,
        )

    env_backend = os.getenv(ENV_HWACCEL_BACKEND, "").strip().lower()
    if env_backend in ("cpu", "none"):
        return HwaccelResolution(backend="cpu", hwaccel_args=[], auto_probed=False)
    if env_backend == "vaapi":
        if is_windows() or not _linux_vaapi_device_accessible():
            LOGGER.warning(
                "VA-API hardware acceleration requested via %s, but "
                "%s is unavailable on this host; falling back to CPU",
                ENV_HWACCEL_BACKEND,
                _LINUX_VAAPI_DEVICE,
            )
            return HwaccelResolution(backend="cpu", hwaccel_args=[], auto_probed=False)
        return HwaccelResolution(
            backend="vaapi",
            hwaccel_args=list(HWACCEL_PROFILES["vaapi"]),
            auto_probed=False,
        )
    if env_backend in HWACCEL_PROFILES:
        return HwaccelResolution(
            backend=env_backend,
            hwaccel_args=list(HWACCEL_PROFILES[env_backend]),
            auto_probed=False,
        )
    if env_backend:
        LOGGER.warning(
            "Unknown %s=%r; falling back to CPU decoding",
            ENV_HWACCEL_BACKEND,
            env_backend,
        )
        return HwaccelResolution(backend="cpu", hwaccel_args=[], auto_probed=False)

    if is_global_hwaccel_disabled():
        return HwaccelResolution(backend="cpu", hwaccel_args=[], auto_probed=False)

    backend = probe_host_hwaccel_backend(ffmpeg_binary)
    if backend in HWACCEL_PROFILES:
        return HwaccelResolution(
            backend=backend,
            hwaccel_args=list(HWACCEL_PROFILES[backend]),
            auto_probed=True,
        )
    return HwaccelResolution(backend="cpu", hwaccel_args=[], auto_probed=False)
