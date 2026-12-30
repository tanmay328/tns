"""Hourly single-file continuous recording compactor.

Merges completed hours of 5-second continuous segments into a single directly
playable ``YYYY-MM-DD_HH-00.mp4`` file per hour using zero-CPU FFmpeg stream
copy (``-c:v copy -c:a copy -movflags +faststart``), updating PostgreSQL and
removing the superseded 5-second files cleanly.

An hour becomes several files when the recorder was restarted, when there is a gap, and
when the format changed, for example because the sub stream was recorded for a while.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
import datetime
import itertools
import json
import logging
import math
import os
import re
import statistics
import subprocess as sp
import threading
from typing import TYPE_CHECKING, Any
import uuid

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from tns.components.storage.const import (
    TIER_CATEGORY_RECORDER,
    TIER_SUBCATEGORY_SEGMENTS,
)
from tns.components.storage.models import FILE_KEY_SEQUENCE, Files, FilesMeta
from tns.const import CAMERA_SEGMENT_DURATION, TEMP_DIR
from tns.domains.camera.const import CHUNKS_DIR_NAME
from tns.domains.camera.joining import (
    concat_list,
    join_in_one_size,
    join_pieces,
    split_by_format,
    split_into_runs,
)
from tns.domains.camera.mp4_fmp4 import (
    between_pauses_args,
    cuts_without_pauses,
    has_only_sound,
    read_joined_video,
    read_piece_clock,
)
from tns.helpers import utcnow
from tns.helpers.download_formats import (
    DEFAULT_DOWNLOAD_CONTAINER,
    DEFAULT_DOWNLOAD_FORMAT,
    DOWNLOAD_CONTAINER_PRESETS,
    H264_DOWNLOAD_FORMAT,
    can_hold,
)
from tns.helpers.export_proof import ZIP_TYPE, Video, write_zip
from tns.helpers.ffmpeg_progress import report_progress, run_ffmpeg
from tns.helpers.platform import (
    find_ffmpeg_binary,
    find_ffprobe_binary,
    hide_path,
)
from tns.helpers.recording_files import (
    INIT_FILENAME,
    INIT_FILENAMES,
    hourly_filename,
    init_filename,
    is_hourly_file,
    is_init_file,
    is_sub_stream_file,
)
from tns.helpers.video_encoder import NoVideoEncoderError, encode, h264_encoder

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Sequence

    from sqlalchemy.orm import Session

    from tns.helpers.video_encoder import VideoEncoder

LOGGER = logging.getLogger(__name__)

FFMPEG_COMPACT_TIMEOUT = 600
# The last pieces of an hour are saved a moment after it has ended.
JOIN_AFTER = datetime.timedelta(minutes=2)
# A joined file plays on after a gap, so all that follows is shown too early.
MAX_GAP_SECONDS = 10
# The fragmenter only corrects half a second or more, less comes from the encoder. If it
# is a lot more, the times mean something else.
_MIN_LATE_SECONDS = 0.5
_MAX_LATE_SECONDS = 30
# A recorder has to run this long before the times of its pieces are certain.
_SETTLED_SECONDS = 30
_MIN_SETTLED_PIECES = 3
# Every try reads the whole hour, and most likely fails for the same reason.
RETRY_AFTER = datetime.timedelta(hours=6)
# Folder, date, and hour of what could not be joined, and when that was tried
_FAILED_HOURS: dict[tuple[str, str, int], datetime.datetime] = {}
# Serialize hourly FFmpeg merges with continuous-segment deletes so Windows
# does not hit WinError 32 on .chunks files held open by concat/HLS demuxers.
SEGMENT_FILE_LOCK = threading.Lock()


def _resolve_utc_offset(utc_offset: datetime.timedelta | None) -> datetime.timedelta:
    """Return explicit UTC offset or fall back to the host's local UTC offset."""
    if utc_offset is not None:
        return utc_offset
    return datetime.datetime.now(
        datetime.timezone.utc
    ).astimezone().utcoffset() or datetime.timedelta(0)


