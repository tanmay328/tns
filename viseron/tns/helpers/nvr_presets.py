"""Multi-vendor NVR/DVR stream presets, path rendering, and channel probing."""

from __future__ import annotations

import json
import logging
import re
import shutil
import socket
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from tns.helpers.go2rtc_streams import build_stream_url, infer_substream_path
from tns.helpers.platform import find_ffprobe_binary
from tns.helpers.rtsp_throttle import acquire_host_slot

LOGGER = logging.getLogger(__name__)

_CH_PLACEHOLDER_RE = re.compile(r"\{ch(?::0(\d+)d)?\}")
_NON_ID_RE = re.compile(r"[^a-z0-9]+")
_CRED_MASK_RE = re.compile(r"(rtsp|rtsps|rtmp|http|https)://[^@\s/]+@")
_PROBE_HOST_CONCURRENCY = 3
#: Upper bound of channels / cameras handled by one bulk request.
MAX_BULK_CAMERAS = 64
#: Not a limit of TNS: larger numbers in names and tokens are dates or serials.
MAX_CHANNEL_NUMBER = 4096
_DETECT_DEADLINE_SECONDS = 45.0
_CONNECT_TIMEOUT_SECONDS = 3.0
_MIN_BRAND_TOKEN_LENGTH = 3
_LARGE_PROBE_CHANNEL_THRESHOLD = 8
_LARGE_PROBE_TIMEOUT_CAP = 3.0
_PROBE_TIMEOUT_ERROR = "Connection timed out"

