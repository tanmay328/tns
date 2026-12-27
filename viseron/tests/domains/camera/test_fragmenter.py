"""Tests for fragmenter."""

from __future__ import annotations

import datetime
import errno
import os
import shutil
import subprocess as sp
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import ANY, MagicMock, Mock, call, patch

import pytest
from apscheduler.jobstores.base import JobLookupError

from tns.components.storage.const import (
    EVENT_CHECK_TIER,
    TIER_CATEGORY_RECORDER,
    TIER_SUBCATEGORY_SEGMENTS,
    CleanupJobNames,
)
from tns.domains.camera import fragmenter
from tns.domains.camera.const import MP4BOX_PATH
from tns.domains.camera.fragmenter import (
    Fragment,
    Fragmenter,
    FragmenterThreadPoolWorker,
    _get_file_path,
    generate_playlist,
    get_available_timespans,
    get_skipped_segment_count,
)
from tns.domains.camera.fragmenter_process import (
    FragmenterWork,
    _extract_extinf_number,
    _extract_program_date_time,
    fragmenter_logger_names,
    set_aside_leftovers,
)
from tns.domains.camera.mp4_fmp4 import PieceClock
from tns.helpers import utcnow
from tns.helpers.platform import is_windows

PLAYLIST_CONTENT = """#EXTM3U
#EXT-X-VERSION:7
#EXT-X-TARGETDURATION:6
#EXT-X-MEDIA-SEQUENCE:0
#EXT-X-PLAYLIST-TYPE:EVENT
#EXT-X-MAP:URI="init.mp4"
#EXTINF:6.001628,
#EXT-X-PROGRAM-DATE-TIME:2024-08-08T09:59:00.229+0000
1723111140.m4s
#EXTINF:4.010498,
#EXT-X-PROGRAM-DATE-TIME:2024-08-08T09:59:06.231+0000
1723111146.m4s
#EXTINF:5.957438,
#EXT-X-PROGRAM-DATE-TIME:2024-08-08T09:59:10.241+0000
1723111150.m4s
#EXTINF:5.021240,
#EXT-X-PROGRAM-DATE-TIME:2024-08-08T09:59:16.199+0000
1723111156.m4s
#EXTINF:4.983073,
#EXT-X-PROGRAM-DATE-TIME:2024-08-08T09:59:21.220+0000
1723111161.m4s
#EXTINF:4.986003,
#EXT-X-PROGRAM-DATE-TIME:2024-08-08T09:59:26.203+0000
1723111166.m4s
#EXTINF:4.987305,
#EXT-X-PROGRAM-DATE-TIME:2024-08-08T09:59:31.189+0000
1723111171.m4s"""


def test_generate_playlist() -> None:
    """Test generate_playlist."""
    now = utcnow()
    fragments = [
        Fragment("test1.mp4", "/test/test1.mp4", 5.1, now),
        Fragment("test2.mp4", "/test/test2.mp4", 4.123, now),
    ]
    program_date_time = now.isoformat(timespec="milliseconds")

    playlist = generate_playlist(fragments, "/test/init.mp4", end=True)
    assert (
        playlist
        == f"""#EXTM3U
#EXT-X-VERSION:6
#EXT-X-MEDIA-SEQUENCE:0
#EXT-X-TARGETDURATION:6
#EXT-X-INDEPENDENT-SEGMENTS
#EXT-X-MAP:URI="/test/init.mp4"
#EXT-X-PROGRAM-DATE-TIME:{program_date_time}
#EXTINF:5.1,
/test/test1.mp4
#EXT-X-PROGRAM-DATE-TIME:{program_date_time}
#EXTINF:4.123,
/test/test2.mp4
#EXT-X-ENDLIST"""
    )


def test_get_file_path_normalizes_windows_backslash_for_ffmpeg_stdin() -> None:
    """FFmpeg HLS-from-stdin needs forward slashes when paths contain spaces."""
    win_path = r"C:\Users\ACER\Desktop\tns recordings\segments\cam\.chunks\a.mp4"
    assert _get_file_path(win_path, file_directive=True) == (
        "file:C:/Users/ACER/Desktop/tns recordings/segments/cam/.chunks/a.mp4"
    )
    assert _get_file_path(win_path, file_directive=False) == win_path


def test_generate_playlist_file_directive_uses_forward_slashes() -> None:
    """Event-clip concat playlists must not emit backslash file: URIs."""
    now = utcnow()
    win_seg = r"C:\Users\ACER\Desktop\tns recordings\seg\a.mp4"
    win_init = r"C:\Users\ACER\Desktop\tns recordings\seg\init.mp4"
    playlist = generate_playlist(
        [Fragment("a.mp4", win_seg, 5.0, now)],
        win_init,
        end=True,
        file_directive=True,
    )
    assert "\\" not in playlist
    assert 'URI="file:C:/Users/ACER/Desktop/tns recordings/seg/init.mp4"' in playlist
    assert "file:C:/Users/ACER/Desktop/tns recordings/seg/a.mp4" in playlist


PLAYLIST_BASE_TIME = datetime.datetime(2024, 1, 1)


def _playlist_segment(index: int, program_date_time: str) -> list[str]:
    return [
        f"#EXT-X-PROGRAM-DATE-TIME:2024-01-01T{program_date_time}+00:00",
        "#EXTINF:5.0,",
        f"/test/{index}.m4s",
    ]