def _ensure_utc(dt: datetime.datetime) -> datetime.datetime:
    """Normalize a naive or aware datetime into a UTC-aware datetime."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(datetime.timezone.utc)


def _norm_path(path: str) -> str:
    """Return a path in a form that can be compared."""
    return os.path.normcase(os.path.normpath(path))


def _ffmpeg_path(path: str) -> str:
    """Convert path separators for FFmpeg playlist and concat list inputs."""
    return path.replace("\\", "/")


def _safe_unlink(path: str) -> bool:
    """Remove a file from disk safely, never removing a header of the segments."""
    if not path or is_init_file(path):
        return False
    try:
        os.remove(path)
    except FileNotFoundError:
        return False
    except OSError as err:
        LOGGER.warning("Failed to remove file %s: %s", path, err)
        return False
    return True


def _is_valid_output(path: str) -> bool:
    """Return True if path exists on disk and has non-zero size."""
    try:
        return os.path.isfile(path) and os.path.getsize(path) > 0
    except OSError:
        return False


def _find_init_file(
    target_dir: str, segments_folder: str, filename: str = INIT_FILENAME
) -> str | None:
    """Locate the init file in target_dir, segments_folder, or their .chunks subdir."""
    for directory in (target_dir, segments_folder):
        if not directory:
            continue
        for candidate in (
            os.path.join(directory, CHUNKS_DIR_NAME, filename),
            os.path.join(directory, filename),
        ):
            if os.path.isfile(candidate):
                return candidate
    return None


def _merge_via_concat(
    ffmpeg_bin: str,
    rows: list[Files],
    target_dir: str,
    target_filename: str,
    tmp_path: str,
) -> bool:
    """Merge standalone MP4 files via FFmpeg concat demuxer stream copy."""
    concat_list_path = os.path.join(target_dir, f".{target_filename}.concat.tmp")
    try:
        with open(concat_list_path, "w", encoding="utf-8") as list_file:
            list_file.write(concat_list((row.path, row.duration) for row in rows))

        ffmpeg_cmd = [
            ffmpeg_bin,
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            concat_list_path,
            "-c:v",
            "copy",
            "-c:a",
            "copy",
            "-movflags",
            "+faststart",
            "-f",
            "mp4",
            "-y",
            tmp_path,
        ]
        proc = sp.run(
            ffmpeg_cmd,
            capture_output=True,
            timeout=FFMPEG_COMPACT_TIMEOUT,
            check=False,
        )
    except (OSError, sp.SubprocessError) as err:
        LOGGER.warning("Concat compaction failed for %s: %s", tmp_path, err)
        _safe_unlink(tmp_path)
        return False
    finally:
        _safe_unlink(concat_list_path)

    if proc.returncode == 0 and _is_valid_output(tmp_path):
        return True

    stderr_text = proc.stderr.decode("utf-8", errors="replace").strip()
    LOGGER.warning(
        "Concat compaction exited %s for %s: %s",
        proc.returncode,
        tmp_path,
        stderr_text,
    )
    _safe_unlink(tmp_path)
    return False


def _merge_bucket_to_tmp(
    rows: list[Files],
    target_dir: str,
    segments_folder: str,
    target_filename: str,
    tmp_path: str,
) -> bool:
    """Merge a part of an hour into tmp_path, and check that nothing is missing."""
    _safe_unlink(tmp_path)
    init_path = _find_init_file(
        target_dir, segments_folder, init_filename(rows[0].filename)
    )
    if join_pieces(
        [(row.path, row.duration) for row in rows],
        tmp_path,
        temp_dir=TEMP_DIR,
        init_path=init_path,
    ) and _holds_everything(tmp_path, rows, init_path):
        return True
    return _merge_via_concat(
        find_ffmpeg_binary() or "ffmpeg", rows, target_dir, target_filename, tmp_path
    ) and _holds_everything(tmp_path, rows, init_path)


def _count_frames(row: Files, init_path: str | None) -> int | None:
    """Return the number of frames in a piece, None if nobody knows.

    ``init_path`` is the header for a piece that does not have its own.
    """
    video = read_piece_clock(row.path) or read_joined_video(row.path)
    if video is None and init_path:
        video = read_piece_clock(row.path, init_path)
    return video.frames if video else None


def _holds_everything(path: str, rows: list[Files], init_path: str | None) -> bool:
    """Return if a joined file can take the place of its pieces, or delete it."""
    joined = read_joined_video(path)
    frames = [_count_frames(row, init_path) for row in rows]
    if joined and None not in frames:
        expected = sum(count for count in frames if count)
        if joined.frames >= expected and joined.shown_seconds >= joined.seconds * 0.99:
            return True
    LOGGER.warning("Not using %s: %s instead of the frames %s", path, joined, frames)
    _safe_unlink(path)
    return False


def _split_at_gaps(rows: list[Files]) -> list[list[Files]]:
    """Split pieces where others are missing."""
    parts = [[rows[0]]]
    for previous, row in itertools.pairwise(rows):
        passed = _ensure_utc(row.orig_ctime) - _ensure_utc(previous.orig_ctime)
        gap = passed.total_seconds() - (previous.duration or CAMERA_SEGMENT_DURATION)
        if abs(gap) > MAX_GAP_SECONDS:
            parts.append([row])
        else:
            parts[-1].append(row)
    return parts


def _kind_of_file(row: Files) -> tuple[bool, bool, bool]:
    """Return if a file is joined, if it holds the sub stream, and if a picture."""
    joined = is_hourly_file(row.filename)
    return (
        joined,
        is_sub_stream_file(row.filename),
        joined or not has_only_sound(row.path),
    )


def _split_hour(rows: list[Files]) -> list[tuple[list[Files], list[Files]]]:
    """Split the recording of an hour into parts that fit into one file each.

    A part ends where the stream or its format changes, where the recorder was started
    again, and where there is a gap. Files that are joined already stay as they are, so
    pieces that arrive late become a part of their own. So do pieces with only sound.

    Returns the files of every part, and all rows of the database that belong to it.
    """
    parts: list[list[Files]] = []
    for (joined, *_), group in itertools.groupby(
        _dedupe_existing_rows(rows), key=_kind_of_file
    ):
        if joined:
            parts += [[row] for row in group]
        else:
            for run in split_into_runs(group):
                parts += _split_at_gaps(run)
    if not parts:
        return []

    part_of = {row.filename: index for index, part in enumerate(parts) for row in part}
    rows_of: list[list[Files]] = [[] for _ in parts]
    index = 0
    for row in rows:
        # Rows without a usable file belong to whatever was recorded before
        index = part_of.get(row.filename, index)
        rows_of[index].append(row)
    return list(zip(parts, rows_of, strict=True))


def _iter_unjoined_parts(
    hours: dict[tuple[str, int], list[Files]], segments_folder: str
) -> Iterator[tuple[tuple[str, int], list[Files], list[Files], bool]]:
    """Yield the parts of completed hours that still consist of pieces.

    Yields the hour, the files and the rows of the part, and if it is the whole hour.
    """
    for hour, rows in sorted(hours.items()):
        if (segments_folder, *hour) in _FAILED_HOURS or all(
            is_hourly_file(row.filename) for row in rows
        ):
            continue
        parts = _split_hour(rows)
        for files, part_rows in parts:
            joined, _sub_stream, has_picture = _kind_of_file(files[0])
            # Sound alone can not be joined, and stays as it is
            if not joined and has_picture:
                yield hour, files, part_rows, len(parts) == 1


def _find_free_filename(
    start: datetime.datetime,
    *,
    sub_stream: bool,
    whole_hour: bool,
    directory: str,
    taken: set[str],
) -> str | None:
    """Return a name for joined pieces that no other joined file has."""
    for simple in (True, False) if whole_hour else (False,):
        name = hourly_filename(start, sub_stream=sub_stream, whole_hour=simple)
        if _norm_path(os.path.join(directory, name)) not in taken:
            return name
    return None


def _bucket_start_and_duration(
    rows: list[Files],
) -> tuple[datetime.datetime, float | None]:
    """Calculate earliest UTC orig_ctime and total duration for a bucket."""
    earliest = min(_ensure_utc(row.orig_ctime) for row in rows)
    total_duration = 0.0
    has_duration = False
    for row in rows:
        if row.duration is not None and row.duration > 0:
            total_duration += float(row.duration)
            has_duration = True
    if has_duration:
        return earliest, total_duration
    latest = max(_ensure_utc(row.orig_ctime) for row in rows)
    elapsed = (latest - earliest).total_seconds()
    fallback_dur = float(len(rows) * CAMERA_SEGMENT_DURATION)
    return earliest, elapsed if elapsed > 0 else fallback_dur


def _seconds_late(rows: list[Files]) -> float:
    """Return how much too late the start of the first joined piece was noted.

    Every piece tells when its recorder was started, and most of them are right. Over a
    slow network the first ones can be off by seconds, and later the clock of the
    recorder can run ahead for a while. After a gap, FFmpeg puts the first frame of a
    piece at the end of the piece before.
    """
    started: list[float] = []
    settled: list[float] = []
    for row in rows:
        clock = read_piece_clock(row.path)
        if clock is None:
            return 0.0
        started.append(_ensure_utc(row.orig_ctime).timestamp() - clock.first)
        if clock.first >= _SETTLED_SECONDS:
            settled.append(started[-1])
    late = started[0] - statistics.median_low(
        settled if len(settled) >= _MIN_SETTLED_PIECES else started
    )
    return late if _MIN_LATE_SECONDS <= abs(late) <= _MAX_LATE_SECONDS else 0.0


def _start_and_duration(
    path: str, rows: list[Files], utc_offset: datetime.timedelta
) -> tuple[datetime.datetime, float | None]:
    """Return when a file with joined pieces begins, and its length.

    The start of a piece is that of its picture. A joined file begins with its sound,
    which a recorder gets a little earlier.
    """
    start, duration = _bucket_start_and_duration(rows)
    joined = read_joined_video(path)
    if joined is None:
        return start, duration
    late = _seconds_late(rows)
    local = start + utc_offset
    into_hour = local - local.replace(minute=0, second=0, microsecond=0)
    # Recordings are listed under the hour in which they begin
    earlier = min(late + joined.begins_at, into_hour.total_seconds())
    return (
        start - datetime.timedelta(seconds=earlier),
        earlier - late + joined.seconds,
    )


def _dedupe_existing_rows(bucket_rows: list[Files]) -> list[Files]:
    """Return existing-on-disk rows ordered by orig_ctime with unique filenames."""
    existing: list[Files] = []
    seen_filenames: set[str] = set()
    for row in bucket_rows:
        if row.filename in seen_filenames:
            continue
        if os.path.isfile(row.path):
            seen_filenames.add(row.filename)
            existing.append(row)
    return existing


def _commit_compacted_row(
    get_session: Callable[[], Session],
    *,
    bucket_rows: list[Files],
    first_row: Files,
    camera_identifier: str,
    target_dir: str,
    target_filename: str,
    target_path: str,
    file_size: int,
    earliest_orig_ctime: datetime.datetime,
    total_duration: float | None,
) -> None:
    """Replace old segment DB rows with one consolidated hourly Files row."""
    norm_target = _norm_path(target_path)
    old_ids = [row.id for row in bucket_rows if _norm_path(row.path) != norm_target]
    with get_session() as session:
        session.execute(
            select(func.pg_advisory_xact_lock(func.hashtext(target_path)))
        )
        if old_ids:
            session.execute(delete(Files).where(Files.id.in_(old_ids)))

        upsert_stmt = (
            pg_insert(Files)
            .values(
                tier_id=first_row.tier_id,
                tier_path=first_row.tier_path,
                camera_identifier=camera_identifier,
                category=TIER_CATEGORY_RECORDER,
                subcategory=TIER_SUBCATEGORY_SEGMENTS,
                path=target_path,
                directory=target_dir,
                filename=target_filename,
                size=file_size,
                orig_ctime=earliest_orig_ctime,
                duration=total_duration,
                file_key=FILE_KEY_SEQUENCE.next_value(),
            )
            .on_conflict_do_update(
                index_elements=[Files.path],
                set_={
                    "tier_id": first_row.tier_id,
                    "tier_path": first_row.tier_path,
                    "directory": target_dir,
                    "filename": target_filename,
                    "size": file_size,
                    "orig_ctime": earliest_orig_ctime,
                    "duration": total_duration,
                },
            )
        )
        session.execute(upsert_stmt)
        session.commit()


def migrate_legacy_chunks_to_hidden_dir(
    get_session: Callable[[], Session],
    camera_identifier: str,
    segments_folder: str,
) -> int:
    """Move legacy top-level chunk files into .chunks/ and sync DB paths."""
    if not segments_folder or not os.path.isdir(segments_folder):
        return 0

    legacy_entries: list[tuple[str, str]] = []
    try:
        with os.scandir(segments_folder) as entries:
            for entry in entries:
                if not entry.is_file():
                    continue
                if entry.name.endswith((".mp4", ".m4s")) and not is_hourly_file(
                    entry.name
                ):
                    legacy_entries.append((entry.name, entry.path))
    except OSError:
        return 0

    if not legacy_entries:
        return 0

    chunks_dir = os.path.join(segments_folder, CHUNKS_DIR_NAME)
    os.makedirs(chunks_dir, exist_ok=True)
    hide_path(chunks_dir)

    moved_pairs: list[tuple[str, str]] = []
    for name, src_path in legacy_entries:
        dst_path = os.path.join(chunks_dir, name)
        try:
            if is_init_file(name) and os.path.exists(dst_path):
                _safe_unlink(src_path)
                continue
            if os.path.exists(dst_path):
                continue
            os.replace(src_path, dst_path)
            moved_pairs.append((src_path, dst_path))
        except OSError as err:
            LOGGER.debug("Skipping legacy chunk move %s: %s", src_path, err)

    if moved_pairs:
        try:
            with get_session() as session:
                for src_path, dst_path in moved_pairs:
                    session.execute(
                        update(Files)
                        .where(Files.camera_identifier == camera_identifier)
                        .where(Files.path == src_path)
                        .values(path=dst_path, directory=chunks_dir)
                    )
                session.commit()
        except Exception:  # pylint: disable=broad-except
            LOGGER.debug(
                "Could not update DB paths for %d migrated chunks in %s",
                len(moved_pairs),
                segments_folder,
                exc_info=True,
            )

    return len(moved_pairs)


def compact_completed_hours(
    get_session: Callable[[], Session],
    camera_identifier: str,
    segments_folder: str,
    utc_offset: datetime.timedelta | None = None,
    now: datetime.datetime | None = None,
    *,
    temporary_files_meta: dict[str, FilesMeta] | None = None,
) -> dict[str, int]:
    """Merge completed hours of segments into playable MP4 files.

    That is one file per hour, or one for each part of it, see ``_split_hour``.

    Args:
        get_session: Callable returning a SQLAlchemy database session.
        camera_identifier: Camera identifier to compact segments for.
        segments_folder: Default segments directory for the camera.
        utc_offset: Local timezone offset used for hourly bucketing and filenames.
            Defaults to the host system's local UTC offset.
        now: Current UTC datetime used to determine the active in-progress hour.
            Defaults to ``utcnow()``.
        temporary_files_meta: Optional ``Storage.temporary_files_meta`` dict used
            to seed metadata before atomic file replacement.

    Returns:
        Summary counts ``{"hours_compacted", "segments_merged", "files_removed"}``.
    """
    resolved_offset = _resolve_utc_offset(utc_offset)
    now_utc = _ensure_utc(now) if now is not None else utcnow()
    now_local = now_utc + resolved_offset - JOIN_AFTER
    current_bucket = (now_local.date().isoformat(), now_local.hour)
    for failed_hour, tried_at in list(_FAILED_HOURS.items()):
        if now_utc - tried_at >= RETRY_AFTER:
            del _FAILED_HOURS[failed_hour]

    stmt = (
        select(Files)
        .where(Files.camera_identifier == camera_identifier)
        .where(Files.category == TIER_CATEGORY_RECORDER)
        .where(Files.subcategory == TIER_SUBCATEGORY_SEGMENTS)
        .where(Files.filename.notin_(INIT_FILENAMES))
        .order_by(Files.orig_ctime.asc(), Files.tier_id.asc())
    )
    with get_session() as session:
        rows = list(session.execute(stmt).scalars().all())

    buckets: dict[tuple[str, int], list[Files]] = {}
    for row in rows:
        if is_init_file(row.filename) or is_init_file(row.path):
            continue
        local_dt = _ensure_utc(row.orig_ctime) + resolved_offset
        bucket_key = (local_dt.date().isoformat(), local_dt.hour)
        if bucket_key < current_bucket:
            buckets.setdefault(bucket_key, []).append(row)

    joined_paths = {
        _norm_path(row.path) for row in rows if is_hourly_file(row.filename)
    }
    hours_compacted = 0
    segments_merged = 0
    files_removed = 0

    for part in _iter_unjoined_parts(buckets, segments_folder):
        (date_str, hour), existing_rows, bucket_rows, whole_hour = part
        first_row = existing_rows[0]
        target_dir = first_row.directory or segments_folder
        if os.path.basename(target_dir) == CHUNKS_DIR_NAME:
            target_dir = os.path.dirname(target_dir) or segments_folder
        target_filename = _find_free_filename(
            _ensure_utc(first_row.orig_ctime) + resolved_offset,
            sub_stream=is_sub_stream_file(first_row.filename),
            whole_hour=whole_hour,
            directory=target_dir,
            taken=joined_paths,
        )
        if target_filename is None:
            LOGGER.warning(
                "Skipping hourly compaction for %s %s %02d:00; all names are taken",
                camera_identifier,
                date_str,
                hour,
            )
            _FAILED_HOURS[(segments_folder, date_str, hour)] = now_utc
            continue
        target_path = os.path.join(target_dir, target_filename)
        tmp_path = os.path.join(target_dir, f".{target_filename}.tmp")

        os.makedirs(target_dir, exist_ok=True)
        with SEGMENT_FILE_LOCK:
            if not _merge_bucket_to_tmp(
                existing_rows, target_dir, segments_folder, target_filename, tmp_path
            ):
                LOGGER.warning(
                    "Skipping hourly compaction for %s %s %02d:00; originals preserved",
                    camera_identifier,
                    date_str,
                    hour,
                )
                _FAILED_HOURS[(segments_folder, date_str, hour)] = now_utc
                continue

            earliest_orig_ctime, total_duration = _start_and_duration(
                tmp_path, existing_rows, resolved_offset
            )
            if temporary_files_meta is not None:
                temporary_files_meta[target_path] = FilesMeta(
                    orig_ctime=earliest_orig_ctime,
                    duration=total_duration,
                )

            try:
                os.replace(tmp_path, target_path)
                file_size = os.path.getsize(target_path)
            except OSError as err:
                LOGGER.error(
                    "Failed staging compacted hourly recording %s: %s",
                    target_path,
                    err,
                )
                _safe_unlink(tmp_path)
                if temporary_files_meta is not None:
                    temporary_files_meta.pop(target_path, None)
                continue

            _commit_compacted_row(
                get_session,
                bucket_rows=bucket_rows,
                first_row=first_row,
                camera_identifier=camera_identifier,
                target_dir=target_dir,
                target_filename=target_filename,
                target_path=target_path,
                file_size=file_size,
                earliest_orig_ctime=earliest_orig_ctime,
                total_duration=total_duration,
            )

            norm_target = _norm_path(target_path)
            joined_paths.add(norm_target)
            removed_paths: set[str] = set()
            for row in bucket_rows:
                norm_path = _norm_path(row.path)
                if norm_path == norm_target or norm_path in removed_paths:
                    continue
                removed_paths.add(norm_path)
                if _safe_unlink(row.path):
                    files_removed += 1

            hours_compacted += 1
            segments_merged += len(existing_rows)
            LOGGER.info(
                "Compacted %s %s %02d:00: merged %d segments into %s (%d bytes)",
                camera_identifier,
                date_str,
                hour,
                len(existing_rows),
                target_filename,
                file_size,
            )

    return {
        "hours_compacted": hours_compacted,
        "segments_merged": segments_merged,
        "files_removed": files_removed,
    }


DOWNLOAD_FORMAT_SUFFIXES: dict[str, str] = {
    DEFAULT_DOWNLOAD_FORMAT: "original",
    H264_DOWNLOAD_FORMAT: "h264",
}

# Stored continuous segments and hourly files are always fragmented/standard MP4,
# so only an MP4 download can be served straight from disk without remuxing.
STORED_RECORDING_MUXER = "mp4"
FFPROBE_CODEC_TIMEOUT = 5
_COPY_VIDEO = ("-c:v", "copy")


class DownloadCancelled(Exception):
    """Nobody waits for the download any more."""


@dataclass(frozen=True)
class ContinuousDownloadArtifact:
    """Resolved file path and download metadata for a continuous recording export."""

    file_path: str
    download_filename: str
    delete_after_send: bool
    content_type: str = "video/mp4"
    # The pictures are encoded again, not only put into another kind of file
    converted: bool = False
    # UTC epoch seconds of what is in it. Only set if the period needs several files
    period: tuple[float, float] | None = None


def _container_preset(container: str) -> dict[str, Any]:
    """Return the download container preset, falling back to the default."""
    return DOWNLOAD_CONTAINER_PRESETS.get(
        container, DOWNLOAD_CONTAINER_PRESETS[DEFAULT_DOWNLOAD_CONTAINER]
    )


def _container_output_args(container: str) -> list[str]:
    """Build FFmpeg muxer arguments for a download container preset."""
    preset = _container_preset(container)
    return [
        *[str(arg) for arg in preset.get("output_args", [])],
        "-f",
        str(preset["muxer"]),
    ]


def _probe_video_codec(path: str) -> str | None:
    """Return the first video stream's codec name via ffprobe, or None."""
    ffprobe_bin = find_ffprobe_binary() or "ffprobe"
    cmd = [
        ffprobe_bin,
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=codec_name",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        path,
    ]
    try:
        proc = sp.run(  # noqa: S603
            cmd,
            check=False,
            capture_output=True,
            timeout=FFPROBE_CODEC_TIMEOUT,
        )
    except (OSError, sp.SubprocessError):
        return None
    if proc.returncode != 0 or not proc.stdout:
        return None
    lines = proc.stdout.decode("utf-8", errors="ignore").strip().splitlines()
    codec = lines[0].strip().lower() if lines else ""
    return codec or None


