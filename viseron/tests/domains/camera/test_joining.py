"""Tests with real FFmpeg for joining recorded pieces into hours, downloads and clips.

The main stream is red and has sound, the sub stream is smaller, blue and silent. So a
look at a frame tells which part of the recording it comes from.
"""

from __future__ import annotations

import datetime
import itertools
import json
import os
import shutil
import subprocess as sp
import zipfile
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import insert, select, update

from tns.components.storage.const import (
    TIER_CATEGORY_RECORDER,
    TIER_SUBCATEGORY_SEGMENTS,
)
from tns.components.storage.models import Files
from tns.components.webserver.api.v1.hls import files_to_fragments
from tns.domains.camera.const import CONFIG_RECORDER
from tns.domains.camera import hourly_compactor
from tns.domains.camera.fragmenter import Fragment, Fragmenter
from tns.domains.camera.hourly_compactor import (
    DownloadCancelled,
    compact_completed_hours,
    prepare_continuous_download,
    prepare_download_files,
)
from tns.domains.camera.joining import (
    concat_list,
    join_in_one_size,
    join_pieces,
    split_by_format,
    split_into_runs,
)
from tns.domains.camera.mp4_fmp4 import read_joined_video, read_piece_clock
from tns.helpers.platform import find_ffmpeg_binary, find_ffprobe_binary
from tns.helpers.video_encoder import h264_encoder

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from sqlalchemy.orm import Session

FFMPEG = find_ffmpeg_binary() or "ffmpeg"
FFPROBE = find_ffprobe_binary() or "ffprobe"
CAMERA = "cam"
MAIN_SIZE = (320, 240)
SUB_SIZE = (176, 100)
FPS = 10
HOUR = datetime.datetime(2026, 6, 15, 10, tzinfo=datetime.timezone.utc)
LATER = HOUR + datetime.timedelta(hours=2)

pytestmark = pytest.mark.skipif(
    shutil.which(FFMPEG) is None, reason="ffmpeg is required"
)


class _Recording:
    """A folder with pieces, stored the way the fragmenter does it."""

    def __init__(self, folder: Path) -> None:
        self.folder = str(folder)
        self.chunks = folder / ".chunks"
        self.chunks.mkdir(parents=True)
        self.pieces: list[tuple[str, datetime.datetime]] = []

    def add(
        self,
        stream: str,
        at: float,
        count: int,
        *,
        codec: str = "libx264",
        sound_first: float = 0,
        lost: float = 0,
    ) -> list[str]:
        """Record pieces of five seconds, starting some seconds into the hour.

        The recorder is started for them, so their timestamps begin at zero. ``lost``
        is for the sub stream, and tells how long nothing came before the last piece.
        """
        sub = stream == "sub"
        width, height = SUB_SIZE if sub else MAIN_SIZE
        color = "blue" if sub else "red"
        suffix = "_sd" if sub else ""
        paths = []
        work = self.chunks / f"work{at}"
        work.mkdir()
        sound = [] if sub else ["-f", "lavfi", "-i", "sine=r=16000"]
        init = str(work / "init.mp4")
        command = (
            [FFMPEG, "-v", "error", "-f", "lavfi"]
            + ["-i", f"color={color}:s={width}x{height}:r={FPS}", *sound]
            + ["-t", str(count * 5), "-c:v", codec, "-preset", "ultrafast"]
            + ["-pix_fmt", "yuv420p", "-g", "50", *([] if sub else ["-c:a", "aac"])]
        )
        if sound_first:
            # An encoder would fill the time before the first picture
            whole = str(work / "whole.mp4")
            sp.run([*command, whole], check=True)
            command = [FFMPEG, "-v", "error", "-itsoffset", str(sound_first)]
            command += ["-i", whole, "-i", whole, "-map", "0:v", "-map", "1:a"]
            command += ["-c", "copy"]
        if lost:
            sp.run([*command, "-t", "5", str(work / "piece.mp4")], check=True)
            entries = ["file 'piece.mp4'\nduration 5\n"] * count
            entries[-2] = f"file 'piece.mp4'\nduration {5 + lost}\n"
            (work / "pieces.txt").write_text("".join(entries), encoding="utf-8")
            command = [FFMPEG, "-v", "error", "-f", "concat", "-safe", "0"]
            command += ["-i", str(work / "pieces.txt"), "-c", "copy"]
        sp.run(
            command
            + ["-f", "hls", "-hls_time", "5", "-hls_segment_type", "fmp4"]
            + ["-hls_list_size", "0", "-hls_fmp4_init_filename"]
            + [init if os.name == "nt" else "init.mp4"]
            + ["-hls_segment_filename", str(work / "%03d.m4s"), str(work / "i.m3u8")],
            check=True,
        )
        shutil.copy(init, self.chunks / f"init{suffix}.mp4")
        for index in range(count):
            after_gap = lost if index == count - 1 else 0
            start = HOUR + datetime.timedelta(seconds=at + index * 5 + after_gap)
            piece = self.chunks / f"{start:%Y%m%d%H%M%S}{suffix}.mp4"
            piece.write_bytes(
                (work / "init.mp4").read_bytes()
                + (work / f"{index:03d}.m4s").read_bytes()
            )
            self.pieces.append((str(piece), start))
            paths.append(str(piece))
        shutil.rmtree(work)
        return paths

    def store(self, get_session: Callable[[], Session]) -> None:
        """Add the pieces to the database."""
        with get_session() as session:
            for path, start in self.pieces:
                session.execute(
                    insert(Files).values(
                        tier_id=0,
                        tier_path=self.folder,
                        camera_identifier=CAMERA,
                        category=TIER_CATEGORY_RECORDER,
                        subcategory=TIER_SUBCATEGORY_SEGMENTS,
                        path=path,
                        directory=os.path.dirname(path),
                        filename=os.path.basename(path),
                        size=os.path.getsize(path),
                        duration=5.0,
                        orig_ctime=start,
                    )
                )
            session.commit()
        self.pieces = []


