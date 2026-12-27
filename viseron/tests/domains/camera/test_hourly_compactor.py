"""Tests for hourly single-file continuous recording compactor."""

from __future__ import annotations

import datetime
import json
import os
import shutil
import subprocess as sp
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import insert, select

from tns.components.storage import Storage
from tns.components.storage.config import StorageRoot
from tns.components.storage.const import (
    TIER_CATEGORY_RECORDER,
    TIER_SUBCATEGORY_SEGMENTS,
)
from tns.components.storage.models import Files
from tns.domains.camera.const import DOMAIN as CAMERA_DOMAIN
from tns.domains.camera.hourly_compactor import compact_completed_hours
from tns.helpers.platform import find_ffmpeg_binary, find_ffprobe_binary
from tns.helpers.recording_files import is_hourly_file

from tests.common import MockCamera

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from sqlalchemy.orm import Session

    from tests.conftest import MockTNS


def _generate_hls_standalone_segments(
    segments_dir: str,
    *,
    video_codec_args: list[str],
    num_segments: int,
    segment_seconds: int = 5,
    prefix: str = "seg",
) -> tuple[str, list[str]]:
    """Generate real fMP4 init.mp4 + standalone .mp4 segments via FFmpeg."""
    ffmpeg_bin = find_ffmpeg_binary() or "ffmpeg"
    tmp_hls_dir = os.path.join(segments_dir, f"_gen_{prefix}")
    os.makedirs(tmp_hls_dir, exist_ok=True)
    total_duration = num_segments * segment_seconds

    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"testsrc=duration={total_duration}:size=160x120:rate=10",
        "-f",
        "hls",
        "-hls_time",
        str(segment_seconds),
        "-hls_segment_type",
        "fmp4",
        "-hls_list_size",
        "0",
        "-hls_fmp4_init_filename",
        os.path.join(tmp_hls_dir, "init.mp4"),
        "-hls_segment_filename",
        os.path.join(tmp_hls_dir, f"{prefix}_%03d.m4s"),
        "-force_key_frames",
        f"expr:gte(t,n_forced*{segment_seconds})",
        *video_codec_args,
        os.path.join(tmp_hls_dir, "index.m3u8"),
    ]
    sp.run(cmd, check=True)

    init_src = os.path.join(tmp_hls_dir, "init.mp4")
    init_dst = os.path.join(segments_dir, "init.mp4")
    shutil.copyfile(init_src, init_dst)

    m4s_files = sorted(f for f in os.listdir(tmp_hls_dir) if f.endswith(".m4s"))
    assert len(m4s_files) >= num_segments

    mp4_paths: list[str] = []
    for idx, m4s_name in enumerate(m4s_files[:num_segments]):
        mp4_path = os.path.join(segments_dir, f"{prefix}_{idx:03d}.mp4")
        with (
            open(init_src, "rb") as init_f,
            open(os.path.join(tmp_hls_dir, m4s_name), "rb") as seg_f,
            open(mp4_path, "wb") as out_f,
        ):
            shutil.copyfileobj(init_f, out_f)
            shutil.copyfileobj(seg_f, out_f)
        mp4_paths.append(mp4_path)

    shutil.rmtree(tmp_hls_dir)
    return init_dst, mp4_paths


def _probe_video(path: str) -> dict:
    """Return ffprobe JSON stream + format metadata for a video file."""
    ffprobe_bin = find_ffprobe_binary() or "ffprobe"
    proc = sp.run(
        [
            ffprobe_bin,
            "-v",
            "error",
            "-show_entries",
            "stream=codec_name,codec_tag_string:format=duration,format_name",
            "-of",
            "json",
            path,
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


def _insert_file_row(
    session: Session,
    *,
    camera_identifier: str,
    tier_path: str,
    path: str,
    orig_ctime: datetime.datetime,
    duration: float = 5.0,
) -> None:
    """Insert a Files row representing a continuous segment."""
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
            size=os.path.getsize(path),
            duration=duration,
            orig_ctime=orig_ctime,
        )
    )