def probe_video_info(path: str) -> dict[str, Any]:
    """Return codec, width, height and frame rate of the first video stream.

    Values that ffprobe cannot tell are left out.
    """
    ffprobe_bin = find_ffprobe_binary() or "ffprobe"
    cmd = [
        ffprobe_bin,
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=codec_name,width,height,avg_frame_rate",
        "-of",
        "json",
        path,
    ]
    try:
        proc = sp.run(  # noqa: S603
            cmd, check=False, capture_output=True, timeout=FFPROBE_CODEC_TIMEOUT
        )
        streams = json.loads(proc.stdout or b"{}").get("streams") or [{}]
    except (OSError, sp.SubprocessError, ValueError):
        return {}
    stream = streams[0] if isinstance(streams[0], dict) else {}
    info: dict[str, Any] = {}
    if isinstance(stream.get("codec_name"), str):
        info["codec"] = stream["codec_name"].lower()
    for name in ("width", "height"):
        if isinstance(stream.get(name), int) and stream[name] > 0:
            info[name] = stream[name]
    numerator, _, denominator = str(stream.get("avg_frame_rate") or "").partition("/")
    try:
        fps = float(numerator) / float(denominator or 1)
    except (ValueError, ZeroDivisionError):
        fps = 0.0
    if fps > 0:
        info["fps"] = round(fps, 3)
    return info


