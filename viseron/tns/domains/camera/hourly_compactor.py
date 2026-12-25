"""Hourly single-file continuous recording compactor.

Merges completed hours of 5-second continuous segments into a single directly
playable ``YYYY-MM-DD_HH-00.mp4`` file per hour using zero-CPU FFmpeg stream
copy (``-c:v copy -c:a copy -movflags +faststart``), updating PostgreSQL and
removing the superseded 5-second files cleanly.
"""

from __future__ import annotations

from dataclasses import dataclass
import datetime
import logging
import os
import re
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
from tns.domains.camera.fragmenter import Fragment, generate_playlist
from tns.helpers import utcnow
from tns.helpers.platform import (
    find_ffmpeg_binary,
    find_ffprobe_binary,
    hide_path,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from sqlalchemy.orm import Session

LOGGER = logging.getLogger(__name__)

HOURLY_FILENAME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}_\d{2}-00\.mp4$")
INIT_SEGMENT_FILENAME = "init.mp4"
FFMPEG_COMPACT_TIMEOUT = 600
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
    """Locate init.mp4 in target_dir, segments_folder, or their .chunks subdir."""
    for directory in (target_dir, segments_folder):
        if not directory:
            continue
        for candidate in (
            os.path.join(directory, CHUNKS_DIR_NAME, INIT_SEGMENT_FILENAME),
            os.path.join(directory, INIT_SEGMENT_FILENAME),
        ):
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
                if entry.name == INIT_SEGMENT_FILENAME or (
                    entry.name.endswith((".mp4", ".m4s"))
                    and not HOURLY_FILENAME_RE.match(entry.name)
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
            if name == INIT_SEGMENT_FILENAME and os.path.exists(dst_path):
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
        if os.path.basename(target_dir) == CHUNKS_DIR_NAME:
            target_dir = os.path.dirname(target_dir) or segments_folder
        target_filename = f"{date_str}_{hour:02d}-00.mp4"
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
                continue

            earliest_orig_ctime, total_duration = _bucket_start_and_duration(
                existing_rows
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


DOWNLOAD_FORMAT_SUFFIXES: dict[str, str] = {
    "copy": "original",
    "mp4": "h264",
    "h265": "h265",
    "h265_plus": "h265_plus",
}

# Stored continuous segments and hourly files are always fragmented/standard MP4,
# so only an MP4 download can be served straight from disk without remuxing.
STORED_RECORDING_MUXER = "mp4"
FFPROBE_CODEC_TIMEOUT = 5

_ENCODER_CODEC_FAMILY: dict[str, str] = {
    "libx264": "h264",
    "h264": "h264",
    "libx265": "hevc",
    "hevc": "hevc",
    "h265": "hevc",
}


@dataclass(frozen=True)
class ContinuousDownloadArtifact:
    """Resolved file path and download metadata for a continuous recording export."""

    file_path: str
    download_filename: str
    delete_after_send: bool
    content_type: str = "video/mp4"


def _container_preset(container: str) -> dict[str, Any]:
    """Return the download container preset, falling back to the default."""
    from tns.helpers.recording_config import (  # noqa: PLC0415
        DEFAULT_DOWNLOAD_CONTAINER,
        DOWNLOAD_CONTAINER_PRESETS,
    )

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


def _strip_arg_pairs(args: list[str], flag: str) -> list[str]:
    """Remove every ``flag value`` pair from an FFmpeg argument list."""
    stripped: list[str] = []
    idx = 0
    while idx < len(args):
        if args[idx] == flag and idx + 1 < len(args):
            idx += 2
            continue
        stripped.append(args[idx])
        idx += 1
    return stripped


def _video_codec_args(requested_format: str, container: str = "mp4") -> list[str]:
    """Build FFmpeg video encoder arguments for a recording format preset."""
    from tns.helpers.recording_config import (  # noqa: PLC0415
        DEFAULT_RECORDING_FORMAT,
        RECORDING_FORMAT_PRESETS,
    )

    preset = RECORDING_FORMAT_PRESETS.get(
        requested_format, RECORDING_FORMAT_PRESETS[DEFAULT_RECORDING_FORMAT]
    )
    codec = preset.get("codec")
    if not codec:
        return ["-c:v", "copy"]
    args = [str(arg) for arg in preset.get("output_args", [])]
    # FourCC tags such as hvc1 are MP4/MOV-only; other muxers reject them.
    if _container_preset(container)["muxer"] != STORED_RECORDING_MUXER:
        args = _strip_arg_pairs(args, "-tag:v")
    return ["-c:v", str(codec), *args]


def _format_output_codec(requested_format: str) -> str | None:
    """Return the codec family a format preset encodes to, or None for copy."""
    from tns.helpers.recording_config import RECORDING_FORMAT_PRESETS  # noqa: PLC0415

    preset = RECORDING_FORMAT_PRESETS.get(requested_format) or {}
    codec = preset.get("codec")
    if not codec:
        return None
    return _ENCODER_CODEC_FAMILY.get(str(codec).lower())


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


def _can_serve_original(
    requested_format: str, stored_format: str, source_codec: str | None
) -> bool:
    """Return True when the stored file already is the requested codec."""
    if requested_format == "copy":
        return True
    target_codec = _format_output_codec(requested_format)
    if target_codec is None or source_codec != target_codec:
        return False
    # H.265 vs H.265+ is indistinguishable by probing; trust the config only here.
    if requested_format == "h265_plus":
        return stored_format == "h265_plus"
    return True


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
        and HOURLY_FILENAME_RE.match(rows[0].filename)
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
    video_args: list[str],
    output_path: str,
    *,
    seek_offset: float | None = None,
    clip_duration: float | None = None,
    container: str = "mp4",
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
            *_container_output_args(container),
            "-y",
            output_path,
        ]
        if _run_ffmpeg_export(cmd, output_path):
            return True
    return False


def _is_compacted_or_multi_segment(row: Files) -> bool:
    """Return True if a Files row spans multiple segments or is an hourly MP4."""
    dur = float(row.duration or 0.0)
    return bool(
        HOURLY_FILENAME_RE.match(row.filename) or dur > CAMERA_SEGMENT_DURATION * 4
    )


def _merge_and_encode_multiple(
    ffmpeg_bin: str,
    rows: list[Files],
    segments_folder: str,
    video_args: list[str],
    temp_dir: str,
    output_path: str,
    *,
    req_start: datetime.datetime | None = None,
    req_end: datetime.datetime | None = None,
    container: str = "mp4",
) -> bool:
    """Merge multiple continuous segments into output_path with video_args."""
    has_compacted = any(_is_compacted_or_multi_segment(row) for row in rows)
    first_dir = rows[0].directory or segments_folder
    init_path = _find_init_file(first_dir, segments_folder)
    if init_path and not has_compacted:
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
        ).encode("utf-8")
        for audio_codec in ("copy", "aac"):
            hls_cmd = [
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
                *video_args,
                "-c:a",
                audio_codec,
                *_container_output_args(container),
                "-y",
                output_path,
            ]
            if _run_ffmpeg_export(hls_cmd, output_path, stdin_bytes=playlist):
                return True

    concat_list_path = os.path.join(
        temp_dir, f"tns_download_{uuid.uuid4().hex}.concat.txt"
    )
    temp_parts: list[str] = []
    try:
        input_paths: list[str] = []
        for row in rows:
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
                if (
                    trim_start > CAMERA_SEGMENT_DURATION * 2
                    or trim_end > CAMERA_SEGMENT_DURATION * 2
                ):
                    seek_offset = max(0.0, trim_start)
                    overlap_start = max(req_start, row_start)
                    overlap_end = min(req_end, row_end)
                    clip_duration = max(
                        1.0, (overlap_end - overlap_start).total_seconds()
                    )
                    tmp_part = os.path.join(
                        temp_dir, f"tns_dl_part_{uuid.uuid4().hex}.mp4"
                    )
                    temp_parts.append(tmp_part)
                    if not _transcode_single_file(
                        ffmpeg_bin,
                        row.path,
                        ["-c:v", "copy"],
                        tmp_part,
                        seek_offset=seek_offset if seek_offset > 0 else None,
                        clip_duration=clip_duration,
                    ):
                        return False
                    input_paths.append(tmp_part)
                    continue
            input_paths.append(row.path)

        with open(concat_list_path, "w", encoding="utf-8") as list_file:
            for input_path in input_paths:
                escaped = _ffmpeg_path(input_path).replace("'", "'\\''")
                list_file.write(f"file '{escaped}'\n")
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