NVR_BRAND_PRESETS: list[dict[str, Any]] = [
    {
        "id": "cpplus_live",
        "label": "CP Plus / Generic RTSP (Video Live)",
        "vendor_group": "CP Plus / Generic",
        "main_path_template": "/video/live?channel={ch}&subtype=0",
        "sub_path_template": "/video/live?channel={ch}&subtype=1",
        "default_port": 554,
        "default_stream_format": "rtsp",
        "notes": "Uses channel=1, 2, 3... with subtype=0 (main) / subtype=1 (sub).",
    },
    {
        "id": "hikvision",
        "label": "Hikvision / HiLook / Prama / Ezviz",
        "vendor_group": "Hikvision OEM",
        "main_path_template": "/Streaming/Channels/{ch}01",
        "sub_path_template": "/Streaming/Channels/{ch}02",
        "default_port": 554,
        "default_stream_format": "rtsp",
        "notes": "Channel 1 = 101/102, Channel 2 = 201/202, Channel 16 = 1601/1602.",
    },
    {
        "id": "dahua",
        "label": "Dahua / Lorex / Amcrest",
        "vendor_group": "Dahua OEM",
        "main_path_template": "/cam/realmonitor?channel={ch}&subtype=0",
        "sub_path_template": "/cam/realmonitor?channel={ch}&subtype=1",
        "default_port": 554,
        "default_stream_format": "rtsp",
        "notes": "Standard Dahua NVR/XVR/DVR RTSP URL.",
    },
    {
        "id": "cpplus_dahua",
        "label": "CP Plus / Godrej / Secureye / Trueview (Dahua OEM)",
        "vendor_group": "Indian OEM (Dahua)",
        "main_path_template": "/cam/realmonitor?channel={ch}&subtype=0",
        "sub_path_template": "/cam/realmonitor?channel={ch}&subtype=1",
        "default_port": 554,
        "default_stream_format": "rtsp",
        "notes": "Most CP Plus Orange/Indigo, Godrej, and Secureye DVRs/NVRs.",
    },
    {
        "id": "uniview",
        "label": "Uniview (UNV) / Honeywell (UNV OEM)",
        "vendor_group": "Uniview / Honeywell",
        "main_path_template": "/unicast/c{ch}/s0/live",
        "sub_path_template": "/unicast/c{ch}/s1/live",
        "camera_main_path": "/media/video1",
        "camera_sub_path": "/media/video2",
        "default_port": 554,
        "default_stream_format": "rtsp",
        "notes": "UNV NVR301/NVR302/NVR304 and Honeywell 35-series NVRs.",
    },
    {
        "id": "tvt",
        "label": "TVT / Matrix / Provision-ISR",
        "vendor_group": "TVT / Matrix",
        "main_path_template": "/chID={ch}&streamType=main",
        "sub_path_template": "/chID={ch}&streamType=sub",
        "default_port": 554,
        "default_stream_format": "rtsp",
        "notes": "TVT, Matrix SATATYA, and Provision-ISR NVRs/DVRs.",
    },
    {
        "id": "reolink",
        "label": "Reolink NVR (RLN8 / RLN16 / RLN36)",
        "vendor_group": "Reolink",
        "main_path_template": "/h264Preview_{ch:02d}_main",
        "sub_path_template": "/h264Preview_{ch:02d}_sub",
        "default_port": 554,
        "default_stream_format": "rtsp",
        "notes": (
            "Zero-padded channels (01, 02, ...). Enable RTSP in NVR Network Settings."
        ),
    },
    {
        "id": "tiandy",
        "label": "Tiandy NVR",
        "vendor_group": "Tiandy",
        "main_path_template": "/ch{ch}/main/av_stream",
        "sub_path_template": "/ch{ch}/sub/av_stream",
        "default_port": 554,
        "default_stream_format": "rtsp",
        "notes": "Tiandy NVR series main and substreams.",
    },
    {
        "id": "hanwha",
        "label": "Hanwha / Samsung Wisenet NVR",
        "vendor_group": "Hanwha / Wisenet",
        "main_path_template": "/Live/Channel/{ch}/Main",
        "sub_path_template": "/Live/Channel/{ch}/Sub",
        "default_port": 554,
        "default_stream_format": "rtsp",
        "notes": "Hanwha Vision / Wisenet XRN/QRN/PRN NVRs.",
    },
    {
        "id": "xiongmai",
        "label": "Xiongmai / NETIP / Generic H.264/H.265 DVR",
        "vendor_group": "Generic Chinese DVR",
        "main_path_template": "/ch{ch:02d}/0",
        "sub_path_template": "/ch{ch:02d}/1",
        "default_port": 554,
        "default_stream_format": "rtsp",
        "notes": "Common white-label XMeye / NETIP / AHD DVRs and NVRs.",
    },
    {
        "id": "vigi",
        "label": "TP-Link VIGI NVR",
        "vendor_group": "TP-Link VIGI",
        "main_path_template": "/stream1?channel={ch}",
        "sub_path_template": "/stream2?channel={ch}",
        "camera_main_path": "/stream1",
        "camera_sub_path": "/stream2",
        "default_port": 554,
        "default_stream_format": "rtsp",
        "notes": "TP-Link VIGI NVR1004H / NVR1008H / NVR1016H.",
    },
    {
        "id": "axis",
        "label": "Axis (VAPIX Multi-Channel / Encoder)",
        "vendor_group": "Axis",
        "main_path_template": "/axis-media/media.amp?camera={ch}",
        "sub_path_template": "/axis-media/media.amp?camera={ch}&resolution=640x360",
        "camera_main_path": "/axis-media/media.amp",
        "camera_sub_path": "/axis-media/media.amp?resolution=640x360",
        "default_port": 554,
        "default_stream_format": "rtsp",
        "notes": "Axis multi-sensor cameras and video encoders.",
    },
    {
        "id": "bosch",
        "label": "Bosch DIVAR / RTSP",
        "vendor_group": "Bosch",
        "main_path_template": "/rtsp_tunnel?h26x=4&line={ch}&inst=1",
        "sub_path_template": "/rtsp_tunnel?h26x=4&line={ch}&inst=2",
        "default_port": 554,
        "default_stream_format": "rtsp",
        "notes": "Bosch DIVAR IP / hybrid recorders.",
    },
    {
        "id": "custom",
        "label": "Custom NVR / DVR Template",
        "vendor_group": "Custom",
        "main_path_template": "/video/live?channel={ch}&subtype=0",
        "sub_path_template": "/video/live?channel={ch}&subtype=1",
        "default_port": 554,
        "default_stream_format": "rtsp",
        "notes": "Use {ch} for 1, 2, 3... or {ch:02d} for 01, 02, 03...",
    },
]

NVR_PRESETS_BY_ID: dict[str, dict[str, Any]] = {
    preset["id"]: preset for preset in NVR_BRAND_PRESETS
}


