"""What a recording can be downloaded as: its picture, and the type of the file."""

from __future__ import annotations

from typing import Any

# What the picture of a download can be
DEFAULT_DOWNLOAD_FORMAT = "copy"
H264_DOWNLOAD_FORMAT = "mp4"
VALID_DOWNLOAD_FORMATS: tuple[str, ...] = (
    DEFAULT_DOWNLOAD_FORMAT,
    H264_DOWNLOAD_FORMAT,
)

DEFAULT_DOWNLOAD_CONTAINER = "mp4"

DOWNLOAD_CONTAINER_PRESETS: dict[str, dict[str, Any]] = {
    "mp4": {
        "id": "mp4",
        "label": "MP4",
        "muxer": "mp4",
        "extension": "mp4",
        "content_type": "video/mp4",
        "output_args": ["-movflags", "+faststart"],
    },
    "mkv": {
        "id": "mkv",
        "label": "MKV",
        "muxer": "matroska",
        "extension": "mkv",
        "content_type": "video/x-matroska",
        "output_args": [],
    },
    "ts": {
        "id": "ts",
        "label": "MPEG-TS",
        "muxer": "mpegts",
        "extension": "ts",
        "content_type": "video/mp2t",
        "output_args": [],
        "only_codecs": ("h264", "hevc", "mpeg4"),
    },
    # For old programs. Most players do not play anything newer than H.264 in it
    "avi": {
        "id": "avi",
        "label": "AVI",
        "muxer": "avi",
        "extension": "avi",
        "content_type": "video/x-msvideo",
        "output_args": [],
        # What it can hold without converting. Everything if this is missing
        "only_codecs": ("h264", "mpeg4", "mjpeg"),
    },
    # Signed (and optionally locked) file for TNS Player: an MKV inside a .tnsv
    "tnsv": {
        "id": "tnsv",
        "label": "TNS",
        "muxer": "matroska",
        "extension": "tnsv",
        "content_type": "application/x-tns-video",
        "output_args": [],
        "wrapper": "tnsv",
        "inner": "mkv",
    },
}

TNS_VIDEO_CONTAINER = "tnsv"
# A wrapped file type is made by its own export route, not by the plain download
VALID_DOWNLOAD_CONTAINERS: tuple[str, ...] = tuple(
    name
    for name, preset in DOWNLOAD_CONTAINER_PRESETS.items()
    if not preset.get("wrapper")
)


def can_hold(container: str, codec: str | None) -> bool:
    """Return if a file type can hold a video as it was recorded."""
    allowed = DOWNLOAD_CONTAINER_PRESETS[container].get("only_codecs")
    return codec is None or allowed is None or codec in allowed