def prepare_continuous_download(
    get_session: Callable[[], Session],
    camera_identifier: str,
    start_timestamp: int,
    end_timestamp: int,
    *,
    requested_format: str = "copy",
    stored_format: str = "copy",
    utc_offset: datetime.timedelta | None = None,
    segments_folder: str = "",
    temp_dir: str = TEMP_DIR,
    container: str = "mp4",
) -> ContinuousDownloadArtifact | None:
    """Resolve or transcode a continuous recording block for download.

    Uses zero-CPU direct file streaming when a single stored MP4 already is the
    requested codec (verified with ffprobe, not assumed from the camera config)
    and an MP4 is requested. Otherwise invokes FFmpeg using
    ``RECORDING_FORMAT_PRESETS`` for the codec and ``DOWNLOAD_CONTAINER_PRESETS``
    for the container when transcoding, remuxing or segment merging is needed.

    Args:
        get_session: Callable returning a SQLAlchemy database session.
        camera_identifier: Target camera identifier.
        start_timestamp: Inclusive UTC epoch seconds start of block.
        end_timestamp: Inclusive UTC epoch seconds end of block.
        requested_format: One of ``VALID_RECORDING_FORMATS``.
        stored_format: The camera's configured recording format preset.
        utc_offset: Local timezone offset for generating the download filename.
        segments_folder: Optional camera segments directory for locating init.mp4.
        temp_dir: Scratch directory for temporary transcoded downloads.
        container: One of ``VALID_DOWNLOAD_CONTAINERS`` (file type to produce).

    Returns:
        ``ContinuousDownloadArtifact`` when matching footage exists, or ``None``
        if no segments were found on disk for the requested window.

    Raises:
        ValueError: If the container cannot hold the resulting video codec.
        RuntimeError: If FFmpeg fails to produce the requested output file.
    """
    resolved_offset = _resolve_utc_offset(utc_offset)
    req_start = datetime.datetime.fromtimestamp(
        start_timestamp, tz=datetime.timezone.utc
    )
    req_end = datetime.datetime.fromtimestamp(
        end_timestamp, tz=datetime.timezone.utc
    )
    lookback_start_dt = req_start - datetime.timedelta(hours=2)
    end_dt = req_end

    stmt = (
        select(Files)
        .where(Files.camera_identifier == camera_identifier)
        .where(Files.category == TIER_CATEGORY_RECORDER)
        .where(Files.subcategory == TIER_SUBCATEGORY_SEGMENTS)
        .where(Files.filename != INIT_SEGMENT_FILENAME)
        .where(Files.orig_ctime >= lookback_start_dt)
        .where(Files.orig_ctime <= end_dt)
        .order_by(Files.orig_ctime.asc(), Files.tier_id.asc())
    )
    with get_session() as session:
        candidate_rows = list(session.execute(stmt).scalars().all())

    effective_req_end = (
        req_end if req_end > req_start else req_end + datetime.timedelta(seconds=1)
    )
    rows: list[Files] = []
    for row in candidate_rows:
        row_start = _ensure_utc(row.orig_ctime)
        row_dur = max(
            float(row.duration or CAMERA_SEGMENT_DURATION),
            float(CAMERA_SEGMENT_DURATION),
        )
        row_end = row_start + datetime.timedelta(seconds=row_dur)
        if row_start < effective_req_end and row_end > req_start:
            rows.append(row)

    existing_rows = _dedupe_existing_rows(rows)
    if not existing_rows:
        return None

    is_subrange = False
    seek_offset: float | None = None
    clip_duration: float | None = None
    if len(existing_rows) == 1:
        row = existing_rows[0]
        row_start = _ensure_utc(row.orig_ctime)
        row_dur = max(
            float(row.duration or CAMERA_SEGMENT_DURATION),
            float(CAMERA_SEGMENT_DURATION),
        )
        row_end = row_start + datetime.timedelta(seconds=row_dur)
        trim_start_delta = (req_start - row_start).total_seconds()
        trim_end_delta = (row_end - req_end).total_seconds()
        is_full_file = (
            trim_start_delta <= CAMERA_SEGMENT_DURATION * 2
            and trim_end_delta <= CAMERA_SEGMENT_DURATION * 2
        )
        is_subrange = not is_full_file
        if is_subrange:
            seek_offset = max(0.0, trim_start_delta)
            overlap_start = max(req_start, row_start)
            overlap_end = min(req_end, row_end)
            clip_duration = max(
                1.0, (overlap_end - overlap_start).total_seconds()
            )

    container_preset = _container_preset(container)
    extension = str(container_preset["extension"])
    content_type = str(container_preset["content_type"])
    supports_hevc = bool(container_preset.get("supports_hevc", True))
    target_codec = _format_output_codec(requested_format)
    is_direct_candidate = (
        len(existing_rows) == 1
        and not is_subrange
        and container_preset["muxer"] == STORED_RECORDING_MUXER
    )

    source_codec: str | None = None
    if (is_direct_candidate and requested_format != "copy") or (
        not supports_hevc and target_codec is None
    ):
        source_codec = _probe_video_codec(existing_rows[0].path)

    output_codec = target_codec or source_codec
    if output_codec == "hevc" and not supports_hevc:
        raise ValueError(
            f"{container_preset.get('label', container)} cannot hold H.265/HEVC "
            "video; choose H.264 or a different file type"
        )

    download_filename = _build_download_filename(
        camera_identifier,
        existing_rows,
        resolved_offset,
        requested_format,
        req_start=req_start,
        is_subrange=is_subrange,
        extension=extension,
    )

    if is_direct_candidate and _can_serve_original(
        requested_format, stored_format, source_codec
    ):
        return ContinuousDownloadArtifact(
            file_path=existing_rows[0].path,
            download_filename=download_filename,
            delete_after_send=False,
            content_type=content_type,
        )

    os.makedirs(temp_dir, exist_ok=True)
    output_path = os.path.join(
        temp_dir, f"tns_download_{uuid.uuid4().hex}.{extension}"
    )
    ffmpeg_bin = find_ffmpeg_binary() or "ffmpeg"
    video_args = _video_codec_args(requested_format, container)

    if len(existing_rows) == 1:
        ok = _transcode_single_file(
            ffmpeg_bin,
            existing_rows[0].path,
            video_args,
            output_path,
            seek_offset=seek_offset,
            clip_duration=clip_duration,
            container=container,
        )
    else:
        ok = _merge_and_encode_multiple(
            ffmpeg_bin,
            existing_rows,
            segments_folder,
            video_args,
            temp_dir,
            output_path,
            req_start=req_start,
            req_end=req_end,
            container=container,
        )

    if not ok:
        _safe_unlink(output_path)
        raise RuntimeError(
            f"Failed to export recording in format '{requested_format}'"
        )

    return ContinuousDownloadArtifact(
        file_path=output_path,
        download_filename=download_filename,
        delete_after_send=True,
        content_type=content_type,
    )
