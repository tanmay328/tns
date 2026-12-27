"""TNS API v1 package."""

from __future__ import annotations

from typing import Any

API_V1_ENDPOINTS: tuple[str, ...] = (
    "alerts",
    "auth",
    "camera",
    "cameras",
    "components",
    "compreface",
    "config",
    "direct",
    "download",
    "events",
    "hls",
    "logger",
    "nvr",
    "onboarding",
    "onvif",
    "profile",
    "provision",
    "ptz",
    "publicimage",
    "recording",
    "recordings",
    "system",
    "timelapse",
    "tune",
)


def get_v1_router_info() -> dict[str, Any]:
    """Return lightweight metadata about available v1 API endpoints."""
    return {
        "version": "v1",
        "endpoints": API_V1_ENDPOINTS,
    }
