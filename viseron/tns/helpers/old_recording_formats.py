"""What older versions of TNS wrote into config.yaml to convert recordings.

Recordings are always copied by now (DECISION-028). The names are only here so that an
old setting is recognised and never stops a recording.
"""

from __future__ import annotations

from typing import Any, Final

OLD_FORMAT_CODECS: Final = frozenset({"libx264", "h264", "libx265", "hevc", "h265"})
_OLD_FORMAT_ARG_PAIRS: Final = frozenset(
    {
        ("-preset", "veryfast"),
        ("-preset", "faster"),
        ("-crf", "23"),
        ("-crf", "26"),
        ("-crf", "28"),
        ("-pix_fmt", "yuv420p"),
        ("-tag:v", "hvc1"),
    }
)
# An FFmpeg without these encoders does not start at all with such an option
_ONLY_FOR_OLD_ENCODERS: Final = frozenset(
    {"-x264-params", "-x264opts", "-x265-params"}
)


def strip_old_format_args(raw_args: Any) -> list[str]:
    """Remove the FFmpeg output_args of older versions, and keep those of the user."""
    if not isinstance(raw_args, list):
        return []
    args = [str(item) for item in raw_args]
    preserved: list[str] = []
    idx = 0
    while idx < len(args):
        if (
            args[idx] in _ONLY_FOR_OLD_ENCODERS
            or tuple(args[idx : idx + 2]) in _OLD_FORMAT_ARG_PAIRS
        ):
            idx += 2
            continue
        preserved.append(args[idx])
        idx += 1
    return preserved