def _sanitize_download_filename(filename: str, extension: str = "mp4") -> str:
    """Return a header-safe download filename ending in the given extension."""
    ext = extension.lstrip(".").lower() or "mp4"
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", filename).strip("._")
    if not cleaned:
        return f"recording.{ext}"
    if not cleaned.lower().endswith(f".{ext}"):
        cleaned = f"{cleaned}.{ext}"
    return cleaned


def _build_download_filename(
    camera_identifier: str,
    rows: list[Files],
    utc_offset: datetime.timedelta,
    requested_format: str,
    *,
    req_start: datetime.datetime | None = None,
    is_subrange: bool = False,
    extension: str = "mp4",
) -> str:
    """Build a descriptive attachment filename for a downloaded continuous block."""
    if (
        not is_subrange
        and len(rows) == 1
        and is_hourly_file(rows[0].filename)
    ):
        stem = os.path.splitext(rows[0].filename)[0]
    elif is_subrange and req_start is not None:
        local_dt = req_start + utc_offset
        stem = local_dt.strftime("%Y-%m-%d_%H-%M")
    else:
        earliest_utc = min(_ensure_utc(row.orig_ctime) for row in rows)
        local_dt = earliest_utc + utc_offset
        stem = local_dt.strftime("%Y-%m-%d_%H-%M")
    suffix = DOWNLOAD_FORMAT_SUFFIXES.get(requested_format, "original")
    return _sanitize_download_filename(
        f"{camera_identifier}_{stem}_{suffix}", extension
    )


