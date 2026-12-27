"""Segment fragmenter worker logic.

Executes in-process on a bounded thread pool without reaching back into TNS
core internals.
"""

from __future__ import annotations

import contextlib
import datetime
import errno
import logging
import os
import re
import shutil
import struct
import subprocess as sp
import time
import uuid
from collections import deque
from typing import TYPE_CHECKING, Any, Protocol

from tns.domains.camera.const import CHUNKS_DIR_NAME, MP4BOX_PATH
from tns.domains.camera.mp4_fmp4 import (
    SPLIT_PAUSE_SECONDS,
    count_fragment_frames,
    cut_out_pauses,
    has_only_sound,
    is_damaged,
    read_piece_clock,
    read_video_track_id,
)
from tns.helpers import get_utc_offset
from tns.helpers.logs import LogPipe
from tns.helpers.platform import (
    find_ffmpeg_binary,
    find_mp4box_binary,
    hide_path,
    list_names,
    move_file,
    set_file_time,
)
from tns.helpers.recording_files import (
    INIT_FILENAME,
    INIT_FILENAMES,
    PLAYLIST_FILENAME,
    SUB_STREAM_PLAYLIST_FILENAME,
    SUB_STREAM_SUFFIX,
    init_filename,
    is_hourly_file,
    is_init_file,
    is_sub_stream_file,
    playlist_filename,
)

if TYPE_CHECKING:
    import threading
    from collections.abc import Callable

    from tns.domains.camera.mp4_fmp4 import PieceClock


LOGGER = logging.getLogger(__name__)


def _read_text_with_retry(path: str, retries: int = 6, base_delay: float = 0.02) -> str:
    """Read a UTF-8 file, retrying brief Windows rename/lock contention."""
    for attempt in range(retries):
        try:
            with open(path, encoding="utf-8") as handle:
                return handle.read()
        except (PermissionError, FileNotFoundError):
            if attempt == retries - 1:
                raise
            time.sleep(base_delay * (attempt + 1))
    return ""


class OutputQueue(Protocol):
    """Minimal queue interface required by FragmenterWork."""

    def put(self, item: dict[str, Any]) -> Any:
        """Enqueue a fragmenter output message."""


TIMELAPSE_FFMPEG_TIMEOUT = 10
_MIN_FRAMES_FOR_LENGTH = 2
_STRFTIME_SEGMENT_STEM_LENGTH = 14


# A writer that has not touched its newest file for this long has closed it.
SEGMENT_QUIET_SECONDS = 30.0
# Pieces of the same recorder follow each other this closely in its playlist.
_SAME_RECORDER = datetime.timedelta(seconds=0.1)
# A piece is handled soon after it was finished. If its time says something else, the
# folder is on a drive whose clock differs from ours.
_MAX_HANDLING_SECONDS = 60.0
# A single piece can seem to be off. Over a slow network it waits for the sound before
# it is finished, and when held up frames arrive in a burst, their clock runs ahead.
_AGREEING_PIECES = 3
_AGREEING_TIME = datetime.timedelta(seconds=15)
# Correcting less than this would only make the times uneven.
_WORTH_CORRECTING = datetime.timedelta(seconds=0.5)


def _finished_by_quiet_period(
    path: str, names: list[str], now: float | None = None
) -> list[str]:
    """Return files a sequential writer has finished, judged from mtimes alone.

    Segment writers write one file at a time, so every file but the newest is
    closed; the newest counts as closed once it has been quiet for
    SEGMENT_QUIET_SECONDS (writer stopped or died).
    """
    stamped: list[tuple[float, str]] = []
    for name in names:
        try:
            stamped.append((os.stat(os.path.join(path, name)).st_mtime, name))
        except OSError:
            continue
    if not stamped:
        return []
    current = time.time() if now is None else now
    newest = max(stamped)[1]
    return [
        name
        for mtime, name in stamped
        if name != newest or current - mtime >= SEGMENT_QUIET_SECONDS
    ]


