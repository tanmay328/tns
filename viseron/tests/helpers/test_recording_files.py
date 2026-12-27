"""Tests for the names of the files that continuous recordings consist of."""

import datetime
import os

import pytest

from tns.helpers.recording_files import (
    hourly_filename,
    init_filename,
    is_hourly_file,
    is_init_file,
    is_sub_stream_file,
    playlist_filename,
)

START = datetime.datetime(2026, 6, 15, 9, 7, 5)


@pytest.mark.parametrize(
    ("filename", "sub_stream"),
    [
        # Windows and Ubuntu name the pieces differently
        ("20260615090705.m4s", False),
        ("20260615090705_sd.m4s", True),
        ("1781514425.mp4", False),
        ("1781514425_sd.mp4", True),
        ("2026-06-15_09-00.mp4", False),
        ("2026-06-15_09-07-05_sd.mp4", True),
    ],
)
def test_every_file_leads_to_its_own_header(filename: str, sub_stream: bool) -> None:
    """Video does not play with the header of the other stream."""
    assert is_sub_stream_file(filename) is sub_stream
    assert init_filename(filename) == ("init_sd.mp4" if sub_stream else "init.mp4")
    assert playlist_filename(filename) == (
        "index_sd.m3u8" if sub_stream else "index.m3u8"
    )


@pytest.mark.parametrize(
    ("sub_stream", "whole_hour", "expected"),
    [
        (False, True, "2026-06-15_09-00.mp4"),
        (True, True, "2026-06-15_09-00_sd.mp4"),
        (False, False, "2026-06-15_09-07-05.mp4"),
        (True, False, "2026-06-15_09-07-05_sd.mp4"),
    ],
)
def test_names_of_joined_files(
    sub_stream: bool, whole_hour: bool, expected: str
) -> None:
    """Joined files are recognised by their name, and sort in the order of time."""
    filename = hourly_filename(START, sub_stream=sub_stream, whole_hour=whole_hour)
    assert filename == expected
    assert is_hourly_file(filename)
    assert is_sub_stream_file(filename) is sub_stream


@pytest.mark.parametrize(
    "filename",
    [
        "20260615090705.mp4",
        "20260615090705_sd.mp4",
        "1781514425.mp4",
        "init.mp4",
        "init_sd.mp4",
        "2026-06-15_09-30.mp4",
        "2026-06-15_09-00.mp4.tmp",
        "2026-06-15_09-00_hd.mp4",
        "",
    ],
)
def test_other_files_are_not_taken_for_joined_ones(filename: str) -> None:
    """Pieces that are taken for a joined hour would never be joined."""
    assert not is_hourly_file(filename)


def test_headers_are_protected_in_every_folder() -> None:
    """Without them the pieces of the current hour can not be played."""
    for name in ("init.mp4", "init_sd.mp4"):
        assert is_init_file(name)
        assert is_init_file(os.path.join("recordings", "cam", ".chunks", name))
    assert not is_init_file("20260615090705.mp4")
    assert not is_init_file("initial.mp4")
