"""Names of the files that continuous recordings consist of.

FFmpeg writes short pieces named after their start, which need the header in
``init.mp4``. Once an hour is over, its pieces are joined into one file.

While the network is too slow for the main stream, the sub stream can be recorded
instead. Its picture has another size, so its files end in ``_sd``, have a header and a
playlist of their own, and are never joined with those of the main stream.
"""

from __future__ import annotations

import os
import re
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    import datetime

INIT_FILENAME: Final = "init.mp4"
SUB_STREAM_SUFFIX: Final = "_sd"
SUB_STREAM_INIT_FILENAME: Final = f"init{SUB_STREAM_SUFFIX}.mp4"
INIT_FILENAMES: Final = frozenset({INIT_FILENAME, SUB_STREAM_INIT_FILENAME})
PLAYLIST_FILENAME: Final = "index.m3u8"
SUB_STREAM_PLAYLIST_FILENAME: Final = f"index{SUB_STREAM_SUFFIX}.m3u8"

HOURLY_FILENAME_RE: Final = re.compile(
    rf"^\d{{4}}-\d{{2}}-\d{{2}}_\d{{2}}-(?:00|\d{{2}}-\d{{2}})"
    rf"(?:{SUB_STREAM_SUFFIX})?\.mp4$"
)


def is_sub_stream_file(filename: str) -> bool:
    """Return if a file holds video of the sub stream."""
    return os.path.splitext(filename)[0].endswith(SUB_STREAM_SUFFIX)


def init_filename(filename: str) -> str:
    """Return the name of the header a piece needs."""
    return SUB_STREAM_INIT_FILENAME if is_sub_stream_file(filename) else INIT_FILENAME


def playlist_filename(filename: str) -> str:
    """Return the name of the playlist FFmpeg lists a finished piece in."""
    if is_sub_stream_file(filename):
        return SUB_STREAM_PLAYLIST_FILENAME
    return PLAYLIST_FILENAME


def is_init_file(path: str) -> bool:
    """Return if a path is a header, which must stay as long as there are pieces."""
    return os.path.basename(path) in INIT_FILENAMES


def is_hourly_file(filename: str) -> bool:
    """Return if a file holds the joined pieces of an hour, or of a part of one."""
    return HOURLY_FILENAME_RE.match(filename) is not None


def hourly_filename(
    start: datetime.datetime, *, sub_stream: bool, whole_hour: bool
) -> str:
    """Return the name for joined pieces that begin at a local time.

    The parts of an hour that needs several files are named after their exact start.
    """
    name = start.strftime("%Y-%m-%d_%H-00" if whole_hour else "%Y-%m-%d_%H-%M-%S")
    return f"{name}{SUB_STREAM_SUFFIX if sub_stream else ''}.mp4"