def render_channel_path(template: str, channel: int) -> str:
    """Safely expand {ch} and {ch:0Nd} placeholders in a stream path template."""
    cleaned = template.strip()
    if not cleaned:
        return ""

    def _replace(match: re.Match[str]) -> str:
        width_str = match.group(1)
        if width_str:
            width = min(int(width_str), 4)
            return f"{channel:0{width}d}"
        return str(channel)

    rendered = _CH_PLACEHOLDER_RE.sub(_replace, cleaned)
    return rendered if rendered.startswith("/") else f"/{rendered}"


def make_channel_identifier(prefix: str, channel: int) -> str:
    """Build a valid lowercase camera identifier for an NVR channel."""
    slug = _NON_ID_RE.sub("_", prefix.strip().lower()).strip("_")
    if not slug:
        slug = "nvr"
    candidate = f"{slug}_ch{channel}"
    return candidate[:64]


def _mask_credentials(text: str) -> str:
    """Redact credentials in URLs returned in probe errors."""
    return _CRED_MASK_RE.sub(r"\1://*****:*****@", text)


def _probe_single_channel(
    channel: int,
    stream_format: str,
    host: str,
    port: int,
    path: str,
    username: str,
    password: str,
    timeout_seconds: float,
    ffprobe_bin: str,
) -> dict[str, Any]:
    """Probe a single NVR channel using ffprobe."""
    cleaned = path.strip()
    normalized_path = cleaned if cleaned.startswith("/") else f"/{cleaned}"
    url = build_stream_url(
        stream_format, host, port, normalized_path, username, password
    )
    cmd = [
        ffprobe_bin,
        "-v",
        "error",
        "-show_entries",
        "stream=codec_type,codec_name,width,height",
        "-of",
        "json",
    ]
    if stream_format == "rtsp":
        cmd.extend(["-rtsp_transport", "tcp"])
    cmd.append(url)

    try:
        with acquire_host_slot(host, _PROBE_HOST_CONCURRENCY):
            completed = subprocess.run(  # noqa: S603
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                check=False,
            )
    except subprocess.TimeoutExpired:
        return {
            "channel": channel,
            "path": normalized_path,
            "status": "offline",
            "codec": None,
            "width": None,
            "height": None,
            "error": _PROBE_TIMEOUT_ERROR,
        }
    except OSError as err:
        return {
            "channel": channel,
            "path": normalized_path,
            "status": "offline",
            "codec": None,
            "width": None,
            "height": None,
            "error": f"Failed to run ffprobe: {err}",
        }

    if completed.returncode == 0:
        try:
            parsed = json.loads(completed.stdout or "{}")
            streams = parsed.get("streams") or []
            video = next(
                (s for s in streams if s.get("codec_type") == "video"),
                streams[0] if streams else None,
            )
            if video:
                return {
                    "channel": channel,
                    "path": normalized_path,
                    "status": "online",
                    "codec": video.get("codec_name"),
                    "width": video.get("width"),
                    "height": video.get("height"),
                    "error": None,
                }
        except ValueError:
            pass

    stderr = _mask_credentials((completed.stderr or "").strip())
    lower_err = stderr.lower()
    if (
        "401" in lower_err
        or "unauthorized" in lower_err
        or "403" in lower_err
        or "forbidden" in lower_err
    ):
        status = "auth_error"
        short_err = "401 Unauthorized (check username/password)"
    elif "404" in lower_err or "not found" in lower_err:
        status = "offline"
        short_err = "Stream path not found (404)"
    else:
        status = "offline"
        first_line = stderr.splitlines()[-1] if stderr else "No video stream"
        short_err = first_line[:160]

    return {
        "channel": channel,
        "path": normalized_path,
        "status": status,
        "codec": None,
        "width": None,
        "height": None,
        "error": short_err,
    }