@pytest.mark.parametrize(
    ("offsets", "can_skip_until", "max_skipped_segments", "end", "expected"),
    [
        pytest.param(
            [0, 5, 10],
            10,
            0,
            False,
            [
                "#EXTM3U",
                "#EXT-X-VERSION:6",
                "#EXT-X-MEDIA-SEQUENCE:0",
                "#EXT-X-TARGETDURATION:5",
                "#EXT-X-SERVER-CONTROL:CAN-SKIP-UNTIL=10",
                "#EXT-X-INDEPENDENT-SEGMENTS",
                '#EXT-X-MAP:URI="/test/init.mp4"',
                *_playlist_segment(1, "00:00:00.000"),
                *_playlist_segment(2, "00:00:05.000"),
                *_playlist_segment(3, "00:00:10.000"),
            ],
            id="server_control_without_skip",
        ),
        pytest.param(
            [0, 5, 10],
            10,
            3,
            False,
            [
                "#EXTM3U",
                "#EXT-X-VERSION:9",
                "#EXT-X-MEDIA-SEQUENCE:0",
                "#EXT-X-TARGETDURATION:5",
                "#EXT-X-SERVER-CONTROL:CAN-SKIP-UNTIL=10",
                "#EXT-X-INDEPENDENT-SEGMENTS",
                "#EXT-X-SKIP:SKIPPED-SEGMENTS=1",
                '#EXT-X-MAP:URI="/test/init.mp4"',
                *_playlist_segment(2, "00:00:05.000"),
                *_playlist_segment(3, "00:00:10.000"),
            ],
            id="delta_update",
        ),
        pytest.param(
            [0, 20, 25],
            10,
            3,
            False,
            [
                "#EXTM3U",
                "#EXT-X-VERSION:9",
                "#EXT-X-MEDIA-SEQUENCE:0",
                "#EXT-X-TARGETDURATION:5",
                "#EXT-X-SERVER-CONTROL:CAN-SKIP-UNTIL=10",
                "#EXT-X-INDEPENDENT-SEGMENTS",
                "#EXT-X-SKIP:SKIPPED-SEGMENTS=1",
                '#EXT-X-MAP:URI="/test/init.mp4"',
                "#EXT-X-DISCONTINUITY",
                *_playlist_segment(2, "00:00:20.000"),
                *_playlist_segment(3, "00:00:25.000"),
            ],
            id="delta_update_keeps_discontinuity_after_skipped_segment",
        ),
        pytest.param(
            [0, 20, 25, 30],
            10,
            3,
            False,
            [
                "#EXTM3U",
                "#EXT-X-VERSION:9",
                "#EXT-X-MEDIA-SEQUENCE:0",
                "#EXT-X-TARGETDURATION:5",
                "#EXT-X-SERVER-CONTROL:CAN-SKIP-UNTIL=10",
                "#EXT-X-INDEPENDENT-SEGMENTS",
                "#EXT-X-SKIP:SKIPPED-SEGMENTS=2",
                '#EXT-X-MAP:URI="/test/init.mp4"',
                *_playlist_segment(3, "00:00:25.000"),
                *_playlist_segment(4, "00:00:30.000"),
            ],
            # Skipped segments remain part of the playlist, so the discontinuity
            # sequence is not advanced and the client restores the skipped
            # discontinuity from its previous playlist
            id="delta_update_skips_discontinuity_in_skipped_segments",
        ),
        pytest.param(
            [0, 5, 10, 15],
            5,
            1,
            False,
            [
                "#EXTM3U",
                "#EXT-X-VERSION:9",
                "#EXT-X-MEDIA-SEQUENCE:0",
                "#EXT-X-TARGETDURATION:5",
                "#EXT-X-SERVER-CONTROL:CAN-SKIP-UNTIL=5",
                "#EXT-X-INDEPENDENT-SEGMENTS",
                "#EXT-X-SKIP:SKIPPED-SEGMENTS=1",
                '#EXT-X-MAP:URI="/test/init.mp4"',
                *_playlist_segment(2, "00:00:05.000"),
                *_playlist_segment(3, "00:00:10.000"),
                *_playlist_segment(4, "00:00:15.000"),
            ],
            id="delta_update_limited_by_max_skipped_segments",
        ),
        pytest.param(
            [0, 5, 10],
            30,
            3,
            False,
            [
                "#EXTM3U",
                "#EXT-X-VERSION:6",
                "#EXT-X-MEDIA-SEQUENCE:0",
                "#EXT-X-TARGETDURATION:5",
                "#EXT-X-SERVER-CONTROL:CAN-SKIP-UNTIL=30",
                "#EXT-X-INDEPENDENT-SEGMENTS",
                '#EXT-X-MAP:URI="/test/init.mp4"',
                *_playlist_segment(1, "00:00:00.000"),
                *_playlist_segment(2, "00:00:05.000"),
                *_playlist_segment(3, "00:00:10.000"),
            ],
            id="playlist_shorter_than_skip_boundary",
        ),
        pytest.param(
            [0, 5, 10],
            10,
            3,
            True,
            [
                "#EXTM3U",
                "#EXT-X-VERSION:6",
                "#EXT-X-MEDIA-SEQUENCE:0",
                "#EXT-X-TARGETDURATION:5",
                "#EXT-X-INDEPENDENT-SEGMENTS",
                '#EXT-X-MAP:URI="/test/init.mp4"',
                *_playlist_segment(1, "00:00:00.000"),
                *_playlist_segment(2, "00:00:05.000"),
                *_playlist_segment(3, "00:00:10.000"),
                "#EXT-X-ENDLIST",
            ],
            id="ended_playlist_ignores_delta_updates",
        ),
    ],
)
def test_generate_playlist_delta_update(
    offsets: list[int],
    can_skip_until: float,
    max_skipped_segments: int,
    end: bool,
    expected: list[str],
) -> None:
    """Test generate_playlist with Playlist Delta Updates."""
    fragments = [
        Fragment(
            f"{index}.m4s",
            f"/test/{index}.m4s",
            5.0,
            PLAYLIST_BASE_TIME + datetime.timedelta(seconds=offset),
        )
        for index, offset in enumerate(offsets, start=1)
    ]

    playlist = generate_playlist(
        fragments,
        "/test/init.mp4",
        end=end,
        can_skip_until=can_skip_until,
        max_skipped_segments=max_skipped_segments,
    )

    assert playlist == "\n".join(expected)


@pytest.mark.parametrize(
    ("media_sequence", "discontinuity_sequence", "expected"),
    [
        pytest.param(0, 0, ["#EXT-X-MEDIA-SEQUENCE:0"], id="first_playlist"),
        pytest.param(
            3, 0, ["#EXT-X-MEDIA-SEQUENCE:3"], id="no_discontinuities_removed"
        ),
        pytest.param(
            3,
            1,
            ["#EXT-X-MEDIA-SEQUENCE:3", "#EXT-X-DISCONTINUITY-SEQUENCE:1"],
            id="discontinuities_removed",
        ),
    ],
)
def test_generate_playlist_sequence_numbers(
    media_sequence: int, discontinuity_sequence: int, expected: list[str]
) -> None:
    """Test that the media and discontinuity sequences are written independently."""
    fragments = [Fragment("1.m4s", "/test/1.m4s", 5.0, PLAYLIST_BASE_TIME)]

    playlist = generate_playlist(
        fragments,
        "/test/init.mp4",
        media_sequence=media_sequence,
        discontinuity_sequence=discontinuity_sequence,
    )

    assert [line for line in playlist.splitlines() if "-SEQUENCE:" in line] == expected


@pytest.mark.parametrize(
    ("durations", "skip_boundary", "expected"),
    [
        pytest.param([5.0] * 15, 30, 9, id="skips_segments_outside_boundary"),
        pytest.param([5.0] * 6, 30, 0, id="playlist_equal_to_boundary"),
        pytest.param([5.0] * 3, 30, 0, id="playlist_shorter_than_boundary"),
        pytest.param([], 30, 0, id="empty_playlist"),
        pytest.param(
            [10.0, 10.0, 4.0, 6.0, 5.0, 5.0, 5.0, 5.0], 30, 2, id="uneven_durations"
        ),
    ],
)
def test_get_skipped_segment_count(
    durations: list[float], skip_boundary: float, expected: int
) -> None:
    """Test that the fragments at the end of the playlist cover the skip boundary."""
    fragments = [
        Fragment(f"{index}.m4s", f"/test/{index}.m4s", duration, PLAYLIST_BASE_TIME)
        for index, duration in enumerate(durations)
    ]

    assert get_skipped_segment_count(fragments, skip_boundary) == expected


