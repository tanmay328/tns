"""Audit tests for sub-hour continuous downloads and Fragmenter concatenation."""

from __future__ import annotations

import datetime
import json
import os
import subprocess as sp
import threading
from itertools import pairwise
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import insert

from tns.components.storage.const import (
    TIER_CATEGORY_RECORDER,
    TIER_SUBCATEGORY_SEGMENTS,
)
from tns.components.storage.models import Files
from tns.components.webserver.api.v1.recordings import RecordingsAPIHandler
from tns.domains.camera.fragmenter import Fragment, Fragmenter
from tns.domains.camera.hourly_compactor import prepare_continuous_download
from tns.helpers.platform import find_ffmpeg_binary, find_ffprobe_binary

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from sqlalchemy.orm import Session


# The structure of an MP4 file without any video in it
EMPTY_MP4 = b"\x00\x00\x00\x08moov\x00\x00\x00\x08mdat"


def _insert_segment_row(
    session: Session,
    *,
    camera_identifier: str,
    tier_path: str,
    path: str,
    orig_ctime: datetime.datetime,
    duration: float,
    size: int = 1024,
) -> None:
    session.execute(
        insert(Files).values(
            tier_id=0,
            tier_path=tier_path,
            camera_identifier=camera_identifier,
            category=TIER_CATEGORY_RECORDER,
            subcategory=TIER_SUBCATEGORY_SEGMENTS,
            path=path,
            directory=os.path.dirname(path),
            filename=os.path.basename(path),
            size=size,
            duration=duration,
            orig_ctime=orig_ctime,
        )
    )


def _generate_test_mp4(ffmpeg_bin: str, path: str, duration_sec: int) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    sp.run(
        [
            ffmpeg_bin,
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"testsrc=duration={duration_sec}:size=160x120:rate=10",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-g",
            "10",
            "-pix_fmt",
            "yuv420p",
            "-y",
            path,
        ],
        check=True,
    )