def probe_nvr_channels(
    *,
    host: str,
    port: int,
    stream_format: str,
    path_template: str = "",
    username: str = "",
    password: str = "",
    channels: list[int],
    channel_paths: dict[str | int, str] | None = None,
    timeout_seconds: float = 5.0,
    max_workers: int = 8,
) -> dict[str, Any]:
    """Concurrently probe multiple NVR channels and return sorted status list.

    Args:
        host: NVR/DVR hostname or IP address.
        port: Stream port (typically ``554`` for RTSP).
        stream_format: Stream protocol (``"rtsp"``, ``"rtmp"``, or ``"mjpeg"``).
        path_template: Optional fallback path template containing ``{ch}``.
        username: Optional stream username.
        password: Optional stream password.
        channels: Channel numbers to probe.
        channel_paths: Optional explicit path mapping keyed by channel number.
        timeout_seconds: Per-channel ``ffprobe`` timeout in seconds.
        max_workers: Maximum concurrent probe worker threads.

    Returns:
        Summary dict containing ``channels``, ``online_count``, ``total_probed``,
        and ``auth_failed``.

    Raises:
        ValueError: If any requested channel lacks both an explicit path in
            ``channel_paths`` and a non-empty ``path_template``.
    """
    ffprobe_bin = shutil.which("ffprobe") or "ffprobe"
    unique_channels = sorted({int(ch) for ch in channels})

    resolved_explicit: dict[int, str] = {}
    if channel_paths:
        for raw_ch, raw_path in channel_paths.items():
            ch_num = int(raw_ch)
            cleaned_path = str(raw_path).strip()
            if not cleaned_path:
                continue
            resolved_explicit[ch_num] = (
                cleaned_path if cleaned_path.startswith("/") else f"/{cleaned_path}"
            )

    template_cleaned = (path_template or "").strip()
    resolved_paths: dict[int, str] = {}
    for ch in unique_channels:
        ch_path = resolved_explicit.get(ch) or (
            render_channel_path(template_cleaned, ch) if template_cleaned else ""
        )
        if not ch_path:
            raise ValueError(
                f"Channel {ch} has no explicit path and no path_template was provided"
            )
        resolved_paths[ch] = ch_path

    effective_timeout = (
        min(timeout_seconds, _LARGE_PROBE_TIMEOUT_CAP)
        if len(unique_channels) > _LARGE_PROBE_CHANNEL_THRESHOLD
        else timeout_seconds
    )
    def _run_pass(pass_channels: list[int], pass_timeout: float) -> None:
        worker_count = max(1, min(max_workers, len(pass_channels)))
        with ThreadPoolExecutor(max_workers=worker_count) as pool:
            futures = {
                pool.submit(
                    _probe_single_channel,
                    ch,
                    stream_format,
                    host,
                    port,
                    resolved_paths[ch],
                    username,
                    password,
                    pass_timeout,
                    ffprobe_bin,
                ): ch
                for ch in pass_channels
            }
            for fut in as_completed(futures):
                ch = futures[fut]
                try:
                    by_channel[ch] = fut.result()
                except Exception as err:  # pylint: disable=broad-except
                    LOGGER.debug("Unexpected error probing channel %s: %s", ch, err)
                    by_channel[ch] = {
                        "channel": ch,
                        "path": resolved_paths[ch],
                        "status": "offline",
                        "codec": None,
                        "width": None,
                        "height": None,
                        "error": str(err)[:160],
                    }

    by_channel: dict[int, dict[str, Any]] = {}
    _run_pass(unique_channels, effective_timeout)

    # A healthy channel can miss the short window when the NVR is slow to send
    # the first keyframe under concurrent sessions; retry only timeouts, once,
    # with the full timeout so it isn't reported (and deselected) as offline.
    timed_out = [
        ch
        for ch in unique_channels
        if by_channel[ch]["status"] == "offline"
        and by_channel[ch]["error"] == _PROBE_TIMEOUT_ERROR
    ]
    if timed_out:
        retry_timeout = max(timeout_seconds, effective_timeout)
        LOGGER.debug(
            "Re-probing %d timed-out channel(s) on %s with %.1fs timeout",
            len(timed_out),
            host,
            retry_timeout,
        )
        _run_pass(timed_out, retry_timeout)

    results = [by_channel[ch] for ch in unique_channels]
    online_count = sum(1 for r in results if r["status"] == "online")
    auth_failed = any(r["status"] == "auth_error" for r in results)
    return {
        "channels": results,
        "online_count": online_count,
        "total_probed": len(results),
        "auth_failed": auth_failed,
    }