@pytest.mark.parametrize(
    ("segment_starts", "expected"),
    [
        pytest.param([], [], id="no_segments"),
        pytest.param(
            [0, 5, 10],
            [{"start": 0, "end": 15, "duration": 15}],
            id="contiguous",
        ),
        pytest.param(
            [0, 5, 15],
            [{"start": 0, "end": 20, "duration": 20}],
            id="gap_within_one_segment_duration",
        ),
        pytest.param(
            [0, 5, 10, 1000, 1005],
            [
                {"start": 0, "end": 15, "duration": 15},
                {"start": 1000, "end": 1010, "duration": 10},
            ],
            id="gap",
        ),
        pytest.param(
            [0, 5, 1000],
            [
                {"start": 0, "end": 10, "duration": 10},
                {"start": 1000, "end": 1005, "duration": 5},
            ],
            id="single_segment_after_gap",
        ),
    ],
)
def test_get_available_timespans(
    segment_starts: list[int], expected: list[dict[str, int]]
) -> None:
    """Test that segments are merged into timespans that split on gaps."""
    segments = [
        MagicMock(
            orig_ctime=datetime.datetime.fromtimestamp(start, tz=datetime.timezone.utc),
            duration=5,
        )
        for start in segment_starts
    ]
    with patch(
        "tns.domains.camera.fragmenter.get_time_period_fragments",
        return_value=segments,
    ):
        assert get_available_timespans(MagicMock(), ["test"], 0) == expected


def _fragmenter_work(temp_segments_folder: str, segments_folder: str) -> FragmenterWork:
    return FragmenterWork(
        "test_camera",
        temp_segments_folder,
        segments_folder,
        None,
        None,
        threading.Event(),
    )


def test_fragmenter_work_supports_threading_event_and_none() -> None:
    """FragmenterWork runs in-process without multiprocessing Event objects."""
    work_with_event = _fragmenter_work("/tmp/temp_segments", "/tmp/segments")
    assert isinstance(work_with_event._worker_event, threading.Event)
    assert work_with_event.temp_segments_folder == "/tmp/temp_segments"
    assert work_with_event.segments_folder == "/tmp/segments"

    work_without_event = FragmenterWork(
        "test_camera",
        "/tmp/temp_segments",
        "/tmp/segments",
        None,
        None,
    )
    collected: list[dict] = []

    class _Collector:
        def put(self, item: dict) -> None:
            collected.append(item)

    work_without_event.output_queue = _Collector()
    now = utcnow()
    work_without_event._send_files_metadata("/segments/1.mp4", now, 5.0)
    assert collected == [
        {"path": "/segments/1.mp4", "orig_ctime": now, "duration": 5.0}
    ]


def test_fragmenter_logger_names_match_the_fragmenter_module() -> None:
    """Log levels configured for the fragmenter module must reach the child."""
    for logger_name in fragmenter_logger_names("test_camera"):
        assert logger_name.startswith(f"{fragmenter.__name__}.")