def _run_ffmpeg_export(
    ffmpeg_cmd: list[str],
    output_path: str,
    *,
    stdin_bytes: bytes | None = None,
) -> bool:
    """Execute FFmpeg export command and verify non-empty output file."""
    try:
        proc = run_ffmpeg(
            ffmpeg_cmd, output_path, stdin=stdin_bytes, timeout=FFMPEG_COMPACT_TIMEOUT
        )
        if proc is None:
            proc = sp.run(
                ffmpeg_cmd,
                input=stdin_bytes,
                capture_output=True,
                timeout=FFMPEG_COMPACT_TIMEOUT,
                check=False,
            )
    except (OSError, sp.SubprocessError) as err:
        LOGGER.warning("FFmpeg continuous download export failed: %s", err)
        _safe_unlink(output_path)
        return False

    if proc.returncode == 0 and _is_valid_output(output_path):
        return True

    stderr_text = proc.stderr.decode("utf-8", errors="replace").strip()
    LOGGER.debug(
        "FFmpeg continuous download export exited %s: %s",
        proc.returncode,
        stderr_text,
    )
    _safe_unlink(output_path)
    return False


def _transcode_single_file(
    ffmpeg_bin: str,
    source_path: str,
    video_args: Sequence[str],
    output_path: str,
    *,
    seek_offset: float | None = None,
    clip_duration: float | None = None,
    container: str = "mp4",
    has_pauses: bool = False,
) -> bool:
    """Transcode or trim a single MP4 recording into output_path using video_args."""
    input_args: list[str] = []
    if seek_offset is not None and seek_offset > 0:
        input_args.extend(["-ss", f"{seek_offset:.3f}"])
    trim_args: list[str] = []
    if clip_duration is not None and clip_duration > 0:
        trim_args.extend(["-t", f"{clip_duration:.3f}"])

    for audio_codec in ("copy", "aac"):
        cmd = [
            ffmpeg_bin,
            "-hide_banner",
            "-loglevel",
            "error",
            *input_args,
            "-i",
            source_path,
            *trim_args,
            *video_args,
            "-c:a",
            audio_codec,
            *(between_pauses_args(audio_codec) if has_pauses else ()),
            *_container_output_args(container),
            "-y",
            output_path,
        ]
        if _run_ffmpeg_export(cmd, output_path):
            return True
    return False


