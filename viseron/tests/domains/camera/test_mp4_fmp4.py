"""Tests for virtual fMP4 slicing of compacted progressive hourly MP4s."""

from __future__ import annotations

import datetime
from itertools import pairwise
import json
import os
import subprocess as sp
import tempfile
from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest
from sqlalchemy import insert, select

from tns.components.storage.const import (
    TIER_CATEGORY_RECORDER,
    TIER_SUBCATEGORY_SEGMENTS,
)
from tns.components.storage.models import Files
from tns.domains.camera.const import CONFIG_LOOKBACK, CONFIG_RECORDER
from tns.domains.camera.mp4_fmp4 import (
    cut_out_pauses,
    read_piece_clock,
    clear_hourly_fmp4_cache,
    get_hourly_fmp4_index,
    render_virtual_segment,
)
from tns.helpers.platform import find_ffmpeg_binary, find_ffprobe_binary

from tests.common import BaseTestWithRecordings, MockCamera
from tests.components.webserver.common import TestAppBaseNoAuth

if TYPE_CHECKING:
    from pathlib import Path


def _build_progressive_mp4(
    output_path: str,
    *,
    video_args: list[str],
    with_audio: bool,
    duration_seconds: int = 12,
    gop_seconds: int = 2,
) -> None:
    """Create a real progressive +faststart MP4 via FFmpeg."""
    ffmpeg_bin = find_ffmpeg_binary() or "ffmpeg"
    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"testsrc=duration={duration_seconds}:size=160x120:rate=10",
    ]
    if with_audio:
        cmd.extend(
            ["-f", "lavfi", "-i", f"sine=frequency=440:duration={duration_seconds}"]
        )
    cmd.extend(
        [
            "-force_key_frames",
            f"expr:gte(t,n_forced*{gop_seconds})",
            *video_args,
        ]
    )
    if with_audio:
        cmd.extend(["-c:a", "aac", "-ar", "16000", "-ac", "1"])
    cmd.extend(["-movflags", "+faststart", "-f", "mp4", "-y", output_path])
    sp.run(cmd, check=True)