def _get_mp4_files_to_fragment(path: str) -> list[str]:
    """Get mp4/m4s files that are finished and no longer being written.

    Never asks the OS which files a writer holds open: on Windows
    psutil.Process.open_files() can hang inside NtQueryObject while holding the
    kernel lock of a file object FFmpeg inherited from TNS (tns.log), which
    froze every logging thread and with it the whole server.
    """
    # Not os.listdir, see list_names. This runs all the time for every camera
    mp4_files = [
        name
        for _folder, _subfolders, names in os.walk(path)
        for name in names
        if name.endswith((".mp4", ".m4s"))
    ]
    if not mp4_files:
        return []
    playlist_paths = [
        playlist_path
        for name in (PLAYLIST_FILENAME, SUB_STREAM_PLAYLIST_FILENAME)
        if os.path.isfile(playlist_path := os.path.join(path, name))
    ]
    if playlist_paths:
        # FFmpeg writes a segment filename into its playlist only after closing it.
        playlist_content = ""
        for playlist_path in playlist_paths:
            try:
                with open(playlist_path, encoding="utf-8") as playlist_file:
                    playlist_content += playlist_file.read()
            except OSError:
                continue
        if playlist_content:
            return [
                name
                for name in mp4_files
                if not is_init_file(name)
                and name.endswith(".m4s")
                and name in playlist_content
            ]
        if any(name.endswith(".m4s") for name in mp4_files):
            return []

    candidates = [name for name in mp4_files if not is_init_file(name)]
    return _finished_by_quiet_period(path, candidates)


def set_aside_leftovers(temp_segments_folder: str, leftover_folder: str) -> bool:
    """Move pieces that were never saved out of the way of a new recorder.

    A new recorder replaces the playlist, and pieces that are not in it are never
    looked at again. Returns if there is anything to save, also from earlier starts.
    """
    pieces = [
        name for name in list_names(temp_segments_folder) if name.endswith(".m4s")
    ]
    if pieces:
        folder = os.path.join(leftover_folder, uuid.uuid4().hex)
        os.makedirs(folder)
        for name in (
            *INIT_FILENAMES,
            PLAYLIST_FILENAME,
            SUB_STREAM_PLAYLIST_FILENAME,
        ):
            source = os.path.join(temp_segments_folder, name)
            copy = os.path.join(folder, name)
            with contextlib.suppress(FileNotFoundError):
                shutil.copyfile(source, copy)
                set_file_time(copy, os.path.getmtime(source))
        for name in pieces:
            try:
                os.replace(
                    os.path.join(temp_segments_folder, name),
                    os.path.join(folder, name),
                )
            except OSError as error:
                # Somebody still has it open. The next start tries again
                LOGGER.debug("Could not set %s aside: %s", name, error)
    return os.path.isdir(leftover_folder)


def _extract_extinf_number(playlist_content: str, file: str) -> float | None:
    """Extract the EXTINF number from a HLS playlist."""
    # Escape special regex characters in the file name
    escaped_file = re.escape(file)

    # Simplified pattern
    pattern = rf"#EXTINF:(\d+(?:\.\d+)?)[^\n]*\n(?:(?!#EXTINF)[^\n]*\n)*{escaped_file}"

    match = re.search(pattern, playlist_content)

    if match:
        # Extract the duration number from the match
        return float(match.group(1))
    return None


def _extract_program_date_time(
    playlist_content: str, file: str
) -> datetime.datetime | None:
    """Extract the EXT-X-PROGRAM-DATE-TIME timestamp from an HLS playlist."""
    escaped_file = re.escape(file)
    pattern = (
        r"#EXT-X-PROGRAM-DATE-TIME:"
        rf"([^\n]+)\n(?:(?!#EXT-X-PROGRAM-DATE-TIME)[^\n]*\n)*{escaped_file}"
    )

    match = re.search(pattern, playlist_content)

    try:
        if match:
            raw_ts = match.group(1).strip()
            # Python <3.11 fromisoformat does not accept 'Z' or '+HHMM' without ':'
            normalized_ts = re.sub(r"Z$", "+00:00", raw_ts)
            normalized_ts = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", normalized_ts)
            parsed = datetime.datetime.fromisoformat(normalized_ts)
            if parsed.tzinfo is not None:
                return parsed.astimezone(datetime.timezone.utc)
            return (parsed - get_utc_offset()).replace(tzinfo=datetime.timezone.utc)
    except ValueError:
        pass
    return None


def _is_last_piece(playlist_content: str, file: str) -> bool:
    """Return if the recorder stopped after this piece."""
    return "#EXT-X-ENDLIST" in playlist_content and (
        playlist_content.rfind(file) > playlist_content.rfind("#EXTINF")
    )