class TestFragmenterWork:
    """Tests for FragmenterWork."""

    def setup_method(self) -> None:
        """Set up test method."""
        self.temp_segments_folder = tempfile.mkdtemp()
        self.segments_folder = tempfile.mkdtemp()
        self.work = _fragmenter_work(self.temp_segments_folder, self.segments_folder)
        self.work.initialize()

    def teardown_method(self) -> None:
        """Tear down test method."""
        self.work._log_pipe.close()
        shutil.rmtree(self.temp_segments_folder)
        shutil.rmtree(self.segments_folder)

    @patch("tns.domains.camera.fragmenter_process.sp.run")
    def test_mp4box_command(self, mock_sp_run: Mock) -> None:
        """Test mp4box command generation."""
        mock_sp_run.return_value = MagicMock()
        self.work._mp4box_command("test.mp4")
        mock_sp_run.assert_called_once_with(
            [
                MP4BOX_PATH,
                "-logs",
                "dash@error:ncl",
                "-noprog",
                "-dash",
                "10000",
                "-rap",
                "-frag-rap",
                "-segment-name",
                "clip_",
                "-out",
                os.path.join(self.temp_segments_folder, "test", "master.m3u8"),
                os.path.join(self.temp_segments_folder, "test.mp4"),
            ],
            stdout=self.work._log_pipe,
            stderr=self.work._log_pipe,
            check=True,
        )

    def test_move_to_segments_folder_mp4box(self) -> None:
        """MP4Box path writes standalone init+segment .mp4 and copies init.mp4."""
        outdir = os.path.join(self.temp_segments_folder, "test")
        os.makedirs(outdir, exist_ok=True)
        init_src = os.path.join(outdir, "clip_init.mp4")
        seg_src = os.path.join(outdir, "clip_1.m4s")
        with open(init_src, "wb") as handle:
            handle.write(b"INIT_MP4BOX_")
        with open(seg_src, "wb") as handle:
            handle.write(b"SEG_MP4BOX_DATA")

        self.work._move_to_segments_folder_mp4box("test.mp4", utcnow())

        chunks_dir = os.path.join(self.segments_folder, ".chunks")
        dst_mp4 = os.path.join(chunks_dir, "test.mp4")
        dst_init = os.path.join(chunks_dir, "init.mp4")
        assert os.path.isfile(dst_mp4)
        assert os.path.isfile(dst_init)
        assert not os.path.exists(seg_src)
        assert not any(
            name.endswith(".m4s") or name.endswith(".tmp")
            for name in os.listdir(chunks_dir)
        )
        with open(dst_mp4, "rb") as handle:
            assert handle.read() == b"INIT_MP4BOX_SEG_MP4BOX_DATA"
        with open(dst_init, "rb") as handle:
            assert handle.read() == b"INIT_MP4BOX_"

    def test_move_to_segments_folder_writes_standalone_mp4(self) -> None:
        """Encoder path writes <stem>.mp4 = init + segment bytes, never .m4s."""
        init_src = os.path.join(self.temp_segments_folder, "init.mp4")
        seg_src = os.path.join(self.temp_segments_folder, "1723111156.m4s")
        with open(init_src, "wb") as handle:
            handle.write(b"FTYP_MOOV_")
        with open(seg_src, "wb") as handle:
            handle.write(b"MOOF_MDAT_BODY")

        self.work._move_to_segments_folder("1723111156.m4s", utcnow())

        chunks_dir = os.path.join(self.segments_folder, ".chunks")
        dst_mp4 = os.path.join(chunks_dir, "1723111156.mp4")
        dst_init = os.path.join(chunks_dir, "init.mp4")
        assert os.path.isfile(dst_mp4)
        assert os.path.isfile(dst_init)
        assert not os.path.exists(seg_src)
        assert os.path.isfile(init_src)
        assert os.listdir(self.segments_folder) == [".chunks"]
        assert sorted(os.listdir(chunks_dir)) == [
            "1723111156.mp4",
            "init.mp4",
        ]
        with open(dst_mp4, "rb") as handle:
            assert handle.read() == b"FTYP_MOOV_MOOF_MDAT_BODY"
        with open(dst_init, "rb") as handle:
            assert handle.read() == b"FTYP_MOOV_"

    def test_handle_m4s_sends_mp4_metadata_and_writes_standalone_mp4(self) -> None:
        """_handle_m4s sends .mp4 path to metadata queue and stores playable .mp4."""
        self.work.output_queue = MagicMock()
        self.work._worker_event = MagicMock()
        init_src = os.path.join(self.temp_segments_folder, "init.mp4")
        seg_src = os.path.join(self.temp_segments_folder, "1723111156.m4s")
        playlist_path = os.path.join(self.temp_segments_folder, "index.m3u8")
        with open(init_src, "wb") as handle:
            handle.write(b"INIT_HEADER_")
        with open(seg_src, "wb") as handle:
            handle.write(b"SEGMENT_DATA")
        with open(playlist_path, "w", encoding="utf-8") as handle:
            handle.write(PLAYLIST_CONTENT)

        self.work._handle_m4s("1723111156.m4s")

        expected_mp4 = os.path.join(self.segments_folder, ".chunks", "1723111156.mp4")
        started_at = datetime.datetime(
            2024, 8, 8, 9, 59, 16, 199000, tzinfo=datetime.timezone.utc
        )
        assert [call.args[0] for call in self.work.output_queue.put.mock_calls] == [
            {"path": expected_mp4, "orig_ctime": started_at, "duration": 5.02124},
            # The frames of this fake piece can not be counted
            {
                "saved_piece": {
                    "orig_ctime": started_at,
                    "duration": 5.02124,
                    "frames": None,
                    "sub_stream": False,
                }
            },
        ]
        assert os.path.isfile(expected_mp4)
        assert not os.path.exists(seg_src)
        with open(expected_mp4, "rb") as handle:
            assert handle.read() == b"INIT_HEADER_SEGMENT_DATA"

    def test_sub_stream_piece_uses_its_own_header_and_playlist(self) -> None:
        """Pieces of both streams can wait at the same time after a switch."""
        self.work.output_queue = MagicMock()
        self.work._worker_event = MagicMock()
        for name, content in (
            ("init.mp4", "MAIN_"),
            ("init_sd.mp4", "SUB_"),
            ("1723111156.m4s", "1"),
            ("1723111161_sd.m4s", "2"),
            ("index.m3u8", PLAYLIST_CONTENT),
            (
                "index_sd.m3u8",
                PLAYLIST_CONTENT.replace("1723111156.m4s", "1723111161_sd.m4s"),
            ),
        ):
            path = os.path.join(self.temp_segments_folder, name)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(content)

        for name in ("1723111161_sd.m4s", "1723111156.m4s"):
            self.work._handle_m4s(name)

        items = [call.args[0] for call in self.work.output_queue.put.mock_calls]
        pieces = [item["saved_piece"] for item in items if "saved_piece" in item]
        assert [piece["sub_stream"] for piece in pieces] == [True, False]
        assert [piece["duration"] for piece in pieces] == [5.02124, 5.02124]
        chunks = os.path.join(self.segments_folder, ".chunks")
        for name, content in (
            ("1723111161_sd.mp4", "SUB_2"),
            ("1723111156.mp4", "MAIN_1"),
        ):
            with open(os.path.join(chunks, name), encoding="utf-8") as handle:
                assert handle.read() == content

    def _save_pieces(
        self,
        first_noted: float,
        finished: list[float],
        *,
        ended: bool = False,
        length: float = 5,
    ) -> list[float]:
        """Save pieces and return the start times that are reported.

        ``finished`` tells when each piece was closed, in seconds from now.
        """
        now = time.time()
        self.work.output_queue = MagicMock()
        self.work._worker_event = MagicMock()
        folder = self.temp_segments_folder
        playlist = "#EXTM3U\n"
        names = [f"{int(now) + index}.m4s" for index in range(len(finished))]
        for index, name in enumerate(names):
            noted = datetime.datetime.fromtimestamp(
                now + first_noted + length * index, tz=datetime.timezone.utc
            )
            playlist += (
                f"#EXTINF:{length:.6f},\n"
                f"#EXT-X-PROGRAM-DATE-TIME:{noted.isoformat(timespec='milliseconds')}\n"
                f"{name}\n"
            )
        if ended:
            playlist += "#EXT-X-ENDLIST\n"
        with open(os.path.join(folder, "index.m3u8"), "w", encoding="utf-8") as handle:
            handle.write(playlist)
        with open(os.path.join(folder, "init.mp4"), "w", encoding="utf-8") as handle:
            handle.write("INIT")
        for name, closed_at in zip(names, finished, strict=True):
            path = os.path.join(folder, name)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("SEGMENT")
            os.utime(path, (now + closed_at, now + closed_at))
            self.work._handle_m4s(name)
        return [
            pytest.approx(item["saved_piece"]["orig_ctime"].timestamp() - now, abs=0.01)
            for call in self.work.output_queue.put.mock_calls
            if "saved_piece" in (item := call.args[0])
        ]

    @pytest.mark.parametrize("error", [2.0, -3.0, 45.0])
    def test_start_time_is_that_of_the_first_frame(self, error: float) -> None:
        """The first frame can be newer or older than the file it is saved in."""
        self.work._copies_video = lambda: True
        # Pieces that are closed a moment late do not make the times uneven
        starts = self._save_pieces(-14.0 - error, [-9.0, -4.0 + 0.4, 1.0 - 0.2])
        assert starts == [-14.0, -9.0, -4.0]
        # A recorder that was started again is off by something else
        assert self._save_pieces(-9.0, [-1.0]) == [-6.0]

    @pytest.mark.parametrize(
        ("shown", "used"),
        [
            ([0.2] + [0.1] * 6, [0.2] * 7),
            ([1.9] + [0.1] * 6, [1.9] * 4 + [0.1] * 3),
            # The order of the pieces does not change
            ([8.0] + [0.1] * 6, [8.0] * 4 + [5.0, 2.0, 0.1]),
            # Nobody knows when the first one was finished
            ([None] + [3.1] * 6, [0.0] * 4 + [3.1] * 3),
        ],
    )
    def test_start_time_is_corrected_when_later_pieces_agree(
        self, shown: list[float | None], used: list[float]
    ) -> None:
        """Over a slow network, a piece waits for the sound before it is finished."""
        self.work._copies_video = lambda: True
        noted = [-55.0 + 6 * index for index in range(7)]
        finished = [
            -500.0 if error is None else at + 6 + error
            for at, error in zip(noted, shown, strict=True)
        ]
        starts = self._save_pieces(noted[0], finished, length=6)
        assert starts == [at + error for at, error in zip(noted, used, strict=True)]

    @pytest.mark.parametrize(
        ("epoch", "used"),
        [
            # The first picture came 2.5 s before FFmpeg opened its file
            (-100.0, [-12.5, -7.5, -2.5]),
            # Left behind by another start of TNS, which counted from another moment
            (-4000.0, [-10.0, -5.0, 0.0]),
            (None, [-10.0, -5.0, 0.0]),
        ],
    )
    def test_converted_recording_knows_when_it_began(
        self, epoch: float | None, used: list[float]
    ) -> None:
        """An encoder holds frames back, so the end of a piece does not tell it."""
        now = time.time()
        self.work._recording_epoch = lambda: None if epoch is None else now + epoch
        clock = PieceClock(87.5, 92.4, 50)
        with patch.object(self.work, "_read_clock", return_value=clock):
            assert self._save_pieces(-10.0, [-1.0, -0.5, 0.0]) == used

    def test_camera_with_a_wrong_clock_is_reported_once(self) -> None:
        """Its recorder is started again with arrival times."""
        self.work._copies_video = lambda: True
        self.work._camera_times = lambda: True
        self.work._save_pieces = None
        clock = MagicMock(is_unusable=True)
        clock.start_of.side_effect = lambda noted, *_args, **_kwargs: noted
        with patch(
            "tns.domains.camera.fragmenter_process.MediaClock", return_value=clock
        ):
            self._save_pieces(-20.0, [-15.0, -10.0, -5.0])
        items = [call.args[0] for call in self.work.output_queue.put.mock_calls]
        assert items.count({"unusable_camera_times": True}) == 1

    def test_frames_that_arrive_in_a_burst_do_not_change_the_times(self) -> None:
        """Their clock runs ahead, but not for long."""
        self.work._copies_video = lambda: True
        finished = [-20.0, -19.8, -19.6, -19.4, -19.2]
        starts = self._save_pieces(-21.0, finished, length=1)
        assert starts == [-21.0, -20.0, -19.0, -18.0, -17.0]

    def test_start_time_stays_when_the_right_one_is_not_known(self) -> None:
        """Encoders hold frames back, and drives can have a clock of their own."""
        assert self._save_pieces(-8.0, [-1.0]) == [-8.0]
        self.work._copies_video = lambda: True
        for finished in (-90.0, 60.0):
            assert self._save_pieces(-9.0, [finished]) == [-9.0]
        # The recorder stopped some time after the last frame
        assert self._save_pieces(-12.0, [-1.0], ended=True) == [-12.0]
        # What follows comes from another recorder, even if it seems to join up
        assert self._save_pieces(-7.0, [-1.0]) == [-6.0]

    @pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is required")
    def test_lost_frames_do_not_shorten_the_last_piece(self) -> None:
        """FFmpeg measures all pieces but the last, where it adds up the frames."""
        folder = Path(self.temp_segments_folder)
        sp.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=r=10:d=5:s=320x180"]
            + ["-c:v", "libx264", "-preset", "ultrafast", "-g", "20", "-f", "hls"]
            + ["-hls_time", "4", "-hls_segment_type", "fmp4", "-hls_list_size", "0"]
            + ["-hls_flags", "program_date_time", "-hls_fmp4_init_filename"]
            + [str(folder / "init.mp4") if is_windows() else "init.mp4"]
            + ["-hls_segment_filename", str(folder / "%d.m4s")]
            + [str(folder / "index.m3u8")],
            check=True,
        )
        playlist = (folder / "index.m3u8").read_text()
        assert playlist.count("#EXTINF:1.000000") == 1
        # What FFmpeg notes when only 4 of the 10 frames have arrived
        playlist = playlist.replace("#EXTINF:1.000000", "#EXTINF:0.400000")
        (folder / "index.m3u8").write_text(playlist)
        self.work.output_queue = MagicMock()
        for name in ("0.m4s", "1.m4s"):
            self.work._handle_m4s(name)
        pieces = [
            item["saved_piece"]
            for call in self.work.output_queue.put.mock_calls
            if "saved_piece" in (item := call.args[0])
        ]
        assert [piece["frames"] for piece in pieces] == [40, 10]
        durations = [piece["duration"] for piece in pieces]
        assert durations == pytest.approx([4, 0.94])

    @pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is required")
    @pytest.mark.parametrize("pieces", [1, 3])
    def test_gap_before_the_last_piece_does_not_make_it_longer(
        self, pieces: int
    ) -> None:
        """FFmpeg puts the first frame after a gap right behind the one before it."""
        folder = Path(self.temp_segments_folder)
        # Another recorder ran before, and its clock has nothing to do with this one
        ended = datetime.datetime(2026, 6, 1, tzinfo=datetime.timezone.utc)
        self.work._noted_end = ended
        self.work._clock_start = ended - datetime.timedelta(hours=1)
        source = folder / "source.mkv"
        sp.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=r=10:d=2:s=320x180"]
            + ["-c:v", "libx264", "-preset", "ultrafast", str(source)],
            check=True,
        )
        # Three seconds are missing at the end of each piece but the last
        (folder / "source.txt").write_text(
            "file 'source.mkv'\nduration 5\n" * pieces, encoding="utf-8"
        )
        sp.run(
            ["ffmpeg", "-v", "error", "-f", "concat", "-safe", "0"]
            + ["-i", str(folder / "source.txt"), "-c", "copy", "-f", "hls"]
            + ["-hls_time", "2", "-hls_segment_type", "fmp4", "-hls_list_size", "0"]
            + ["-hls_flags", "program_date_time", "-hls_fmp4_init_filename"]
            + [str(folder / "init.mp4") if is_windows() else "init.mp4"]
            + ["-hls_segment_filename", str(folder / "%d.m4s")]
            + [str(folder / "index.m3u8")],
            check=True,
        )
        self.work.output_queue = MagicMock()
        for index in range(pieces):
            self.work._handle_m4s(f"{index}.m4s")
        durations = [
            item["saved_piece"]["duration"]
            for call in self.work.output_queue.put.mock_calls
            if "saved_piece" in (item := call.args[0])
        ]
        assert durations == pytest.approx([5.0] * (pieces - 1) + [2.0], abs=0.02)

    @pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is required")
    def test_piece_of_the_last_recorder_keeps_its_header(self) -> None:
        """The next recorder empties the header before all pieces are saved."""
        folder = Path(self.temp_segments_folder)
        sp.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=r=10:d=4:s=320x180"]
            + ["-c:v", "libx264", "-preset", "ultrafast", "-g", "20", "-f", "hls"]
            + ["-hls_time", "2", "-hls_segment_type", "fmp4", "-hls_list_size", "0"]
            + ["-hls_flags", "program_date_time", "-hls_fmp4_init_filename"]
            + [str(folder / "init.mp4") if is_windows() else "init.mp4"]
            + ["-hls_segment_filename", str(folder / "%d.m4s")]
            + [str(folder / "index.m3u8")],
            check=True,
        )
        self.work.output_queue = MagicMock()
        self.work._handle_m4s("0.m4s")
        header = (folder / "init.mp4").read_bytes()
        (folder / "init.mp4").write_bytes(b"")
        later = time.time() + 1
        os.utime(folder / "init.mp4", (later, later))
        self.work._handle_m4s("1.m4s")

        chunks = Path(self.segments_folder) / ".chunks"
        assert (chunks / "init.mp4").read_bytes() == header
        for name in ("0.mp4", "1.mp4"):
            assert (chunks / name).read_bytes().startswith(header)
        frames = [
            item["saved_piece"]["frames"]
            for call in self.work.output_queue.put.mock_calls
            if "saved_piece" in (item := call.args[0])
        ]
        assert frames == [20, 20]

    @pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is required")
    def test_video_from_before_a_crash_is_saved(self) -> None:
        """A new recorder replaces the playlist, so nobody would look at it again."""
        folder = Path(self.temp_segments_folder)
        sp.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i"]
            + ["testsrc=r=10:d=12:s=320x180"]
            + ["-c:v", "libx264", "-preset", "ultrafast", "-g", "20", "-f", "hls"]
            + ["-hls_time", "2", "-hls_segment_type", "fmp4", "-hls_list_size", "0"]
            + ["-hls_flags", "program_date_time", "-hls_fmp4_init_filename"]
            + [str(folder / "init.mp4") if is_windows() else "init.mp4"]
            + ["-hls_segment_filename", str(folder / "%d.m4s")]
            + [str(folder / "index.m3u8")],
            check=True,
        )
        # An hour ago, three pieces were in the playlist, and 0 had been saved
        playlist = (folder / "index.m3u8").read_text().split("3.m4s", maxsplit=1)[0]
        (folder / "index.m3u8").write_text(playlist.rpartition("#EXTINF")[0])
        closed_at = time.time() - 3600
        os.utime(folder / "init.mp4", (closed_at - 1, closed_at - 1))
        for index in range(6):
            path = folder / f"{index}.m4s"
            os.utime(path, (closed_at + 2 * index, closed_at + 2 * index))
        chunks = Path(self.segments_folder) / ".chunks"
        (chunks / "0.mp4").write_text("SAVED")
        # The PC went off while 4 was written, and 5 comes from another recorder
        cut_off = (folder / "4.m4s").read_bytes()[:-500]
        (folder / "4.m4s").write_bytes(cut_off)
        os.utime(folder / "5.m4s", (closed_at - 600, closed_at - 600))
        (folder / "latest_snapshot.jpg").write_text("PICTURE")

        leftover = folder.parent / f"{folder.name}_leftover"
        assert set_aside_leftovers(str(folder), str(leftover))
        # The next recorder starts at once
        (folder / "index.m3u8").write_text("#EXTM3U\n")
        (folder / "init.mp4").write_text("NEW")
        self.work._copies_video = lambda: True
        self.work.output_queue = MagicMock()
        self.work._worker_event = MagicMock()
        self.work.work_input({"cmd": "leftovers", "folder": str(leftover)})

        assert not leftover.exists()
        assert sorted(os.listdir(folder)) == [
            "index.m3u8",
            "init.mp4",
            "latest_snapshot.jpg",
        ]
        assert (chunks / "0.mp4").read_text() == "SAVED"
        saved = {path.name for path in chunks.glob("[0-9]*.mp4")}
        assert saved == {"0.mp4", "1.mp4", "2.mp4", "3.mp4"}
        items = [call.args[0] for call in self.work.output_queue.put.mock_calls]
        # An old piece says nothing about how the camera does now
        assert not any("saved_piece" in item for item in items)
        times = {
            Path(item["path"]).name: item["orig_ctime"].timestamp() - closed_at
            for item in items
        }
        assert times == {
            "1.mp4": pytest.approx(0, abs=0.1),
            "2.mp4": pytest.approx(2, abs=0.1),
            "3.mp4": pytest.approx(4, abs=0.1),
        }
        assert set_aside_leftovers(str(folder), str(leftover)) is False

    @pytest.mark.parametrize(
        ("error", "reported"),
        [
            (OSError(errno.ENOSPC, "No space left on device"), "no_space_left"),
            (PermissionError(errno.EACCES, "Permission denied"), None),
        ],
    )
    def test_piece_that_could_not_be_saved_is_not_reported_as_saved(
        self, error: OSError, reported: str | None
    ) -> None:
        """A full or read-only drive must not look like a complete recording."""
        self.work.output_queue = MagicMock()
        self.work._worker_event = MagicMock()
        for name, content in (
            ("init.mp4", "INIT"),
            ("1723111156.m4s", "SEGMENT"),
            ("index.m3u8", PLAYLIST_CONTENT),
        ):
            path = os.path.join(self.temp_segments_folder, name)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(content)

        with patch(
            "tns.domains.camera.fragmenter_process._write_standalone_mp4",
            side_effect=error,
        ):
            self.work._handle_m4s("1723111156.m4s")

        items = [call.args[0] for call in self.work.output_queue.put.mock_calls]
        assert not any("saved_piece" in item for item in items)
        assert ({"error": reported} in items) is (reported is not None)