def _join_formats(
    ffmpeg_bin: str,
    runs: list[list[Files]],
    segments_folder: str,
    temp_dir: str,
    output_path: str,
    *,
    req_start: datetime.datetime,
    req_end: datetime.datetime,
    container: str,
) -> bool:
    """Convert a recording that changed its format, for example its picture size."""
    if h264_encoder(ffmpeg_bin) is None:
        raise NoVideoEncoderError
    parts: list[str] = []
    try:
        for rows in runs:
            part = os.path.join(temp_dir, f"tns_dl_part_{uuid.uuid4().hex}.mp4")
            parts.append(part)
            if not _merge_and_encode_multiple(
                ffmpeg_bin,
                rows,
                segments_folder,
                _COPY_VIDEO,
                temp_dir,
                part,
                req_start=req_start,
                req_end=req_end,
            ):
                return False
        return join_in_one_size(
            parts,
            output_path,
            output_args=_container_output_args(container),
        )
    finally:
        for part in parts:
            _safe_unlink(part)


def _is_compacted_or_multi_segment(row: Files) -> bool:
    """Return True if a Files row spans multiple segments or is an hourly MP4."""
    dur = float(row.duration or 0.0)
    return bool(
        is_hourly_file(row.filename) or dur > CAMERA_SEGMENT_DURATION * 4
    )


def _merge_and_encode_multiple(
    ffmpeg_bin: str,
    rows: list[Files],
    segments_folder: str,
    video_args: Sequence[str],
    temp_dir: str,
    output_path: str,
    *,
    req_start: datetime.datetime | None = None,
    req_end: datetime.datetime | None = None,
    container: str = "mp4",
) -> bool:
    """Merge multiple continuous segments into output_path with video_args."""
    init_path = _find_init_file(
        rows[0].directory or segments_folder,
        segments_folder,
        init_filename(rows[0].filename),
    )
    runs: list[list[Files]] = []
    for compacted, group in itertools.groupby(rows, key=_is_compacted_or_multi_segment):
        files = list(group)
        runs += [[row] for row in files] if compacted else split_into_runs(files)
    one_run = len(runs) == 1 and not _is_compacted_or_multi_segment(rows[0])
    if one_run and join_pieces(
        [(row.path, row.duration) for row in rows],
        output_path,
        temp_dir=temp_dir,
        init_path=init_path,
        video_args=video_args,
        audio_codecs=("copy", "aac"),
        output_args=_container_output_args(container),
    ):
        return True

    concat_list_path = os.path.join(
        temp_dir, f"tns_download_{uuid.uuid4().hex}.concat.txt"
    )
    temp_parts: list[str] = []
    try:
        inputs: list[tuple[str, float | None]] = []
        for run in runs:
            row = run[0]
            if (
                req_start is not None
                and req_end is not None
                and _is_compacted_or_multi_segment(row)
            ):
                row_start = _ensure_utc(row.orig_ctime)
                row_dur = max(
                    float(row.duration or CAMERA_SEGMENT_DURATION),
                    float(CAMERA_SEGMENT_DURATION),
                )
                row_end = row_start + datetime.timedelta(seconds=row_dur)
                trim_start = (req_start - row_start).total_seconds()
                trim_end = (row_end - req_end).total_seconds()
                overlap_start = max(req_start, row_start)
                overlap_end = min(req_end, row_end)
                cuts = cuts_without_pauses(
                    row.path,
                    max(0.0, trim_start),
                    max(1.0, (overlap_end - overlap_start).total_seconds()),
                )
                if (
                    trim_start > CAMERA_SEGMENT_DURATION * 2
                    or trim_end > CAMERA_SEGMENT_DURATION * 2
                    or len(cuts) > 1
                ):
                    for seek_offset, clip_duration in cuts:
                        tmp_part = os.path.join(
                            temp_dir, f"tns_dl_part_{uuid.uuid4().hex}.mp4"
                        )
                        temp_parts.append(tmp_part)
                        if not _transcode_single_file(
                            ffmpeg_bin,
                            row.path,
                            _COPY_VIDEO,
                            tmp_part,
                            seek_offset=seek_offset if seek_offset > 0 else None,
                            clip_duration=clip_duration,
                            has_pauses=len(cuts) > 1,
                        ):
                            return False
                        inputs.append((tmp_part, None))
                    continue
            pieces = [(piece.path, piece.duration) for piece in run]
            if len(run) > 1 and not one_run:
                tmp_part = os.path.join(temp_dir, f"tns_dl_part_{uuid.uuid4().hex}.mp4")
                temp_parts.append(tmp_part)
                if join_pieces(
                    pieces, tmp_part, temp_dir=temp_dir, init_path=init_path
                ):
                    pieces = [(tmp_part, None)]
            inputs += pieces

        with open(concat_list_path, "w", encoding="utf-8") as list_file:
            list_file.write(concat_list(inputs))
        for audio_codec in ("copy", "aac"):
            concat_cmd = [
                ffmpeg_bin,
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                concat_list_path,
                *video_args,
                "-c:a",
                audio_codec,
                *_container_output_args(container),
                "-y",
                output_path,
            ]
            if _run_ffmpeg_export(concat_cmd, output_path):
                return True
    finally:
        _safe_unlink(concat_list_path)
        for tmp_part in temp_parts:
            _safe_unlink(tmp_part)
    return False


@dataclass(frozen=True)
class _Request:
    """What somebody wants to download."""

    camera_identifier: str
    start: datetime.datetime
    end: datetime.datetime
    download_format: str
    container: str
    utc_offset: datetime.timedelta
    segments_folder: str
    temp_dir: str

    @property
    def preset(self) -> dict[str, Any]:
        """Return the type of the file."""
        return _container_preset(self.container)


def _seconds_of(row: Files) -> float:
    return max(
        float(row.duration or CAMERA_SEGMENT_DURATION), float(CAMERA_SEGMENT_DURATION)
    )