@pytest.fixture(name="recording")
def recording_fixture(tmp_path: Path) -> _Recording:
    """Return a recording that was switched to the sub stream and back."""
    recording = _Recording(tmp_path / CAMERA)
    recording.add("main", 0, 3)
    recording.add("sub", 17, 2)
    recording.add("main", 30, 2)
    return recording


def _join_hours(
    recording: _Recording,
    get_session: Callable[[], Session],
    now: datetime.datetime = LATER,
) -> dict[str, int]:
    return compact_completed_hours(
        get_session,
        CAMERA,
        recording.folder,
        utc_offset=datetime.timedelta(0),
        now=now,
    )


def _files(get_session: Callable[[], Session]) -> list[Files]:
    with get_session() as session:
        return list(
            session.execute(select(Files).order_by(Files.orig_ctime)).scalars().all()
        )


def _probe(path: str) -> tuple[tuple[int, int], float, bool]:
    """Return the picture size, the duration, and if there is sound."""
    result = json.loads(
        sp.run(
            [FFPROBE, "-v", "error", "-show_entries"]
            + ["stream=codec_type,width,height:format=duration", "-of", "json", path],
            capture_output=True,
            check=True,
        ).stdout
    )
    video = [item for item in result["streams"] if item["codec_type"] == "video"]
    assert len(video) == 1
    return (
        (video[0]["width"], video[0]["height"]),
        float(result["format"]["duration"]),
        len(result["streams"]) > 1,
    )