class TestFragmenter:
    """Tests for Fragmenter."""

    def setup_method(self) -> None:
        """Set up test method."""
        self.vis = MagicMock()
        self.camera = MagicMock()
        self.camera.identifier = "test_camera"
        self.camera.temp_segments_folder = tempfile.mkdtemp()
        self.camera.segments_folder = tempfile.mkdtemp()
        self.camera.timelapse_folder = None
        self.camera.temp_timelapse_folder = None
        self.fragmenter = Fragmenter(self.vis, self.camera)
        self.fragmenter.start()

    def teardown_method(self) -> None:
        """Tear down test method."""
        self.fragmenter.unload()
        shutil.rmtree(self.camera.temp_segments_folder)
        shutil.rmtree(self.camera.segments_folder)

    def test_drain_waits_for_worker(self) -> None:
        """Drain returns once the thread-pool worker completes."""
        assert self.fragmenter._fragment_worker is not None
        assert self.fragmenter._fragment_worker.drain(timeout=10)


@pytest.mark.parametrize(
    ("cmd", "expected_handled", "expected_result"),
    [
        pytest.param("fragment", 5, None, id="fragment_limits_batch"),
        pytest.param("drain", 7, {"drained": True}, id="drain_handles_all"),
        pytest.param("unknown", 0, None, id="unknown_cmd"),
    ],
)
def test_work_input(
    cmd: str, expected_handled: int, expected_result: dict | None
) -> None:
    """Drain fragments every pending segment and replies when done."""
    work = MagicMock()
    files = [f"{i}.m4s" for i in range(7)]

    with patch(
        "tns.domains.camera.fragmenter_process._get_mp4_files_to_fragment",
        return_value=files,
    ):
        result = FragmenterWork.work_input(work, {"cmd": cmd})

    assert result == expected_result
    assert work._handle_m4s.call_count == expected_handled