@pytest.mark.parametrize(
    ("codec_label", "codec_args", "expected_codec", "expected_tag"),
    [
        (
            "h264",
            ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"],
            "h264",
            "avc1",
        ),
        (
            "h265",
            [
                "-c:v",
                "libx265",
                "-preset",
                "ultrafast",
                "-crf",
                "28",
                "-tag:v",
                "hvc1",
            ],
            "hevc",
            "hvc1",
        ),
    ],
)
def test_compact_completed_hours_real_ffmpeg_h264_and_h265(
    tmp_path: Path,
    get_db_session: Callable[[], Session],
    codec_label: str,
    codec_args: list[str],
    expected_codec: str,
    expected_tag: str,
) -> None:
    """Past hour collapses into one playable MP4; current hour and init.mp4 stay."""
    camera_id = f"cam_{codec_label}"
    segments_dir = str(tmp_path / "segments" / camera_id)
    os.makedirs(segments_dir, exist_ok=True)

    # Generate 3 past-hour segments + 2 current-hour segments using real FFmpeg.
    init_path, all_segments = _generate_hls_standalone_segments(
        segments_dir,
        video_codec_args=codec_args,
        num_segments=5,
        segment_seconds=5,
        prefix=codec_label,
    )
    past_segments = all_segments[:3]
    current_segments = all_segments[3:5]

    utc_offset = datetime.timedelta(hours=5, minutes=30)
    # Local 2026-06-15 10:00:00 (+05:30) == UTC 2026-06-15 04:30:00
    past_hour_start = datetime.datetime(
        2026, 6, 15, 4, 30, 0, tzinfo=datetime.timezone.utc
    )
    # Local 2026-06-15 11:05:00 (+05:30) == UTC 2026-06-15 05:35:00 (in-progress)
    current_hour_start = datetime.datetime(
        2026, 6, 15, 5, 35, 0, tzinfo=datetime.timezone.utc
    )
    now_utc = datetime.datetime(2026, 6, 15, 5, 40, 0, tzinfo=datetime.timezone.utc)

    with get_db_session() as session:
        for idx, seg_path in enumerate(past_segments):
            _insert_file_row(
                session,
                camera_identifier=camera_id,
                tier_path=str(tmp_path),
                path=seg_path,
                orig_ctime=past_hour_start + datetime.timedelta(seconds=idx * 5),
                duration=5.0,
            )
        for idx, seg_path in enumerate(current_segments):
            _insert_file_row(
                session,
                camera_identifier=camera_id,
                tier_path=str(tmp_path),
                path=seg_path,
                orig_ctime=current_hour_start + datetime.timedelta(seconds=idx * 5),
                duration=5.0,
            )
        session.commit()

    stats = compact_completed_hours(
        get_db_session,
        camera_id,
        segments_dir,
        utc_offset=utc_offset,
        now=now_utc,
    )
    assert stats == {
        "hours_compacted": 1,
        "segments_merged": len(past_segments),
        "files_removed": len(past_segments),
    }

    expected_filename = "2026-06-15_10-00.mp4"
    expected_path = os.path.join(segments_dir, expected_filename)
    assert is_hourly_file(expected_filename)
    assert os.path.isfile(expected_path)
    assert os.path.getsize(expected_path) > 0

    # Verify codec and playability with real ffprobe.
    probe = _probe_video(expected_path)
    video_streams = [s for s in probe["streams"] if "codec_name" in s]
    assert video_streams[0]["codec_name"] == expected_codec
    assert video_streams[0]["codec_tag_string"] == expected_tag
    assert float(probe["format"]["duration"]) >= 12.0

    # Old 5-second files from past hour deleted from disk; init.mp4 + live untouched.
    for old_path in past_segments:
        assert not os.path.exists(old_path)
    assert os.path.isfile(init_path)
    for live_path in current_segments:
        assert os.path.isfile(live_path)

    # Verify DB rows: 1 compacted hourly row + 2 current-hour rows.
    with get_db_session() as session:
        db_rows = (
            session.execute(
                select(Files)
                .where(Files.camera_identifier == camera_id)
                .order_by(Files.orig_ctime.asc())
            )
            .scalars()
            .all()
        )
    assert [r.filename for r in db_rows] == [
        expected_filename,
        os.path.basename(current_segments[0]),
        os.path.basename(current_segments[1]),
    ]
    assert db_rows[0].size == os.path.getsize(expected_path)
    assert db_rows[0].duration == pytest.approx(15.0, abs=0.2)
    assert db_rows[0].orig_ctime == past_hour_start

    # Second run is a clean idempotent no-op.
    second_stats = compact_completed_hours(
        get_db_session,
        camera_id,
        segments_dir,
        utc_offset=utc_offset,
        now=now_utc,
    )
    assert second_stats == {
        "hours_compacted": 0,
        "segments_merged": 0,
        "files_removed": 0,
    }