def _get_orig_ctime(
    file: str, program_date_time: datetime.datetime | None
) -> datetime.datetime:
    """Return the creation time of a segment from metadata or filename stem."""
    if program_date_time:
        return program_date_time
    stem = file.split(".", maxsplit=1)[0].removesuffix(SUB_STREAM_SUFFIX)
    if len(stem) == _STRFTIME_SEGMENT_STEM_LENGTH and stem.isdigit():
        return datetime.datetime.strptime(stem, "%Y%m%d%H%M%S").replace(
            tzinfo=datetime.timezone.utc
        )
    return datetime.datetime.fromtimestamp(int(stem), tz=datetime.timezone.utc)


def _read_segment_payload(init_path: str, segment_path: str) -> bytes:
    """Read and concatenate init and segment bytes for FFmpeg stdin piping."""
    with open(init_path, "rb") as init_file:
        init_bytes = init_file.read()
    with open(segment_path, "rb") as segment_file:
        segment_bytes = segment_file.read()
    return init_bytes + segment_bytes


def _segment_mp4_filename(file: str) -> str:
    """Return the standalone .mp4 destination filename for a segment."""
    if file.lower().endswith(".mp4"):
        return file
    return f"{os.path.splitext(file)[0]}.mp4"


def _write_standalone_mp4(
    init_path: str,
    segment_path: str,
    segments_folder: str,
    mp4_filename: str,
) -> str:
    """Concatenate init and segment bytes atomically into a playable .mp4."""
    dst_path = os.path.join(segments_folder, mp4_filename)
    tmp_path = os.path.join(segments_folder, f".{mp4_filename}.tmp")
    try:
        with (
            open(init_path, "rb") as init_file,
            open(segment_path, "rb") as segment_file,
            open(tmp_path, "wb") as out_file,
        ):
            shutil.copyfileobj(init_file, out_file)
            shutil.copyfileobj(segment_file, out_file)
        os.replace(tmp_path, dst_path)
    except Exception:
        try:
            os.remove(tmp_path)
        except FileNotFoundError:
            pass
        raise
    return dst_path


def fragmenter_logger_names(camera_identifier: str) -> tuple[str, str]:
    """Return the names of the loggers the fragmenter child process creates.

    Named after the fragmenter module so that log levels configured for it also apply
    to the child process.
    """
    logger_name = "tns.domains.camera.fragmenter"
    return (
        f"{logger_name}.subprocess.{camera_identifier}",
        f"{logger_name}.{camera_identifier}.mp4box",
    )