@pytest.mark.parametrize(("unchanged", "frames"), [(True, 125), (False, None)])
def test_saved_piece_is_judged(unchanged: bool, frames: int | None) -> None:
    """The frames of converted recordings say nothing, so they are not passed on."""
    piece = {"duration": 5.0, "frames": 125, "sub_stream": unchanged}
    worker = MagicMock()
    worker._camera.saves_video_unchanged = unchanged
    started_at = datetime.datetime(2024, 8, 8, 10, tzinfo=datetime.timezone.utc)
    with patch("tns.domains.camera.fragmenter.get_stream_health_monitor") as monitor:
        FragmenterThreadPoolWorker.work_output(
            worker,
            {"saved_piece": {"orig_ctime": started_at, **piece}},
        )
    monitor.return_value.record_piece.assert_called_once_with(
        worker._camera.identifier,
        started_at.timestamp(),
        5.0,
        frames,
        sub_stream=unchanged,
    )
    worker.on_metadata.assert_not_called()


def test_worker_does_not_stop_on_shutdown_signal() -> None:
    """Only the Fragmenter stops the worker, so it is never stopped concurrently."""
    vis = MagicMock()

    worker = FragmenterThreadPoolWorker(
        vis, MagicMock(), MagicMock(), "/tmp/temp", "/tmp/segments", MagicMock()
    )
    try:
        vis.register_signal_handler.assert_not_called()
    finally:
        worker.stop()


