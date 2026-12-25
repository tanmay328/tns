"""Segment fragmenter worker logic.

Executes in-process on a bounded thread pool without reaching back into TNS
core internals.
"""

from __future__ import annotations

import datetime
import errno
import logging
import os
import re
import shutil
import subprocess as sp
import time
from typing import TYPE_CHECKING, Any, Protocol

from path import Path

from tns.domains.camera.const import CHUNKS_DIR_NAME, MP4BOX_PATH
from tns.helpers import get_utc_offset
from tns.helpers.logs import LogPipe
from tns.helpers.platform import find_ffmpeg_binary, find_mp4box_binary, hide_path

if TYPE_CHECKING:
    import threading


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


_HOURLY_FILENAME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}_\d{2}-00\.mp4$")


class OutputQueue(Protocol):
    """Minimal queue interface required by FragmenterWork."""

    def put(self, item: dict[str, Any]) -> Any:
        """Enqueue a fragmenter output message."""


TIMELAPSE_FFMPEG_TIMEOUT = 10
_STRFTIME_SEGMENT_STEM_LENGTH = 14


# A writer that has not touched its newest file for this long has closed it.
SEGMENT_QUIET_SECONDS = 30.0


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
    mp4_files = [
        file for file in Path(path).walkfiles() if file.endswith((".mp4", ".m4s"))
    ]
    if not mp4_files:
        return []
    m3u8_path = os.path.join(path, "index.m3u8")
    if os.path.isfile(m3u8_path):
        # FFmpeg writes a segment filename into index.m3u8 only after closing it.
        try:
            with open(m3u8_path, encoding="utf-8") as playlist_file:
                playlist_content = playlist_file.read()
        except OSError:
            playlist_content = ""
        if playlist_content:
            return [
                str(f.name)
                for f in mp4_files
                if str(f.name) != "init.mp4"
                and str(f.name).endswith(".m4s")
                and str(f.name) in playlist_content
            ]
        if any(str(f.name).endswith(".m4s") for f in mp4_files):
            return []

    candidates = [str(f.name) for f in mp4_files if str(f.name) != "init.mp4"]
    return _finished_by_quiet_period(path, candidates)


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


def _get_orig_ctime(
    file: str, program_date_time: datetime.datetime | None
) -> datetime.datetime:
    """Return the creation time of a segment from metadata or filename stem."""
    if program_date_time:
        return program_date_time
    stem = file.split(".", maxsplit=1)[0]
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
    """Concatenate init.mp4 and segment bytes atomically into a playable .mp4."""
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
    ) -> None:
        self._camera_identifier = camera_identifier
        self.temp_segments_folder = temp_segments_folder
        self.segments_folder = segments_folder
        self._timelapse_folder = timelapse_folder
        self._temp_timelapse_folder = temp_timelapse_folder
        self._worker_event = worker_event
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
                    if entry.name == "init.mp4" or (
                        entry.name.endswith(".mp4")
                        and not _HOURLY_FILENAME_RE.match(entry.name)
                    ):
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
        init_path = os.path.join(self.temp_segments_folder, "init.mp4")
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
                shutil.move(tmp_frame_path, frame_path)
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
    ) -> None:
        """Write standalone playable .mp4 created by mp4box to segments folder."""
        if os.path.basename(file) == "init.mp4":
            return
        self._segment_hook_mp4box(file, orig_ctime)
        outdir_name = file.split(".", maxsplit=1)[0]
        mp4_file = _segment_mp4_filename(file)
        init_src = os.path.join(self.temp_segments_folder, outdir_name, "clip_init.mp4")
        seg_src = os.path.join(self.temp_segments_folder, outdir_name, "clip_1.m4s")
        try:
            chunks_dir = self._chunks_folder()
            _write_standalone_mp4(init_src, seg_src, chunks_dir, mp4_file)
            try:
                os.remove(seg_src)
            except FileNotFoundError:
                pass
            shutil.copy(
                init_src,
                os.path.join(chunks_dir, "init.mp4"),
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

    def _move_to_segments_folder(
        self, file: str, orig_ctime: datetime.datetime
    ) -> None:
        """Write standalone playable .mp4 created by encoder to segments folder."""
        if os.path.basename(file) == "init.mp4":
            return
        self._segment_hook(file, orig_ctime)
        mp4_file = _segment_mp4_filename(file)
        init_src = os.path.join(self.temp_segments_folder, "init.mp4")
        seg_src = os.path.join(self.temp_segments_folder, file)
        try:
            chunks_dir = self._chunks_folder()
            _write_standalone_mp4(init_src, seg_src, chunks_dir, mp4_file)
            try:
                os.remove(seg_src)
            except FileNotFoundError:
                pass
            shutil.copy(
                init_src,
                os.path.join(chunks_dir, "init.mp4"),
            )
        except FileNotFoundError:
            self._logger.debug(f"{file} not found", exc_info=True)
        except OSError as err:
            if err.errno == errno.ENOSPC:
                self._logger.error(
                    "No space left on device, trigger tier check",
                    exc_info=err,
                )
                self._emit_output({"error": "no_space_left"})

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

    def _read_m3u8_mp4box(self, file: str) -> str:
        """Read m3u8 file created by MP4Box."""
        return _read_text_with_retry(
            os.path.join(
                self.temp_segments_folder,
                file.split(".", maxsplit=1)[0],
                "master_1.m3u8",
            )
        )

    def _read_m3u8(self) -> str:
        """Read m3u8 file created by encoder."""
        return _read_text_with_retry(
            os.path.join(
                self.temp_segments_folder,
                "index.m3u8",
            )
        )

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
                    self._move_to_segments_folder_mp4box(file, orig_ctime)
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

    def _handle_m4s(self, file: str) -> None:
        """Handle m4s (fragmented mp4) files."""
        try:
            m3u8 = self._read_m3u8()
        except (PermissionError, FileNotFoundError) as err:
            self._logger.debug(
                f"Deferring m4s file {file}; playlist busy or unavailable: {err}"
            )
            return

        try:
            extinf = _extract_extinf_number(m3u8, file)
            program_date_time = _extract_program_date_time(m3u8, file)
            if extinf:
                orig_ctime = _get_orig_ctime(file, program_date_time)
                mp4_file = _segment_mp4_filename(file)
                self._send_files_metadata(
                    os.path.join(self._chunks_path(), mp4_file), orig_ctime, extinf
                )
                self._move_to_segments_folder(file, orig_ctime)
            else:
                if file in m3u8:
                    self._logger.error(f"Failed to get extinf for {file}")
                else:
                    self._logger.debug(
                        f"Skipping stale segment {file} not present in index.m3u8"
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
