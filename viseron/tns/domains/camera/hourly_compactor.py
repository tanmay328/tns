"""Hourly single-file continuous recording compactor.

Merges completed hours of 5-second continuous segments into a single directly
playable ``YYYY-MM-DD_HH-00.mp4`` file per hour using zero-CPU FFmpeg stream
copy (``-c:v copy -c:a copy -movflags +faststart``), updating PostgreSQL and
removing the superseded 5-second files cleanly.
"""

from __future__ import annotations

import datetime
import logging
import os
import re
import subprocess as sp
from typing import TYPE_CHECKING

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from tns.components.storage.const import (
    TIER_CATEGORY_RECORDER,
    TIER_SUBCATEGORY_SEGMENTS,
)
from tns.components.storage.models import FILE_KEY_SEQUENCE, Files, FilesMeta
from tns.const import CAMERA_SEGMENT_DURATION
from tns.domains.camera.fragmenter import Fragment, generate_playlist
from tns.helpers import utcnow
from tns.helpers.platform import find_ffmpeg_binary

if TYPE_CHECKING:
    from collections.abc import Callable

    from sqlalchemy.orm import Session

LOGGER = logging.getLogger(__name__)

HOURLY_FILENAME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}_\d{2}-00\.mp4$")
INIT_SEGMENT_FILENAME = "init.mp4"
FFMPEG_COMPACT_TIMEOUT = 600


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


def _ffmpeg_path(path: str) -> str:
    """Convert path separators for FFmpeg playlist and concat list inputs."""
    return path.replace("\\", "/")


def _safe_unlink(path: str) -> bool:
    """Remove a file from disk safely, never removing init.mp4."""
    if not path or os.path.basename(path) == INIT_SEGMENT_FILENAME:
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


def _find_init_file(target_dir: str, segments_folder: str) -> str | None:
    """Locate init.mp4 in target_dir or segments_folder."""
    for directory in (target_dir, segments_folder):
        if not directory:
            continue
        candidate = os.path.join(directory, INIT_SEGMENT_FILENAME)
        if os.path.isfile(candidate):
            return candidate
    return None


def _merge_via_hls(
    ffmpeg_bin: str,
    rows: list[Files],
    init_path: str,
    tmp_path: str,
) -> bool:
    """Merge segments using an in-memory HLS playlist and FFmpeg stream copy."""
    fragments = [
        Fragment(
            filename=row.filename,
            path=_ffmpeg_path(row.path),
            duration=(
                float(row.duration)
                if row.duration is not None and row.duration > 0
                else float(CAMERA_SEGMENT_DURATION)
            ),
            creation_time=_ensure_utc(row.orig_ctime),
        )
        for row in rows
    ]
    playlist = generate_playlist(
        fragments,
        _ffmpeg_path(init_path),
        end=True,
        file_directive=True,
    )
    ffmpeg_cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "hls",
        "-protocol_whitelist",
        "file,pipe,fd",
        "-i",
        "-",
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
    try:
        proc = sp.run(
            ffmpeg_cmd,
            input=playlist.encode("utf-8"),
            capture_output=True,
            timeout=FFMPEG_COMPACT_TIMEOUT,
            check=False,
        )
    except (OSError, sp.SubprocessError) as err:
        LOGGER.debug("HLS compaction failed for %s: %s", tmp_path, err)
        _safe_unlink(tmp_path)
        return False

    if proc.returncode == 0 and _is_valid_output(tmp_path):
        return True

    stderr_text = proc.stderr.decode("utf-8", errors="replace").strip()
    LOGGER.debug(
        "HLS compaction exited %s for %s: %s", proc.returncode, tmp_path, stderr_text
    )
    _safe_unlink(tmp_path)
    return False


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
            for row in rows:
                escaped = _ffmpeg_path(row.path).replace("'", "'\\''")
                list_file.write(f"file '{escaped}'\n")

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
    """Merge an hour bucket into tmp_path via HLS first, then concat fallback."""
    _safe_unlink(tmp_path)
    ffmpeg_bin = find_ffmpeg_binary() or "ffmpeg"
    init_path = _find_init_file(target_dir, segments_folder)
    if init_path and _merge_via_hls(ffmpeg_bin, rows, init_path, tmp_path):
        return True
    return _merge_via_concat(ffmpeg_bin, rows, target_dir, target_filename, tmp_path)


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
    norm_target = os.path.normcase(os.path.normpath(target_path))
    old_ids = [
        row.id
        for row in bucket_rows
        if os.path.normcase(os.path.normpath(row.path)) != norm_target
    ]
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


def compact_completed_hours(
    get_session: Callable[[], Session],
    camera_identifier: str,
    segments_folder: str,
    utc_offset: datetime.timedelta | None = None,
    now: datetime.datetime | None = None,
    *,
    temporary_files_meta: dict[str, FilesMeta] | None = None,
) -> dict[str, int]:
    """Merge completed hours of segments into one playable MP4 file per hour.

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
    now_local = now_utc + resolved_offset
    current_bucket = (now_local.date().isoformat(), now_local.hour)

    stmt = (
        select(Files)
        .where(Files.camera_identifier == camera_identifier)
        .where(Files.category == TIER_CATEGORY_RECORDER)
        .where(Files.subcategory == TIER_SUBCATEGORY_SEGMENTS)
        .where(Files.filename != INIT_SEGMENT_FILENAME)
        .order_by(Files.orig_ctime.asc(), Files.tier_id.asc())
    )
    with get_session() as session:
        rows = list(session.execute(stmt).scalars().all())

    buckets: dict[tuple[str, int], list[Files]] = {}
    for row in rows:
        if (
            row.filename == INIT_SEGMENT_FILENAME
            or os.path.basename(row.path) == INIT_SEGMENT_FILENAME
        ):
            continue
        local_dt = _ensure_utc(row.orig_ctime) + resolved_offset
        bucket_key = (local_dt.date().isoformat(), local_dt.hour)
        buckets.setdefault(bucket_key, []).append(row)

    hours_compacted = 0
    segments_merged = 0
    files_removed = 0

    for date_str, hour in sorted(buckets.keys()):
        if (date_str, hour) >= current_bucket:
            continue

        bucket_rows = buckets[(date_str, hour)]
        if (
            len(bucket_rows) == 1
            and HOURLY_FILENAME_RE.match(bucket_rows[0].filename)
            and os.path.isfile(bucket_rows[0].path)
        ):
            continue

        existing_rows = _dedupe_existing_rows(bucket_rows)
        if not existing_rows:
            continue

        first_row = existing_rows[0]
        target_dir = first_row.directory or segments_folder
        target_filename = f"{date_str}_{hour:02d}-00.mp4"
        target_path = os.path.join(target_dir, target_filename)
        tmp_path = os.path.join(target_dir, f".{target_filename}.tmp")

        os.makedirs(target_dir, exist_ok=True)
        if not _merge_bucket_to_tmp(
            existing_rows, target_dir, segments_folder, target_filename, tmp_path
        ):
            LOGGER.warning(
                "Skipping hourly compaction for %s %s %02d:00; originals preserved",
                camera_identifier,
                date_str,
                hour,
            )
            continue

        earliest_orig_ctime, total_duration = _bucket_start_and_duration(existing_rows)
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
                "Failed staging compacted hourly recording %s: %s", target_path, err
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

        norm_target = os.path.normcase(os.path.normpath(target_path))
        removed_paths: set[str] = set()
        for row in bucket_rows:
            norm_path = os.path.normcase(os.path.normpath(row.path))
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