class FragmenterWork:
    """Fragment the segments of a camera."""

    def __init__(
        self,
        camera_identifier: str,
        temp_segments_folder: str,
        segments_folder: str,
        timelapse_folder: str | None,
        temp_timelapse_folder: str | None,
        worker_event: threading.Event | None = None,
        copies_video: Callable[[], bool] = lambda: False,
    ) -> None:
        self._camera_identifier = camera_identifier
        self.temp_segments_folder = temp_segments_folder
        self.segments_folder = segments_folder
        self._timelapse_folder = timelapse_folder
        self._temp_timelapse_folder = temp_timelapse_folder
        self._worker_event = worker_event
        self._copies_video = copies_video
        self._saves_leftovers = False
        self._noted_end: datetime.datetime | None = None
        # When the clock of the recorder was at zero, by the times that FFmpeg notes
        self._clock_start: datetime.datetime | None = None
        self._start_error = datetime.timedelta()
        # When the last pieces were finished, and the start error each one shows
        self._recent_errors: deque[tuple[datetime.datetime, datetime.timedelta]] = (
            deque()
        )
        self._previous_length = datetime.timedelta()
        self._logger = logging.getLogger(fragmenter_logger_names(camera_identifier)[0])
        self._log_pipe: LogPipe
        self.output_queue: OutputQueue | None = None

    @property
    def logger_names(self) -> tuple[str, ...]:
        """Return the names of the loggers the work uses in the child process."""
        return fragmenter_logger_names(self._camera_identifier)

    def _chunks_path(self) -> str:
        """Return hidden directory path for raw 5s chunks and init.mp4."""
        return os.path.join(self.segments_folder, CHUNKS_DIR_NAME)

    def _chunks_folder(self) -> str:
        """Create and hide the directory for raw 5s chunks and init.mp4."""
        chunks_dir = self._chunks_path()
        os.makedirs(chunks_dir, exist_ok=True)
        hide_path(chunks_dir)
        return chunks_dir

    def _hide_legacy_top_level_chunks(self) -> None:
        """Hide legacy raw chunk files sitting directly in segments_folder."""
        if not self.segments_folder or not os.path.isdir(self.segments_folder):
            return
        try:
            with os.scandir(self.segments_folder) as entries:
                for entry in entries:
                    if not entry.is_file():
                        continue
                    if entry.name.endswith(".mp4") and not is_hourly_file(entry.name):
                        hide_path(entry.path)
        except OSError:
            pass

    def initialize(self) -> None:
        """Create the MP4Box log pipe and hidden chunks folder."""
        self._log_pipe = LogPipe(
            logging.getLogger(fragmenter_logger_names(self._camera_identifier)[1]),
            logging.DEBUG,
        )
        if self.segments_folder:
            self._chunks_folder()
            self._hide_legacy_top_level_chunks()

    def work_input(self, item) -> dict | None:
        """Handle input commands in the child process."""
        cmd = item.get("cmd")
        if cmd == "leftovers":
            self._save_leftovers(item["folder"])
            return None
        if cmd not in ("fragment", "drain"):
            return None

        self._logger.debug(
            f"Checking for new segments to fragment in {self.temp_segments_folder}"
        )
        mp4s = sorted(_get_mp4_files_to_fragment(self.temp_segments_folder))
        if cmd == "fragment":
            mp4s = mp4s[:5]
        for mp4 in mp4s:
            self._logger.debug(f"Processing {mp4}")
            if mp4.split(".")[1] == "m4s":
                self._handle_m4s(mp4)
            else:
                self._handle_mp4(mp4)

        if cmd == "drain":
            return {"drained": True}
        return None

    def _save_leftovers(self, leftover_folder: str) -> None:
        """Save what earlier recorders left behind, and delete what is of no use."""
        for name in list_names(leftover_folder):
            folder = os.path.join(leftover_folder, name)
            work = FragmenterWork(
                self._camera_identifier,
                folder,
                self.segments_folder,
                self._timelapse_folder,
                self._temp_timelapse_folder,
                self._worker_event,
                self._copies_video,
            )
            work._log_pipe = self._log_pipe  # noqa: SLF001
            work.output_queue = self.output_queue
            work.save_all()
            shutil.rmtree(folder, ignore_errors=True)
        with contextlib.suppress(OSError):
            os.rmdir(leftover_folder)

    def save_all(self) -> None:
        """Save every piece that can be used, from a recorder that is gone."""
        self._saves_leftovers = True
        found = [
            name
            for name in list_names(self.temp_segments_folder)
            if name.endswith(".m4s")
        ]
        for name in found:
            if os.path.exists(
                os.path.join(self._chunks_path(), _segment_mp4_filename(name))
            ):
                os.remove(os.path.join(self.temp_segments_folder, name))
        self.work_input({"cmd": "drain"})
        for name in sorted(found):
            if os.path.exists(os.path.join(self.temp_segments_folder, name)):
                self._save_unlisted_piece(name)
        saved = sum(
            os.path.exists(
                os.path.join(self._chunks_path(), _segment_mp4_filename(name))
            )
            for name in found
        )
        self._logger.info(
            "Found %d pieces of an earlier recording that had not been saved: "
            "%d are saved now, %d can not be used",
            len(found),
            saved,
            len(found) - saved,
        )

    def _save_unlisted_piece(self, file: str) -> None:
        """Save a piece that the recorder finished, but had not listed yet."""
        path = os.path.join(self.temp_segments_folder, file)
        header = os.path.join(self.temp_segments_folder, init_filename(file))
        try:
            closed_at = os.path.getmtime(path)
            if os.path.getmtime(header) > closed_at or is_damaged(path):
                return
            clock = self._read_clock(file)
            if clock is None or clock.frames < _MIN_FRAMES_FOR_LENGTH:
                return
            length = (clock.last - clock.first) * clock.frames / (clock.frames - 1)
            start = datetime.datetime.fromtimestamp(
                closed_at - length, tz=datetime.timezone.utc
            )
            if self._noted_end is not None:
                start = max(start, self._noted_end + self._start_error)
            self._save_piece(file, start, length)
        except Exception as err:  # pylint: disable=broad-except
            self._logger.debug(f"Could not save the leftover {file}: {err}")

    def _mp4box_command(self, file: str) -> bool:
        """Create fragmented fmp4 from mp4 using MP4Box."""
        outdir = os.path.join(self.temp_segments_folder, file.split(".", maxsplit=1)[0])
        os.makedirs(outdir, exist_ok=True)
        mp4box_bin = find_mp4box_binary() or MP4BOX_PATH
        try:
            sp.run(  # type: ignore[call-overload]
                [
                    mp4box_bin,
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
                    os.path.join(outdir, "master.m3u8"),
                    os.path.join(self.temp_segments_folder, file),
                ],
                stdout=self._log_pipe,
                stderr=self._log_pipe,
                check=True,
            )
        except sp.CalledProcessError as err:
            self._logger.error("MP4Box command failed", exc_info=err)
            return False
        return True

    def _segment_hook_mp4box(self, file: str, orig_ctime: datetime.datetime) -> None:
        """Perform per fragment tasks before moving fragment to storage.

        Currently only used for extracting timelapse frames from fragments.
        """
        if self._timelapse_folder is None or self._temp_timelapse_folder is None:
            return

        frame_filename = os.path.splitext(os.path.basename(file))[0] + ".jpg"
        tmp_frame_path = os.path.join(self._temp_timelapse_folder, frame_filename)
        frame_path = os.path.join(self._timelapse_folder, frame_filename)
        init_path = os.path.join(
            self.temp_segments_folder, file.split(".", maxsplit=1)[0], "clip_init.mp4"
        )
        segment_path = os.path.join(
            self.temp_segments_folder, file.split(".", maxsplit=1)[0], "clip_1.m4s"
        )

        self._extract_timelapse_frame(
            init_path, segment_path, tmp_frame_path, frame_path, orig_ctime
        )

    def _segment_hook(self, file: str, orig_ctime: datetime.datetime) -> None:
        """Perform per fragment tasks before moving fragment to storage.

        Currently only used for extracting timelapse frames from fragments.
        """
        if self._timelapse_folder is None or self._temp_timelapse_folder is None:
            return

        frame_filename = os.path.splitext(os.path.basename(file))[0] + ".jpg"
        tmp_frame_path = os.path.join(self._temp_timelapse_folder, frame_filename)
        frame_path = os.path.join(self._timelapse_folder, frame_filename)
        init_path = self._header_of(file)
        segment_path = os.path.join(self.temp_segments_folder, file)

        self._extract_timelapse_frame(
            init_path, segment_path, tmp_frame_path, frame_path, orig_ctime
        )

    def _extract_timelapse_frame(
        self,
        init_path: str,
        segment_path: str,
        tmp_frame_path: str,
        frame_path: str,
        orig_ctime: datetime.datetime,
    ) -> None:
        """Extract a timelapse frame from segment files."""
        try:
            ffmpeg_bin = find_ffmpeg_binary() or "ffmpeg"
            payload = _read_segment_payload(init_path, segment_path)
            cmd = [
                ffmpeg_bin,
                "-skip_frame",
                "nokey",
                "-i",
                "pipe:0",
                "-frames:v",
                "1",
                "-update",
                "true",
                "-f",
                "mjpeg",
                tmp_frame_path,
                "-y",
            ]

            result = sp.run(
                cmd,
                input=payload,
                capture_output=True,
                timeout=TIMELAPSE_FFMPEG_TIMEOUT,
                check=False,
            )
            if result.returncode == 0:
                self._logger.debug(f"Timelapse: Extracted frame {tmp_frame_path}")
                self._send_files_metadata(frame_path, orig_ctime, None)
                move_file(tmp_frame_path, frame_path)
            else:
                stderr_text = (
                    result.stderr.decode(errors="replace")
                    if isinstance(result.stderr, bytes)
                    else result.stderr
                )
                self._logger.warning(
                    f"Timelapse: Failed to extract frame {frame_path}: {stderr_text}"
                )
                os.remove(tmp_frame_path)

        except FileNotFoundError as error:
            self._logger.debug(f"Timelapse file not found: {error}")

        except (OSError, sp.TimeoutExpired, sp.SubprocessError) as error:
            self._logger.error(
                f"Timelapse: Error extracting frame {frame_path}: {error}"
            )

        finally:
            try:
                os.remove(tmp_frame_path)
            except FileNotFoundError:
                pass

    def _emit_output(self, payload: dict[str, Any]) -> None:
        """Emit an output dict to output_queue and synchronize via worker_event."""
        if self.output_queue is None:
            return
        if self._worker_event is not None:
            self._worker_event.clear()
        self.output_queue.put(payload)
        if self._worker_event is not None:
            self._worker_event.wait(timeout=1)

    def _move_to_segments_folder_mp4box(
        self, file: str, orig_ctime: datetime.datetime
    ) -> bool:
        """Write standalone playable .mp4 created by mp4box to segments folder.

        Returns whether the piece was saved.
        """
        if is_init_file(file):
            return False
        self._segment_hook_mp4box(file, orig_ctime)
        outdir_name = file.split(".", maxsplit=1)[0]
        mp4_file = _segment_mp4_filename(file)
        init_src = os.path.join(self.temp_segments_folder, outdir_name, "clip_init.mp4")
        seg_src = os.path.join(self.temp_segments_folder, outdir_name, "clip_1.m4s")
        saved = False
        try:
            chunks_dir = self._chunks_folder()
            _write_standalone_mp4(init_src, seg_src, chunks_dir, mp4_file)
            saved = True
            try:
                os.remove(seg_src)
            except FileNotFoundError:
                pass
            shutil.copy(
                init_src,
                os.path.join(chunks_dir, INIT_FILENAME),
            )
        except FileNotFoundError:
            self._logger.debug(f"{file} not found")
        except OSError as err:
            if err.errno == errno.ENOSPC:
                self._logger.error(
                    "No space left on device, trigger tier check",
                    exc_info=err,
                )
                self._emit_output({"error": "no_space_left"})
        return saved

    def _move_to_segments_folder(
        self, file: str, orig_ctime: datetime.datetime
    ) -> bool:
        """Write standalone playable .mp4 created by encoder to segments folder.

        Returns whether the piece was saved.
        """
        if is_init_file(file):
            return False
        self._segment_hook(file, orig_ctime)
        mp4_file = _segment_mp4_filename(file)
        init_src = self._header_of(file)
        seg_src = os.path.join(self.temp_segments_folder, file)
        saved = False
        try:
            chunks_dir = self._chunks_folder()
            _write_standalone_mp4(init_src, seg_src, chunks_dir, mp4_file)
            saved = True
            try:
                os.remove(seg_src)
            except FileNotFoundError:
                pass
            saved_header = os.path.join(chunks_dir, init_filename(file))
            if init_src != saved_header:
                shutil.copy(init_src, saved_header)
        except FileNotFoundError:
            self._logger.debug(f"{file} not found", exc_info=True)
        except OSError as err:
            if err.errno == errno.ENOSPC:
                self._logger.error(
                    "No space left on device, trigger tier check",
                    exc_info=err,
                )
                self._emit_output({"error": "no_space_left"})
        return saved

    def _send_files_metadata(
        self, path: str, orig_ctime: datetime.datetime, duration: float | None
    ) -> None:
        """Save temporary metadata which is later used when inserting into the DB."""
        self._emit_output(
            {
                "path": path,
                "orig_ctime": orig_ctime,
                "duration": duration,
            }
        )

    def _report_saved_piece(
        self,
        file: str,
        orig_ctime: datetime.datetime,
        duration: float,
        frames: int | None,
    ) -> None:
        """Tell the parent about a piece that has arrived in the segments folder."""
        if self._saves_leftovers:
            return  # Says nothing about how the camera does now
        self._emit_output(
            {
                "saved_piece": {
                    "orig_ctime": orig_ctime,
                    "duration": duration,
                    "frames": frames,
                    "sub_stream": is_sub_stream_file(file),
                }
            }
        )

    def _header_of(self, file: str) -> str:
        """Return the file with the header that a piece was recorded with.

        A recorder empties the header when it starts, and fills it with its first piece.
        What the recorder before has left behind needs the one that was saved then.
        """
        header = os.path.join(self.temp_segments_folder, init_filename(file))
        saved_header = os.path.join(self._chunks_path(), init_filename(file))
        try:
            written = os.path.getmtime(os.path.join(self.temp_segments_folder, file))
            if (
                os.path.getmtime(header) > written
                and read_video_track_id(saved_header) is not None
            ):
                return saved_header
        except (OSError, ValueError, struct.error):
            pass
        return header

    def _cut_out_pauses(self, file: str, seconds: float) -> float:
        """Shorten a piece in which the PC slept, and return by how many seconds."""
        if seconds < SPLIT_PAUSE_SECONDS:
            return 0.0
        path = os.path.join(self.temp_segments_folder, file)
        try:
            return cut_out_pauses(path, self._header_of(file))
        except (OSError, ValueError, IndexError, struct.error) as err:
            self._logger.debug(f"Could not look for pauses in {file}: {err}")
            return 0.0

    def _count_frames(self, file: str) -> int | None:
        """Count the video frames of a segment, or None when that is not possible."""
        try:
            header = self._header_of(file)
            track_id = read_video_track_id(header)
            if track_id is None:
                return 0 if has_only_sound(header) else None
            return count_fragment_frames(
                os.path.join(self.temp_segments_folder, file), track_id
            )
        except (OSError, ValueError, struct.error) as err:
            self._logger.debug(f"Could not count the frames of {file}: {err}")
            return None

    def _read_m3u8_mp4box(self, file: str) -> str:
        """Read m3u8 file created by MP4Box."""
        return _read_text_with_retry(
            os.path.join(
                self.temp_segments_folder,
                file.split(".", maxsplit=1)[0],
                "master_1.m3u8",
            )
        )

    def _read_m3u8(self, file: str) -> str:
        """Read the m3u8 file the encoder lists a segment in."""
        return _read_text_with_retry(
            os.path.join(
                self.temp_segments_folder,
                playlist_filename(file),
            )
        )

    def _read_clock(self, file: str) -> PieceClock | None:
        """Return the times of the video in a piece, None if they can not be read."""
        return read_piece_clock(
            os.path.join(self.temp_segments_folder, file), self._header_of(file)
        )

    def _is_first_piece(self, noted: datetime.datetime) -> bool:
        """Return if a piece comes from another recorder than the one before."""
        return self._noted_end is None or abs(noted - self._noted_end) > _SAME_RECORDER

    def _length_of_last_piece(
        self, file: str, start: datetime.datetime | None, noted: float
    ) -> float:
        """Return how long the piece is that a recorder was stopped in.

        FFmpeg measures a piece when the next one begins. For the last one it adds up
        its frames, and that leaves out the time of all frames that got lost.
        """
        clock = self._read_clock(file)
        if clock is None:
            return noted
        first = clock.first
        if start and self._clock_start and not self._is_first_piece(start):
            # After a gap, the first frame is written where the piece before ended
            first = max(first, (start - self._clock_start).total_seconds())
        return max(noted, clock.last - first + noted / clock.frames)

    def _start_time(
        self,
        file: str,
        noted: datetime.datetime | None,
        duration: float,
        is_last: bool,
    ) -> datetime.datetime:
        """Return when the first frame of a piece arrived.

        FFmpeg notes when it opens its first file, and adds up the lengths from there.
        The first frame can be seconds newer, because FFmpeg waits for a keyframe, or
        older, because the stream was analysed before. The first piece of a recorder
        shows how far off that is, and the pieces after it correct that.
        """
        if noted is None:
            return _get_orig_ctime(file, None)
        length = datetime.timedelta(seconds=duration)
        finished = None if is_last else self._finished_at(file)
        is_first = self._is_first_piece(noted)
        if is_first:
            clock = self._read_clock(file)
            self._clock_start = (
                noted - datetime.timedelta(seconds=clock.first) if clock else None
            )
            self._recent_errors.clear()
            self._start_error = datetime.timedelta()
        if finished is not None:
            self._recent_errors.append((finished, finished - length - noted))
            if is_first:
                self._start_error = self._recent_errors[0][1]
            else:
                self._correct_start_error()
        self._previous_length = length
        self._noted_end = None if is_last else noted + length
        return noted + self._start_error

    def _correct_start_error(self) -> None:
        """Correct the start error if the last pieces agree that it is wrong."""
        recent = self._recent_errors
        now = recent[-1][0]
        while len(recent) > _AGREEING_PIECES and now - recent[1][0] >= _AGREEING_TIME:
            recent.popleft()
        if len(recent) < _AGREEING_PIECES or now - recent[0][0] < _AGREEING_TIME:
            return
        errors = [error for _finished, error in recent]
        lowest, highest = min(errors), max(errors)
        if lowest - self._start_error > _WORTH_CORRECTING:
            self._start_error = lowest
        elif self._start_error - highest > _WORTH_CORRECTING:
            # A piece must stay behind the one before it
            self._start_error = max(
                highest, self._start_error - self._previous_length / 2
            )

    def _finished_at(self, file: str) -> datetime.datetime | None:
        """Return when the keyframe after a piece arrived, None if nobody knows.

        FFmpeg closes a piece at that moment, or a little later if it still waits for
        the sound. But an encoder holds frames back before that, and the last piece is
        only closed when the recorder stops.
        """
        if not self._copies_video():
            return None
        try:
            closed_at = os.path.getmtime(os.path.join(self.temp_segments_folder, file))
        except OSError:
            return None
        waited = time.time() - closed_at
        if waited < -1 or (
            waited > _MAX_HANDLING_SECONDS and not self._saves_leftovers
        ):
            return None
        return datetime.datetime.fromtimestamp(closed_at, tz=datetime.timezone.utc)

    def _handle_mp4(self, file: str) -> None:
        """Handle mp4 files."""
        try:
            if self._mp4box_command(file):
                extinf = _extract_extinf_number(
                    self._read_m3u8_mp4box(file), "clip_1.m4s"
                )
                if extinf:
                    orig_ctime = _get_orig_ctime(file, None)
                    mp4_file = _segment_mp4_filename(file)
                    self._send_files_metadata(
                        os.path.join(self._chunks_path(), mp4_file),
                        orig_ctime,
                        extinf,
                    )
                    if self._move_to_segments_folder_mp4box(file, orig_ctime):
                        self._report_saved_piece(file, orig_ctime, extinf, None)
                else:
                    self._logger.error(f"Failed to get extinf for {file}")
        except Exception as err:  # pylint: disable=broad-except
            self._logger.error(f"Failed to fragment {file}", exc_info=err)

        try:
            os.remove(os.path.join(self.temp_segments_folder, file))
            shutil.rmtree(
                os.path.join(self.temp_segments_folder, file.split(".", maxsplit=1)[0]),
            )
        except FileNotFoundError as err:
            self._logger.error("Failed to delete broken fragment", exc_info=err)

    def _save_piece(
        self, file: str, orig_ctime: datetime.datetime, duration: float
    ) -> None:
        """Save a piece as a file that plays on its own."""
        frames = self._count_frames(file)
        duration -= self._cut_out_pauses(file, duration)
        self._send_files_metadata(
            os.path.join(self._chunks_path(), _segment_mp4_filename(file)),
            orig_ctime,
            duration,
        )
        if self._move_to_segments_folder(file, orig_ctime):
            self._report_saved_piece(file, orig_ctime, duration, frames)

    def _handle_m4s(self, file: str) -> None:
        """Handle m4s (fragmented mp4) files."""
        try:
            m3u8 = self._read_m3u8(file)
        except (PermissionError, FileNotFoundError) as err:
            self._logger.debug(
                f"Deferring m4s file {file}; playlist busy or unavailable: {err}"
            )
            return

        try:
            extinf = _extract_extinf_number(m3u8, file)
            program_date_time = _extract_program_date_time(m3u8, file)
            if extinf:
                is_last = _is_last_piece(m3u8, file)
                if is_last:
                    extinf = self._length_of_last_piece(file, program_date_time, extinf)
                orig_ctime = self._start_time(file, program_date_time, extinf, is_last)
                self._save_piece(file, orig_ctime, extinf)
            else:
                if file in m3u8:
                    self._logger.error(f"Failed to get extinf for {file}")
                else:
                    self._logger.debug(
                        f"Skipping stale segment {file} not present in the playlist"
                    )
                try:
                    os.remove(os.path.join(self.temp_segments_folder, file))
                except FileNotFoundError:
                    pass
        except Exception as err:  # pylint: disable=broad-except
            self._logger.error(f"Failed to process m4s file {file}", exc_info=err)
        finally:
            try:
                os.remove(os.path.join(self.temp_segments_folder, file))
            except FileNotFoundError:
                pass
