"""Per-host concurrency throttling for RTSP FFprobe calls."""

from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import TYPE_CHECKING
from urllib.parse import urlparse

if TYPE_CHECKING:
    from collections.abc import Iterator

_LOCK = threading.Lock()
_HOST_SEMAPHORES: dict[tuple[str, int], threading.BoundedSemaphore] = {}


def extract_rtsp_host(target: str) -> str:
    """Normalize a hostname or stream URL into a lowercase host key."""
    cleaned = (target or "").strip()
    if not cleaned:
        return "default"

    candidate = cleaned if "://" in cleaned else f"rtsp://{cleaned}"
    try:
        parsed = urlparse(candidate)
        hostname = parsed.hostname
    except ValueError:
        hostname = None

    if hostname:
        if "@" in hostname:
            hostname = hostname.rsplit("@", maxsplit=1)[-1]
        if hostname:
            return hostname.lower()

    if "://" not in cleaned and ("/" in cleaned or "\\" in cleaned):
        return "default"

    stripped = cleaned.split("://", maxsplit=1)[-1]
    stripped = stripped.split("/", maxsplit=1)[0]
    stripped = stripped.rsplit("@", maxsplit=1)[-1]
    if stripped.startswith("[") and "]" in stripped:
        stripped = stripped[1 : stripped.index("]")]
    elif stripped.count(":") == 1:
        stripped = stripped.split(":", maxsplit=1)[0]
    return stripped.lower() if stripped else "default"


def _get_host_semaphore(host: str, max_concurrent: int) -> threading.BoundedSemaphore:
    """Return or create the per-host bounded semaphore."""
    normalized_host = extract_rtsp_host(host)
    limit = max(1, int(max_concurrent))
    key = (normalized_host, limit)
    with _LOCK:
        semaphore = _HOST_SEMAPHORES.get(key)
        if semaphore is None:
            semaphore = threading.BoundedSemaphore(limit)
            _HOST_SEMAPHORES[key] = semaphore
        return semaphore


@contextmanager
def acquire_host_slot(host: str, max_concurrent: int = 3) -> Iterator[None]:
    """Limit concurrent RTSP probe connections to the same host."""
    semaphore = _get_host_semaphore(host, max_concurrent)
    semaphore.acquire()
    try:
        yield
    finally:
        semaphore.release()