def _probe_duration(ffprobe_bin: str, path: str) -> float:
    proc = sp.run(
        [
            ffprobe_bin,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "json",
            path,
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return float(json.loads(proc.stdout)["format"]["duration"])


def test_recordings_api_download_route_registered_once() -> None:
    """RecordingsAPIHandler.routes registers the continuous download route once."""
    download_routes = [
        route
        for route in RecordingsAPIHandler.routes
        if str(route.get("path_pattern", "")).endswith("/download")
    ]
    assert len(download_routes) == 1
    assert download_routes[0]["method"] == "download_continuous_recording"


@pytest.mark.parametrize(
    ("requested_format", "expected_codec_fragment"),
    [
        ("copy", "copy"),
        ("mp4", "libx264"),
        ("h265", "libx265"),
        ("h265_plus", "libx265"),
    ],
)
def test_prepare_continuous_download_sub_hour_trims_all_four_formats(
    tmp_path: Path,
    get_db_session: Callable[[], Session],
    requested_format: str,
    expected_codec_fragment: str,
) -> None:
    """15-min sub-range inside compacted 1h MP4 trims via -ss/-t for all 4 formats."""
    hour_10 = datetime.datetime(2026, 12, 14, 10, 0, 0, tzinfo=datetime.timezone.utc)
    hour_11 = hour_10 + datetime.timedelta(hours=1)
    seg_dir = tmp_path / "segments" / "cam_dl"
    seg_dir.mkdir(parents=True, exist_ok=True)
    path_10 = str(seg_dir / "2026-12-14_10-00.mp4")
    path_11 = str(seg_dir / "2026-12-14_11-00.mp4")
    with open(path_10, "wb") as handle:
        handle.write(b"MP4_10_00")
    with open(path_11, "wb") as handle:
        handle.write(b"MP4_11_00")

    with get_db_session() as session:
        _insert_segment_row(
            session,
            camera_identifier="cam_dl",
            tier_path=str(tmp_path),
            path=path_10,
            orig_ctime=hour_10,
            duration=3600.0,
        )
        _insert_segment_row(
            session,
            camera_identifier="cam_dl",
            tier_path=str(tmp_path),
            path=path_11,
            orig_ctime=hour_11,
            duration=3600.0,
        )
        session.commit()

    sub_start = int((hour_10 + datetime.timedelta(minutes=15)).timestamp())
    sub_end = int((hour_10 + datetime.timedelta(minutes=30)).timestamp())
    seen_cmds: list[list[str]] = []

    def _fake_export(
        ffmpeg_cmd: list[str], output_path: str, **_kwargs: object
    ) -> bool:
        seen_cmds.append(ffmpeg_cmd)
        with open(output_path, "wb") as out_f:
            out_f.write(b"TRIMMED_MP4")
        return True

    with patch(
        "tns.domains.camera.hourly_compactor._run_ffmpeg_export",
        side_effect=_fake_export,
    ):
        artifact = prepare_continuous_download(
            get_db_session,
            "cam_dl",
            sub_start,
            sub_end,
            requested_format=requested_format,
            stored_format="copy",
            utc_offset=datetime.timedelta(0),
            segments_folder=str(seg_dir),
            temp_dir=str(tmp_path / "tmp"),
        )

    assert artifact is not None
    assert artifact.delete_after_send is True
    assert artifact.file_path != path_10
    assert os.path.isfile(artifact.file_path)
    assert "2026-12-14_10-15" in artifact.download_filename
    assert len(seen_cmds) == 1
    cmd = seen_cmds[0]
    assert "-ss" in cmd
    assert cmd[cmd.index("-ss") + 1] == "900.000"
    assert "-t" in cmd
    assert cmd[cmd.index("-t") + 1] == "900.000"
    assert path_10 in cmd
    assert path_11 not in cmd
    assert expected_codec_fragment in cmd


def test_prepare_continuous_download_full_hour_copy_uses_fast_path(
    tmp_path: Path,
    get_db_session: Callable[[], Session],
) -> None:
    """Full-hour copy download uses zero-CPU direct file fast path without 11-00."""
    hour_10 = datetime.datetime(2026, 12, 14, 10, 0, 0, tzinfo=datetime.timezone.utc)
    hour_11 = hour_10 + datetime.timedelta(hours=1)
    seg_dir = tmp_path / "segments" / "cam_fast"
    seg_dir.mkdir(parents=True, exist_ok=True)
    path_10 = str(seg_dir / "2026-12-14_10-00.mp4")
    path_11 = str(seg_dir / "2026-12-14_11-00.mp4")
    with open(path_10, "wb") as handle:
        handle.write(b"FULL_10")
    with open(path_11, "wb") as handle:
        handle.write(b"FULL_11")

    with get_db_session() as session:
        _insert_segment_row(
            session,
            camera_identifier="cam_fast",
            tier_path=str(tmp_path),
            path=path_10,
            orig_ctime=hour_10,
            duration=3600.0,
        )
        _insert_segment_row(
            session,
            camera_identifier="cam_fast",
            tier_path=str(tmp_path),
            path=path_11,
            orig_ctime=hour_11,
            duration=3600.0,
        )
        session.commit()

    with patch(
        "tns.domains.camera.hourly_compactor._run_ffmpeg_export"
    ) as mock_export:
        artifact = prepare_continuous_download(
            get_db_session,
            "cam_fast",
            int(hour_10.timestamp()),
            int(hour_11.timestamp()),
            requested_format="copy",
            stored_format="copy",
            utc_offset=datetime.timedelta(0),
            segments_folder=str(seg_dir),
            temp_dir=str(tmp_path / "tmp"),
        )

    mock_export.assert_not_called()
    assert artifact is not None
    assert artifact.file_path == path_10
    assert artifact.delete_after_send is False
    assert artifact.download_filename == "cam_fast_2026-12-14_10-00_original.mp4"


def test_prepare_continuous_download_real_ffmpeg_subrange_trim(
    tmp_path: Path,
    get_db_session: Callable[[], Session],
) -> None:
    """Real FFmpeg trims a sub-range inside a compacted multi-minute MP4."""
    ffmpeg_bin = find_ffmpeg_binary()
    ffprobe_bin = find_ffprobe_binary()
    if not ffmpeg_bin or not ffprobe_bin:
        pytest.skip("ffmpeg/ffprobe unavailable")

    base = datetime.datetime(2026, 12, 14, 10, 0, 0, tzinfo=datetime.timezone.utc)
    seg_dir = tmp_path / "segments" / "cam_real"
    hourly_path = str(seg_dir / "2026-12-14_10-00.mp4")
    _generate_test_mp4(ffmpeg_bin, hourly_path, duration_sec=30)

    with get_db_session() as session:
        _insert_segment_row(
            session,
            camera_identifier="cam_real",
            tier_path=str(tmp_path),
            path=hourly_path,
            orig_ctime=base,
            duration=30.0,
        )
        session.commit()

    artifact = prepare_continuous_download(
        get_db_session,
        "cam_real",
        int((base + datetime.timedelta(seconds=12)).timestamp()),
        int((base + datetime.timedelta(seconds=18)).timestamp()),
        requested_format="mp4",
        stored_format="copy",
        utc_offset=datetime.timedelta(0),
        segments_folder=str(seg_dir),
        temp_dir=str(tmp_path / "tmp"),
    )
    assert artifact is not None
    assert artifact.delete_after_send is True
    assert os.path.isfile(artifact.file_path)
    trimmed_duration = _probe_duration(ffprobe_bin, artifact.file_path)
    assert 4.0 <= trimmed_duration <= 9.0


def test_prepare_continuous_download_cross_hour_trims_boundaries(
    tmp_path: Path,
    get_db_session: Callable[[], Session],
) -> None:
    """Spanning 10:45-11:15 across two compacted hours trims both boundaries."""
    hour_10 = datetime.datetime(2026, 12, 14, 10, 0, 0, tzinfo=datetime.timezone.utc)
    hour_11 = hour_10 + datetime.timedelta(hours=1)
    seg_dir = tmp_path / "segments" / "cam_span"
    seg_dir.mkdir(parents=True, exist_ok=True)
    path_10 = str(seg_dir / "2026-12-14_10-00.mp4")
    path_11 = str(seg_dir / "2026-12-14_11-00.mp4")
    with open(path_10, "wb") as handle:
        handle.write(EMPTY_MP4)
    with open(path_11, "wb") as handle:
        handle.write(EMPTY_MP4)

    with get_db_session() as session:
        _insert_segment_row(
            session,
            camera_identifier="cam_span",
            tier_path=str(tmp_path),
            path=path_10,
            orig_ctime=hour_10,
            duration=3600.0,
        )
        _insert_segment_row(
            session,
            camera_identifier="cam_span",
            tier_path=str(tmp_path),
            path=path_11,
            orig_ctime=hour_11,
            duration=3600.0,
        )
        session.commit()

    dl_tmp = tmp_path / "dl_tmp"
    seen_cmds: list[list[str]] = []

    def _fake_export(
        ffmpeg_cmd: list[str], output_path: str, **_kwargs: object
    ) -> bool:
        seen_cmds.append(ffmpeg_cmd)
        with open(output_path, "wb") as out_f:
            out_f.write(b"OK")
        return True

    with patch(
        "tns.domains.camera.hourly_compactor._run_ffmpeg_export",
        side_effect=_fake_export,
    ):
        artifact = prepare_continuous_download(
            get_db_session,
            "cam_span",
            int((hour_10 + datetime.timedelta(minutes=45)).timestamp()),
            int((hour_11 + datetime.timedelta(minutes=15)).timestamp()),
            requested_format="copy",
            stored_format="copy",
            utc_offset=datetime.timedelta(0),
            segments_folder=str(seg_dir),
            temp_dir=str(dl_tmp),
        )

    assert artifact is not None
    assert artifact.delete_after_send is True
    # 2 boundary sub-clip trims + 1 concat merge
    assert len(seen_cmds) == 3
    assert seen_cmds[0][seen_cmds[0].index("-ss") + 1] == "2700.000"
    assert seen_cmds[0][seen_cmds[0].index("-t") + 1] == "900.000"
    assert seen_cmds[1][seen_cmds[1].index("-t") + 1] == "900.000"
    assert "-f" in seen_cmds[2]
    assert seen_cmds[2][seen_cmds[2].index("-f") + 1] == "concat"
    assert os.listdir(dl_tmp) == [os.path.basename(artifact.file_path)]


def test_fragmenter_concat_fallback_and_hourly_subclip_and_cleanup(
    tmp_path: Path,
) -> None:
    """Fragmenter falls back from HLS to concat, sub-clips hourly MP4, cleans tmp."""
    vis = MagicMock()
    camera = MagicMock()
    camera.identifier = "audit_cam"
    camera.segments_folder = str(tmp_path / "segments")
    camera.temp_segments_folder = str(tmp_path / "temp_segments")
    camera.timelapse_folder = None
    camera.temp_timelapse_folder = None
    camera.stopped = threading.Event()
    camera.recorder = MagicMock(lookback=10)
    camera.config = {"recorder": {"ffmpeg_loglevel": "error"}}

    chunks_dir = tmp_path / "segments" / ".chunks"
    chunks_dir.mkdir(parents=True, exist_ok=True)
    init_file = chunks_dir / "init.mp4"
    init_file.write_bytes(b"INIT")
    seg_a = chunks_dir / "1700000000.mp4"
    seg_b = chunks_dir / "1700000005.mp4"
    seg_a.write_bytes(EMPTY_MP4)
    seg_b.write_bytes(EMPTY_MP4)

    temp_dir = tmp_path / "temp_out"
    temp_dir.mkdir(parents=True, exist_ok=True)
    frag = Fragmenter(vis, camera)

    base = datetime.datetime(2026, 12, 14, 10, 0, 0, tzinfo=datetime.timezone.utc)
    frags = [
        Fragment(seg_a.name, str(seg_a), 5.0, base),
        Fragment(seg_b.name, str(seg_b), 5.0, base + datetime.timedelta(seconds=5)),
    ]

    # 1. HLS fails -> concat copy fails -> concat aac succeeds
    recorded_cmds: list[list[str]] = []

    def _hls_then_aac(cmd: list[str], **_kwargs: object) -> MagicMock:
        recorded_cmds.append(cmd)
        if "-f" in cmd and cmd[cmd.index("-f") + 1] == "hls":
            raise sp.CalledProcessError(1, cmd)
        if "-c:a" in cmd and cmd[cmd.index("-c:a") + 1] == "copy":
            raise sp.CalledProcessError(1, cmd)
        out_path = cmd[-1]
        with open(out_path, "wb") as handle:
            handle.write(b"CLIP")
        return MagicMock(returncode=0)

    with (
        patch("tns.domains.camera.fragmenter.TEMP_DIR", str(temp_dir)),
        patch("tns.domains.camera.fragmenter.sp.run", side_effect=_hls_then_aac),
    ):
        result = frag.concatenate_fragments(frags)

    assert isinstance(result, str)
    assert os.path.isfile(result)
    assert len(recorded_cmds) == 3
    assert recorded_cmds[0][recorded_cmds[0].index("-f") + 1] == "hls"
    assert recorded_cmds[1][recorded_cmds[1].index("-f") + 1] == "concat"
    assert recorded_cmds[2][recorded_cmds[2].index("-c:a") + 1] == "aac"
    assert not any(name.endswith(".concat.txt") for name in os.listdir(temp_dir))

    # 2. Compacted hourly MP4 + boundary segment sub-clips hourly MP4 & cleans up
    hourly_path = tmp_path / "segments" / "2026-12-14_10-00.mp4"
    hourly_path.write_bytes(EMPTY_MP4)
    hourly_frags = [
        Fragment("2026-12-14_10-00.mp4", str(hourly_path), 3600.0, base),
        Fragment(
            seg_a.name,
            str(seg_a),
            5.0,
            base + datetime.timedelta(hours=1),
        ),
    ]
    sub_cmds: list[list[str]] = []

    def _subclip_and_fail_concat(cmd: list[str], **_kwargs: object) -> MagicMock:
        sub_cmds.append(cmd)
        if "-ss" in cmd:
            with open(cmd[-1], "wb") as handle:
                handle.write(b"PART")
            return MagicMock(returncode=0)
        raise sp.CalledProcessError(1, cmd)

    with (
        patch("tns.domains.camera.fragmenter.TEMP_DIR", str(temp_dir)),
        patch(
            "tns.domains.camera.fragmenter.sp.run",
            side_effect=_subclip_and_fail_concat,
        ),
    ):
        failed = frag.concatenate_fragments(
            hourly_frags,
            clip_start=base + datetime.timedelta(minutes=59, seconds=50),
            clip_end=base + datetime.timedelta(hours=1, seconds=5),
        )

    assert failed is False
    assert "-ss" in sub_cmds[0]
    assert sub_cmds[0][sub_cmds[0].index("-ss") + 1] == "3590.000"
    assert sub_cmds[0][sub_cmds[0].index("-t") + 1] == "10.000"
    # Even on concat failure, no .concat.txt or _part_*.mp4 files remain in temp_dir.
    assert [
        name
        for name in os.listdir(temp_dir)
        if name.endswith(".concat.txt") or "_part_" in name
    ] == []


def test_fragmenter_real_ffmpeg_subclips_hourly_and_chunks_mp4(tmp_path: Path) -> None:
    """Real FFmpeg sub-clips a progressive MP4 and merges with standalone chunk MP4."""
    ffmpeg_bin = find_ffmpeg_binary()
    ffprobe_bin = find_ffprobe_binary()
    if not ffmpeg_bin or not ffprobe_bin:
        pytest.skip("ffmpeg/ffprobe unavailable")

    vis = MagicMock()
    camera = MagicMock()
    camera.identifier = "real_concat_cam"
    camera.segments_folder = str(tmp_path / "segments")
    camera.temp_segments_folder = str(tmp_path / "temp_segments")
    camera.timelapse_folder = None
    camera.temp_timelapse_folder = None
    camera.stopped = threading.Event()
    camera.config = {"recorder": {"ffmpeg_loglevel": "error"}}

    hourly_mp4 = tmp_path / "segments" / "2026-12-14_10-00.mp4"
    chunk_mp4 = tmp_path / "segments" / ".chunks" / "1700000000.mp4"
    _generate_test_mp4(ffmpeg_bin, str(hourly_mp4), duration_sec=30)
    _generate_test_mp4(ffmpeg_bin, str(chunk_mp4), duration_sec=4)

    temp_dir = tmp_path / "temp_out"
    temp_dir.mkdir(parents=True, exist_ok=True)
    frag = Fragmenter(vis, camera)
    base = datetime.datetime(2026, 12, 14, 10, 0, 0, tzinfo=datetime.timezone.utc)

    with patch("tns.domains.camera.fragmenter.TEMP_DIR", str(temp_dir)):
        clip_path = frag.concatenate_fragments(
            [
                Fragment("2026-12-14_10-00.mp4", str(hourly_mp4), 30.0, base),
                Fragment(
                    "1700000000.mp4",
                    str(chunk_mp4),
                    4.0,
                    base + datetime.timedelta(seconds=30),
                ),
            ],
            clip_start=base + datetime.timedelta(seconds=25),
            clip_end=base + datetime.timedelta(seconds=34),
        )

    assert isinstance(clip_path, str)
    assert os.path.isfile(clip_path)
    clip_duration = _probe_duration(ffprobe_bin, clip_path)
    assert 6.0 <= clip_duration <= 13.0
    assert not any(
        name.endswith(".concat.txt") or "_part_" in name
        for name in os.listdir(temp_dir)
    )


def _single_hour_row(
    tmp_path: Path, get_db_session: Callable[[], Session], camera_identifier: str
) -> tuple[str, datetime.datetime]:
    hour_10 = datetime.datetime(2026, 12, 14, 10, 0, 0, tzinfo=datetime.timezone.utc)
    seg_dir = tmp_path / "segments" / camera_identifier
    seg_dir.mkdir(parents=True, exist_ok=True)
    path_10 = str(seg_dir / "2026-12-14_10-00.mp4")
    with open(path_10, "wb") as handle:
        handle.write(b"HOUR_10")
    with get_db_session() as session:
        _insert_segment_row(
            session,
            camera_identifier=camera_identifier,
            tier_path=str(tmp_path),
            path=path_10,
            orig_ctime=hour_10,
            duration=3600.0,
        )
        session.commit()
    return path_10, hour_10


def _fake_export_into(seen_cmds: list[list[str]]) -> Callable[..., bool]:
    def _fake_export(
        ffmpeg_cmd: list[str], output_path: str, **_kwargs: object
    ) -> bool:
        seen_cmds.append(ffmpeg_cmd)
        with open(output_path, "wb") as out_f:
            out_f.write(b"EXPORTED")
        return True

    return _fake_export


@pytest.mark.parametrize(
    ("container", "muxer", "extension", "content_type"),
    [
        ("mp4", "mp4", "mp4", "video/mp4"),
        ("mkv", "matroska", "mkv", "video/x-matroska"),
        ("ts", "mpegts", "ts", "video/mp2t"),
        ("avi", "avi", "avi", "video/x-msvideo"),
    ],
)
def test_prepare_continuous_download_container_sets_muxer_and_extension(
    tmp_path: Path,
    get_db_session: Callable[[], Session],
    container: str,
    muxer: str,
    extension: str,
    content_type: str,
) -> None:
    """Each container writes its own muxer, file extension and content type."""
    _path, hour_10 = _single_hour_row(tmp_path, get_db_session, "cam_box")
    seen_cmds: list[list[str]] = []
    with (
        patch(
            "tns.domains.camera.hourly_compactor._run_ffmpeg_export",
            side_effect=_fake_export_into(seen_cmds),
        ),
        patch(
            "tns.domains.camera.hourly_compactor._probe_video_codec",
            return_value="hevc",
        ),
    ):
        artifact = prepare_continuous_download(
            get_db_session,
            "cam_box",
            int((hour_10 + datetime.timedelta(minutes=15)).timestamp()),
            int((hour_10 + datetime.timedelta(minutes=30)).timestamp()),
            requested_format="mp4",
            stored_format="copy",
            utc_offset=datetime.timedelta(0),
            temp_dir=str(tmp_path / "tmp"),
            container=container,
        )

    assert artifact is not None
    assert artifact.content_type == content_type
    assert artifact.download_filename.endswith(f"_h264.{extension}")
    assert artifact.file_path.endswith(f".{extension}")
    cmd = seen_cmds[0]
    assert cmd[cmd.index("-f") + 1] == muxer
    assert ("+faststart" in cmd) is (container == "mp4")


@pytest.mark.parametrize("container", ["mkv", "ts"])
def test_hevc_export_strips_mp4_only_codec_tag(
    tmp_path: Path, get_db_session: Callable[[], Session], container: str
) -> None:
    """The MP4-only hvc1 FourCC tag is dropped for non-MP4 containers."""
    _path, hour_10 = _single_hour_row(tmp_path, get_db_session, "cam_tag")
    seen_cmds: list[list[str]] = []
    with patch(
        "tns.domains.camera.hourly_compactor._run_ffmpeg_export",
        side_effect=_fake_export_into(seen_cmds),
    ):
        prepare_continuous_download(
            get_db_session,
            "cam_tag",
            int(hour_10.timestamp()),
            int((hour_10 + datetime.timedelta(hours=1)).timestamp()),
            requested_format="h265",
            stored_format="copy",
            utc_offset=datetime.timedelta(0),
            temp_dir=str(tmp_path / "tmp"),
            container=container,
        )
    cmd = seen_cmds[0]
    assert "libx265" in cmd
    assert "-tag:v" not in cmd


@pytest.mark.parametrize(
    ("requested_format", "probed"),
    [("h265", None), ("h265_plus", None), ("copy", "hevc")],
)
def test_avi_rejects_hevc_output(
    tmp_path: Path,
    get_db_session: Callable[[], Session],
    requested_format: str,
    probed: str | None,
) -> None:
    """AVI cannot hold HEVC, whether re-encoded or stream-copied."""
    _path, hour_10 = _single_hour_row(tmp_path, get_db_session, "cam_avi")
    with (
        patch(
            "tns.domains.camera.hourly_compactor._run_ffmpeg_export"
        ) as mock_export,
        patch(
            "tns.domains.camera.hourly_compactor._probe_video_codec",
            return_value=probed,
        ),
        pytest.raises(ValueError, match="HEVC"),
    ):
        prepare_continuous_download(
            get_db_session,
            "cam_avi",
            int(hour_10.timestamp()),
            int((hour_10 + datetime.timedelta(hours=1)).timestamp()),
            requested_format=requested_format,
            stored_format="copy",
            utc_offset=datetime.timedelta(0),
            temp_dir=str(tmp_path / "tmp"),
            container="avi",
        )
    mock_export.assert_not_called()


def test_instant_path_skipped_when_probe_disagrees_with_config(
    tmp_path: Path, get_db_session: Callable[[], Session]
) -> None:
    """Config says H.264 but the file is HEVC: transcode, never mislabel."""
    path_10, hour_10 = _single_hour_row(tmp_path, get_db_session, "cam_lie")
    seen_cmds: list[list[str]] = []
    with (
        patch(
            "tns.domains.camera.hourly_compactor._run_ffmpeg_export",
            side_effect=_fake_export_into(seen_cmds),
        ),
        patch(
            "tns.domains.camera.hourly_compactor._probe_video_codec",
            return_value="hevc",
        ),
    ):
        artifact = prepare_continuous_download(
            get_db_session,
            "cam_lie",
            int(hour_10.timestamp()),
            int((hour_10 + datetime.timedelta(hours=1)).timestamp()),
            requested_format="mp4",
            stored_format="mp4",
            utc_offset=datetime.timedelta(0),
            temp_dir=str(tmp_path / "tmp"),
        )
    assert artifact is not None
    assert artifact.file_path != path_10
    assert artifact.delete_after_send is True
    assert "libx264" in seen_cmds[0]


def test_instant_path_used_when_probe_matches_even_if_config_is_copy(
    tmp_path: Path, get_db_session: Callable[[], Session]
) -> None:
    """A native H.264 recording is served as-is for an H.264 MP4 request."""
    path_10, hour_10 = _single_hour_row(tmp_path, get_db_session, "cam_native")
    with (
        patch(
            "tns.domains.camera.hourly_compactor._run_ffmpeg_export"
        ) as mock_export,
        patch(
            "tns.domains.camera.hourly_compactor._probe_video_codec",
            return_value="h264",
        ),
    ):
        artifact = prepare_continuous_download(
            get_db_session,
            "cam_native",
            int(hour_10.timestamp()),
            int((hour_10 + datetime.timedelta(hours=1)).timestamp()),
            requested_format="mp4",
            stored_format="copy",
            utc_offset=datetime.timedelta(0),
            temp_dir=str(tmp_path / "tmp"),
        )
    mock_export.assert_not_called()
    assert artifact is not None
    assert artifact.file_path == path_10
    assert artifact.download_filename == "cam_native_2026-12-14_10-00_h264.mp4"


def test_copy_into_mkv_remuxes_without_reencoding(
    tmp_path: Path, get_db_session: Callable[[], Session]
) -> None:
    """Stream Copy into a non-MP4 container is a cheap remux, not the raw file."""
    path_10, hour_10 = _single_hour_row(tmp_path, get_db_session, "cam_remux")
    seen_cmds: list[list[str]] = []
    with patch(
        "tns.domains.camera.hourly_compactor._run_ffmpeg_export",
        side_effect=_fake_export_into(seen_cmds),
    ):
        artifact = prepare_continuous_download(
            get_db_session,
            "cam_remux",
            int(hour_10.timestamp()),
            int((hour_10 + datetime.timedelta(hours=1)).timestamp()),
            requested_format="copy",
            stored_format="copy",
            utc_offset=datetime.timedelta(0),
            temp_dir=str(tmp_path / "tmp"),
            container="mkv",
        )
    assert artifact is not None
    assert artifact.file_path != path_10
    assert artifact.download_filename == "cam_remux_2026-12-14_10-00_original.mkv"
    cmd = seen_cmds[0]
    assert cmd[cmd.index("-c:v") + 1] == "copy"
    assert cmd[cmd.index("-f") + 1] == "matroska"


def _hour_with_a_pause(ffmpeg_bin: str, path: Path) -> None:
    """Write 6 s of video, nothing for 10 minutes, and 6 s more, like old versions."""
    path.parent.mkdir(parents=True)
    later = "gte(T,6)*600/TB"
    sp.run(
        [ffmpeg_bin, "-v", "error"]
        + ["-f", "lavfi", "-i", "testsrc=duration=12:size=160x120:rate=10"]
        + ["-f", "lavfi", "-i", "sine=duration=12:sample_rate=16000"]
        + ["-vf", f"setpts='PTS+{later}'", "-af", f"asetpts='PTS+{later}'"]
        + ["-fps_mode", "passthrough", "-g", "20", "-c:v", "libx264"]
        + ["-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)],
        check=True,
    )


def _longest_picture(path: str) -> tuple[float, int]:
    """Return for how long a picture stands still, and the number of pictures."""
    times = sorted(
        float(line.strip(","))
        for line in sp.run(
            [find_ffprobe_binary() or "ffprobe", "-v", "error"]
            + ["-select_streams", "v", "-show_entries", "packet=pts_time"]
            + ["-of", "csv=p=0", path],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split()
    )
    return max(b - a for a, b in pairwise(times)), len(times)


@pytest.mark.parametrize("requested_format", ["copy", "mp4"])
@pytest.mark.parametrize(("start", "pictures"), [(0, 120), (4, 80)])
def test_pause_in_an_old_hour_is_left_out_of_downloads(
    tmp_path: Path,
    get_db_session: Callable[[], Session],
    requested_format: str,
    start: int,
    pictures: int,
) -> None:
    """Otherwise the video shows a picture that stands still for ten minutes."""
    ffmpeg_bin = find_ffmpeg_binary()
    if not ffmpeg_bin or not find_ffprobe_binary():
        pytest.skip("ffmpeg/ffprobe unavailable")
    base = datetime.datetime(2026, 12, 14, 10, 0, 0, tzinfo=datetime.timezone.utc)
    hour = tmp_path / "segments" / "2026-12-14_10-00.mp4"
    _hour_with_a_pause(ffmpeg_bin, hour)
    clip_start = base + datetime.timedelta(seconds=start)

    with get_db_session() as session:
        _insert_segment_row(
            session,
            camera_identifier="paused",
            tier_path=str(tmp_path),
            path=str(hour),
            orig_ctime=base,
            duration=612.0,
        )
        session.commit()
    artifact = prepare_continuous_download(
        get_db_session,
        "paused",
        int(clip_start.timestamp()),
        int(base.timestamp()) + 612,
        requested_format=requested_format,
        segments_folder=str(hour.parent),
        temp_dir=str(tmp_path / "tmp"),
    )
    assert artifact is not None

    camera = MagicMock()
    camera.segments_folder = str(hour.parent)
    camera.temp_segments_folder = str(tmp_path / "pieces")
    camera.config = {"recorder": {"ffmpeg_loglevel": "error"}}
    with patch("tns.domains.camera.fragmenter.TEMP_DIR", str(tmp_path / "clip")):
        clip = Fragmenter(MagicMock(), camera).concatenate_fragments(
            [Fragment(hour.name, str(hour), 612.0, base)],
            clip_start=clip_start,
            clip_end=base + datetime.timedelta(seconds=612),
        )
    assert isinstance(clip, str)
    for path in (artifact.file_path, clip):
        still, count = _longest_picture(path)
        assert still < 1.5
        # A copy begins at a keyframe, there is one every 20 pictures. An encoder makes
        # the frame rate even, and drops up to one picture per part for that.
        assert pictures - 2 <= count <= pictures + 20