def test_compact_completed_hours_concat_fallback_without_init(
    tmp_path: Path, get_db_session: Callable[[], Session]
) -> None:
    """When init.mp4 is absent, compactor falls back cleanly to FFmpeg concat."""
    camera_id = "cam_no_init"
    segments_dir = str(tmp_path / "segments" / camera_id)
    os.makedirs(segments_dir, exist_ok=True)

    init_path, segments = _generate_hls_standalone_segments(
        segments_dir,
        video_codec_args=["-c:v", "libx264", "-preset", "ultrafast"],
        num_segments=2,
        segment_seconds=5,
        prefix="noinit",
    )
    os.remove(init_path)
    assert not os.path.exists(init_path)

    past_start = datetime.datetime(2026, 6, 15, 2, 0, 0, tzinfo=datetime.timezone.utc)
    now_utc = datetime.datetime(2026, 6, 15, 4, 0, 0, tzinfo=datetime.timezone.utc)
    with get_db_session() as session:
        for idx, seg_path in enumerate(segments):
            _insert_file_row(
                session,
                camera_identifier=camera_id,
                tier_path=str(tmp_path),
                path=seg_path,
                orig_ctime=past_start + datetime.timedelta(seconds=idx * 5),
                duration=5.0,
            )
        session.commit()

    stats = compact_completed_hours(
        get_db_session,
        camera_id,
        segments_dir,
        utc_offset=datetime.timedelta(0),
        now=now_utc,
    )
    assert stats == {"hours_compacted": 1, "segments_merged": 2, "files_removed": 2}
    compacted_path = os.path.join(segments_dir, "2026-06-15_02-00.mp4")
    assert os.path.isfile(compacted_path)
    probe = _probe_video(compacted_path)
    assert probe["streams"][0]["codec_name"] == "h264"
    assert not any(f.endswith(".tmp") for f in os.listdir(segments_dir))


def test_compact_completed_hours_preserves_originals_on_merge_failure(
    tmp_path: Path, get_db_session: Callable[[], Session]
) -> None:
    """If FFmpeg merge fails, temp files are cleaned and originals stay intact."""
    camera_id = "cam_corrupt"
    segments_dir = str(tmp_path / "segments" / camera_id)
    os.makedirs(segments_dir, exist_ok=True)

    bad_seg = os.path.join(segments_dir, "1700000000.mp4")
    with open(bad_seg, "wb") as handle:
        handle.write(b"not-a-valid-mp4-stream")

    past_start = datetime.datetime(2026, 6, 15, 1, 0, 0, tzinfo=datetime.timezone.utc)
    now_utc = datetime.datetime(2026, 6, 15, 4, 0, 0, tzinfo=datetime.timezone.utc)
    with get_db_session() as session:
        _insert_file_row(
            session,
            camera_identifier=camera_id,
            tier_path=str(tmp_path),
            path=bad_seg,
            orig_ctime=past_start,
            duration=5.0,
        )
        session.commit()

    stats = compact_completed_hours(
        get_db_session,
        camera_id,
        segments_dir,
        utc_offset=datetime.timedelta(0),
        now=now_utc,
    )
    assert stats == {"hours_compacted": 0, "segments_merged": 0, "files_removed": 0}
    assert os.path.isfile(bad_seg)
    assert not any(f.endswith(".tmp") for f in os.listdir(segments_dir))


def test_storage_compact_all_cameras_lock_and_scheduling(
    tmp_path: Path, vis: MockTNS
) -> None:
    """Storage schedules compaction safely and skips overlapping runs via lock."""
    with patch("tns.components.storage.CleanupManager"):
        storage = Storage(vis, StorageRoot().storage)

    storage._get_session = MagicMock()
    cam = MockCamera(identifier="cam_sched")
    cam.segments_folder = str(tmp_path / "segments" / "cam_sched")
    vis.get_registered_identifiers = MagicMock(return_value={"cam_sched": cam})

    with patch(
        "tns.components.storage.compact_completed_hours",
        return_value={"hours_compacted": 1, "segments_merged": 3, "files_removed": 3},
    ) as mock_compact:
        res = storage.compact_all_cameras()
        assert res == {
            "cam_sched": {
                "hours_compacted": 1,
                "segments_merged": 3,
                "files_removed": 3,
            }
        }
        mock_compact.assert_called_once()

        # Overlapping call while lock is held skips cleanly without calling compactor.
        mock_compact.reset_mock()
        assert storage._hourly_compaction_lock.acquire(blocking=False)
        try:
            assert storage.compact_all_cameras() == {}
            mock_compact.assert_not_called()
        finally:
            storage._hourly_compaction_lock.release()

    # Scheduling works with mocked/unstarted scheduler without raising.
    storage._schedule_hourly_compaction()
    assert vis.get_registered_identifiers.call_args[0][0] == CAMERA_DOMAIN