def test_worker_in_process_state_coalescing_and_output_relay() -> None:
    """Thread-pool worker uses threading primitives, coalesces ticks, and relays."""
    vis = MagicMock()
    storage = MagicMock()
    camera = MagicMock()
    camera.identifier = "test_camera"
    camera.timelapse_folder = "/timelapse/test_camera"
    camera.temp_timelapse_folder = "/tmp/timelapse/test_camera"
    on_metadata = MagicMock()

    worker = FragmenterThreadPoolWorker(
        vis, storage, camera, "/tmp/temp", "/segments", on_metadata
    )
    try:
        assert not hasattr(worker, "_mp_context")
        assert isinstance(worker._worker_event, threading.Event)
        assert worker._work.segments_folder == "/segments"
        assert worker._work._timelapse_folder == "/timelapse/test_camera"

        entered = threading.Event()
        release = threading.Event()
        seen_cmds: list[str] = []

        def _fake_work_input(item: dict) -> dict | None:
            seen_cmds.append(item["cmd"])
            if len(seen_cmds) == 1:
                entered.set()
                release.wait(timeout=5)
                worker._work.output_queue.put(
                    {
                        "path": "/segments/1.mp4",
                        "orig_ctime": utcnow(),
                        "duration": 5.0,
                    }
                )
            elif item["cmd"] == "drain":
                worker._work.output_queue.put({"error": "no_space_left"})
                return {"drained": True}
            return None

        with patch.object(worker._work, "work_input", side_effect=_fake_work_input):
            worker.input_queue.put({"cmd": "fragment"}, timeout=1)
            assert entered.wait(timeout=5)
            # Redundant fragment ticks while in-flight coalesce to a single pending item
            worker.input_queue.put({"cmd": "fragment"}, timeout=1)
            worker.input_queue.put({"cmd": "fragment"}, timeout=1)
            worker.input_queue.put({"cmd": "drain"}, timeout=1)
            release.set()
            assert worker.drain(timeout=5)
            # Wait briefly so any queued drain completes cleanly
            deadline = time.monotonic() + 2
            while worker._in_flight and time.monotonic() < deadline:
                time.sleep(0.01)

        assert seen_cmds[0] == "fragment"
        assert "drain" in seen_cmds
        assert len(seen_cmds) <= 3
        on_metadata.assert_called_once()
        vis.dispatch_event.assert_any_call(
            EVENT_CHECK_TIER.format(
                camera_identifier="test_camera",
                tier_id=0,
                category=TIER_CATEGORY_RECORDER,
                subcategory=TIER_SUBCATEGORY_SEGMENTS,
            ),
            ANY,
            store=False,
        )
        assert isinstance(
            vis.dispatch_event.call_args.args[1], fragmenter.EventEmptyData
        )
        storage.cleanup_manager.run_job.assert_any_call(
            CleanupJobNames.ORPHANED_FILES
        )
    finally:
        worker.stop()


class TestFragmenterLifecycle:
    """Tests for starting and stopping the Fragmenter thread-pool worker."""

    def setup_method(self) -> None:
        """Set up test method."""
        self.vis = MagicMock()
        self.camera = MagicMock()
        self.camera.identifier = "test_camera"
        self.camera.temp_segments_folder = tempfile.mkdtemp()
        self.camera.temp_timelapse_folder = None
        self.camera.stopped = threading.Event()
        self._worker_patcher = patch(
            "tns.domains.camera.fragmenter.FragmenterThreadPoolWorker"
        )
        self.mock_worker_cls = self._worker_patcher.start()
        self.mock_worker = self.mock_worker_cls.return_value
        self.mock_job = self.vis.background_scheduler.add_job.return_value
        # The monitor is shared by all cameras and schedules a job of its own
        self._monitor_patcher = patch(
            "tns.domains.camera.fragmenter.get_stream_health_monitor"
        )
        self.mock_monitor = self._monitor_patcher.start().return_value
        self.fragmenter = Fragmenter(self.vis, self.camera)

    def teardown_method(self) -> None:
        """Tear down test method."""
        self._worker_patcher.stop()
        self._monitor_patcher.stop()
        shutil.rmtree(self.camera.temp_segments_folder)

    def test_recording_is_only_watched_while_running(self) -> None:
        """A stopped camera must not be reported as losing video."""
        self.mock_monitor.start_camera.assert_not_called()
        self.fragmenter.start()
        self.fragmenter.start()
        self.mock_monitor.start_camera.assert_called_once_with("test_camera")
        self.fragmenter.stop()
        self.mock_monitor.stop_camera.assert_called_with("test_camera")

    def test_init_does_not_start_worker(self) -> None:
        """No child process is spawned until the camera is started."""
        self.mock_worker_cls.assert_not_called()
        self.vis.background_scheduler.add_job.assert_not_called()

    @pytest.mark.parametrize("left", [0, 1, 3])
    def test_start_saves_what_was_left_behind(self, left: int) -> None:
        """This comes first, before anything of the new recorder."""
        folder = Path(self.camera.temp_segments_folder)
        for index in range(left):
            (folder / f"{index}.m4s").write_text("PIECE")
        self.fragmenter.start()
        leftover = folder.parent / ".leftover" / "test_camera"
        if left:
            self.mock_worker.enqueue.assert_called_once_with(
                {"cmd": "leftovers", "folder": str(leftover)}
            )
            assert len(list(leftover.glob("*/*.m4s"))) == left
            shutil.rmtree(leftover)
        else:
            self.mock_worker.enqueue.assert_not_called()
        assert list(folder.glob("*.m4s")) == []

    def test_start_is_idempotent(self) -> None:
        """Starting twice spawns a single worker and job."""
        self.fragmenter.start()
        self.fragmenter.start()

        self.mock_worker_cls.assert_called_once()
        self.vis.background_scheduler.add_job.assert_called_once()

    def test_stop_is_idempotent(self) -> None:
        """Stopping twice stops the worker and removes the job only once."""
        self.fragmenter.start()
        self.fragmenter.stop()
        self.fragmenter.stop()

        self.mock_worker.stop.assert_called_once_with()
        self.mock_job.remove.assert_called_once_with()

    @pytest.mark.parametrize(
        "drained",
        [
            pytest.param(True, id="drained"),
            pytest.param(False, id="drain_timed_out"),
        ],
    )
    def test_stop_drains_before_stopping_worker(self, drained: bool) -> None:
        """Pending segments are fragmented before the worker is stopped."""
        manager = MagicMock()
        manager.attach_mock(self.mock_job.remove, "remove_job")
        manager.attach_mock(self.mock_worker.drain, "drain")
        manager.attach_mock(self.mock_worker.stop, "stop")
        self.mock_worker.drain.return_value = drained
        self.fragmenter.start()

        self.fragmenter.stop()

        assert [name for name, _, _ in manager.mock_calls] == [
            "remove_job",
            "drain",
            "stop",
        ]

    def test_stop_after_scheduler_removed_job(self) -> None:
        """TNS removes all jobs before shutdown, which must not skip the stop."""
        self.mock_job.remove.side_effect = JobLookupError("fragment_test_camera")
        self.fragmenter.start()

        self.fragmenter.stop()

        self.mock_worker.stop.assert_called_once_with()

    def test_shutdown_stops_worker(self) -> None:
        """The shutdown signal stops a worker whose camera was not stopped by NVR."""
        self.camera.stopped.set()
        self.fragmenter.start()

        self.fragmenter._shutdown()

        self.mock_worker.drain.assert_called_once()
        self.mock_worker.stop.assert_called_once_with()

    def test_shutdown_during_camera_stop_stops_worker_once(self) -> None:
        """The shutdown signal waits for a stop_camera() drain instead of racing it."""
        drain_started = threading.Event()
        release_drain = threading.Event()

        def blocking_drain(**_kwargs: float) -> bool:
            drain_started.set()
            return release_drain.wait(5)

        self.mock_worker.drain.side_effect = blocking_drain
        self.fragmenter.start()
        self.camera.stopped.set()
        camera_stop = threading.Thread(target=self.fragmenter.stop)
        shutdown = threading.Thread(target=self.fragmenter._shutdown)

        camera_stop.start()
        assert drain_started.wait(5)
        shutdown.start()
        shutdown.join(0.2)
        # Blocked on the lock held by the draining camera stop
        assert shutdown.is_alive()
        release_drain.set()
        camera_stop.join(5)
        shutdown.join(5)

        self.mock_worker.drain.assert_called_once()
        self.mock_worker.stop.assert_called_once_with()

    def test_stop_without_start(self) -> None:
        """Stopping a fragmenter that was never started does nothing."""
        self.fragmenter.stop()

        self.mock_worker.stop.assert_not_called()

    def test_restart_spawns_new_worker(self) -> None:
        """A stopped worker cannot be reused, so a new one is spawned on start."""
        self.fragmenter.start()
        self.fragmenter.stop()
        self.fragmenter.start()

        assert self.mock_worker_cls.call_count == 2
        assert self.vis.background_scheduler.add_job.call_count == 2

    def test_unload_stops_worker(self) -> None:
        """Unloading a started fragmenter stops the worker."""
        self.fragmenter.start()
        self.fragmenter.unload()

        self.mock_worker.stop.assert_called_once_with()
        self.mock_job.remove.assert_called_once_with()

    def test_fragment_command_after_stop(self) -> None:
        """A job run racing with stop does not send work to the stopped worker."""
        self.fragmenter.start()
        self.fragmenter.stop()

        self.fragmenter._fragment_command()

        self.mock_worker.input_queue.put.assert_not_called()

    def test_fragment_command_while_started(self) -> None:
        """A running fragmenter sends fragment commands to its worker."""
        self.fragmenter.start()

        self.fragmenter._fragment_command()

        self.mock_worker.input_queue.put.assert_called_once_with(
            {"cmd": "fragment"}, timeout=1
        )