def _end_of(row: Files) -> datetime.datetime:
    return _ensure_utc(row.orig_ctime) + datetime.timedelta(seconds=_seconds_of(row))


def _real_end_of(row: Files) -> datetime.datetime:
    """Return when the video ends, also if it is shorter than usual."""
    return _ensure_utc(row.orig_ctime) + datetime.timedelta(
        seconds=float(row.duration or CAMERA_SEGMENT_DURATION)
    )


def _files_of_period(
    get_session: Callable[[], Session],
    camera_identifier: str,
    start: datetime.datetime,
    end: datetime.datetime,
) -> list[Files]:
    """Return the recorded files that hold a part of a period, the oldest first."""
    stmt = (
        select(Files)
        .where(Files.camera_identifier == camera_identifier)
        .where(Files.category == TIER_CATEGORY_RECORDER)
        .where(Files.subcategory == TIER_SUBCATEGORY_SEGMENTS)
        .where(Files.filename.notin_(INIT_FILENAMES))
        .where(Files.orig_ctime >= start - datetime.timedelta(hours=2))
        .where(Files.orig_ctime <= end)
        .order_by(Files.orig_ctime.asc(), Files.tier_id.asc())
    )
    with get_session() as session:
        candidate_rows = list(session.execute(stmt).scalars().all())
    if end <= start:
        end = end + datetime.timedelta(seconds=1)
    return _dedupe_existing_rows(
        [
            row
            for row in candidate_rows
            if _ensure_utc(row.orig_ctime) < end and _end_of(row) > start
        ]
    )


def recorded_parts(
    get_session: Callable[[], Session],
    camera_identifier: str,
    start_timestamp: int,
    end_timestamp: int,
) -> list[dict[str, Any]]:
    """Return the formats in a period, one entry for each file of an original download.

    ``codec`` is None if nobody can tell.
    """
    rows = _files_of_period(
        get_session,
        camera_identifier,
        datetime.datetime.fromtimestamp(start_timestamp, tz=datetime.timezone.utc),
        datetime.datetime.fromtimestamp(end_timestamp, tz=datetime.timezone.utc),
    )
    return [
        {
            "codec": _probe_video_codec(run[0].path),
            "sub_stream": is_sub_stream_file(run[0].filename),
        }
        for run in split_by_format(rows)
    ]


def _part_filename(request: _Request, run: list[Files]) -> str:
    """Return a name that sorts by time and tells the quality."""
    start = max(request.start, _ensure_utc(run[0].orig_ctime)) + request.utc_offset
    quality = "SD" if is_sub_stream_file(run[0].filename) else "HD"
    return _sanitize_download_filename(
        f"{request.camera_identifier}_{start:%Y-%m-%d_%H-%M-%S}_{quality}_"
        f"{DOWNLOAD_FORMAT_SUFFIXES[DEFAULT_DOWNLOAD_FORMAT]}",
        str(request.preset["extension"]),
    )


def _export_file(
    request: _Request,
    runs: list[list[Files]],
    on_progress: Callable[[float], None] | None,
) -> ContinuousDownloadArtifact:
    """Return one file with all runs, which is the recorded one if nothing changes."""
    rows = [row for run in runs for row in run]
    single = rows[0] if len(rows) == 1 else None
    seek_offset: float | None = None
    clip_duration: float | None = None
    if single is not None:
        row_start = _ensure_utc(single.orig_ctime)
        trim_start = (request.start - row_start).total_seconds()
        trim_end = (_end_of(single) - request.end).total_seconds()
        if max(trim_start, trim_end) > CAMERA_SEGMENT_DURATION * 2:
            seek_offset = max(0.0, trim_start)
            overlap = min(request.end, _end_of(single)) - max(request.start, row_start)
            clip_duration = max(1.0, overlap.total_seconds())
    is_subrange = clip_duration is not None
    # Hours that older versions joined show a pause as a picture that stands still
    has_pause = (
        single is not None
        and _is_compacted_or_multi_segment(single)
        and len(
            cuts_without_pauses(
                single.path, seek_offset or 0.0, clip_duration or math.inf
            )
        )
        > 1
    )

    # What already is H.264 only loses quality if it is converted once more
    converts = request.download_format == H264_DOWNLOAD_FORMAT and (
        len(runs) > 1 or _probe_video_codec(rows[0].path) != "h264"
    )
    extension = str(request.preset["extension"])
    content_type = str(request.preset["content_type"])
    download_filename = _build_download_filename(
        request.camera_identifier,
        rows,
        request.utc_offset,
        request.download_format,
        req_start=request.start,
        is_subrange=is_subrange,
        extension=extension,
    )
    if (
        single is not None
        and not has_pause
        and not is_subrange
        and not converts
        and request.preset["muxer"] == STORED_RECORDING_MUXER
    ):
        return ContinuousDownloadArtifact(
            file_path=single.path,
            download_filename=download_filename,
            delete_after_send=False,
            content_type=content_type,
        )

    os.makedirs(request.temp_dir, exist_ok=True)
    output_path = os.path.join(
        request.temp_dir, f"tns_download_{uuid.uuid4().hex}.{extension}"
    )
    ffmpeg_bin = find_ffmpeg_binary() or "ffmpeg"

    def write(video_args: Sequence[str]) -> bool:
        if single is not None and not has_pause:
            return _transcode_single_file(
                ffmpeg_bin,
                single.path,
                video_args,
                output_path,
                seek_offset=seek_offset,
                clip_duration=clip_duration,
                container=request.container,
            )
        return _merge_and_encode_multiple(
            ffmpeg_bin,
            rows,
            request.segments_folder,
            video_args,
            request.temp_dir,
            output_path,
            req_start=request.start,
            req_end=request.end,
            container=request.container,
        )

    def convert(encoder: VideoEncoder) -> bool:
        return write(encoder.args)

    seconds = (
        min(request.end, _real_end_of(rows[-1]))
        - max(request.start, _ensure_utc(rows[0].orig_ctime))
    ).total_seconds()
    ok = False
    try:
        with report_progress(output_path, seconds, on_progress):
            if len(runs) > 1:
                ok = _join_formats(
                    ffmpeg_bin,
                    runs,
                    request.segments_folder,
                    request.temp_dir,
                    output_path,
                    req_start=request.start,
                    req_end=request.end,
                    container=request.container,
                )
            else:
                ok = encode(ffmpeg_bin, convert) if converts else write(_COPY_VIDEO)
    finally:
        if not ok:
            _safe_unlink(output_path)
    if not ok:
        raise RuntimeError(
            f"Failed to export recording in format '{request.download_format}'"
        )
    return ContinuousDownloadArtifact(
        file_path=output_path,
        download_filename=download_filename,
        delete_after_send=True,
        content_type=content_type,
        converted=converts,
    )