def _ffprobe_streams(mp4_path: str) -> list[dict]:
    """Return ffprobe stream entries for an MP4 file."""
    ffprobe_bin = find_ffprobe_binary() or "ffprobe"
    proc = sp.run(
        [
            ffprobe_bin,
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type,codec_name,codec_tag_string",
            "-of",
            "json",
            mp4_path,
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)["streams"]


@pytest.fixture(autouse=True)
def _reset_cache():
    """Ensure virtual fMP4 cache stays isolated between test cases."""
    clear_hourly_fmp4_cache()
    yield
    clear_hourly_fmp4_cache()


@pytest.mark.parametrize(
    ("label", "video_args", "with_audio", "expected_codecs"),
    [
        (
            "h264_video_only",
            ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"],
            False,
            {"h264"},
        ),
        (
            "h264_with_aac",
            ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"],
            True,
            {"h264", "aac"},
        ),
        (
            "h265_video_only",
            ["-c:v", "libx265", "-preset", "ultrafast", "-tag:v", "hvc1"],
            False,
            {"hevc"},
        ),
    ],
)
def test_virtual_fmp4_slice_and_ffmpeg_decode(
    tmp_path: Path,
    label: str,
    video_args: list[str],
    with_audio: bool,
    expected_codecs: set[str],
) -> None:
    """Progressive +faststart MP4 slices into valid GOP-aligned fMP4 HLS segments."""
    mp4_path = str(tmp_path / f"{label}_2026-12-14_11-00.mp4")
    _build_progressive_mp4(
        mp4_path,
        video_args=video_args,
        with_audio=with_audio,
        duration_seconds=12,
        gop_seconds=2,
    )

    index = get_hourly_fmp4_index(mp4_path)
    assert index is not None
    assert len(index.segments) >= 2
    assert b"mvex" in index.init_segment
    assert b"trex" in index.init_segment
    assert sum(seg.duration_seconds for seg in index.segments) == pytest.approx(
        12.0, abs=0.3
    )

    init_path = str(tmp_path / f"{label}_init.mp4")
    with open(init_path, "wb") as fh:
        fh.write(index.init_segment)

    playlist_lines = [
        "#EXTM3U",
        "#EXT-X-VERSION:7",
        "#EXT-X-TARGETDURATION:10",
        "#EXT-X-MEDIA-SEQUENCE:0",
        f'#EXT-X-MAP:URI="{os.path.basename(init_path)}"',
    ]
    for seg in index.segments:
        seg_bytes = render_virtual_segment(index, seg.seq)
        assert seg_bytes is not None
        assert b"moof" in seg_bytes[:2048]
        assert b"mdat" in seg_bytes
        seg_name = f"{label}_{seg.seq}.m4s"
        with open(tmp_path / seg_name, "wb") as fh:
            fh.write(seg_bytes)
        playlist_lines.append(f"#EXTINF:{seg.duration_seconds:.6f},")
        playlist_lines.append(seg_name)
    playlist_lines.append("#EXT-X-ENDLIST")

    m3u8_path = str(tmp_path / f"{label}.m3u8")
    with open(m3u8_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(playlist_lines))

    # Concatenating init.mp4 + segment 0 must be valid MP4 for ffprobe.
    combined_path = str(tmp_path / f"{label}_combined0.mp4")
    with (
        open(init_path, "rb") as init_fh,
        open(tmp_path / f"{label}_0.m4s", "rb") as seg_fh,
        open(combined_path, "wb") as out_fh,
    ):
        out_fh.write(init_fh.read())
        out_fh.write(seg_fh.read())
    streams = _ffprobe_streams(combined_path)
    assert {stream["codec_name"] for stream in streams} == expected_codecs

    # Full virtual HLS playlist decodes end-to-end with zero FFmpeg errors.
    ffmpeg_bin = find_ffmpeg_binary() or "ffmpeg"
    decode_proc = sp.run(
        [ffmpeg_bin, "-v", "error", "-i", m3u8_path, "-f", "null", "-"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert decode_proc.stderr.strip() == ""


@pytest.mark.parametrize(
    ("sound_first", "is_hidden", "video_args", "expected"),
    [
        (0.0, False, ["-preset", "ultrafast"], 0.0),
        (0.6, True, ["-preset", "ultrafast"], 0.0),
        (0.6, False, ["-preset", "ultrafast"], 0.6),
        (0.0, False, ["-bf", "2"], 0.0),
    ],
)
def test_times_count_from_the_first_picture(
    tmp_path: Path,
    sound_first: float,
    is_hidden: bool,
    video_args: list[str],
    expected: float,
) -> None:
    """FFmpeg can hide sound before the first picture, or let the file begin with it."""
    whole, path = str(tmp_path / "whole.mp4"), str(tmp_path / "2026-12-14_11-00.mp4")
    _build_progressive_mp4(
        whole,
        video_args=["-c:v", "libx264", "-pix_fmt", "yuv420p", *video_args],
        with_audio=True,
    )
    sound_at, video_at = (-sound_first, 0.0) if is_hidden else (0.0, sound_first)
    sp.run(
        [find_ffmpeg_binary() or "ffmpeg", "-v", "error", "-copyts"]
        + ["-itsoffset", str(video_at), "-i", whole]
        + ["-itsoffset", str(sound_at), "-i", whole]
        + ["-map", "0:v", "-map", "1:a", "-c", "copy", path],
        check=True,
    )
    index = get_hourly_fmp4_index(path)
    assert index is not None
    starts = [segment.start_offset_seconds for segment in index.segments]
    assert starts[0] == pytest.approx(expected, abs=0.07)
    lengths = [segment.duration_seconds for segment in index.segments]
    assert [later - earlier for earlier, later in pairwise(starts)] == pytest.approx(
        lengths[:-1]
    )


def _record_a_sleep(output: list[str], pause: int, folder: Path) -> None:
    """Record 12 seconds while the PC sleeps after 3, and not at a keyframe."""
    later = f"gte(T,3)*{pause}/TB"
    sp.run(
        [find_ffmpeg_binary() or "ffmpeg", "-v", "error"]
        + ["-f", "lavfi", "-i", "testsrc=duration=12:size=160x120:rate=10"]
        + ["-f", "lavfi", "-i", "sine=duration=12:sample_rate=16000"]
        + ["-vf", f"setpts='PTS+{later}'", "-af", f"asetpts='PTS+{later}'"]
        + ["-fps_mode", "passthrough", "-g", "20", "-c:v", "libx264"]
        + ["-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", *output],
        check=True,
        cwd=folder,
    )


def test_playlist_leaves_out_a_pause(tmp_path: Path) -> None:
    """A frame that lasts ten minutes stops players for good."""
    path = str(tmp_path / "2026-12-14_11-00.mp4")
    _record_a_sleep([path], 600, tmp_path)
    index = get_hourly_fmp4_index(path)
    assert index is not None
    lengths = [segment.duration_seconds for segment in index.segments]
    assert max(lengths) < 8
    assert sum(lengths) == pytest.approx(12, abs=0.3)
    starts = [segment.start_offset_seconds for segment in index.segments]
    # The keyframe after the pause is where it was recorded
    assert starts[:2] == pytest.approx([0, 604], abs=0.2)
    for segment in index.segments:
        data = render_virtual_segment(index, segment.seq)
        assert data is not None
        name = tmp_path / f"{segment.seq}.mp4"
        name.write_bytes(index.init_segment + data)
        duration = sp.run(
            ["ffprobe", "-v", "error", "-show_entries", "packet=duration_time"]
            + ["-of", "csv=p=0", str(name)],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split()
        assert max(float(value) for value in duration) < 1


@pytest.mark.parametrize(("pause", "cut"), [(600, 600), (4, 0)])
def test_pause_is_cut_out_of_a_piece(tmp_path: Path, pause: int, cut: int) -> None:
    """All frames stay, and the next piece still starts at its own time."""
    _record_a_sleep(
        ["-f", "hls", "-hls_time", "6", "-hls_segment_type", "fmp4"]
        + ["-hls_list_size", "0", "-hls_fmp4_init_filename", "init.mp4"]
        + ["-hls_segment_filename", "%d.m4s", "x.m3u8"],
        pause,
        tmp_path,
    )
    header = tmp_path / "init.mp4"
    pieces = sorted(tmp_path.glob("*.m4s"), key=lambda path: int(path.stem))
    before = [read_piece_clock(str(piece), str(header)) for piece in pieces]
    sizes = [piece.stat().st_size for piece in pieces]
    removed = [cut_out_pauses(str(piece), str(header)) for piece in pieces]
    assert sum(removed) == pytest.approx(cut, abs=0.2)
    assert [piece.stat().st_size for piece in pieces] == sizes
    after = [read_piece_clock(str(piece), str(header)) for piece in pieces]
    for old, new, seconds in zip(before, after, removed, strict=True):
        assert old is not None
        assert new is not None
        assert (new.first, new.frames) == (old.first, old.frames)
        assert new.last == pytest.approx(old.last - seconds, abs=0.01)
    assert [cut_out_pauses(str(piece), str(header)) for piece in pieces] == [0.0] * len(
        pieces
    )
    with open(tmp_path / "whole.mp4", "wb") as whole:
        whole.write(header.read_bytes() + pieces[0].read_bytes())
    errors = sp.run(
        [find_ffmpeg_binary() or "ffmpeg", "-v", "error"]
        + ["-i", str(tmp_path / "whole.mp4"), "-f", "null", "-"],
        capture_output=True,
        text=True,
        check=True,
    ).stderr
    assert not errors


def test_get_hourly_fmp4_index_returns_none_for_fragmented_mp4(tmp_path: Path) -> None:
    """Fragmented fMP4 inputs (already containing mvex/moof) return None gracefully."""
    ffmpeg_bin = find_ffmpeg_binary() or "ffmpeg"
    fmp4_path = str(tmp_path / "already_fragmented.mp4")
    sp.run(
        [
            ffmpeg_bin,
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=duration=4:size=160x120:rate=10",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-movflags",
            "+frag_keyframe+empty_moov+default_base_moof",
            "-f",
            "mp4",
            "-y",
            fmp4_path,
        ],
        check=True,
    )
    assert get_hourly_fmp4_index(fmp4_path) is None


class TestCompactedHourlyHlsApi(TestAppBaseNoAuth, BaseTestWithRecordings):
    """End-to-end Tornado HLS API tests for compacted hourly MP4 virtualization."""

    def test_timeline_playlist_virtualizes_hourly_mp4_and_serves_compact_routes(
        self,
    ) -> None:
        """Timeline playlist splits compacted hourly MP4 into virtual fMP4 segments."""
        hourly_filename = "2026-12-14_11-00.mp4"
        with tempfile.TemporaryDirectory() as tmp_dir:
            hourly_path = os.path.join(tmp_dir, hourly_filename)
            _build_progressive_mp4(
                hourly_path,
                video_args=[
                    "-c:v",
                    "libx264",
                    "-preset",
                    "ultrafast",
                    "-pix_fmt",
                    "yuv420p",
                ],
                with_audio=False,
                duration_seconds=12,
                gop_seconds=2,
            )

            # Put compacted hour right before self._now (where live chunks reside)
            hourly_start = self._now - datetime.timedelta(minutes=30)
            with self._get_db_session() as session:
                session.execute(
                    insert(Files).values(
                        tier_id=0,
                        tier_path=tmp_dir,
                        camera_identifier="test",
                        category=TIER_CATEGORY_RECORDER,
                        subcategory=TIER_SUBCATEGORY_SEGMENTS,
                        path=hourly_path,
                        directory=tmp_dir,
                        filename=hourly_filename,
                        size=os.path.getsize(hourly_path),
                        orig_ctime=hourly_start,
                        duration=12.0,
                        created_at=hourly_start,
                    )
                )
                session.commit()
                hourly_file_key = session.execute(
                    select(Files.file_key)
                    .where(Files.camera_identifier == "test")
                    .where(Files.filename == hourly_filename)
                ).scalar_one()

            mocked_camera = MockCamera(
                identifier="test", config={CONFIG_RECORDER: {CONFIG_LOOKBACK: 5}}
            )
            start_ts = int((hourly_start - datetime.timedelta(minutes=5)).timestamp())
            end_ts = int((self._now + datetime.timedelta(seconds=90)).timestamp())

            with (
                patch(
                    "tns.components.webserver.request_handler.TNSRequestHandler._get_camera",
                    return_value=mocked_camera,
                ),
                patch(
                    "tns.components.webserver.request_handler.TNSRequestHandler._get_session",
                    return_value=self._get_db_session(),
                ),
                patch(
                    "tns.components.webserver.api.v1.hls._get_init_file",
                    return_value="/test/init.mp4",
                ),
            ):
                playlist_resp = self.fetch(
                    f"/api/v1/hls/test/index.m3u8?start_timestamp={start_ts}&end_timestamp={end_ts}"
                )
                assert playlist_resp.code == 200
                playlist = playlist_resp.body.decode()

                expected_compact_init = (
                    f"/api/v1/hls/test/compact/{hourly_file_key:x}/init.mp4"
                )
                assert f'#EXT-X-MAP:URI="{expected_compact_init}"' in playlist
                assert f"/api/v1/hls/test/compact/{hourly_file_key:x}/0.m4s" in playlist
                assert "#EXT-X-DISCONTINUITY" in playlist
                assert '#EXT-X-MAP:URI="/files/test/init.mp4"' in playlist
                # Progressive MP4 raw /file/ URI must not be fed to hls.js directly.
                assert f"/file/test/{hourly_file_key:x}\n" not in playlist

                # Fetch compact init & segment 0 over HTTP.
                init_resp = self.fetch(expected_compact_init)
                assert init_resp.code == 200
                assert init_resp.headers["Content-Type"] == "video/mp4"
                assert b"moov" in init_resp.body
                assert b"mvex" in init_resp.body

                seg_resp = self.fetch(
                    f"/api/v1/hls/test/compact/{hourly_file_key:x}/0.m4s"
                )
                assert seg_resp.code == 200
                assert seg_resp.headers["Content-Type"] == "video/iso.segment"
                assert b"moof" in seg_resp.body[:2048]
                assert b"mdat" in seg_resp.body

                # Out-of-range segment index returns 404 cleanly.
                missing_resp = self.fetch(
                    f"/api/v1/hls/test/compact/{hourly_file_key:x}/99999.m4s"
                )
                assert missing_resp.code == 404
