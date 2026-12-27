"""Keep go2rtc streams in sync with ffmpeg camera configuration.

The ffmpeg camera entry (host/port/path/username/password) is the single source
of truth. Any plain network stream in ``go2rtc.streams`` for a configured camera
is regenerated from it, so fixing a credential in one place can never leave the
live view (go2rtc) pointing at stale credentials.

When a camera defines ``substream`` (or its RTSP main path matches a standard
multi-vendor main-stream convention), a companion ``<identifier>__sub`` stream
is also registered in ``go2rtc.streams`` so Live View can automatically switch
between Sub Stream (SD) in multi-camera grids and Main Stream (HD) in single,
fullscreen, or zoomed views.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote, unquote, urlsplit

SUBSTREAM_SUFFIX = "__sub"
_PLAIN_SCHEMES = ("rtsp://", "rtsps://", "rtmp://", "http://", "https://")
# go2rtc gives up on a camera that is silent for 5 s and connects again. What the
# camera had sent by then is lost, although it would only have been late.
CAMERA_SILENCE_SECONDS = 15
_INFERABLE_FORMATS = frozenset({"rtsp", "rtsps", "rtmp"})

# Multi-vendor RTSP main -> substream path patterns (ordered specific-first).
_SUBTYPE_ZERO_RE = re.compile(r"([?&]subtype=)0(?=$|&)", re.IGNORECASE)
_HIKVISION_MAIN_RE = re.compile(
    r"^(/Streaming/Channels/\d*?[1-9]\d*0)1(?=$|[/?])", re.IGNORECASE
)
_UNIVIEW_MAIN_RE = re.compile(r"^(/unicast/c\d+/s)0(/live.*)$", re.IGNORECASE)
_UNIVIEW_MEDIA_RE = re.compile(r"^(/media/video)1(?=$|[/?])", re.IGNORECASE)
_TVT_STREAMTYPE_RE = re.compile(r"([?&]streamType=)main(?=$|&)", re.IGNORECASE)
_REOLINK_MAIN_RE = re.compile(
    r"^(/h26[45]Preview_\d+_)main(?=$|[/?])", re.IGNORECASE
)
_PREVIEW_MAIN_RE = re.compile(r"^(/Preview_\d+_)main(?=$|[/?])", re.IGNORECASE)
_AV_STREAM_MAIN_RE = re.compile(
    r"^(/.*/ch\d+/)main(/av_stream.*)$|^(/ch\d+/)main(/av_stream.*)$",
    re.IGNORECASE,
)
_HANWHA_MAIN_RE = re.compile(
    r"^(/Live/Channel/\d+/)Main(?=$|[/?])"
)
_HANWHA_MAIN_CI_RE = re.compile(
    r"^(/Live/Channel/\d+/)main(?=$|[/?])", re.IGNORECASE
)
_XIONGMAI_CH_RE = re.compile(r"^(/ch\d+/)0(?=$|[/?])", re.IGNORECASE)
_XIONGMAI_SDP_RE = re.compile(r"([?&]stream=)0(\.sdp)(?=$|&)", re.IGNORECASE)
_VIGI_STREAM_RE = re.compile(r"^(/stream)1(?=$|\?)", re.IGNORECASE)
_BOSCH_INST_RE = re.compile(r"([?&]inst=)1(?=$|&)", re.IGNORECASE)


def make_substream_id(identifier: str) -> str:
    """Return the go2rtc substream key for a camera identifier."""
    return f"{identifier}{SUBSTREAM_SUFFIX}"


def strip_substream_suffix(stream_id: str) -> tuple[str, bool]:
    """Split a go2rtc stream name into ``(camera_identifier, is_substream)``."""
    if (
        stream_id.endswith(SUBSTREAM_SUFFIX)
        and len(stream_id) > len(SUBSTREAM_SUFFIX)
    ):
        return stream_id[: -len(SUBSTREAM_SUFFIX)], True
    return stream_id, False


def infer_substream_path(main_path: str) -> str:
    """Infer a vendor-standard RTSP substream path from a main-stream path.

    Returns an empty string when ``main_path`` does not match a known dual-stream
    pattern or already points at a substream.
    """
    raw = (main_path or "").strip()
    if not raw:
        return ""
    norm = raw if raw.startswith("/") else f"/{raw}"

    if _SUBTYPE_ZERO_RE.search(norm):
        return _SUBTYPE_ZERO_RE.sub(r"\g<1>1", norm, count=1)

    if _HIKVISION_MAIN_RE.search(norm):
        return _HIKVISION_MAIN_RE.sub(r"\g<1>2", norm, count=1)

    if _UNIVIEW_MAIN_RE.search(norm):
        return _UNIVIEW_MAIN_RE.sub(r"\g<1>1\g<2>", norm, count=1)

    if _UNIVIEW_MEDIA_RE.search(norm):
        return _UNIVIEW_MEDIA_RE.sub(r"\g<1>2", norm, count=1)

    if _TVT_STREAMTYPE_RE.search(norm):
        return _TVT_STREAMTYPE_RE.sub(r"\g<1>sub", norm, count=1)

    if _REOLINK_MAIN_RE.search(norm):
        return _REOLINK_MAIN_RE.sub(r"\g<1>sub", norm, count=1)

    if _PREVIEW_MAIN_RE.search(norm):
        return _PREVIEW_MAIN_RE.sub(r"\g<1>sub", norm, count=1)

    av_match = _AV_STREAM_MAIN_RE.match(norm)
    if av_match:
        prefix = av_match.group(1) or av_match.group(3)
        suffix = av_match.group(2) or av_match.group(4)
        return f"{prefix}sub{suffix}"

    if _HANWHA_MAIN_RE.search(norm):
        return _HANWHA_MAIN_RE.sub(r"\g<1>Sub", norm, count=1)
    if _HANWHA_MAIN_CI_RE.search(norm):
        return _HANWHA_MAIN_CI_RE.sub(r"\g<1>Sub", norm, count=1)

    if _XIONGMAI_CH_RE.search(norm):
        return _XIONGMAI_CH_RE.sub(r"\g<1>1", norm, count=1)

    if _XIONGMAI_SDP_RE.search(norm):
        return _XIONGMAI_SDP_RE.sub(r"\g<1>1\g<2>", norm, count=1)

    if _VIGI_STREAM_RE.search(norm):
        return _VIGI_STREAM_RE.sub(r"\g<1>2", norm, count=1)

    if _BOSCH_INST_RE.search(norm):
        return _BOSCH_INST_RE.sub(r"\g<1>2", norm, count=1)

    return ""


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


def with_time_limit(source: Any) -> Any:
    """Return a go2rtc source that waits long enough for a camera that is late.

    Only plain RTSP sources know this option, and one from the user is kept.
    """
    if not isinstance(source, str):
        return source
    url, *options = source.split("#")
    if not url.strip().lower().startswith(("rtsp://", "rtsps://")) or any(
        option.startswith("timeout=") for option in options
    ):
        return source
    return f"{source}#timeout={CAMERA_SILENCE_SECONDS}"


def _source_key(url: Any) -> tuple[Any, ...] | None:
    """Return what identifies the source behind a stream URL, however it is encoded."""
    try:
        parts = urlsplit(str(url or "").strip().split("#", maxsplit=1)[0])
        port = parts.port
    except ValueError:
        return None
    if not parts.hostname:
        return None
    return (
        parts.scheme.lower(),
        parts.hostname.lower(),
        port,
        unquote(parts.path) or "/",
        unquote(parts.query),
        unquote(parts.username or ""),
        unquote(parts.password or ""),
    )


def is_same_source(sources: Any, url: str) -> bool:
    """Return if every configured go2rtc source is the stream behind ``url``."""
    wanted = _source_key(url)
    entries = sources if isinstance(sources, list) else [sources]
    return (
        wanted is not None
        and bool(entries)
        and all(_source_key(entry) == wanted for entry in entries)
    )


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


def _camera_substream_url(camera: dict[str, Any]) -> str | None:
    """Build a go2rtc substream URL from explicit ``substream`` or inferred path."""
    host = camera.get("host")
    main_path = str(camera.get("path") or "").strip()
    if not host or not main_path:
        return None

    norm_main = main_path if main_path.startswith("/") else f"/{main_path}"
    base_format = str(camera.get("stream_format", "rtsp")).lower()
    try:
        base_port = int(camera.get("port", 554))
    except (TypeError, ValueError):
        return None
    base_user = str(camera.get("username") or "")
    base_pass = str(camera.get("password") or "")

    sub_cfg = camera.get("substream")
    if isinstance(sub_cfg, dict):
        raw_sub_path = str(sub_cfg.get("path") or "").strip()
        if raw_sub_path:
            norm_sub = (
                raw_sub_path if raw_sub_path.startswith("/") else f"/{raw_sub_path}"
            )
            sub_host = str(sub_cfg.get("host") or host)
            try:
                sub_port = int(sub_cfg.get("port", base_port))
            except (TypeError, ValueError):
                sub_port = base_port
            sub_format = str(sub_cfg.get("stream_format") or base_format)
            sub_user = (
                str(sub_cfg["username"])
                if sub_cfg.get("username") not in (None, "")
                else base_user
            )
            sub_pass = (
                str(sub_cfg["password"])
                if sub_cfg.get("password") not in (None, "")
                else base_pass
            )
            if norm_sub != norm_main or sub_port != base_port or sub_host != str(host):
                return build_stream_url(
                    sub_format,
                    sub_host,
                    sub_port,
                    norm_sub,
                    sub_user,
                    sub_pass,
                )

    if base_format not in _INFERABLE_FORMATS:
        return None
    inferred_sub = infer_substream_path(norm_main)
    if not inferred_sub or inferred_sub == norm_main:
        return None
    return build_stream_url(
        base_format,
        str(host),
        base_port,
        inferred_sub,
        base_user,
        base_pass,
    )


def _is_plain_stream_entry(existing: Any) -> bool:
    """Return True when a go2rtc stream entry is a plain network URL."""
    if not existing:
        return True
    first = existing[0] if isinstance(existing, list) else existing
    return str(first).lower().startswith(_PLAIN_SCHEMES)


def sync_go2rtc_streams(config: dict[str, Any]) -> dict[str, Any]:
    """Regenerate go2rtc main and substreams from ffmpeg cameras.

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
        if _is_plain_stream_entry(streams.get(identifier)):
            streams[identifier] = [url]

        sub_id = make_substream_id(identifier)
        sub_url = _camera_substream_url(camera)
        if sub_url is not None:
            if _is_plain_stream_entry(streams.get(sub_id)):
                streams[sub_id] = [sub_url]
        elif sub_id in streams and _is_plain_stream_entry(streams.get(sub_id)):
            del streams[sub_id]

    go2rtc_cfg["streams"] = streams
    return config