def test_find_init_file_checks_hidden_chunks_subdir(tmp_path: Path) -> None:
    """_find_init_file locates init.mp4 inside .chunks/ as well as root."""
    from tns.domains.camera.hourly_compactor import _find_init_file  # noqa: PLC0415

    segments_dir = tmp_path / "segments" / "cam1"
    chunks_dir = segments_dir / ".chunks"
    chunks_dir.mkdir(parents=True)
    init_file = chunks_dir / "init.mp4"
    init_file.write_bytes(b"INIT")

    assert _find_init_file(str(segments_dir), str(segments_dir)) == str(init_file)


def test_migrate_legacy_chunks_to_hidden_dir(tmp_path: Path) -> None:
    """Legacy 5s chunks and init.mp4 move into .chunks/; hourly MP4s stay put."""
    from tns.domains.camera.hourly_compactor import (  # noqa: PLC0415
        migrate_legacy_chunks_to_hidden_dir,
    )

    segments_dir = tmp_path / "segments" / "cam1"
    segments_dir.mkdir(parents=True)
    hourly_file = segments_dir / "2026-12-11_16-00.mp4"
    hourly_file.write_bytes(b"HOURLY")
    chunk_file = segments_dir / "20261211170003.mp4"
    chunk_file.write_bytes(b"CHUNK")
    init_file = segments_dir / "init.mp4"
    init_file.write_bytes(b"INIT")

    session = MagicMock()
    session_cm = MagicMock()
    session_cm.__enter__.return_value = session
    session_cm.__exit__.return_value = False

    moved = migrate_legacy_chunks_to_hidden_dir(
        lambda: session_cm, "cam1", str(segments_dir)
    )
    assert moved == 2
    assert hourly_file.is_file()
    assert not chunk_file.exists()
    assert not init_file.exists()
    assert (segments_dir / ".chunks" / "20261211170003.mp4").is_file()
    assert (segments_dir / ".chunks" / "init.mp4").is_file()
    assert session.execute.call_count == 2
    session.commit.assert_called_once()


def test_pieces_with_only_sound_are_kept_and_the_others_joined(
    tmp_path: Path, get_db_session: Callable[[], Session]
) -> None:
    """A recorder without a picture must not keep the rest of the hour in pieces."""
    segments_dir = str(tmp_path / "segments" / "cam_sound")
    os.makedirs(segments_dir)
    _init, pieces = _generate_hls_standalone_segments(
        segments_dir,
        video_codec_args=["-c:v", "libx264", "-preset", "ultrafast"],
        num_segments=4,
    )
    sound = []
    for index in range(2):
        path = os.path.join(segments_dir, f"sound_{index}.mp4")
        sp.run(
            [find_ffmpeg_binary() or "ffmpeg", "-v", "error", "-f", "lavfi"]
            + ["-i", "sine=duration=5", "-c:a", "aac"]
            + ["-movflags", "frag_keyframe+empty_moov+default_base_moof", path],
            check=True,
        )
        sound.append(path)
    start = datetime.datetime(2026, 6, 15, 4, 30, tzinfo=datetime.timezone.utc)
    with get_db_session() as session:
        for index, path in enumerate([*pieces[:2], *sound, *pieces[2:]]):
            _insert_file_row(
                session,
                camera_identifier="cam_sound",
                tier_path=str(tmp_path),
                path=path,
                orig_ctime=start + datetime.timedelta(seconds=5 * index),
            )
        session.commit()

    def compact() -> list[str]:
        compact_completed_hours(
            get_db_session,
            "cam_sound",
            segments_dir,
            utc_offset=datetime.timedelta(hours=5, minutes=30),
            now=start + datetime.timedelta(hours=2),
        )
        with get_db_session() as session:
            return list(session.scalars(select(Files.path).order_by(Files.orig_ctime)))

    paths = compact()
    assert [path for path in paths if path in sound] == sound
    joined = [path for path in paths if path not in sound]
    assert len(joined) == 2
    assert all(os.path.isfile(path) for path in paths)
    assert not any(os.path.exists(path) for path in pieces)
    # The next look has nothing left to do
    assert compact() == paths