def camera_path_candidates(brand_hint: str | None = None) -> list[dict[str, str]]:
    """Return distinct single-camera RTSP paths, best brand match first.

    A preset's standalone ``camera_main_path`` is tried before its recorder
    template rendered for channel 1, since many cameras answer either form.
    """
    hint_words = {
        word
        for word in _NON_ID_RE.split((brand_hint or "").lower())
        if len(word) >= _MIN_BRAND_TOKEN_LENGTH
    }

    def _matches(preset: dict[str, Any]) -> bool:
        words = set(_NON_ID_RE.split(f"{preset['id']} {preset['label']}".lower()))
        return bool(hint_words & words)

    candidates: list[dict[str, str]] = []
    seen: set[str] = set()
    for preset in sorted(NVR_BRAND_PRESETS, key=lambda item: not _matches(item)):
        pairs = [
            (preset.get("camera_main_path"), preset.get("camera_sub_path")),
            (
                render_channel_path(preset["main_path_template"], 1),
                render_channel_path(preset["sub_path_template"], 1),
            ),
        ]
        for main_path, sub_path in pairs:
            if not main_path or main_path in seen:
                continue
            seen.add(main_path)
            candidates.append(
                {
                    "preset_id": str(preset["id"]),
                    "label": str(preset["label"]),
                    "main_path": str(main_path),
                    "substream_path": str(sub_path or ""),
                }
            )
    return candidates


def probe_camera_stream(
    host: str,
    port: int,
    path: str,
    username: str = "",
    password: str = "",
    timeout_seconds: float = 6.0,
) -> dict[str, Any]:
    """Probe one RTSP path of a camera (status, codec, size, error)."""
    return _probe_single_channel(
        1,
        "rtsp",
        host,
        port,
        path,
        username,
        password,
        timeout_seconds,
        find_ffprobe_binary() or "ffprobe",
    )


def detect_camera_rtsp(
    host: str,
    port: int = 554,
    username: str = "",
    password: str = "",
    brand_hint: str | None = None,
    path: str = "",
    substream_path: str = "",
    timeout_seconds: float = 6.0,
) -> dict[str, Any]:
    """Find a working RTSP path on a camera that has no usable ONVIF.

    An explicit ``path`` is the only one tried. Otherwise the brand presets are
    tried in turn until one plays, the camera rejects the login, or the overall
    deadline passes. ``status`` is ``online``, ``auth_error``, ``offline`` or
    ``unreachable`` (nothing listens on the RTSP port).
    """
    try:
        with socket.create_connection((host, port), timeout=_CONNECT_TIMEOUT_SECONDS):
            pass
    except OSError:
        return {
            "status": "unreachable",
            "error": f"No answer from {host} on port {port}",
        }

    if path.strip():
        candidates = [
            {
                "preset_id": "custom",
                "label": "Custom path",
                "main_path": path.strip(),
                "substream_path": substream_path.strip() or infer_substream_path(path),
            }
        ]
    else:
        candidates = camera_path_candidates(brand_hint)

    deadline = time.monotonic() + _DETECT_DEADLINE_SECONDS
    last_error = "No known stream path worked"
    for candidate in candidates:
        if time.monotonic() > deadline:
            last_error = "The camera took too long to answer"
            break
        main = probe_camera_stream(
            host, port, candidate["main_path"], username, password, timeout_seconds
        )
        if main["status"] == "auth_error":
            return {"status": "auth_error", "error": main["error"]}
        if main["status"] != "online":
            if path.strip():
                last_error = main["error"] or last_error
            continue
        sub = None
        if candidate["substream_path"]:
            probed = probe_camera_stream(
                host,
                port,
                candidate["substream_path"],
                username,
                password,
                timeout_seconds,
            )
            sub = probed if probed["status"] == "online" else None
        return {
            "status": "online",
            "error": None,
            "preset_id": candidate["preset_id"],
            "label": candidate["label"],
            "main_path": main["path"],
            "substream_path": sub["path"] if sub else "",
            "main": {key: main[key] for key in ("codec", "width", "height")},
            "sub": (
                {key: sub[key] for key in ("codec", "width", "height")} if sub else None
            ),
        }
    return {"status": "offline", "error": last_error}
