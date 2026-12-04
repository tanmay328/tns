"""Keep go2rtc streams in sync with ffmpeg camera configuration.

The ffmpeg camera entry (host/port/path/username/password) is the single source
of truth. Any plain network stream in ``go2rtc.streams`` for a configured camera
is regenerated from it, so fixing a credential in one place can never leave the
live view (go2rtc) pointing at stale credentials.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

_PLAIN_SCHEMES = ("rtsp://", "rtsps://", "rtmp://", "http://", "https://")


def build_stream_url(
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


def _camera_url(camera: dict[str, Any]) -> str | None:
    host = camera.get("host")
    path = camera.get("path")
    if not host or not path:
        return None
    try:
        port = int(camera.get("port", 554))
    except (TypeError, ValueError):
        return None
    return build_stream_url(
        str(camera.get("stream_format", "rtsp")),
        str(host),
        port,
        str(path),
        str(camera.get("username") or ""),
        str(camera.get("password") or ""),
    )


def sync_go2rtc_streams(config: dict[str, Any]) -> dict[str, Any]:
    """Regenerate go2rtc streams from ffmpeg cameras (mutates and returns config).

    Only applies when the go2rtc component is configured. Custom sources such as
    ``ffmpeg:...`` transcodes or ``exec:`` are left untouched.
    """
    if "go2rtc" not in config:
        return config
    cameras = (config.get("ffmpeg") or {}).get("camera") or {}
    if not isinstance(cameras, dict):
        return config

    go2rtc_cfg = config["go2rtc"]
    if not isinstance(go2rtc_cfg, dict):
        return config
    streams = go2rtc_cfg.get("streams")
    if not isinstance(streams, dict):
        streams = {}

    for identifier, camera in cameras.items():
        if not isinstance(camera, dict):
            continue
        url = _camera_url(camera)
        if url is None:
            continue
        existing = streams.get(identifier)
        if existing:
            first = existing[0] if isinstance(existing, list) else existing
            if not str(first).lower().startswith(_PLAIN_SCHEMES):
                continue
        streams[identifier] = [url]

    go2rtc_cfg["streams"] = streams
    return config