def test_extract_extinf_number():
    """Test _extract_extinf_number."""
    extinf_number = _extract_extinf_number(PLAYLIST_CONTENT, "1723111150.m4s")
    assert extinf_number == 5.957438


def test_extract_program_date_time() -> None:
    """Test _extract_program_date_time."""
    date_time_tag = _extract_program_date_time(PLAYLIST_CONTENT, "1723111156.m4s")
    assert date_time_tag == datetime.datetime(
        2024, 8, 8, 9, 59, 16, 199000, tzinfo=datetime.timezone.utc
    )


@pytest.mark.parametrize(
    ("handler", "file", "m3u8", "expected_orig_ctime"),
    [
        pytest.param(
            "_handle_m4s",
            "1723111156.m4s",
            PLAYLIST_CONTENT,
            datetime.datetime(
                2024, 8, 8, 9, 59, 16, 199000, tzinfo=datetime.timezone.utc
            ),
            id="encoder_program_date_time",
        ),
        pytest.param(
            "_handle_mp4",
            "1723111156.mp4",
            "#EXTINF:5.0,\nclip_1.m4s\n",
            datetime.datetime(2024, 8, 8, 9, 59, 16, tzinfo=datetime.timezone.utc),
            id="mp4box_filename_epoch",
        ),
    ],
)
def test_timelapse_frame_metadata_uses_segment_orig_ctime(
    handler: str, file: str, m3u8: str, expected_orig_ctime: datetime.datetime
) -> None:
    """The frame is inserted with its segment's timestamp, not the DB insert time."""
    work = FragmenterWork(
        "test_camera",
        "/tmp/temp",
        "/segments",
        "/timelapse/test_camera",
        "/tmp/timelapse/test_camera",
        MagicMock(),
    )
    order = MagicMock()
    work.output_queue = order.output_queue

    with (
        patch.object(work, "_read_m3u8", return_value=m3u8),
        patch.object(work, "_read_m3u8_mp4box", return_value=m3u8),
        patch.object(work, "_mp4box_command", return_value=True),
        patch(
            "tns.domains.camera.fragmenter_process._read_segment_payload",
            return_value=b"fake-segment-bytes",
        ),
        patch("tns.domains.camera.fragmenter_process.sp.run") as mock_run,
        patch("tns.domains.camera.fragmenter_process.shutil"),
        patch("tns.domains.camera.fragmenter_process.move_file", order.move_file),
        patch("tns.domains.camera.fragmenter_process.os.remove"),
        patch.object(
            work, "_chunks_folder", return_value=os.path.join("/segments", ".chunks")
        ),
    ):
        mock_run.return_value.returncode = 0
        getattr(work, handler)(file)

    frame_path = os.path.join("/timelapse/test_camera", "1723111156.jpg")
    frame_meta = call.output_queue.put(
        {"path": frame_path, "orig_ctime": expected_orig_ctime, "duration": None}
    )
    assert frame_meta in order.mock_calls
    # The metadata must be registered before the file appears in the tier
    frame_move = call.move_file(
        os.path.join("/tmp/timelapse/test_camera", "1723111156.jpg"), frame_path
    )
    assert order.mock_calls.index(frame_meta) < order.mock_calls.index(frame_move)
    segment_meta = order.output_queue.put.call_args_list[0].args[0]
    assert segment_meta["orig_ctime"] == expected_orig_ctime
    assert segment_meta["path"] == os.path.join(
        "/segments", ".chunks", "1723111156.mp4"
    )


def test_fragmenter_lazy_log_pipe_creation_and_stop_cleanup(tmp_path) -> None:
    """Fragmenter opens zero LogPipe threads on __init__, creates lazily, and closes."""
    vis = MagicMock()
    camera = MagicMock()
    camera.identifier = "lazy_pipe_cam"
    camera.temp_segments_folder = str(tmp_path / "temp_segments")
    camera.segments_folder = str(tmp_path / "segments")
    camera.temp_timelapse_folder = None
    camera.timelapse_folder = None
    camera.stopped = threading.Event()
    camera.config = {"recorder": {"ffmpeg_loglevel": "error"}}

    created_pipes: list[MagicMock] = []

    def _fake_log_pipe(*_args, **_kwargs) -> MagicMock:
        pipe = MagicMock()
        created_pipes.append(pipe)
        return pipe

    with (
        patch(
            "tns.domains.camera.fragmenter.LogPipe",
            side_effect=_fake_log_pipe,
        ) as mock_frag_pipe,
        patch(
            "tns.domains.camera.fragmenter_process.LogPipe",
            side_effect=_fake_log_pipe,
        ) as mock_worker_pipe,
        patch("tns.domains.camera.fragmenter.sp.run") as mock_run,
    ):
        frag = Fragmenter(vis, camera)
        assert frag._log_pipe_ffmpeg_instance is None
        mock_frag_pipe.assert_not_called()
        mock_worker_pipe.assert_not_called()

        frag.start()
        assert mock_worker_pipe.call_count == 1
        assert mock_frag_pipe.call_count == 0

        result = frag.concatenate_fragments(
            [
                Fragment(
                    "1.m4s",
                    os.path.join(camera.segments_folder, "1.m4s"),
                    5.0,
                    PLAYLIST_BASE_TIME,
                )
            ]
        )
        assert isinstance(result, str)
        assert result.endswith(".mp4")
        assert mock_frag_pipe.call_count == 1
        assert mock_run.call_count == 1

        # Reuses existing FFmpeg LogPipe across multiple concatenations before stop.
        frag.concatenate_fragments([])
        assert mock_frag_pipe.call_count == 1

        frag.stop()

    assert frag._log_pipe_ffmpeg_instance is None
    assert len(created_pipes) == 2
    for pipe in created_pipes:
        pipe.close.assert_called_once_with()
