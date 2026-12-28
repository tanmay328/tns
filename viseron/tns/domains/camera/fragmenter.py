"""Convert MP4 to fragmented MP4 for streaming."""

from __future__ import annotations

import datetime
import itertools
import logging
import os
import subprocess as sp
import threading
import uuid
import weakref
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from math import ceil
from typing import TYPE_CHECKING, Any, Literal, TypedDict

from apscheduler.jobstores.base import JobLookupError

from tns.components.data_stream import COMPONENT as DATA_STREAM_COMPONENT
from tns.components.storage.const import (
    COMPONENT as STORAGE_COMPONENT,
    EVENT_CHECK_TIER,
    TIER_CATEGORY_RECORDER,
    TIER_SUBCATEGORY_SEGMENTS,
    CleanupJobNames,
)
from tns.components.storage.models import FilesMeta
from tns.components.storage.queries import get_time_period_fragments
from tns.const import (
    CAMERA_SEGMENT_DURATION,
    TEMP_DIR,
    TNS_SIGNAL_LAST_WRITE,
    TNS_SIGNAL_SHUTDOWN,
)
from tns.domains.camera.const import (
    CHUNKS_DIR_NAME,
    CONFIG_FFMPEG_LOGLEVEL,
    CONFIG_RECORDER,
    LEFTOVER_DIR_NAME,
)
from tns.domains.camera.fragmenter_process import (
    FragmenterWork,
    set_aside_leftovers,
)
from tns.domains.camera.joining import (
    concat_list,
    join_in_one_size,
    join_pieces,
    split_by_format,
    split_into_runs,
)
from tns.domains.camera.mp4_fmp4 import between_pauses_args, cuts_without_pauses
from tns.domains.camera.stream_health import get_stream_health_monitor
from tns.events import EventEmptyData
from tns.helpers.logs import LogPipe
from tns.helpers.platform import find_ffmpeg_binary, leave_out_of_search
from tns.helpers.recording_files import (
    INIT_FILENAMES,
    init_filename,
    is_hourly_file,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from apscheduler.schedulers.base import Job
    from sqlalchemy.orm import Session

    from tns import TNS
    from tns.components.storage import Storage
    from tns.domains.camera import AbstractCamera

LOGGER = logging.getLogger(__name__)
FRAGMENTER_DRAIN_TIMEOUT = CAMERA_SEGMENT_DURATION * 2
_SUBCLIP_EPSILON_SECONDS = 0.5
_DEFAULT_LOOKBACK_SECONDS = 15.0


def _ensure_utc(dt_value: datetime.datetime) -> datetime.datetime:
    """Normalize a naive or aware datetime into UTC."""
    if dt_value.tzinfo is None:
        return dt_value.replace(tzinfo=datetime.timezone.utc)
    return dt_value.astimezone(datetime.timezone.utc)


def _safe_unlink(path: str) -> None:
    """Remove a temporary file if it exists, ignoring OS errors."""
    if not path:
        return
    try:
        os.remove(path)
    except OSError:
        pass


def _is_progressive_fragment(frag: Fragment) -> bool:
    """Return True if fragment is a compacted hourly or multi-segment MP4."""
    return bool(
        is_hourly_file(frag.filename or "")
        or (
            frag.duration is not None
            and float(frag.duration) > CAMERA_SEGMENT_DURATION * 4
        )
    )

_EXECUTOR_LOCK = threading.Lock()
_FRAGMENTER_EXECUTOR: ThreadPoolExecutor | None = None


def _get_fragmenter_executor() -> ThreadPoolExecutor:
    """Return the shared thread pool executor for segment fragmentation."""
    global _FRAGMENTER_EXECUTOR  # noqa: PLW0603
    if _FRAGMENTER_EXECUTOR is None:
        with _EXECUTOR_LOCK:
            if _FRAGMENTER_EXECUTOR is None:
                _FRAGMENTER_EXECUTOR = ThreadPoolExecutor(
                    max_workers=min(8, max(2, os.cpu_count() or 4)),
                    thread_name_prefix="tns_fragmenter",
                )
    return _FRAGMENTER_EXECUTOR


def shutdown_fragmenter_executor(wait: bool = True) -> None:
    """Shut down the shared fragmenter thread pool executor."""
    global _FRAGMENTER_EXECUTOR  # noqa: PLW0603
    with _EXECUTOR_LOCK:
        executor = _FRAGMENTER_EXECUTOR
        _FRAGMENTER_EXECUTOR = None
    if executor is not None:
        executor.shutdown(wait=wait)


_SHUTDOWN_HOOK_VIS: weakref.WeakSet[Any] = weakref.WeakSet()


def _shutdown_fragmenter_pool() -> None:
    """Shut down the shared fragmenter executor after all fragmenters stop."""
    shutdown_fragmenter_executor(wait=True)


class _OutputCollectorQueue:
    """In-memory output collector queue that relays emitted items immediately."""

    def __init__(self, on_emit: Callable[[dict[str, Any]], None]) -> None:
        self.items: list[dict[str, Any]] = []
        self._on_emit = on_emit

    def put(self, item: dict[str, Any]) -> None:
        """Collect item and forward it to the output handler."""
        self.items.append(item)
        self._on_emit(item)


class _FragmenterInputQueue:
    """Adapter exposing queue-like .put() over FragmenterThreadPoolWorker."""

    def __init__(self, worker: FragmenterThreadPoolWorker) -> None:
        self._worker = worker

    def put(self, item: dict[str, Any], timeout: float | None = None) -> None:  # noqa: ARG002
        """Submit item with per-camera single-flight coalescing."""
        self._worker.enqueue(item)


class FragmenterThreadPoolWorker:
    """In-process thread-pool worker for segment fragmentation."""

    def __init__(
        self,
        vis: TNS,
        storage: Storage,
        camera: AbstractCamera,
        temp_segments_folder: str,
        segments_folder: str,
        metadata_callback: Callable[[dict[str, Any]], None],
    ) -> None:
        self._vis = vis
        self._storage = storage
        self._camera = camera
        self._worker_event = threading.Event()
        self.on_metadata = metadata_callback
        self._output_callback = self.work_output
        self._work = FragmenterWork(
            camera.identifier,
            temp_segments_folder,
            segments_folder,
            camera.timelapse_folder,
            camera.temp_timelapse_folder,
            self._worker_event,
            copies_video=lambda: camera.saves_video_unchanged,
            camera_times=lambda: camera.records_camera_times,
            recording_epoch=lambda: camera.recording_epoch,
        )
        self._work.initialize()
        self._state_lock = threading.Lock()
        self._in_flight = False
        self._pending_item: dict[str, Any] | None = None
        self._stopped = False
        self._drain_event = threading.Event()
        self._drain_event.set()
        self.input_queue = _FragmenterInputQueue(self)

    def enqueue(self, item: dict[str, Any]) -> None:
        """Submit item to the shared executor, coalescing redundant ticks."""
        with self._state_lock:
            if self._stopped:
                return
            if self._in_flight:
                if (
                    self._pending_item is None
                    or self._pending_item.get("cmd") != "drain"
                    or item.get("cmd") == "drain"
                ):
                    self._pending_item = item
                return
            self._in_flight = True
            self._drain_event.clear()
            self._submit(item)

    def _submit(self, item: dict[str, Any]) -> None:
        try:
            _get_fragmenter_executor().submit(self._execute_item, item)
        except RuntimeError:
            self._in_flight = False
            self._drain_event.set()

    def _execute_item(self, item: dict[str, Any]) -> None:
        resubmitted = False
        try:
            collector = _OutputCollectorQueue(self._output_callback)
            self._work.output_queue = collector
            result = self._work.work_input(item)
            if isinstance(result, dict):
                self._output_callback(result)
        except Exception:  # pylint: disable=broad-except
            LOGGER.exception(
                "Fragmenter worker failed for camera %s",
                self._camera.identifier,
            )
        finally:
            with self._state_lock:
                if self._pending_item is not None and not self._stopped:
                    next_item = self._pending_item
                    self._pending_item = None
                    self._submit(next_item)
                    resubmitted = self._in_flight
                if not resubmitted:
                    self._in_flight = False
                    self._drain_event.set()

    def drain(self, timeout: float | None = FRAGMENTER_DRAIN_TIMEOUT) -> bool:
        """Fragment all pending segments, blocking until done or timeout."""
        with self._state_lock:
            if not self._stopped:
                drain_item: dict[str, Any] = {"cmd": "drain"}
                if self._in_flight:
                    self._pending_item = drain_item
                else:
                    self._in_flight = True
                    self._drain_event.clear()
                    self._submit(drain_item)
        return self._drain_event.wait(timeout=timeout)

    def stop(self) -> None:
        """Stop accepting new work and wait briefly for active execution."""
        with self._state_lock:
            self._stopped = True
            self._pending_item = None
        self._drain_event.wait(timeout=FRAGMENTER_DRAIN_TIMEOUT)
        log_pipe = getattr(self._work, "_log_pipe", None)
        if log_pipe is not None:
            log_pipe.close()

    def work_output(self, item: dict[str, Any] | None) -> None:
        """Relay metadata and disk-space alerts from worker to TNS."""
        if item is None:
            return

        if item.get("error") == "no_space_left":
            self._vis.dispatch_event(
                EVENT_CHECK_TIER.format(
                    camera_identifier=self._camera.identifier,
                    tier_id=0,
                    category=TIER_CATEGORY_RECORDER,
                    subcategory=TIER_SUBCATEGORY_SEGMENTS,
                ),
                EventEmptyData(),
                store=False,
            )
            self._storage.cleanup_manager.run_job(CleanupJobNames.ORPHANED_FILES)

        if "path" in item:
            self.on_metadata(item)

        if item.get("unusable_camera_times"):
            # Waits for the recorder to finish its last piece, which is saved here
            threading.Thread(
                target=self._camera.give_up_camera_times,
                name="tns.fragmenter.give_up_camera_times",
                daemon=True,
            ).start()

        if piece := item.get("saved_piece"):
            get_stream_health_monitor(self._vis).record_piece(
                self._camera.identifier,
                _ensure_utc(piece["orig_ctime"]).timestamp(),
                piece["duration"],
                # Converted video has another number of frames, but never none
                piece["frames"]
                if self._camera.saves_video_unchanged or piece["frames"] == 0
                else None,
                sub_stream=piece["sub_stream"],
            )

        self._worker_event.set()


class Fragmenter:
    """Convert MP4 to fragmented MP4 for streaming."""

    def __init__(
        self,
        vis: TNS,
        camera: AbstractCamera,
    ) -> None:
        self._logger = logging.getLogger(f"{self.__module__}.{camera.identifier}")
        self._vis = vis
        self._camera = camera
        self._storage = vis.data[STORAGE_COMPONENT]
        os.makedirs(camera.temp_segments_folder, exist_ok=True)
        # Pieces keep this mark when they are moved to the recordings
        leave_out_of_search(camera.temp_segments_folder)
        if camera.temp_timelapse_folder is not None:
            os.makedirs(camera.temp_timelapse_folder, exist_ok=True)
        for init_name in INIT_FILENAMES:
            self._storage.ignore_file(init_name)

        self._log_pipe_lock = threading.Lock()
        self._log_pipe_ffmpeg_instance: LogPipe | None = None

        self._lock = threading.Lock()
        self._worker_event = threading.Event()
        self._fragment_worker: FragmenterThreadPoolWorker | None = None
        self._fragment_job: Job | None = None
        self._fragment_job_id = f"fragment_{self._camera.identifier}"
        self._event_listeners = []
        self._event_listeners.append(
            vis.register_signal_handler(TNS_SIGNAL_SHUTDOWN, self._shutdown)
        )
        if (
            DATA_STREAM_COMPONENT in getattr(vis, "data", {})
            and vis not in _SHUTDOWN_HOOK_VIS
        ):
            _SHUTDOWN_HOOK_VIS.add(vis)
            vis.register_signal_handler(
                TNS_SIGNAL_LAST_WRITE, _shutdown_fragmenter_pool
            )

    @property
    def _log_pipe_ffmpeg(self) -> LogPipe:
        """Lazily allocate the FFmpeg LogPipe when concatenation runs."""
        with self._log_pipe_lock:
            if self._log_pipe_ffmpeg_instance is None:
                self._log_pipe_ffmpeg_instance = LogPipe(
                    logging.getLogger(
                        f"{self.__module__}.{self._camera.identifier}.ffmpeg"
                    ),
                    logging.ERROR,
                )
            return self._log_pipe_ffmpeg_instance

    def _close_log_pipe_ffmpeg(self) -> None:
        """Close and clear the lazy FFmpeg LogPipe if allocated."""
        with self._log_pipe_lock:
            pipe = self._log_pipe_ffmpeg_instance
            self._log_pipe_ffmpeg_instance = None
        if pipe is not None:
            pipe.close()

    def start(self) -> None:
        """Start the fragmentation thread-pool worker and the job that feeds it."""
        with self._lock:
            if self._fragment_worker is not None:
                return

            self._logger.debug("Starting fragmenter")
            leftover_folder = os.path.join(
                os.path.dirname(self._camera.temp_segments_folder),
                LEFTOVER_DIR_NAME,
                self._camera.identifier,
            )
            try:
                has_leftovers = set_aside_leftovers(
                    self._camera.temp_segments_folder, leftover_folder
                )
            except OSError as error:
                self._logger.warning("Could not look for unsaved video: %s", error)
                has_leftovers = False
            self._fragment_worker = FragmenterThreadPoolWorker(
                self._vis,
                self._storage,
                self._camera,
                self._camera.temp_segments_folder,
                self._camera.segments_folder,
                self._on_metadata_from_worker,
            )
            if has_leftovers:
                self._fragment_worker.enqueue(
                    {"cmd": "leftovers", "folder": leftover_folder}
                )
            self._fragment_job = self._vis.background_scheduler.add_job(
                self._fragment_command,
                "interval",
                seconds=1,
                id=self._fragment_job_id,
                max_instances=1,
                coalesce=True,
                replace_existing=True,
            )
        get_stream_health_monitor(self._vis).start_camera(self._camera.identifier)

    def stop(self) -> None:
        """Stop the fragmentation thread-pool worker and the job that feeds it."""
        get_stream_health_monitor(self._vis).stop_camera(self._camera.identifier)
        with self._lock:
            if self._fragment_worker is not None:
                self._logger.debug("Stopping fragmenter")
                if self._fragment_job is not None:
                    try:
                        self._fragment_job.remove()
                    except JobLookupError:
                        pass
                    except Exception:  # pylint: disable=broad-except
                        self._logger.exception("Failed to remove fragment job.")
                    self._fragment_job = None

                # Recordings stopped along with the camera need their last segments
                if not self._fragment_worker.drain(timeout=FRAGMENTER_DRAIN_TIMEOUT):
                    self._logger.warning("Timed out fragmenting remaining segments")
                self._fragment_worker.stop()
                self._fragment_worker = None
        self._close_log_pipe_ffmpeg()

    def _on_metadata_from_worker(self, item) -> None:
        """Update temporary_files_meta with metadata from worker."""
        self._storage.temporary_files_meta[item["path"]] = FilesMeta(
            orig_ctime=item["orig_ctime"], duration=item["duration"]
        )

    def _fragment_command(self) -> None:
        """Periodically send work to the thread-pool worker."""
        # Local reference since stop() may clear the worker from another thread
        worker = self._fragment_worker
        if worker is None or self._camera.stopped.is_set():
            return

        worker.input_queue.put({"cmd": "fragment"}, timeout=1)

    def _shutdown(self) -> None:
        """Handle shutdown event."""
        self._logger.debug("Shutting down fragment thread")
        if not self._camera.stopped.is_set():
            self._camera.stopped.wait(timeout=10)
        self.stop()
        self._close_log_pipe_ffmpeg()

    def unload(self) -> None:
        """Unload fragmenter."""
        self._logger.debug("Unloading fragmenter")
        self._shutdown()
        for unsubscribe in self._event_listeners:
            unsubscribe()

    def _join_runs(
        self,
        fragments: list[Fragment],
        file_uuid: str,
        init_path: str | None,
        temp_parts: list[str],
    ) -> dict[int, str | None]:
        """Join the pieces of every run of the recorder into a temporary file.

        Returns that file for the first fragment of a run, and None for the others.
        """
        joined: dict[int, str | None] = {}
        index = 0
        for progressive, group in itertools.groupby(
            fragments, key=_is_progressive_fragment
        ):
            pieces = list(group)
            if progressive:
                index += len(pieces)
                continue
            for run in split_into_runs(pieces):
                if len(run) > 1:
                    part = os.path.join(TEMP_DIR, f"{file_uuid}_run_{index}.mp4")
                    temp_parts.append(part)
                    if join_pieces(
                        [(piece.path, piece.duration) for piece in run],
                        part,
                        temp_dir=TEMP_DIR,
                        init_path=init_path,
                    ):
                        joined |= dict.fromkeys(range(index, index + len(run)))
                        joined[index] = part
                index += len(run)
        return joined

    def _cut_out(
        self,
        path: str,
        output_path: str,
        offset: float,
        seconds: float,
        *,
        ffmpeg_bin: str,
        loglevel: str,
        log_pipe: LogPipe,
        has_pauses: bool = False,
    ) -> bool:
        """Copy a part of a joined file into a file of its own."""
        for audio_codec in ("copy", "aac"):
            command = [
                ffmpeg_bin,
                "-hide_banner",
                "-loglevel",
                loglevel,
                "-fflags",
                "+genpts",
                "-ss",
                f"{offset:.3f}",
                "-i",
                path,
                "-t",
                f"{seconds:.3f}",
                "-c:v",
                "copy",
                "-c:a",
                audio_codec,
                *(between_pauses_args(audio_codec) if has_pauses else ()),
                "-avoid_negative_ts",
                "make_zero",
                "-movflags",
                "+faststart",
                "-y",
                output_path,
            ]
            try:
                sp.run(  # type: ignore[call-overload]
                    command, stdout=log_pipe, stderr=log_pipe, check=True
                )
            except (sp.CalledProcessError, OSError) as err:
                _safe_unlink(output_path)
                if audio_codec == "aac":
                    self._logger.error(err)
            else:
                return True
        return False

    def _prepare_concat_inputs(
        self,
        *,
        fragments: list[Fragment],
        file_uuid: str,
        ffmpeg_bin: str,
        loglevel: str,
        log_pipe: LogPipe,
        init_path: str,
        has_init: bool,
        clip_start: datetime.datetime | None,
        clip_end: datetime.datetime | None,
        joined_runs: dict[int, str | None],
        temp_parts: list[str],
    ) -> list[tuple[str, float | None]]:
        """Build the input for concat_list, sub-clipping compacted MP4s."""
        recorder_obj = getattr(self._camera, "recorder", None)
        raw_lookback = getattr(recorder_obj, "lookback", _DEFAULT_LOOKBACK_SECONDS)
        lookback = (
            float(raw_lookback)
            if isinstance(raw_lookback, (int, float))
            and not isinstance(raw_lookback, bool)
            else _DEFAULT_LOOKBACK_SECONDS
        )

        concat_inputs: list[tuple[str, float | None]] = []
        for idx, frag in enumerate(fragments):
            if idx in joined_runs:
                if joined_run := joined_runs[idx]:
                    concat_inputs.append((joined_run, None))
                continue

            if _is_progressive_fragment(frag):
                frag_start = _ensure_utc(frag.creation_time)
                frag_dur = (
                    float(frag.duration)
                    if frag.duration is not None and frag.duration > 0
                    else float(CAMERA_SEGMENT_DURATION)
                )
                frag_end = frag_start + datetime.timedelta(seconds=frag_dur)

                if clip_start is not None or clip_end is not None:
                    bound_start = (
                        _ensure_utc(clip_start)
                        if clip_start is not None
                        else frag_start
                    )
                    bound_end = (
                        _ensure_utc(clip_end) if clip_end is not None else frag_end
                    )
                    sub_start = max(frag_start, bound_start)
                    sub_end = min(frag_end, bound_end)
                elif len(fragments) > 1:
                    if idx < len(fragments) - 1:
                        next_start = _ensure_utc(fragments[idx + 1].creation_time)
                        sub_end = (
                            min(frag_end, next_start)
                            if next_start > frag_start
                            else frag_end
                        )
                        tail_secs = min(
                            frag_dur, lookback + CAMERA_SEGMENT_DURATION * 2
                        )
                        sub_start = max(
                            frag_start,
                            sub_end - datetime.timedelta(seconds=tail_secs),
                        )
                    else:
                        prev_frag = fragments[idx - 1]
                        prev_dur = (
                            float(prev_frag.duration)
                            if prev_frag.duration is not None
                            and prev_frag.duration > 0
                            else float(CAMERA_SEGMENT_DURATION)
                        )
                        prev_end = _ensure_utc(
                            prev_frag.creation_time
                        ) + datetime.timedelta(seconds=prev_dur)
                        sub_start = (
                            max(frag_start, prev_end)
                            if prev_end < frag_end
                            else frag_start
                        )
                        head_secs = min(
                            frag_dur, lookback + CAMERA_SEGMENT_DURATION * 4
                        )
                        sub_end = min(
                            frag_end,
                            sub_start + datetime.timedelta(seconds=head_secs),
                        )
                else:
                    sub_start, sub_end = frag_start, frag_end

                offset = max(0.0, (sub_start - frag_start).total_seconds())
                span_sec = (sub_end - sub_start).total_seconds()
                if span_sec <= 0:
                    continue

                cuts = cuts_without_pauses(frag.path, offset, span_sec)
                if (
                    offset > _SUBCLIP_EPSILON_SECONDS
                    or span_sec < frag_dur - _SUBCLIP_EPSILON_SECONDS
                    or len(cuts) > 1
                ):
                    for cut, (cut_offset, cut_seconds) in enumerate(cuts):
                        tmp_part = os.path.join(
                            TEMP_DIR, f"{file_uuid}_part_{idx}_{cut}.mp4"
                        )
                        temp_parts.append(tmp_part)
                        if not self._cut_out(
                            frag.path,
                            tmp_part,
                            cut_offset,
                            cut_seconds,
                            ffmpeg_bin=ffmpeg_bin,
                            loglevel=loglevel,
                            log_pipe=log_pipe,
                            has_pauses=len(cuts) > 1,
                        ):
                            return []
                        concat_inputs.append((tmp_part, None))
                    continue

            if (
                has_init
                and frag.path.lower().endswith(".m4s")
                and os.path.isfile(frag.path)
            ):
                tmp_m4s_mp4 = os.path.join(
                    TEMP_DIR, f"{file_uuid}_m4s_{idx}.mp4"
                )
                temp_parts.append(tmp_m4s_mp4)
                with (
                    open(init_path, "rb") as init_f,
                    open(frag.path, "rb") as seg_f,
                    open(tmp_m4s_mp4, "wb") as out_f,
                ):
                    out_f.write(init_f.read())
                    out_f.write(seg_f.read())
                concat_inputs.append((tmp_m4s_mp4, frag.duration))
                continue

            concat_inputs.append((frag.path, frag.duration))

        return concat_inputs

    def _concatenate_formats(
        self,
        runs: list[list[Fragment]],
        filename: str,
        clip_start: datetime.datetime | None,
        clip_end: datetime.datetime | None,
    ) -> str | Literal[False]:
        """Concatenate fragments that do not fit into one file without encoding."""
        parts: list[str] = []
        try:
            for run in runs:
                part = self.concatenate_fragments(
                    run, clip_start=clip_start, clip_end=clip_end
                )
                if part:
                    parts.append(part)
            if len(parts) < len(runs):
                self._logger.warning(
                    "%d of %d parts are missing in the joined recording",
                    len(runs) - len(parts),
                    len(runs),
                )
            if not parts or not join_in_one_size(parts, filename):
                return False
        finally:
            for part in parts:
                _safe_unlink(part)
        return filename

    def concatenate_fragments(
        self,
        fragments: list[Fragment],
        clip_start: datetime.datetime | None = None,
        clip_end: datetime.datetime | None = None,
    ) -> str | Literal[False]:
        """Concatenate fragments into a single mp4 file."""
        if not fragments:
            return False

        os.makedirs(TEMP_DIR, exist_ok=True)
        file_uuid = str(uuid.uuid4())
        filename = os.path.join(TEMP_DIR, f"{file_uuid}.mp4")

        runs = split_by_format(fragments)
        if not runs:
            return False
        if len(runs) > 1:
            return self._concatenate_formats(runs, filename, clip_start, clip_end)

        fragments = runs[0]
        init_name = init_filename(fragments[0].filename or "")
        chunks_init = os.path.join(
            self._camera.segments_folder, CHUNKS_DIR_NAME, init_name
        )
        init_path = (
            chunks_init
            if os.path.isfile(chunks_init)
            else os.path.join(self._camera.segments_folder, init_name)
        )
        has_init = os.path.isfile(init_path)
        has_progressive = any(_is_progressive_fragment(frag) for frag in fragments)

        ffmpeg_bin = find_ffmpeg_binary() or "ffmpeg"
        loglevel = self._camera.config[CONFIG_RECORDER][CONFIG_FFMPEG_LOGLEVEL]
        log_pipe = self._log_pipe_ffmpeg

        one_run = not has_progressive and len(split_into_runs(fragments)) == 1
        if one_run and join_pieces(
            [(frag.path, frag.duration) for frag in fragments],
            filename,
            temp_dir=TEMP_DIR,
            init_path=init_path if has_init else None,
        ):
            return filename

        temp_parts: list[str] = []
        concat_list_path = os.path.join(TEMP_DIR, f"{file_uuid}.concat.txt")
        try:
            joined_runs: dict[int, str | None] = {}
            if not one_run:
                joined_runs = self._join_runs(
                    fragments, file_uuid, init_path if has_init else None, temp_parts
                )
            concat_inputs = self._prepare_concat_inputs(
                fragments=fragments,
                file_uuid=file_uuid,
                ffmpeg_bin=ffmpeg_bin,
                loglevel=loglevel,
                log_pipe=log_pipe,
                init_path=init_path,
                has_init=has_init,
                clip_start=clip_start,
                clip_end=clip_end,
                joined_runs=joined_runs,
                temp_parts=temp_parts,
            )
            if not concat_inputs:
                return False

            with open(concat_list_path, "w", encoding="utf-8") as list_file:
                list_file.write(concat_list(concat_inputs))

            for audio_codec in ("copy", "aac"):
                concat_cmd = [
                    ffmpeg_bin,
                    "-hide_banner",
                    "-loglevel",
                    loglevel,
                    "-fflags",
                    "+genpts",
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    concat_list_path,
                    "-c:v",
                    "copy",
                    "-c:a",
                    audio_codec,
                    "-avoid_negative_ts",
                    "make_zero",
                    "-movflags",
                    "+faststart",
                    "-y",
                    filename,
                ]
                self._logger.debug(
                    f"Concat fallback command: {' '.join(concat_cmd)}"
                )
                try:
                    sp.run(  # type: ignore[call-overload]
                        concat_cmd,
                        stdout=log_pipe,
                        stderr=log_pipe,
                        check=True,
                    )
                except (sp.CalledProcessError, OSError) as err:
                    _safe_unlink(filename)
                    if audio_codec == "aac":
                        self._logger.error(err)
                        return False
                    self._logger.debug(
                        "Concat fallback with -c:a copy failed, retrying with aac: %s",
                        err,
                    )
                else:
                    return filename
        except Exception as err:  # pylint: disable=broad-except
            _safe_unlink(filename)
            self._logger.error(err)
            return False
        finally:
            _safe_unlink(concat_list_path)
            for tmp_part in temp_parts:
                _safe_unlink(tmp_part)
        return False


def _get_file_path(
    file: str,
    file_directive: bool,
) -> str:
    """Prepend 'file:' directive to file path if file_directive is True.

    'file:' Needed when ffmpeg reads a playlist from stdin.

    Windows backslash paths that contain spaces fail inside FFmpeg's HLS demuxer
    with ``Error when loading first segment`` / ``No such file or directory`` even
    when the file exists. Forward slashes work (see hourly_compactor._ffmpeg_path).
    """
    if file_directive:
        return "file:" + file.replace("\\", "/")
    return file


def gap_in_fragments(prev_fragment: Fragment, fragment: Fragment) -> bool:
    """Check if there is a gap between two fragments."""
    return (
        fragment.creation_time
        - (
            prev_fragment.creation_time
            + datetime.timedelta(seconds=prev_fragment.duration)
        )
    ).total_seconds() > 1


def get_skipped_segment_count(fragments: list[Fragment], skip_boundary: float) -> int:
    """Get the number of fragments a Playlist Delta Update can skip.

    Fragments are kept from the end of the playlist until they cover the skip
    boundary, everything before them is skipped.
    """
    kept_duration = 0.0
    for index in range(len(fragments) - 1, -1, -1):
        if kept_duration >= skip_boundary:
            return index + 1
        kept_duration += fragments[index].duration
    return 0


def generate_playlist(
    fragments: list[Fragment],
    init_file: str,
    media_sequence: int = 0,
    target_duration: int | None = None,
    *,
    discontinuity_sequence: int = 0,
    end: bool = False,
    file_directive: bool = False,
    can_skip_until: float | None = None,
    max_skipped_segments: int = 0,
) -> str:
    """Generate a playlist from a list of fragments.

    If can_skip_until is set, Playlist Delta Updates are advertised, and up to
    max_skipped_segments of the fragments older than the skip boundary are replaced
    by EXT-X-SKIP. Both are ignored for ended playlists.
    """
    skipped = 0
    if can_skip_until is not None and not end:
        skipped = min(
            get_skipped_segment_count(fragments, can_skip_until), max_skipped_segments
        )

    playlist = []
    playlist.append("#EXTM3U")
    # EXT-X-SKIP requires compatibility version 9
    playlist.append(f"#EXT-X-VERSION:{9 if skipped else 6}")

    playlist.append(f"#EXT-X-MEDIA-SEQUENCE:{media_sequence}")
    if discontinuity_sequence:
        playlist.append(f"#EXT-X-DISCONTINUITY-SEQUENCE:{discontinuity_sequence}")

    if target_duration:
        pass
    elif fragments and target_duration is None:
        target_duration = ceil(max(f.duration for f in fragments))
        target_duration = max(target_duration, CAMERA_SEGMENT_DURATION)
    else:
        target_duration = CAMERA_SEGMENT_DURATION

    playlist.append(f"#EXT-X-TARGETDURATION:{target_duration}")
    if can_skip_until is not None and not end:
        playlist.append(f"#EXT-X-SERVER-CONTROL:CAN-SKIP-UNTIL={can_skip_until}")
    playlist.append("#EXT-X-INDEPENDENT-SEGMENTS")
    if skipped:
        playlist.append(f"#EXT-X-SKIP:SKIPPED-SEGMENTS={skipped}")

    first_visible = fragments[skipped] if skipped < len(fragments) else None
    current_map_uri = _get_file_path(
        first_visible.init_uri
        if first_visible and first_visible.init_uri
        else init_file,
        file_directive,
    )
    playlist.append(f'#EXT-X-MAP:URI="{current_map_uri}"')

    # Compare against the last skipped fragment so a gap right after it is kept
    prev_fragment: Fragment | None = fragments[skipped - 1] if skipped else None
    if prev_fragment is not None:
        current_map_uri = _get_file_path(
            prev_fragment.init_uri or init_file, file_directive
        )
    for fragment in fragments[skipped:]:
        frag_map_uri = _get_file_path(fragment.init_uri or init_file, file_directive)
        map_changed = frag_map_uri != current_map_uri
        if prev_fragment and (gap_in_fragments(prev_fragment, fragment) or map_changed):
            playlist.append("#EXT-X-DISCONTINUITY")
        if map_changed:
            playlist.append(f'#EXT-X-MAP:URI="{frag_map_uri}"')
            current_map_uri = frag_map_uri
        program_date_time = fragment.creation_time.replace(
            tzinfo=datetime.timezone.utc
        ).isoformat(timespec="milliseconds")
        playlist.append(f"#EXT-X-PROGRAM-DATE-TIME:{program_date_time}")
        playlist.append(f"#EXTINF:{fragment.duration},")
        playlist.append(_get_file_path(fragment.path, file_directive))
        prev_fragment = fragment
    if end:
        playlist.append("#EXT-X-ENDLIST")
    return "\n".join(playlist)


@dataclass
class Fragment:
    """Represents a fragment of a mp4 file."""

    filename: str
    path: str
    duration: float
    creation_time: datetime.datetime
    init_uri: str | None = None


class Timespan(TypedDict):
    """Timespan of available HLS fragments."""

    start: int
    end: int
    duration: int


def get_available_timespans(
    get_session: Callable[[], Session],
    camera_identifiers: list[str],
    time_from: float,
    time_to: float | None = None,
) -> list[Timespan]:
    """Get the available timespans of HLS fragments for a time period."""
    files = get_time_period_fragments(
        camera_identifiers, time_from, time_to, get_session
    )
    spans: list[tuple[float, float]] = []
    for file in files:
        file_start = file.orig_ctime.timestamp()
        file_end = file_start + file.duration
        if spans and file_start <= spans[-1][1] + file.duration:
            spans[-1] = (spans[-1][0], file_end)
        else:
            spans.append((file_start, file_end))
    return [
        {"start": int(start), "end": int(end), "duration": int(end - start)}
        for start, end in spans
    ]