def _frames(path: str) -> tuple[int, float]:
    """Return the number of frames, and for how long a picture stands still at most."""
    lines = sp.run(
        [FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries"]
        + ["packet=dts_time", "-of", "csv=p=0", path],
        capture_output=True,
        check=True,
        text=True,
    ).stdout.split()
    times = [float(line.strip(",")) for line in lines]
    return len(times), max(b - a for a, b in itertools.pairwise(times))


def _errors(path: str) -> str:
    """Return what FFmpeg complains about when it plays a file."""
    return sp.run(
        [FFMPEG, "-v", "error", "-i", path, "-f", "null", "-"],
        capture_output=True,
        check=False,
        text=True,
    ).stderr


def _colors(path: str, *seconds: float) -> list[str]:
    """Return the color of the whole picture at some moments."""
    names = []
    for second in seconds:
        pixels = sp.run(
            [FFMPEG, "-v", "error", "-ss", str(second), "-i", path, "-frames:v", "1"]
            + ["-vf", "scale=2:2:flags=area", "-f", "rawvideo", "-pix_fmt", "rgb24"]
            + ["-"],
            capture_output=True,
            check=True,
        ).stdout
        assert len(pixels) == 12
        reds, blues = pixels[0::3], pixels[2::3]
        if min(reds) > 200 and max(blues) < 60:
            names.append("red")
        elif min(blues) > 200 and max(reds) < 60:
            names.append("blue")
        else:
            names.append(str(list(pixels)))
    return names


def _clip(
    recording: _Recording,
    get_session: Callable[[], Session],
    tmp_path: Path,
    seconds: float,
) -> str:
    """Make a clip of everything there is, the way the recorder does it for events."""
    camera = MagicMock(
        identifier=CAMERA,
        segments_folder=recording.folder,
        config={CONFIG_RECORDER: {"ffmpeg_loglevel": "error"}},
    )
    camera.recorder.lookback = 5
    camera.temp_segments_folder = str(tmp_path / "temp_segments")
    camera.temp_timelapse_folder = None
    fragmenter = Fragmenter(MagicMock(data={"storage": MagicMock()}), camera)
    clip = fragmenter.concatenate_fragments(
        [
            Fragment(file.filename, file.path, file.duration, file.orig_ctime)
            for file in _files(get_session)
        ],
        clip_start=HOUR,
        clip_end=HOUR + datetime.timedelta(seconds=seconds),
    )
    assert clip
    return clip


def test_hour_with_both_streams_becomes_one_file_per_part(
    recording: _Recording, get_db_session: Callable[[], Session]
) -> None:
    """No file holds two picture sizes, nothing is lost, and nothing is done twice."""
    recording.store(get_db_session)
    stats = _join_hours(recording, get_db_session)
    assert stats["segments_merged"] == 7

    files = _files(get_db_session)
    assert [file.filename for file in files] == [
        "2026-06-15_10-00-00.mp4",
        "2026-06-15_10-00-17_sd.mp4",
        "2026-06-15_10-00-30.mp4",
    ]
    assert [round(file.duration) for file in files] == [15, 10, 10]
    assert [_probe(file.path)[0] for file in files] == [MAIN_SIZE, SUB_SIZE, MAIN_SIZE]
    assert [_colors(file.path, 1, 8) for file in files] == [
        ["red", "red"],
        ["blue", "blue"],
        ["red", "red"],
    ]
    # New pieces still need both headers
    assert sorted(os.listdir(recording.chunks)) == ["init.mp4", "init_sd.mp4"]
    assert _join_hours(recording, get_db_session)["hours_compacted"] == 0


def test_hour_of_the_sub_stream_alone(
    tmp_path: Path, get_db_session: Callable[[], Session]
) -> None:
    """A whole hour keeps its simple name."""
    recording = _Recording(tmp_path / CAMERA)
    recording.add("sub", 0, 2)
    recording.store(get_db_session)
    _join_hours(recording, get_db_session)
    (file,) = _files(get_db_session)
    assert file.filename == "2026-06-15_10-00_sd.mp4"
    assert _probe(file.path)[0] == SUB_SIZE


@pytest.fixture(name="empty")
def empty_fixture(tmp_path: Path) -> _Recording:
    """Return a recording without any pieces."""
    return _Recording(tmp_path / CAMERA)


def _names_and_seconds(get_session: Callable[[], Session]) -> list[tuple[str, int]]:
    """Return the name and the real length of every file."""
    return [
        (file.filename.removeprefix("2026-06-15_"), round(_probe(file.path)[1]))
        for file in _files(get_session)
    ]


def test_late_piece_becomes_a_file_of_its_own(
    empty: _Recording, get_db_session: Callable[[], Session]
) -> None:
    """Joining a joined file once more would lose most of it."""
    empty.add("main", 0, 4)
    late = empty.pieces.pop()
    empty.store(get_db_session)
    _join_hours(empty, get_db_session)
    (hour,) = _files(get_db_session)
    empty.pieces = [late]
    empty.store(get_db_session)
    assert _join_hours(empty, get_db_session)["hours_compacted"] == 1
    assert _names_and_seconds(get_db_session) == [
        ("10-00.mp4", 15),
        ("10-00-15.mp4", 5),
    ]
    assert _files(get_db_session)[0].size == hour.size
    assert _join_hours(empty, get_db_session)["hours_compacted"] == 0


def test_change_of_the_format_within_an_hour(
    empty: _Recording, get_db_session: Callable[[], Session], tmp_path: Path
) -> None:
    """The header of the newer pieces does not fit the older ones."""
    empty.add("main", 0, 3)
    empty.add("main", 15, 3, codec="libx265")
    empty.store(get_db_session)
    _join_hours(empty, get_db_session)
    assert _names_and_seconds(get_db_session) == [
        ("10-00-00.mp4", 15),
        ("10-00-15.mp4", 15),
    ]
    for file in _files(get_db_session):
        assert _frames(file.path)[0] == 15 * FPS
        assert not _errors(file.path)

    start = int(HOUR.timestamp())
    originals = prepare_download_files(
        get_db_session,
        CAMERA,
        start,
        start + 30,
        utc_offset=datetime.timedelta(0),
        temp_dir=str(tmp_path / "temp"),
    )
    # They are the recorded files, nothing was made for the download
    assert [file.file_path for file in originals] == [
        file.path for file in _files(get_db_session)
    ]
    [converted] = prepare_download_files(
        get_db_session,
        CAMERA,
        start,
        start + 30,
        requested_format="mp4",
        utc_offset=datetime.timedelta(0),
        temp_dir=str(tmp_path / "temp"),
    )
    assert converted.converted
    assert _probe(converted.file_path)[1] == pytest.approx(30, abs=0.5)
    assert not _errors(converted.file_path)


def test_recorder_that_was_restarted(
    empty: _Recording, get_db_session: Callable[[], Session]
) -> None:
    """After every start, the time that is shown is right again."""
    empty.add("main", 0, 2)
    empty.add("main", 12, 1)
    empty.add("main", 21, 2)
    empty.store(get_db_session)
    _join_hours(empty, get_db_session)
    assert _names_and_seconds(get_db_session) == [
        ("10-00-00.mp4", 10),
        ("10-00-12.mp4", 5),
        ("10-00-21.mp4", 10),
    ]


@pytest.mark.parametrize(("picture_at", "begins_at"), [(100, 98.5), (1, 0)])
def test_sound_that_begins_before_the_picture(
    empty: _Recording,
    get_db_session: Callable[[], Session],
    picture_at: float,
    begins_at: float,
) -> None:
    """No picture is shown earlier than it was made.

    Up to FFmpeg 9.0 a file begins with its sound. Right after a full hour, it still
    belongs to that hour. FFmpeg 9.1 hides that sound, so the file begins with the
    picture.
    """
    empty.add("main", picture_at, 2, sound_first=1.5)
    empty.store(get_db_session)
    _join_hours(empty, get_db_session)
    (file,) = _files(get_db_session)
    begins = file.orig_ctime.replace(tzinfo=datetime.timezone.utc)
    video = read_joined_video(file.path)
    assert video is not None
    if video.begins_at < 0.1:
        begins_at = picture_at
    else:
        assert video.begins_at == pytest.approx(1.5, abs=0.1)
    assert (begins - HOUR).total_seconds() == pytest.approx(begins_at, abs=0.1)
    assert file.duration == pytest.approx(
        picture_at - begins_at + video.seconds, abs=0.1
    )
    if begins_at:
        shown = files_to_fragments("", [file])[0].creation_time
        assert (shown - HOUR).total_seconds() == pytest.approx(picture_at, abs=0.1)


@pytest.mark.parametrize(
    ("count", "wrong", "late", "lost"),
    [
        (4, slice(1), 1.9, 0),
        (9, slice(3), 1.9, 0),
        # Frames that arrive in a burst make the start seem earlier than it was
        (9, slice(3), -1.9, 0),
        (12, slice(-2, None), -2.3, 0),
        # A gap says nothing about the start
        (4, slice(0), 0, 4),
        (7, slice(0), 0, 4),
        (9, slice(0), 0, 4),
        (9, slice(3), 1.9, 4),
    ],
)
def test_start_that_was_noted_wrong(
    empty: _Recording,
    get_db_session: Callable[[], Session],
    count: int,
    wrong: slice,
    late: float,
    lost: float,
) -> None:
    """Most pieces tell when a recorder began that ran on a slow network."""
    empty.add("sub", 100, count, lost=lost)
    empty.pieces[wrong] = [
        (path, start + datetime.timedelta(seconds=late))
        for path, start in empty.pieces[wrong]
    ]
    empty.store(get_db_session)
    _join_hours(empty, get_db_session)
    (file,) = _files(get_db_session)
    begins = file.orig_ctime.replace(tzinfo=datetime.timezone.utc)
    assert (begins - HOUR).total_seconds() == pytest.approx(100, abs=0.1)
    assert file.duration == pytest.approx(5 * count + lost, abs=0.1)


def test_piece_without_its_header_is_saved(
    empty: _Recording, get_db_session: Callable[[], Session]
) -> None:
    """It was cut off in earlier versions if the recorder was just started again."""
    paths = empty.add("main", 100, 4)
    with open(paths[-1], "rb") as piece:
        content = piece.read()
    with open(paths[-1], "wb") as piece:
        piece.write(content[content.index(b"styp") - 4 :])
    empty.store(get_db_session)
    _join_hours(empty, get_db_session)
    assert _names_and_seconds(get_db_session) == [
        ("10-01-40.mp4", 15),
        ("10-01-55.mp4", 5),
    ]
    assert not any(os.path.exists(path) for path in paths)


@pytest.mark.parametrize(
    ("missing", "expected"),
    [
        (1, [("10-00.mp4", 30)]),
        (3, [("10-00-00.mp4", 10), ("10-00-25.mp4", 5)]),
    ],
)
def test_missing_pieces(
    empty: _Recording,
    get_db_session: Callable[[], Session],
    missing: int,
    expected: list[tuple[str, int]],
) -> None:
    """The rest stays at its place, and nobody has to look at a still for long."""
    empty.add("main", 0, 6)
    for path, _start in empty.pieces[2 : 2 + missing]:
        os.remove(path)
    del empty.pieces[2 : 2 + missing]
    empty.store(get_db_session)
    _join_hours(empty, get_db_session)
    assert _names_and_seconds(get_db_session) == expected
    file = _files(get_db_session)[0]
    assert round(file.duration) == expected[0][1]


@pytest.mark.parametrize("damage", ["empty", "cut off", "zeros"])
@pytest.mark.parametrize("place", [0, 1, 4])
def test_damaged_piece_costs_nothing_else(
    empty: _Recording,
    get_db_session: Callable[[], Session],
    tmp_path: Path,
    damage: str,
    place: int,
) -> None:
    """FFmpeg would silently drop all that comes after it."""
    path = empty.add("main", 0, 5)[place]
    size = os.path.getsize(path)
    if damage == "cut off":
        os.truncate(path, size // 2)
    else:
        with open(path, "wb") as piece:
            piece.write(bytes(size) if damage == "zeros" else b"")
    empty.store(get_db_session)

    start = int(HOUR.timestamp())
    download = prepare_continuous_download(
        get_db_session,
        CAMERA,
        start,
        start + 25,
        utc_offset=datetime.timedelta(0),
        temp_dir=str(tmp_path / "temp"),
    )
    assert download is not None
    assert _frames(download.file_path)[0] == 20 * FPS

    _join_hours(empty, get_db_session)
    (hour,) = _files(get_db_session)
    assert hour.filename == "2026-06-15_10-00.mp4"
    assert _frames(hour.path)[0] == 20 * FPS
    assert os.listdir(empty.chunks) == ["init.mp4"]


def test_nothing_but_damaged_pieces(
    empty: _Recording, get_db_session: Callable[[], Session], tmp_path: Path
) -> None:
    """There is nothing to join, and nothing to download."""
    for path in empty.add("main", 0, 2):
        os.truncate(path, 100)
    empty.store(get_db_session)
    assert _join_hours(empty, get_db_session)["hours_compacted"] == 0
    start = int(HOUR.timestamp())
    assert (
        prepare_continuous_download(
            get_db_session, CAMERA, start, start + 10, temp_dir=str(tmp_path / "temp")
        )
        is None
    )


def test_pieces_stay_when_the_joined_file_is_too_short(
    empty: _Recording,
    get_db_session: Callable[[], Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The hour is tried again, but not every few minutes."""
    pieces = empty.add("main", 0, 4)
    empty.store(get_db_session)
    tries = []

    def _lose_one(pieces: list[tuple[str, float]], path: str, **options: str) -> bool:
        tries.append("pieces")
        return join_pieces(pieces[:-1], path, **options)

    def _lose_most(_ffmpeg: str, rows: list[Files], *args: str) -> bool:
        tries.append("concat")
        return join_pieces([(rows[0].path, 5.0)], args[-1], temp_dir=args[0])

    with monkeypatch.context() as patched:
        patched.setattr(hourly_compactor, "join_pieces", _lose_one)
        patched.setattr(hourly_compactor, "_merge_via_concat", _lose_most)
        assert _join_hours(empty, get_db_session)["hours_compacted"] == 0
    assert tries == ["pieces", "concat"]
    assert [file.path for file in _files(get_db_session)] == pieces
    assert all(os.path.getsize(piece) for piece in pieces)
    assert os.listdir(empty.folder) == [".chunks"]

    soon = LATER + datetime.timedelta(hours=5, minutes=59)
    assert _join_hours(empty, get_db_session, soon)["hours_compacted"] == 0
    later = LATER + datetime.timedelta(hours=6)
    assert _join_hours(empty, get_db_session, later)["hours_compacted"] == 1
    assert _names_and_seconds(get_db_session) == [("10-00.mp4", 20)]


def test_last_pieces_of_an_hour_are_awaited(
    empty: _Recording, get_db_session: Callable[[], Session]
) -> None:
    """They are saved a moment after the hour has ended."""
    empty.add("main", 0, 1)
    empty.store(get_db_session)
    end = HOUR + datetime.timedelta(hours=1)
    early = end + datetime.timedelta(minutes=1, seconds=59)
    assert _join_hours(empty, get_db_session, early)["hours_compacted"] == 0
    in_time = end + datetime.timedelta(minutes=2)
    assert _join_hours(empty, get_db_session, in_time)["hours_compacted"] == 1


def test_joined_file_of_another_hour_is_not_replaced(
    empty: _Recording, get_db_session: Callable[[], Session]
) -> None:
    """The same hour comes twice when the clocks are put back."""
    empty.add("main", 0, 2)
    empty.store(get_db_session)
    _join_hours(empty, get_db_session)
    with get_db_session() as session:
        session.execute(
            update(Files).values(orig_ctime=HOUR - datetime.timedelta(hours=1))
        )
        session.commit()
    empty.add("main", 0, 1)
    empty.store(get_db_session)
    _join_hours(empty, get_db_session)
    assert _names_and_seconds(get_db_session) == [
        ("10-00.mp4", 10),
        ("10-00-00.mp4", 5),
    ]


@pytest.fixture(name="export", params=["download", "encoded download", "clip"])
def export_fixture(
    request: pytest.FixtureRequest,
    empty: _Recording,
    get_db_session: Callable[[], Session],
    tmp_path: Path,
) -> Iterator[Callable[[int], str]]:
    """Return a function that exports the first seconds of the hour in every way."""
    paths = []

    def _export(seconds: int) -> str:
        if request.param == "clip":
            paths.append(_clip(empty, get_db_session, tmp_path, seconds))
            return paths[-1]
        start = int(HOUR.timestamp())
        result = prepare_continuous_download(
            get_db_session,
            CAMERA,
            start,
            start + seconds,
            requested_format="copy" if request.param == "download" else "mp4",
            utc_offset=datetime.timedelta(0),
            temp_dir=str(tmp_path / "temp"),
        )
        assert result is not None
        assert os.listdir(tmp_path / "temp") == [os.path.basename(result.file_path)]
        return result.file_path

    yield _export
    for path in paths:
        os.remove(path)


def test_export_of_a_joined_hour_and_newer_pieces(
    empty: _Recording,
    get_db_session: Callable[[], Session],
    export: Callable[[int], str],
) -> None:
    """The pieces go on with the time of their recorder, which is no pause."""
    empty.add("main", 0, 8)
    empty.pieces, newer = empty.pieces[:4], empty.pieces[4:]
    empty.store(get_db_session)
    _join_hours(empty, get_db_session)
    empty.pieces = newer
    empty.store(get_db_session)

    path = export(40)
    frames, longest = _frames(path)
    assert frames == 40 * FPS
    assert longest < 0.2
    assert _probe(path)[1] == pytest.approx(40, abs=0.5)


def test_export_across_restarts_of_the_recorder(
    empty: _Recording,
    get_db_session: Callable[[], Session],
    export: Callable[[int], str],
) -> None:
    """FFmpeg hides or drops frames that go back in time."""
    empty.add("main", 0, 3)
    empty.add("main", 16, 1)
    empty.add("main", 22, 2)
    empty.store(get_db_session)

    path = export(32)
    frames, longest = _frames(path)
    assert frames == 30 * FPS
    assert longest < 0.2
    assert _probe(path)[1] == pytest.approx(30, abs=0.5)


def _picture_hash(path: str) -> str:
    """Return a fingerprint of the encoded pictures, whatever file they are in."""
    return sp.run(
        [find_ffmpeg_binary() or "ffmpeg", "-v", "error", "-i", path, "-map", "0:v"]
        + ["-c", "copy", "-bsf:v", "h264_mp4toannexb", "-f", "h264", "-"],
        capture_output=True,
        check=True,
    ).stdout.hex()


@pytest.mark.parametrize("joined", [False, True])
def test_download_with_both_streams_in_h264(
    recording: _Recording,
    get_db_session: Callable[[], Session],
    tmp_path: Path,
    joined: bool,
) -> None:
    """One file in the better size."""
    recording.store(get_db_session)
    if joined:
        _join_hours(recording, get_db_session)
    start = int(HOUR.timestamp())
    result = prepare_continuous_download(
        get_db_session,
        CAMERA,
        start,
        start + 40,
        requested_format="mp4",
        utc_offset=datetime.timedelta(0),
        segments_folder=recording.folder,
        temp_dir=str(tmp_path / "temp"),
    )
    assert result is not None
    assert result.converted
    size, duration, has_sound = _probe(result.file_path)
    assert size == MAIN_SIZE
    assert duration == pytest.approx(35, abs=1)
    assert has_sound
    # The seconds that are missing at a switch are not filled up
    assert _colors(result.file_path, 1, 13, 17, 23, 27, 33) == [
        *("red", "red"),
        *("blue", "blue"),
        *("red", "red"),
    ]
    assert os.listdir(tmp_path / "temp") == [os.path.basename(result.file_path)]


@pytest.mark.parametrize("container", ["mp4", "mkv", "ts", "avi"])
@pytest.mark.parametrize("joined", [False, True])
def test_original_with_both_streams_is_not_converted(
    recording: _Recording,
    get_db_session: Callable[[], Session],
    tmp_path: Path,
    joined: bool,
    container: str,
) -> None:
    """A file for each part, in one ZIP file, with the pictures as they were."""
    recording.store(get_db_session)
    if joined:
        _join_hours(recording, get_db_session)
    start = int(HOUR.timestamp())
    found: list[float] = []
    result = prepare_continuous_download(
        get_db_session,
        CAMERA,
        start,
        start + 40,
        utc_offset=datetime.timedelta(hours=1),
        segments_folder=recording.folder,
        temp_dir=str(tmp_path / "temp"),
        container=container,
        on_progress=found.append,
    )
    assert result is not None
    assert not result.converted
    assert result.download_filename == "cam_2026-06-15_11-00-00_original.zip"
    # The recorded files are still there, and nothing else is left
    assert all(os.path.exists(file.path) for file in _files(get_db_session))
    assert os.listdir(tmp_path / "temp") == [os.path.basename(result.file_path)]
    with zipfile.ZipFile(result.file_path) as archive:
        names = archive.namelist()
        archive.extractall(tmp_path / "unpacked")
    assert [name.split("_")[-2] for name in names] == ["HD", "SD", "HD"]
    assert names == sorted(names)
    assert "_11-00-00_" in names[0]
    parts = [str(tmp_path / "unpacked" / name) for name in names]
    assert [_probe(part)[0] for part in parts] == [MAIN_SIZE, SUB_SIZE, MAIN_SIZE]
    assert [_colors(part, 1)[0] for part in parts] == ["red", "blue", "red"]
    for part in parts:
        assert not _errors(part)

    if not joined and container == "mp4":
        recorded: dict[int, str] = {}
        for index, run in enumerate(split_by_format(_files(get_db_session))):
            joined_run = str(tmp_path / f"run_{index}.mp4")
            assert join_pieces(
                [(file.path, file.duration) for file in run],
                joined_run,
                temp_dir=str(tmp_path / "check"),
            )
            recorded[index] = _picture_hash(joined_run)
        assert [_picture_hash(part) for part in parts] == list(recorded.values())


def test_download_of_a_part_of_one_stream_is_still_copied(
    recording: _Recording, get_db_session: Callable[[], Session], tmp_path: Path
) -> None:
    """Only the requested time counts."""
    recording.store(get_db_session)
    start = int(HOUR.timestamp())
    result = prepare_continuous_download(
        get_db_session,
        CAMERA,
        start + 18,
        start + 26,
        utc_offset=datetime.timedelta(0),
        segments_folder=recording.folder,
        temp_dir=str(tmp_path / "temp"),
    )
    assert result is not None
    assert _probe(result.file_path)[0] == SUB_SIZE


@pytest.mark.parametrize(("start", "end"), [(0, 40), (0, 10)])
def test_download_reports_how_much_is_converted(
    recording: _Recording,
    get_db_session: Callable[[], Session],
    tmp_path: Path,
    start: int,
    end: int,
) -> None:
    """With two sizes in one file, and with one."""
    recording.store(get_db_session)
    found: list[float] = []
    begin = int(HOUR.timestamp())
    result = prepare_continuous_download(
        get_db_session,
        CAMERA,
        begin + start,
        begin + end,
        requested_format="mp4",
        utc_offset=datetime.timedelta(0),
        segments_folder=recording.folder,
        temp_dir=str(tmp_path / "temp"),
        on_progress=found.append,
    )
    assert result is not None
    assert _probe(result.file_path)
    assert found == sorted(found)
    assert found[-1] >= 80


def test_cancelled_download_leaves_nothing_behind(
    recording: _Recording, get_db_session: Callable[[], Session], tmp_path: Path
) -> None:
    """Also when parts were made first."""
    recording.store(get_db_session)

    def cancel(_percent: float) -> None:
        raise DownloadCancelled

    begin = int(HOUR.timestamp())
    with pytest.raises(DownloadCancelled):
        prepare_continuous_download(
            get_db_session,
            CAMERA,
            begin,
            begin + 40,
            requested_format="mp4",
            utc_offset=datetime.timedelta(0),
            segments_folder=recording.folder,
            temp_dir=str(tmp_path / "temp"),
            on_progress=cancel,
        )
    assert not os.listdir(tmp_path / "temp")


@pytest.mark.parametrize("joined", [False, True])
def test_clip_with_both_streams(
    recording: _Recording,
    get_db_session: Callable[[], Session],
    tmp_path: Path,
    joined: bool,
) -> None:
    """A clip of an event that lasted while the stream was switched."""
    recording.store(get_db_session)
    if joined:
        _join_hours(recording, get_db_session)
    clip = _clip(recording, get_db_session, tmp_path, 40)
    try:
        size, duration, has_sound = _probe(clip)
        assert size == MAIN_SIZE
        assert duration == pytest.approx(35, abs=1)
        assert has_sound
        assert _colors(clip, 7, 20, 30) == ["red", "blue", "red"]
    finally:
        os.remove(clip)


def test_parts_without_any_sound(tmp_path: Path) -> None:
    """The largest picture decides, wherever it is, and no sound is made up."""
    paths = []
    for name, size in (("a", "64x48"), ("b", "175x99"), ("c", "64x48")):
        paths.append(str(tmp_path / f"{name}.mp4"))
        sp.run(
            [FFMPEG, "-v", "error", "-f", "lavfi", "-i", f"color=red:s={size}:r=10"]
            + ["-t", "1", "-c:v", "mjpeg", paths[-1]],
            check=True,
        )
    output = str(tmp_path / "output.mp4")
    assert join_in_one_size(paths, output)
    size, duration, has_sound = _probe(output)
    # H.264 needs even numbers
    assert size == (174, 98)
    assert duration == pytest.approx(3, abs=0.3)
    assert not has_sound


def test_split_by_format(empty: _Recording) -> None:
    """A new start of the recorder changes nothing, another format does."""
    paths = [
        *empty.add("main", 0, 2),
        *empty.add("main", 10, 1),
        *empty.add("main", 15, 1, codec="libx265"),
        *empty.add("sub", 20, 1),
        *empty.add("main", 25, 1),
    ]
    os.truncate(paths[1], 1000)
    files = [Fragment("", path, 5.0, HOUR) for path in paths]
    groups = split_by_format(files)
    assert [[paths.index(file.path) for file in group] for group in groups] == [
        [0, 2],
        [3],
        [4],
        [5],
    ]
    assert split_by_format([]) == []
    # Nobody knows the format of a file that is gone, so it is no reason to encode
    missing = Fragment("", "missing.mp4", 5.0, HOUR)
    assert split_by_format([files[0], missing, files[2]]) == [
        [files[0], missing, files[2]]
    ]


def test_split_into_runs(empty: _Recording) -> None:
    """The clock of the recorder tells when it was started, and when it paused."""
    first = empty.add("main", 0, 6)
    # One piece is missing in the first run, and three in the second
    paths = [
        *(first[0], first[2]),
        *empty.add("sub", 40, 1),
        *(first[1], first[5]),
    ]
    files = [Fragment("", path, 5.0, HOUR) for path in paths]
    assert [len(run) for run in split_into_runs(files)] == [2, 1, 1, 1]
    # Without any header there is no clock either
    missing = [Fragment("", f"missing{number}", 5.0, HOUR) for number in range(3)]
    assert split_into_runs(missing) == [missing]
    assert split_into_runs([]) == []


def test_long_pause_within_a_run(empty: _Recording, tmp_path: Path) -> None:
    """FFmpeg would take it out, and move all that follows."""
    paths = empty.add("main", 0, 6)
    output = str(tmp_path / "joined.mp4")
    pieces = [(path, 5.0) for path in (paths[0], paths[5])]
    assert join_pieces(pieces, output, temp_dir=str(tmp_path / "temp"))
    video = read_joined_video(output)
    assert video is not None
    assert video.frames == 10 * FPS
    assert video.seconds == pytest.approx(30, abs=0.2)
    assert video.shown_seconds == pytest.approx(30, abs=0.2)
    assert _probe(output)[1] == pytest.approx(30, abs=0.2)
    assert os.listdir(tmp_path / "temp") == []


def test_pieces_without_their_own_header(empty: _Recording, tmp_path: Path) -> None:
    """They need the header that is stored beside them."""
    piece = tmp_path / "1.m4s"
    output = str(tmp_path / "joined.mp4")
    header = str(empty.chunks / "init.mp4")
    (path,) = empty.add("main", 0, 1)
    with open(path, "rb") as whole:
        piece.write_bytes(whole.read()[os.path.getsize(header) :])
    pieces = [(str(piece), 5.0)]
    assert not join_pieces(pieces, output, temp_dir=str(tmp_path))
    assert join_pieces(pieces, output, temp_dir=str(tmp_path), init_path=header)
    assert _frames(output)[0] == 5 * FPS


def test_times_and_lengths_of_files(empty: _Recording, tmp_path: Path) -> None:
    """A piece has a clock, and a joined file has a length."""
    first, second = empty.add("main", 0, 2)
    clock = read_piece_clock(second)
    assert clock is not None
    assert clock.first == pytest.approx(5, abs=0.1)
    assert clock.last == pytest.approx(9.9, abs=0.1)
    assert clock.frames == 5 * FPS
    assert read_joined_video("missing.mp4") is None
    assert read_piece_clock("missing.mp4") is None

    joined = str(tmp_path / "it's joined.mp4")
    assert join_in_one_size([first], joined)
    assert read_piece_clock(joined) is None
    video = read_joined_video(joined)
    assert video is not None
    assert video.frames == 5 * FPS
    assert video.seconds == pytest.approx(video.shown_seconds) == 5

    lines = concat_list([(joined, 9.0), (first, 4.8), (second, None)]).splitlines()
    assert [line.split()[0] for line in lines] == [
        *("file", "file", "duration"),
        *("file", "duration"),
    ]
    assert lines[0].endswith("/it'\\''s joined.mp4'")
    assert [lines[2], lines[4]] == ["duration 4.800000", "duration 5.000000"]


def test_broken_part_leaves_nothing_behind(tmp_path: Path) -> None:
    """The caller learns that it did not work."""
    broken = tmp_path / "broken.mp4"
    broken.write_bytes(b"no video")
    output = tmp_path / "output.mp4"
    assert not join_in_one_size([str(broken)], str(output))
    assert not join_in_one_size([str(tmp_path / "missing.mp4")], str(output))
    assert not output.exists()


@pytest.mark.parametrize("rates", [(25, 10), (30, 7), (10, 10)])
@pytest.mark.parametrize("index", range(3))
def test_parts_with_different_frame_rates(
    tmp_path: Path, rates: tuple[int, int], index: int
) -> None:
    """HD often has more pictures per second than SD, and chips are picky about that."""
    encoder = h264_encoder(FFMPEG, index)
    if encoder is None:
        pytest.skip("This PC has no more encoders")
    parts = []
    for number, (rate, size) in enumerate(zip(rates, (MAIN_SIZE, SUB_SIZE))):
        parts.append(str(tmp_path / f"{number}.mp4"))
        sp.run(
            [FFMPEG, "-v", "error", "-f", "lavfi", "-i"]
            + [f"testsrc2=s={size[0]}x{size[1]}:r={rate}:d=3", "-c:v", "mpeg4"]
            + [parts[-1]],
            check=True,
        )
    output = str(tmp_path / "joined.mp4")
    with patch(
        "tns.domains.camera.joining.encode",
        side_effect=lambda _ffmpeg, run: run(encoder),
    ):
        assert join_in_one_size(parts, output)
    shown = sorted(
        float(line.strip(","))
        for line in sp.run(
            [FFPROBE, "-v", "error", "-select_streams", "v:0"]
            + ["-show_entries", "frame=pts_time", "-of", "csv=p=0", output],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split()
    )
    expected = [
        part * 3 + picture / rate
        for part, rate in enumerate(rates)
        for picture in range(3 * rate)
    ]
    assert shown == pytest.approx(expected, abs=0.02)