def discard_download(files: Iterable[ContinuousDownloadArtifact]) -> None:
    """Delete what was only made for a download."""
    for file in files:
        if file.delete_after_send:
            _safe_unlink(file.file_path)


def _export_parts(
    request: _Request,
    runs: list[list[Files]],
    on_progress: Callable[[float], None] | None,
) -> list[ContinuousDownloadArtifact]:
    """Return one untouched file for each format that was recorded."""
    files: list[ContinuousDownloadArtifact] = []
    names: set[str] = set()

    def report(percent: float) -> None:
        if on_progress is not None:
            on_progress((100 * len(files) + percent) / len(runs))

    try:
        for run in runs:
            name = _part_filename(request, run)
            if name in names:
                stem, extension = os.path.splitext(name)
                name = f"{stem}_{len(names) + 1}{extension}"
            names.add(name)
            start = max(request.start, _ensure_utc(run[0].orig_ctime))
            end = min(request.end, _real_end_of(run[-1]))
            files.append(
                replace(
                    _export_file(request, [run], report),
                    download_filename=name,
                    period=(start.timestamp(), max(start, end).timestamp()),
                )
            )
    except BaseException:
        discard_download(files)
        raise
    return files


def prepare_download_files(
    get_session: Callable[[], Session],
    camera_identifier: str,
    start_timestamp: int,
    end_timestamp: int,
    *,
    requested_format: str = DEFAULT_DOWNLOAD_FORMAT,
    utc_offset: datetime.timedelta | None = None,
    segments_folder: str = "",
    temp_dir: str = TEMP_DIR,
    container: str = DEFAULT_DOWNLOAD_CONTAINER,
    on_progress: Callable[[float], None] | None = None,
) -> list[ContinuousDownloadArtifact]:
    """Return the files of a period, ready to be sent.

    The original is never converted. One file can not hold two formats, so a period in
    which the format changed, for example between main and sub stream, becomes several
    files. H.264 is always one file.

    Args:
        get_session: Callable returning a SQLAlchemy database session.
        camera_identifier: Target camera identifier.
        start_timestamp: Inclusive UTC epoch seconds start of block.
        end_timestamp: Inclusive UTC epoch seconds end of block.
        requested_format: One of ``VALID_DOWNLOAD_FORMATS``.
        utc_offset: Local timezone offset for generating the download filename.
        segments_folder: Optional camera segments directory for locating init.mp4.
        temp_dir: Scratch directory for temporary downloads.
        container: One of ``VALID_DOWNLOAD_CONTAINERS`` (file type to produce).
        on_progress: Called with the percentage while FFmpeg writes the files. It can
            raise ``DownloadCancelled`` to stop.

    Returns:
        The files, none if nothing was recorded in this period.

    Raises:
        ValueError: If the file type cannot hold the video as it was recorded.
        RuntimeError: If FFmpeg fails to produce a file, or can not convert.
    """
    request = _Request(
        camera_identifier,
        datetime.datetime.fromtimestamp(start_timestamp, tz=datetime.timezone.utc),
        datetime.datetime.fromtimestamp(end_timestamp, tz=datetime.timezone.utc),
        requested_format,
        container,
        _resolve_utc_offset(utc_offset),
        segments_folder,
        temp_dir,
    )
    rows = _files_of_period(
        get_session, camera_identifier, request.start, request.end
    )
    runs = split_by_format(rows) if len(rows) > 1 else [rows]
    if not runs or not runs[0]:
        return []
    if requested_format == H264_DOWNLOAD_FORMAT:
        return [_export_file(request, runs, on_progress)]

    if "only_codecs" in request.preset and not all(
        can_hold(container, _probe_video_codec(run[0].path)) for run in runs
    ):
        raise ValueError(
            f"{request.preset['label']} cannot hold this recording as it is. Use MKV "
            "or MP4 for the original, or choose H.264"
        )
    if len(runs) == 1:
        return [_export_file(request, runs, on_progress)]
    return _export_parts(request, runs, on_progress)


def zip_filename(files: Sequence[ContinuousDownloadArtifact]) -> str:
    """Return the name for a ZIP file with these files.

    Several parts are named after their quality, and their ZIP file has all of them.
    """
    stem = os.path.splitext(files[0].download_filename)[0]
    if len(files) > 1:
        stem = re.sub(r"_(?:HD|SD)(_[a-z0-9]+)$", r"\1", stem)
    return f"{stem}.zip"


def zip_download(
    files: Sequence[ContinuousDownloadArtifact], temp_dir: str = TEMP_DIR
) -> ContinuousDownloadArtifact:
    """Put several files into one ZIP file, and delete what was only made for it."""
    path = os.path.join(temp_dir, f"tns_download_{uuid.uuid4().hex}.zip")
    os.makedirs(temp_dir, exist_ok=True)
    try:
        write_zip(
            [Video(file.file_path, file.download_filename) for file in files], path
        )
    finally:
        discard_download(files)
    return ContinuousDownloadArtifact(
        file_path=path,
        download_filename=zip_filename(files),
        delete_after_send=True,
        content_type=ZIP_TYPE,
        converted=any(file.converted for file in files),
    )


def prepare_continuous_download(
    get_session: Callable[[], Session],
    camera_identifier: str,
    start_timestamp: int,
    end_timestamp: int,
    *,
    temp_dir: str = TEMP_DIR,
    **options: Any,
) -> ContinuousDownloadArtifact | None:
    """Return one file for a period: the video, or a ZIP file if it needs several.

    The options are those of ``prepare_download_files``.
    """
    files = prepare_download_files(
        get_session,
        camera_identifier,
        start_timestamp,
        end_timestamp,
        temp_dir=temp_dir,
        **options,
    )
    if len(files) > 1:
        return zip_download(files, temp_dir)
    return files[0] if files else None
