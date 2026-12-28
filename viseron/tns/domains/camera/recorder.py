"""Base recorder."""

from __future__ import annotations

import datetime
import logging
import math
import os
import subprocess as sp
import threading
import time
import weakref
from abc import ABC, abstractmethod
from concurrent.futures import Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from functools import partial
from time import sleep
from typing import TYPE_CHECKING, Any, TypedDict

import cv2
import numpy as np
from sqlalchemy import case, delete, func, insert, select, update

from tns.components.data_stream import COMPONENT as DATA_STREAM_COMPONENT
from tns.components.storage.const import (
    COMPONENT as STORAGE_COMPONENT,
    TIER_CATEGORY_RECORDER,
    TIER_CATEGORY_SNAPSHOTS,
    TIER_SUBCATEGORY_EVENT_CLIPS,
    TIER_SUBCATEGORY_SEGMENTS,
    TIER_SUBCATEGORY_THUMBNAILS,
)
from tns.components.storage.locks import (
    file_is_locked,
    period_is_locked,
    recording_is_locked,
)
from tns.components.storage.models import (
    Files,
    Motion,
    MotionContours,
    Objects,
    PostProcessorResults,
    Recordings,
    TriggerTypes,
    TripwireEvents,
)
from tns.components.storage.queries import get_recording_fragments
from tns.const import (
    CAMERA_SEGMENT_DURATION,
    TEMP_DIR,
    TNS_SIGNAL_LAST_WRITE,
)
from tns.domains.camera.fragmenter import Fragment, generate_playlist
from tns.domains.camera.hd_picture import replace_picture, save_in_hd_later
from tns.domains.camera.hourly_compactor import SEGMENT_FILE_LOCK
from tns.domains.camera.recordings_changed import announce_recordings_changed
from tns.domains.camera.schedule import resolve_timezone
from tns.domains.events.registry import get_event_type_registry
from tns.domains.object_detector.tripwire import (
    VALID_CROSS_DIRECTIONS,
    merge_trigger_directions,
)
from tns.events import EventData
from tns.helpers import (
    create_directory,
    daterange_to_utc,
    draw_objects,
    get_utc_offset,
    utc_from_timestamp,
    utcnow,
)
from tns.helpers.platform import (
    find_ffmpeg_binary,
    find_ffprobe_binary,
    list_names,
    move_file,
    sanitize_filename,
    to_files_url,
    to_picture_url,
)
from tns.helpers.recording_files import (
    INIT_FILENAMES,
    init_filename,
    is_hourly_file,
    is_init_file,
    is_sub_stream_file,
)
from tns.helpers.validators import UNDEFINED
from tns.tns_types import SnapshotDomain
from tns.watchdog.thread_watchdog import RestartableThread

from .const import (
    CHUNKS_DIR_NAME,
    CONFIG_FILENAME_PATTERN,
    CONFIG_IDLE_TIMEOUT,
    CONFIG_LOOKBACK,
    CONFIG_MAX_RECORDING_TIME,
    CONFIG_RECORDER,
    CONFIG_SAVE_TO_DISK,
    CONFIG_SCHEDULE,
    CONFIG_THUMBNAIL,
    CONTINUOUS_THUMBNAIL_DIR_NAME,
    DEFAULT_LOOKBACK,
    DOMAIN,
    EVENT_RECORDER_COMPLETE,
    EVENT_RECORDER_START,
    EVENT_RECORDER_STOP,
)
from .entity.binary_sensor import RecorderBinarySensor
from .entity.image import ThumbnailImage

if TYPE_CHECKING:
    from collections.abc import Callable, Container, Sequence

    from sqlalchemy.orm import Session

    from tns import TNS
    from tns.domains.camera import AbstractCamera, FailedCamera
    from tns.domains.object_detector.detected_object import DetectedObject

    from .shared_frames import SharedFrame

LOGGER = logging.getLogger(__name__)

_ANALYTICS_TRIGGER_TO_SNAPSHOT_DOMAIN: dict[TriggerTypes, SnapshotDomain] = {
    TriggerTypes.TRESPASS: SnapshotDomain.TRESPASS,
    TriggerTypes.PEOPLE_COUNTER: SnapshotDomain.PEOPLE_COUNTER,
    TriggerTypes.LICENSE_PLATE: SnapshotDomain.LICENSE_PLATE,
}
_KIND_TO_SNAPSHOT_DOMAIN: dict[str, SnapshotDomain] = {
    "trespass": SnapshotDomain.TRESPASS,
    "people_counter": SnapshotDomain.PEOPLE_COUNTER,
    "license_plate": SnapshotDomain.LICENSE_PLATE,
}
# Tripwire (trespass / people counter) proof snapshots are written at the exact
# crossing moment by the object detector (tripwire_capture), independent of
# recording, so the recorder must never write a second, clip-timed copy.
_TRIPWIRE_SNAPSHOT_DOMAINS = frozenset(
    {SnapshotDomain.TRESPASS, SnapshotDomain.PEOPLE_COUNTER}
)
IN_PROGRESS_GRACE_SECONDS = 120
ZERO_UTC_OFFSET = datetime.timedelta(0)
# Recording thumbnails are HD (same source as the recording, capped at 1080p width).
THUMBNAIL_MAX_WIDTH = 1920
THUMBNAIL_JPEG_QUALITY = 82
THUMBNAIL_EXECUTOR_MAX_WORKERS = 2

_THUMBNAIL_EXECUTOR_LOCK = threading.Lock()
_THUMBNAIL_EXECUTOR: ThreadPoolExecutor | None = None
_THUMBNAIL_FUTURES_LOCK = threading.Lock()
_THUMBNAIL_FUTURES: set[Future[Any]] = set()
_LATEST_THUMBNAIL_LOCK = threading.Lock()
_LATEST_THUMBNAIL_PENDING: dict[str, tuple[str, np.ndarray]] = {}
_LATEST_THUMBNAIL_IN_FLIGHT: set[str] = set()
_SHUTDOWN_HOOK_VIS: weakref.WeakSet[Any] = weakref.WeakSet()
_ANALYTICS_SNAPSHOT_SEQ_LOCK = threading.Lock()
_ANALYTICS_SNAPSHOT_SEQ = 0


def _next_analytics_snapshot_seq() -> int:
    """Return a monotonically increasing sequence number for snapshot filenames."""
    global _ANALYTICS_SNAPSHOT_SEQ  # noqa: PLW0603
    with _ANALYTICS_SNAPSHOT_SEQ_LOCK:
        _ANALYTICS_SNAPSHOT_SEQ += 1
        return _ANALYTICS_SNAPSHOT_SEQ


def _get_thumbnail_executor() -> ThreadPoolExecutor:
    """Return the lazily initialized shared thumbnail ThreadPoolExecutor."""
    global _THUMBNAIL_EXECUTOR  # noqa: PLW0603
    if _THUMBNAIL_EXECUTOR is None:
        with _THUMBNAIL_EXECUTOR_LOCK:
            if _THUMBNAIL_EXECUTOR is None:
                _THUMBNAIL_EXECUTOR = ThreadPoolExecutor(
                    max_workers=THUMBNAIL_EXECUTOR_MAX_WORKERS,
                    thread_name_prefix="tns_thumbnail",
                )
    return _THUMBNAIL_EXECUTOR


def shutdown_thumbnail_executor(wait: bool = False) -> None:
    """Shut down the shared thumbnail executor cleanly."""
    global _THUMBNAIL_EXECUTOR  # noqa: PLW0603
    with _THUMBNAIL_EXECUTOR_LOCK:
        executor = _THUMBNAIL_EXECUTOR
        _THUMBNAIL_EXECUTOR = None
    with _LATEST_THUMBNAIL_LOCK:
        _LATEST_THUMBNAIL_PENDING.clear()
        _LATEST_THUMBNAIL_IN_FLIGHT.clear()
    if executor is not None:
        executor.shutdown(wait=wait)


def _shutdown_thumbnails_on_last_write() -> None:
    """Flush queued thumbnail writes and stop the executor after cameras stop."""
    drain_thumbnail_futures(timeout=2.0)
    shutdown_thumbnail_executor(wait=True)


def drain_thumbnail_futures(timeout: float = 5.0) -> None:
    """Wait until all queued thumbnail writes complete or timeout expires."""
    deadline = time.monotonic() + max(0.0, timeout)
    while True:
        with _THUMBNAIL_FUTURES_LOCK:
            for done_future in [f for f in _THUMBNAIL_FUTURES if f.done()]:
                _THUMBNAIL_FUTURES.discard(done_future)
            pending = list(_THUMBNAIL_FUTURES)
        if not pending:
            return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        wait(pending, timeout=remaining)


def _submit_thumbnail_future(fn: Callable[..., Any], *args: Any) -> Future[Any] | None:
    """Submit a task to the shared thumbnail executor and track its future."""
    executor = _get_thumbnail_executor()
    try:
        future = executor.submit(fn, *args)
    except RuntimeError:
        return None
    with _THUMBNAIL_FUTURES_LOCK:
        _THUMBNAIL_FUTURES.add(future)

    def _cleanup(done: Future[Any]) -> None:
        with _THUMBNAIL_FUTURES_LOCK:
            _THUMBNAIL_FUTURES.discard(done)

    future.add_done_callback(_cleanup)
    return future


def _has_relative_coords(obj: Any) -> bool:
    """Return True if detected object has numeric relative bounding box coordinates."""
    return all(
        isinstance(getattr(obj, attr, None), (int, float))
        and not isinstance(getattr(obj, attr, None), bool)
        for attr in ("rel_x1", "rel_y1", "rel_x2", "rel_y2")
    )


def _prepare_thumbnail_frame(
    frame: np.ndarray, objects: Sequence[DetectedObject] | None
) -> np.ndarray:
    """Downscale frame proportionally to <=THUMBNAIL_MAX_WIDTH and draw object boxes."""
    height, width = frame.shape[:2]
    if width > THUMBNAIL_MAX_WIDTH:
        scale = THUMBNAIL_MAX_WIDTH / float(width)
        target_width = THUMBNAIL_MAX_WIDTH
        target_height = max(1, int(round(height * scale)))
        prepared = cv2.resize(
            frame,
            (target_width, target_height),
            interpolation=cv2.INTER_AREA,
        )
    else:
        target_width = width
        target_height = height
        prepared = frame.copy() if objects else frame

    if objects:
        object_list = list(objects)
        # Thumbnails (<id>.jpg, latest_thumbnail.jpg) are user-facing —
        # never draw the internal "Filter: <name>" tuning overlay on them.
        if all(_has_relative_coords(obj) for obj in object_list):
            draw_objects(
                prepared,
                object_list,
                resolution=(target_width, target_height),
                show_filter=False,
            )
        else:
            draw_objects(prepared, object_list, show_filter=False)

    return prepared


def _probe_clip_duration(clip_path: str) -> float | None:
    """Return MP4 duration in seconds via ffprobe, or None if unavailable."""
    ffprobe_bin = find_ffprobe_binary() or "ffprobe"
    cmd = [
        ffprobe_bin,
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        clip_path,
    ]
    try:
        completed = sp.run(  # noqa: S603
            cmd,
            check=False,
            capture_output=True,
            timeout=5,
        )
    except Exception:  # pylint: disable=broad-exception-caught
        return None
    if completed.returncode != 0 or not completed.stdout:
        return None
    try:
        duration = float(completed.stdout.decode("utf-8", errors="ignore").strip())
    except (ValueError, TypeError):
        return None
    if not math.isfinite(duration) or duration <= 0:
        return None
    return duration


def _compute_clip_thumbnail_seek_seconds(
    lookback: float,
    segment_duration: float,
    clip_duration: float | None,
) -> float:
    """Return seek offset near the recording trigger, clamped below clip duration."""
    target_offset = max(0.0, float(lookback) + float(segment_duration))
    if clip_duration is not None and math.isfinite(clip_duration) and clip_duration > 0:
        margin = min(0.5, clip_duration * 0.25)
        max_seek = max(0.0, clip_duration - margin)
        return min(target_offset, max_seek)
    return target_offset


def _clamp_clip_seek(offset: float, clip_duration: float | None) -> float:
    """Clamp a clip seek offset to [0, clip_duration - margin]."""
    seek = max(0.0, float(offset)) if math.isfinite(offset) else 0.0
    if clip_duration is not None and math.isfinite(clip_duration) and clip_duration > 0:
        margin = min(0.5, clip_duration * 0.25)
        seek = min(seek, max(0.0, clip_duration - margin))
    return seek


def _utc_timestamp(value: datetime.datetime) -> float:
    """Epoch seconds for a DB datetime (naive values are UTC)."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=datetime.timezone.utc)
    return value.timestamp()


def _frame_capture_time(shared_frame: Any, fallback: datetime.datetime) -> float:
    """Wall-clock capture time of a detection frame, else the fallback time."""
    capture_time = getattr(shared_frame, "capture_time", None)
    if (
        isinstance(capture_time, (int, float))
        and not isinstance(capture_time, bool)
        and math.isfinite(capture_time)
        and capture_time > 0
    ):
        return float(capture_time)
    return fallback.timestamp()


def _is_resolution_upgrade(
    frame: np.ndarray, current: np.ndarray | None, current_path: str
) -> bool:
    """Return True if ``frame`` yields a wider thumbnail than the current one."""
    current_width: int | None = None
    if isinstance(current, np.ndarray) and current.size > 0:
        current_width = int(current.shape[1])
    else:
        existing = cv2.imread(current_path)
        if isinstance(existing, np.ndarray) and existing.size > 0:
            current_width = int(existing.shape[1])
    if current_width is None:
        return True
    return min(int(frame.shape[1]), THUMBNAIL_MAX_WIDTH) > current_width


def _write_jpeg_atomic(path: str, frame: np.ndarray, logger: logging.Logger) -> bool:
    """Atomically write JPEG at quality 82 via .tmp.<tid>.jpg staging rename."""
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp_path = f"{path}.tmp.{threading.get_ident()}.jpg"
    try:
        saved = cv2.imwrite(
            tmp_path,
            frame,
            [int(cv2.IMWRITE_JPEG_QUALITY), THUMBNAIL_JPEG_QUALITY],
        )
        if not saved:
            logger.error(f"Failed saving thumbnail {path} to disk")
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
            return False
        os.replace(tmp_path, path)
    except Exception as err:  # pylint: disable=broad-except # noqa: BLE001
        logger.error(f"Failed saving thumbnail {path} to disk: {err}")
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        return False
    return True


def _drain_latest_thumbnail(camera_identifier: str, logger: logging.Logger) -> None:
    """Drain coalesced latest_thumbnail.jpg updates single-flight per camera."""
    while True:
        with _LATEST_THUMBNAIL_LOCK:
            pending = _LATEST_THUMBNAIL_PENDING.pop(camera_identifier, None)
            if pending is None:
                _LATEST_THUMBNAIL_IN_FLIGHT.discard(camera_identifier)
                return
        latest_path, frame = pending
        try:
            _write_jpeg_atomic(latest_path, frame, logger)
        except Exception:  # pylint: disable=broad-except # noqa: BLE001
            logger.exception("Unexpected error writing latest_thumbnail.jpg")


def _enqueue_latest_thumbnail(
    camera_identifier: str,
    latest_path: str,
    frame: np.ndarray,
    logger: logging.Logger,
) -> None:
    """Coalesce latest_thumbnail.jpg writes single-flight per camera."""
    should_submit = False
    with _LATEST_THUMBNAIL_LOCK:
        _LATEST_THUMBNAIL_PENDING[camera_identifier] = (latest_path, frame)
        if camera_identifier not in _LATEST_THUMBNAIL_IN_FLIGHT:
            _LATEST_THUMBNAIL_IN_FLIGHT.add(camera_identifier)
            should_submit = True
    if should_submit:
        future = _submit_thumbnail_future(
            _drain_latest_thumbnail, camera_identifier, logger
        )
        if future is None:
            with _LATEST_THUMBNAIL_LOCK:
                _LATEST_THUMBNAIL_IN_FLIGHT.discard(camera_identifier)
                _LATEST_THUMBNAIL_PENDING.pop(camera_identifier, None)


def _write_thumbnail_from_cache(
    camera_identifier: str,
    thumbnail_path: str,
    latest_path: str | None,
    cached_snapshot_path: str,
    objects: list[DetectedObject],
    logger: logging.Logger,
) -> None:
    """Read cached latest_snapshot.jpg off-thread and write downscaled thumbnail."""
    if not os.path.exists(cached_snapshot_path):
        return
    cached_frame = cv2.imread(cached_snapshot_path)
    if cached_frame is None or cached_frame.size == 0:
        return
    prepared = _prepare_thumbnail_frame(cached_frame, objects)
    _write_jpeg_atomic(thumbnail_path, prepared, logger)
    if latest_path is None:
        return
    run_inline = False
    with _LATEST_THUMBNAIL_LOCK:
        if (
            camera_identifier not in _LATEST_THUMBNAIL_PENDING
            and camera_identifier not in _LATEST_THUMBNAIL_IN_FLIGHT
        ):
            _LATEST_THUMBNAIL_IN_FLIGHT.add(camera_identifier)
            _LATEST_THUMBNAIL_PENDING[camera_identifier] = (latest_path, prepared)
            run_inline = True
    if run_inline:
        _drain_latest_thumbnail(camera_identifier, logger)


class RecordingDict(TypedDict):
    """Recording dict."""

    id: int
    camera_identifier: str
    start_time: datetime.datetime
    start_timestamp: float
    end_time: datetime.datetime | None
    end_timestamp: float | None
    trigger_type: TriggerTypes | None
    initial_trigger_type: TriggerTypes | None
    trigger_direction: str | None
    trigger_id: int | None
    thumbnail_path: str
    hls_url: str
    # Direct MP4 event clip when concatenate_fragments finished (preferred over HLS).
    video_url: str | None


@dataclass
class EventRecorderData(EventData):
    """Hold information on recorder start/stop/complete event."""

    camera: AbstractCamera
    recording: Recording

    def as_dict(self):
        """Return as dict."""
        return {
            "camera": self.camera,
            "recording": self.recording,
        }


@dataclass
class Recording:
    """Recording dict representation."""

    id: int
    start_time: datetime.datetime
    start_timestamp: float
    end_time: datetime.datetime | None
    end_timestamp: float | None
    date: str
    thumbnail: np.ndarray | None
    thumbnail_path: str | None
    clip_path: str | None
    objects: list[DetectedObject]
    trigger_type: TriggerTypes | None
    initial_trigger_type: TriggerTypes | None = None
    trigger_direction: str | None = None
    # Set while the on-disk thumbnail came from the (possibly SD) detection
    # frame: wall-clock time of that frame plus the boxes drawn on it, so the
    # thumbnail can be re-rendered from the HD event clip at the same instant.
    thumbnail_capture_time: float | None = None
    thumbnail_objects: list[DetectedObject] | None = None

    def as_dict(self):
        """Return as dict."""
        return {
            "id": self.id,
            "start_time": self.start_time,
            "start_timestamp": self.start_timestamp,
            "end_time": self.end_time,
            "end_timestamp": self.end_timestamp,
            "date": self.date,
            "thumbnail_path": self.thumbnail_path,
            "objects": self.objects,
            "trigger_type": self.trigger_type,
            "initial_trigger_type": (
                self.initial_trigger_type
                if self.initial_trigger_type is not None
                else self.trigger_type
            ),
            "trigger_direction": self.trigger_direction,
        }

    def get_fragments(
        self, lookback: float, get_session: Callable[[], Session], now=None
    ):
        """Return a list of files for this recording."""
        return get_recording_fragments(self.id, lookback, get_session, now)


@dataclass
class ManualRecording:
    """Dataclass for manual recordings."""

    duration: int | None = None


class RecorderBase:
    """Base recorder."""

    def __init__(
        self,
        vis: TNS,
        config: dict[str, Any],
        camera: AbstractCamera | FailedCamera,
    ) -> None:
        self._logger = logging.getLogger(self.__module__ + "." + camera.identifier)
        self._vis = vis
        self._config = config
        self._camera = camera

        self._storage = vis.data[STORAGE_COMPONENT]

        schedule = config.get(CONFIG_RECORDER, {}).get(CONFIG_SCHEDULE)
        if schedule and schedule != UNDEFINED:
            self._logger.info(
                "Recording schedule is configured, evaluating cron "
                "expressions using timezone: %s",
                resolve_timezone(schedule),
            )

    def get_recordings(
        self, utc_offset: datetime.timedelta, date=None, subpath: str = ""
    ) -> dict[str, dict[int, RecordingDict]]:
        """Return all recordings."""
        return get_recordings(
            self._storage.get_session,
            self._camera.identifier,
            utc_offset,
            date=date,
            subpath=subpath,
        )

    def get_latest_recording(
        self, utc_offset: datetime.timedelta, date=None, subpath: str = ""
    ) -> dict[str, dict[int, RecordingDict]]:
        """Return the latest recording."""
        return get_recordings(
            self._storage.get_session,
            self._camera.identifier,
            utc_offset,
            date=date,
            latest=True,
            subpath=subpath,
        )

    def get_latest_recording_daily(
        self, utc_offset: datetime.timedelta, subpath: str = ""
    ) -> dict[str, dict[int, RecordingDict]]:
        """Return the latest recording for each day."""
        return get_recordings(
            self._storage.get_session,
            self._camera.identifier,
            utc_offset,
            latest=True,
            daily=True,
            subpath=subpath,
        )

    def get_continuous_recordings(
        self,
        utc_offset: datetime.timedelta,
        date: str | None = None,
        subpath: str = "",
    ) -> dict[str, list[dict[str, Any]]]:
        """Return continuous 24/7 recordings grouped by local date and hour."""
        # Local import to avoid circular import via ffmpeg.camera -> domains.camera
        # pylint: disable-next=import-outside-toplevel
        from tns.helpers.recording_config import (  # noqa: PLC0415
            detect_recording_format,
        )

        rec_cfg = (
            self._config.get(CONFIG_RECORDER)
            if isinstance(self._config, dict)
            else None
        )
        return get_continuous_recordings(
            self._storage.get_session,
            self._camera.identifier,
            utc_offset,
            date=date,
            subpath=subpath,
            recording_format=detect_recording_format(rec_cfg),
        )

    def delete_continuous_segments(
        self,
        utc_offset: datetime.timedelta = ZERO_UTC_OFFSET,
        date: str | None = None,
        start_timestamp: int | None = None,
        end_timestamp: int | None = None,
    ) -> dict[str, int]:
        """Delete continuous recording segments for this camera."""
        return delete_continuous_segments(
            self._storage.get_session,
            camera_identifier=self._camera.identifier,
            utc_offset=utc_offset,
            date=date,
            start_timestamp=start_timestamp,
            end_timestamp=end_timestamp,
        )

    def delete_recording(
        self,
        utc_offset: datetime.timedelta,
        date=None,
        recording_id=None,
        include_continuous: bool = False,
    ) -> bool:
        """Delete recording(s) and optionally continuous segments.

        When include_continuous is False, segments are left to be cleaned up by
        the tier handler. When include_continuous is True and recording_id is
        None, matching continuous segments are also removed.
        """
        deleted_recordings = delete_recordings(
            self._storage.get_session,
            self._camera.identifier,
            utc_offset,
            date=date,
            recording_id=recording_id,
        )
        deleted_segments = 0
        if include_continuous and recording_id is None:
            seg_result = delete_continuous_segments(
                self._storage.get_session,
                camera_identifier=self._camera.identifier,
                utc_offset=utc_offset,
                date=date,
            )
            deleted_segments = seg_result["deleted_segments"]
        return bool(deleted_recordings) or deleted_segments > 0

    @property
    @abstractmethod
    def lookback(self) -> int:
        """Return lookback."""


class AbstractRecorder(ABC, RecorderBase):
    """Abstract recorder."""

    def __init__(self, vis: TNS, component, config, camera: AbstractCamera) -> None:
        super().__init__(vis, config, camera)
        self._storage = vis.data[STORAGE_COMPONENT]
        self._camera: AbstractCamera = camera

        self.is_recording = False
        self._active_recording: Recording | None = None
        self._last_closed_recording: Recording | None = None
        self._latest_thumbnail_recording_id: int | None = None

        create_directory(self._camera.event_clips_folder)
        for _analytics_folder in (
            getattr(self._camera, "event_clips_trespass_folder", None),
            getattr(self._camera, "event_clips_people_counter_folder", None),
            getattr(self._camera, "event_clips_license_plate_folder", None),
        ):
            if _analytics_folder:
                create_directory(_analytics_folder)
        create_directory(self._camera.segments_folder)
        create_directory(self._camera.temp_segments_folder)
        create_directory(self._camera.thumbnails_folder)

        self._recorder_sensor = RecorderBinarySensor(vis, self._camera)
        vis.add_entity(
            component,
            self._recorder_sensor,
            DOMAIN,
            camera.identifier,
        )
        vis.add_entity(
            component,
            ThumbnailImage(vis, self._camera),
            DOMAIN,
            camera.identifier,
        )
        if DATA_STREAM_COMPONENT in vis.data and vis not in _SHUTDOWN_HOOK_VIS:
            _SHUTDOWN_HOOK_VIS.add(vis)
            vis.register_signal_handler(
                TNS_SIGNAL_LAST_WRITE, _shutdown_thumbnails_on_last_write
            )

    def _save_thumbnail_to_disk(self) -> bool:
        """Return whether latest_thumbnail.jpg should be saved to disk."""
        recorder_cfg = self._config[CONFIG_RECORDER]
        if not recorder_cfg:
            return False
        thumbnail_cfg = (
            recorder_cfg.get(CONFIG_THUMBNAIL)
            if isinstance(recorder_cfg, dict)
            else recorder_cfg[CONFIG_THUMBNAIL]
        )
        if not thumbnail_cfg:
            return False
        return bool(
            thumbnail_cfg.get(CONFIG_SAVE_TO_DISK, False)
            if isinstance(thumbnail_cfg, dict)
            else thumbnail_cfg[CONFIG_SAVE_TO_DISK]
        )

    def as_dict(self) -> dict[str, dict[int, RecordingDict]]:
        """Return recorder information as dict."""
        return self.get_recordings(get_utc_offset())

    def create_thumbnail(
        self,
        recording_id: int,
        frame: np.ndarray,
        objects: list[DetectedObject],
        *,
        update_latest: bool = True,
    ) -> tuple[np.ndarray, str]:
        """Prepare HD thumbnail and enqueue atomic off-thread disk writes."""
        self._logger.debug(f"Saving thumbnail in {self._camera.thumbnails_folder}")
        thumbnail_name = f"{recording_id}.jpg"
        thumbnail_path = os.path.join(self._camera.thumbnails_folder, thumbnail_name)

        prepared = _prepare_thumbnail_frame(frame, objects)
        _submit_thumbnail_future(
            _write_jpeg_atomic,
            thumbnail_path,
            prepared,
            self._logger,
        )

        if update_latest and self._save_thumbnail_to_disk():
            self._latest_thumbnail_recording_id = recording_id
            latest_path = os.path.join(
                self._camera.thumbnails_folder, "latest_thumbnail.jpg"
            )
            _enqueue_latest_thumbnail(
                self._camera.identifier,
                latest_path,
                prepared,
                self._logger,
            )
        return prepared, thumbnail_path

    def _analytics_snapshot_domains(
        self, trigger_type: TriggerTypes
    ) -> list[SnapshotDomain]:
        """Resolve snapshot domains for this analytics start (multi-kind fan-out)."""
        kinds = getattr(self._camera, "_analytics_snapshot_kinds", None)
        domains: list[SnapshotDomain] = []
        seen: set[SnapshotDomain] = set()
        if isinstance(kinds, list) and kinds:
            for kind in kinds:
                domain = _KIND_TO_SNAPSHOT_DOMAIN.get(str(kind))
                if domain is not None and domain not in seen:
                    domains.append(domain)
                    seen.add(domain)
        if not domains:
            domain = _ANALYTICS_TRIGGER_TO_SNAPSHOT_DOMAIN.get(trigger_type)
            if domain is not None:
                domains.append(domain)
        return [d for d in domains if d not in _TRIPWIRE_SNAPSHOT_DOMAINS]

    def _maybe_write_analytics_snapshots(
        self,
        *,
        recording_id: int,
        start_time: datetime.datetime,
        trigger_type: TriggerTypes,
        hd_frame: np.ndarray,
        objects_in_fov: list[DetectedObject] | None,
        capture_time: datetime.datetime | None = None,
        snapshot_seq: int | None = None,
        trigger_direction: str | None = None,
        shared_frame: SharedFrame | None = None,
    ) -> None:
        """Write annotated full-res JPGs into analytics snapshot folders (async).

        Never updates camera latest_snapshot / Home thumbnails. Tripwire kinds
        are excluded (see ``_TRIPWIRE_SNAPSHOT_DOMAINS``).
        """
        domains = self._analytics_snapshot_domains(trigger_type)
        # Clear fan-out kinds even if we skip (non-analytics or empty domains).
        if hasattr(self._camera, "_analytics_snapshot_kinds"):
            try:
                self._camera._analytics_snapshot_kinds = []  # noqa: SLF001
            except Exception:  # pylint: disable=broad-exception-caught
                pass
        if not domains:
            return

        try:
            frame_copy = hd_frame.copy()
        except Exception:  # pylint: disable=broad-exception-caught
            self._logger.debug(
                "Analytics snapshot skipped for %s: could not copy HD frame",
                self._camera.identifier,
                exc_info=True,
            )
            return

        objects = list(objects_in_fov) if objects_in_fov else []
        norm_dir = (
            trigger_direction.lower()
            if isinstance(trigger_direction, str)
            and trigger_direction.lower() in VALID_CROSS_DIRECTIONS
            else None
        )
        dir_suffix = f"_{norm_dir}" if norm_dir is not None else ""
        if capture_time is None and snapshot_seq is None:
            filename = (
                f"{recording_id}_{start_time.strftime('%H-%M-%S')}{dir_suffix}.jpg"
            )
        else:
            stamp = capture_time or start_time
            seq = (
                _next_analytics_snapshot_seq() if snapshot_seq is None else snapshot_seq
            )
            filename = (
                f"{recording_id}_{stamp.strftime('%H-%M-%S')}_"
                f"{stamp.microsecond // 1000:03d}_{seq}{dir_suffix}.jpg"
            )
        camera = self._camera
        logger = self._logger

        def _draw(frame: np.ndarray) -> None:
            if not objects:
                return
            # Saved analytics snapshots show only the clean "Label <conf>%" bounding
            # box, never the internal "Filter: <name>" overlay used in live debug.
            if all(_has_relative_coords(obj) for obj in objects):
                height, width = frame.shape[:2]
                draw_objects(
                    frame, objects, resolution=(width, height), show_filter=False
                )
            else:
                draw_objects(frame, objects, show_filter=False)

        def _write() -> None:
            try:
                _draw(frame_copy)
                paths = []
                for domain in domains:
                    try:
                        paths.append(
                            camera.write_snapshot(frame_copy, domain, filename=filename)
                        )
                    except Exception:  # pylint: disable=broad-exception-caught
                        logger.warning(
                            "Failed writing analytics snapshot %s for %s",
                            domain.value,
                            camera.identifier,
                            exc_info=True,
                        )
                if shared_frame is not None and all(map(_has_relative_coords, objects)):
                    save_in_hd_later(camera, shared_frame, partial(_improve, paths))
            except Exception:  # pylint: disable=broad-exception-caught
                logger.warning(
                    "Analytics snapshot annotate/write failed for %s",
                    camera.identifier,
                    exc_info=True,
                )

        def _improve(paths: list[str], frame: np.ndarray) -> None:
            _draw(frame)
            for path in paths:
                replace_picture(path, frame, logger)

        if _submit_thumbnail_future(_write) is None:
            # Executor unavailable — do not block clip start; best-effort sync.
            try:
                threading.Thread(
                    target=_write,
                    name=f"tns_analytics_snap_{camera.identifier}",
                    daemon=True,
                ).start()
            except Exception:  # pylint: disable=broad-exception-caught
                logger.debug(
                    "Could not schedule analytics snapshot write for %s",
                    camera.identifier,
                    exc_info=True,
                )

    def start(
        self,
        shared_frame: SharedFrame | None,
        objects_in_fov: list[DetectedObject],
        trigger_type: TriggerTypes,
    ) -> Recording:
        """Start recording."""
        self._logger.info("Starting recorder")
        self.is_recording = True
        start_time = utcnow()
        save_to_disk = self._save_thumbnail_to_disk()
        raw_trigger_direction = getattr(
            self._camera, "_analytics_trigger_direction", None
        )
        if hasattr(self._camera, "_analytics_trigger_direction"):
            try:
                self._camera._analytics_trigger_direction = None  # noqa: SLF001
            except Exception:  # pylint: disable=broad-exception-caught
                pass
        trigger_direction = (
            raw_trigger_direction.lower()
            if isinstance(raw_trigger_direction, str)
            and raw_trigger_direction.lower() in VALID_CROSS_DIRECTIONS
            else None
        )

        with self._storage.get_session() as session:
            stmt = (
                insert(Recordings)
                .values(
                    camera_identifier=self._camera.identifier,
                    trigger_type=trigger_type,
                    initial_trigger_type=trigger_type,
                    trigger_direction=trigger_direction,
                    start_time=start_time,
                    adjusted_start_time=start_time
                    - datetime.timedelta(seconds=self.lookback)
                    - datetime.timedelta(seconds=CAMERA_SEGMENT_DURATION),
                )
                .returning(Recordings.id)
            )
            result = session.execute(stmt).scalars()
            recording_id = result.one()
            thumbnail_path = os.path.join(
                self._camera.thumbnails_folder, f"{recording_id}.jpg"
            )
            stmt2 = (
                update(Recordings)
                .values(
                    thumbnail_path=thumbnail_path,
                )
                .where(Recordings.id == recording_id)
            )
            session.execute(stmt2)
            session.commit()

        link_tripwire_events(
            self._storage.get_session,
            self._camera.identifier,
            recording_id,
            self._linked_events_since(start_time),
            logger=self._logger,
        )

        thumbnail: np.ndarray | None = None
        thumb_capture_time: float | None = None
        thumb_objects: list[DetectedObject] | None = None
        if shared_frame is not None:
            # Draw bounding boxes on the exact frame YOLO analyzed so boxes align
            # with the subject; grab_mainstream_still() can lag/lead and misalign.
            # That frame is usually the SD detection stream, so remember its
            # capture time: the clip writer re-renders it from the HD recording.
            decoded_frame = self._camera.shared_frames.get_decoded_frame_rgb(
                shared_frame
            ).copy()
            thumbnail, _ = self.create_thumbnail(
                recording_id,
                decoded_frame,
                objects_in_fov,
            )
            thumb_capture_time = _frame_capture_time(shared_frame, start_time)
            thumb_objects = list(objects_in_fov) if objects_in_fov else []
            self._maybe_write_analytics_snapshots(
                recording_id=recording_id,
                start_time=start_time,
                trigger_type=trigger_type,
                hd_frame=decoded_frame,
                objects_in_fov=objects_in_fov,
                trigger_direction=trigger_direction,
                shared_frame=shared_frame,
            )
        else:
            hd_frame: np.ndarray | None = None
            grab_hd = getattr(self._camera, "grab_mainstream_still", None)
            if callable(grab_hd):
                try:
                    candidate = grab_hd()
                    if isinstance(candidate, np.ndarray) and candidate.size > 0:
                        hd_frame = candidate
                except Exception:  # pylint: disable=broad-exception-caught
                    self._logger.debug(
                        "HD mainstream still failed for %s; falling back to cache",
                        self._camera.identifier,
                        exc_info=True,
                    )
                    hd_frame = None

            if hd_frame is not None:
                # Never stamp stale objects_in_fov onto a frame from a different source.
                thumbnail, _ = self.create_thumbnail(
                    recording_id,
                    hd_frame,
                    [],
                )
                self._maybe_write_analytics_snapshots(
                    recording_id=recording_id,
                    start_time=start_time,
                    trigger_type=trigger_type,
                    hd_frame=hd_frame,
                    objects_in_fov=[],
                    trigger_direction=trigger_direction,
                )
            else:
                thumb_capture_time = start_time.timestamp()
                thumb_objects = []
                cached_snapshot_path = (
                    self._camera.get_cached_snapshot_path()
                    if hasattr(self._camera, "get_cached_snapshot_path")
                    else None
                )
                if isinstance(cached_snapshot_path, (str, os.PathLike)):
                    cached_path_str = os.fspath(cached_snapshot_path)
                    if cached_path_str:
                        latest_path = (
                            os.path.join(
                                self._camera.thumbnails_folder, "latest_thumbnail.jpg"
                            )
                            if save_to_disk
                            else None
                        )
                        if latest_path is not None:
                            self._latest_thumbnail_recording_id = recording_id
                        _submit_thumbnail_future(
                            _write_thumbnail_from_cache,
                            self._camera.identifier,
                            thumbnail_path,
                            latest_path,
                            cached_path_str,
                            list(objects_in_fov) if objects_in_fov else [],
                            self._logger,
                        )

        recording = Recording(
            id=recording_id,
            start_time=start_time,
            start_timestamp=start_time.timestamp(),
            end_time=None,
            end_timestamp=None,
            date=start_time.date().isoformat(),
            thumbnail=thumbnail,
            thumbnail_path=thumbnail_path if save_to_disk else None,
            clip_path=None,
            objects=objects_in_fov,
            trigger_type=trigger_type,
            initial_trigger_type=trigger_type,
            trigger_direction=trigger_direction,
            thumbnail_capture_time=thumb_capture_time,
            thumbnail_objects=thumb_objects,
        )

        self._start(recording, shared_frame, objects_in_fov)
        self._active_recording = recording
        if shared_frame is not None:
            self._improve_thumbnail(recording, shared_frame)
        self._last_closed_recording = None
        self._vis.dispatch_event(
            EVENT_RECORDER_START.format(camera_identifier=self._camera.identifier),
            EventRecorderData(
                camera=self._camera,
                recording=recording,
            ),
        )
        announce_recordings_changed(
            self._vis, self._camera.identifier, "started"
        )
        return recording

    def promote_active_recording_analytics(
        self,
        *,
        trigger_type: TriggerTypes,
        shared_frame: SharedFrame | None,
        objects_in_fov: list[DetectedObject],
        snapshot_kinds: list[str],
        capture_time: datetime.datetime | None = None,
        trigger_direction: str | None = None,
    ) -> bool:
        """Record an analytics crossing on an active recording.

        When the active recording was non-analytics (MOTION / OBJECT) or lacked
        bounding boxes, promotes trigger_type and updates the clip thumbnail
        once. When an analytics clip already has its initial bounding-box
        thumbnail, preserves ``<recording_id>.jpg`` and writes a separate unique
        analytics snapshot per crossing.
        """
        recording = self._active_recording
        if recording is None:
            return False

        was_analytics = recording.trigger_type in _ANALYTICS_TRIGGER_TO_SNAPSHOT_DOMAIN
        had_objects = bool(recording.objects)

        updates: dict[str, object] = {}
        if recording.trigger_type in (
            None,
            TriggerTypes.MOTION,
            TriggerTypes.OBJECT,
        ):
            recording.trigger_type = trigger_type
            updates["trigger_type"] = trigger_type

        merged_direction = merge_trigger_directions(
            recording.trigger_direction, trigger_direction
        )
        if merged_direction != recording.trigger_direction:
            recording.trigger_direction = merged_direction
            updates["trigger_direction"] = merged_direction

        if updates:
            with self._storage.get_session() as session:
                stmt = (
                    update(Recordings)
                    .where(Recordings.id == recording.id)
                    .values(**updates)
                )
                session.execute(stmt)
                session.commit()

        link_tripwire_events(
            self._storage.get_session,
            self._camera.identifier,
            recording.id,
            self._linked_events_since(recording.start_time),
            logger=self._logger,
        )

        if not had_objects and objects_in_fov:
            recording.objects = list(objects_in_fov)

        if shared_frame is not None:
            update_thumbnail = not (was_analytics and had_objects)
            self._refresh_active_recording_visuals(
                recording=recording,
                shared_frame=shared_frame,
                objects_in_fov=objects_in_fov,
                trigger_type=trigger_type,
                snapshot_kinds=snapshot_kinds,
                update_thumbnail=update_thumbnail,
                snapshot_capture_time=(
                    (capture_time or utcnow()) if was_analytics else None
                ),
                snapshot_seq=_next_analytics_snapshot_seq() if was_analytics else None,
                snapshot_direction=trigger_direction,
            )
        return True

    def update_active_recording_objects_thumbnail(
        self,
        *,
        shared_frame: SharedFrame | None,
        objects_in_fov: list[DetectedObject],
    ) -> bool:
        """Populate thumbnail and objects on an active recording missing bounding boxes.

        Covers recordings started by MOTION (or reopened/no-box starts) once the
        object detector spots a triggering subject inside the clip, without
        altering ``trigger_type``.
        """
        recording = self._active_recording
        if (
            recording is None
            or recording.objects
            or shared_frame is None
            or not objects_in_fov
        ):
            return False

        recording.objects = list(objects_in_fov)
        self._refresh_active_recording_visuals(
            recording=recording,
            shared_frame=shared_frame,
            objects_in_fov=objects_in_fov,
            trigger_type=recording.trigger_type,
            snapshot_kinds=None,
        )
        return True

    def _improve_thumbnail(
        self, recording: Recording, shared_frame: SharedFrame
    ) -> None:
        """Replace the thumbnail with the same moment in HD, once it is recorded.

        The clip would do that too, but only when the recording has ended.
        """
        moment = recording.thumbnail_capture_time

        def write(frame: np.ndarray) -> None:
            path = os.path.join(self._camera.thumbnails_folder, f"{recording.id}.jpg")
            # Something better may have come, or the recording was deleted
            if recording.thumbnail_capture_time != moment or not os.path.isfile(path):
                return
            objects = recording.thumbnail_objects or []
            recording.thumbnail, _ = self.create_thumbnail(
                recording.id,
                frame,
                list(objects) if all(map(_has_relative_coords, objects)) else [],
                update_latest=self._latest_thumbnail_recording_id == recording.id,
            )
            recording.thumbnail_capture_time = None

        save_in_hd_later(self._camera, shared_frame, write)

    def _refresh_active_recording_visuals(
        self,
        *,
        recording: Recording,
        shared_frame: SharedFrame,
        objects_in_fov: list[DetectedObject],
        trigger_type: TriggerTypes | None,
        snapshot_kinds: list[str] | None,
        update_thumbnail: bool = True,
        snapshot_capture_time: datetime.datetime | None = None,
        snapshot_seq: int | None = None,
        snapshot_direction: str | None = None,
    ) -> None:
        """Redraw thumbnail (when requested) and analytics snapshots from a frame."""
        decoded_frame = self._camera.shared_frames.get_decoded_frame_rgb(
            shared_frame
        ).copy()
        if update_thumbnail:
            thumbnail, _ = self.create_thumbnail(
                recording.id,
                decoded_frame,
                objects_in_fov,
            )
            recording.thumbnail = thumbnail
            recording.thumbnail_capture_time = _frame_capture_time(
                shared_frame, recording.start_time
            )
            recording.thumbnail_objects = list(objects_in_fov) if objects_in_fov else []
            self._improve_thumbnail(recording, shared_frame)
        resolved_trigger = trigger_type or TriggerTypes.OBJECT
        if snapshot_kinds:
            setattr(
                self._camera,
                "_analytics_snapshot_kinds",
                list(snapshot_kinds),
            )
        if snapshot_kinds or resolved_trigger in _ANALYTICS_TRIGGER_TO_SNAPSHOT_DOMAIN:
            if snapshot_capture_time is None and snapshot_seq is None:
                self._maybe_write_analytics_snapshots(
                    recording_id=recording.id,
                    start_time=recording.start_time,
                    trigger_type=resolved_trigger,
                    hd_frame=decoded_frame,
                    objects_in_fov=objects_in_fov,
                    trigger_direction=snapshot_direction,
                    shared_frame=shared_frame,
                )
            else:
                self._maybe_write_analytics_snapshots(
                    recording_id=recording.id,
                    start_time=recording.start_time,
                    trigger_type=resolved_trigger,
                    hd_frame=decoded_frame,
                    objects_in_fov=objects_in_fov,
                    capture_time=snapshot_capture_time,
                    snapshot_seq=snapshot_seq,
                    shared_frame=shared_frame,
                    trigger_direction=snapshot_direction,
                )

    @abstractmethod
    def _start(
        self,
        recording: Recording,
        shared_frame: SharedFrame | None,
        objects_in_fov: list[DetectedObject],
    ):
        """Start the recorder."""

    def extend_or_reopen_recording(self, recording_id: int) -> bool:
        """Clear end_time on a just-closed Recordings row and restore active state."""
        with self._storage.get_session() as session:
            stmt = (
                update(Recordings)
                .where(
                    Recordings.id == recording_id,
                    Recordings.camera_identifier == self._camera.identifier,
                )
                .values(end_time=None)
                .returning(
                    Recordings.id,
                    Recordings.start_time,
                    Recordings.thumbnail_path,
                    Recordings.clip_path,
                    Recordings.trigger_type,
                    Recordings.initial_trigger_type,
                    Recordings.trigger_direction,
                )
            )
            row = session.execute(stmt).first()
            if row is None:
                session.rollback()
                return False
            session.commit()

        if (
            self._last_closed_recording is not None
            and self._last_closed_recording.id == recording_id
        ):
            reopened = self._last_closed_recording
            reopened.end_time = None
            reopened.end_timestamp = None
            self._last_closed_recording = None
        else:
            start_time = row.start_time
            if start_time.tzinfo is None:
                start_time = start_time.replace(tzinfo=datetime.timezone.utc)
            reopened = Recording(
                id=row.id,
                start_time=start_time,
                start_timestamp=start_time.timestamp(),
                end_time=None,
                end_timestamp=None,
                date=start_time.date().isoformat(),
                thumbnail=None,
                thumbnail_path=(
                    row.thumbnail_path if self._save_thumbnail_to_disk() else None
                ),
                clip_path=row.clip_path,
                objects=[],
                trigger_type=row.trigger_type,
                initial_trigger_type=getattr(row, "initial_trigger_type", None)
                or row.trigger_type,
                trigger_direction=getattr(row, "trigger_direction", None),
            )

        self._active_recording = reopened
        self.is_recording = True
        if self._recorder_sensor.entity_id is not None:
            self._recorder_sensor._recording = reopened  # noqa: SLF001
            self._recorder_sensor._recording_active = True  # noqa: SLF001
            self._recorder_sensor.set_state()
        return True

    def stop(self, recording: Recording | None) -> None:
        """Stop recording."""
        self._logger.info("Stopping recorder")
        if recording is None:
            self._logger.error("No active recording to stop")
            return

        end_time = utcnow()
        recording.end_time = end_time
        recording.end_timestamp = end_time.timestamp()

        with self._storage.get_session() as session:
            stmt = (
                update(Recordings)
                .where(Recordings.id == recording.id)
                .values(
                    end_time=recording.end_time,
                )
            )
            session.execute(stmt)
            session.commit()

        link_tripwire_events(
            self._storage.get_session,
            self._camera.identifier,
            recording.id,
            self._linked_events_since(recording.start_time),
            end_time,
            logger=self._logger,
        )

        self._stop(recording)
        self._last_closed_recording = recording
        self._active_recording = None
        self._vis.dispatch_event(
            EVENT_RECORDER_STOP.format(camera_identifier=self._camera.identifier),
            EventRecorderData(
                camera=self._camera,
                recording=recording,
            ),
        )
        announce_recordings_changed(
            self._vis, self._camera.identifier, "stopped"
        )
        self.is_recording = False

        # Always write one combined MP4 per UI event recording so disk count
        # matches the Recordings list (create_event_clip is still set by modes).
        if self._vis.shutdown_event.is_set():
            self._logger.warning(
                "Skipping event clip creation since TNS is shutting down"
            )
            return
        concat_thread = RestartableThread(
            name=f"tns.camera.{self._camera.identifier}.concatenate_fragments",
            target=self._concatenate_fragments,
            args=(recording,),
            daemon=True,
            register=False,
        )
        concat_thread.start()

    def _linked_events_since(self, start_time: datetime.datetime) -> datetime.datetime:
        """Earliest crossing time a clip covers (start minus lookback/segment)."""
        return (
            start_time
            - datetime.timedelta(seconds=self.lookback)
            - datetime.timedelta(seconds=CAMERA_SEGMENT_DURATION)
        )

    def video_name(
        self, start_time: datetime.datetime, recording_id: int | None = None
    ) -> str:
        """Return video name; include recording id to avoid same-second collisions."""
        filename_pattern = (start_time + get_utc_offset()).strftime(
            self._config[CONFIG_RECORDER][CONFIG_FILENAME_PATTERN]
        )
        base = sanitize_filename(filename_pattern)
        if recording_id is not None:
            return f"{recording_id}_{base}.{self._camera.extension}"
        return f"{base}.{self._camera.extension}"

    def _resolve_event_clips_root(self, trigger: Any) -> str:
        """Resolve the clip root folder for a trigger via the event registry.

        Built-in analytics types keep their existing configured tier folders
        (``event_clips_<subdir>_folder``); any future/custom registered type with
        a ``storage_subdir`` resolves to ``<event_clips>/<subdir>/<camera>/`` with
        no code change. Unknown/plain triggers use the base event-clips folder.
        """
        clips_root = self._camera.event_clips_folder
        trigger_val = getattr(trigger, "value", trigger)
        registry = get_event_type_registry()
        normalized = registry.normalize_event_type(trigger_val)
        if normalized == "license_plate_recognition":
            normalized = "license_plate"
        if normalized is None:
            return clips_root
        spec = registry.get(normalized)
        if spec is None or not spec.storage_subdir:
            return clips_root
        configured = getattr(
            self._camera, f"event_clips_{spec.storage_subdir}_folder", None
        )
        if configured:
            return configured
        fallback = os.path.join(
            clips_root, spec.storage_subdir, self._camera.identifier
        )
        create_directory(fallback)
        return fallback

    def _concatenate_fragments(self, recording: Recording) -> int | None:
        sleep(CAMERA_SEGMENT_DURATION * 2)  # include segments still being written to
        files = recording.get_fragments(
            self.lookback,
            self._storage.get_session,
        )
        fragments = [
            Fragment(file.filename, file.path, file.duration, file.orig_ctime)
            for file in files
        ]
        num_fragments = len(fragments)
        if num_fragments == 0:
            # Common after bulk delete while an event recording is still finalizing.
            self._logger.warning(
                "No fragments available for recording %s (segments may have been deleted)",
                getattr(recording, "id", None),
            )
            return None
        event_clip = self._camera.fragmenter.concatenate_fragments(
            fragments,
            clip_start=recording.start_time
            - datetime.timedelta(seconds=self.lookback),
            clip_end=recording.end_time,
        )
        if not event_clip:
            return None

        # Create filename — {id}_{HH-MM-SS}.mp4 for 1 UI card = 1 disk file
        video_name = self.video_name(recording.start_time, recording.id)

        # Create foldername using server-local date (consistent with filename).
        # Analytics triggers land under event_clips/<kind>/<camera>/.
        clips_root = self._resolve_event_clips_root(
            getattr(recording, "trigger_type", None)
        )
        full_path = os.path.join(
            clips_root,
            (recording.start_time + get_utc_offset()).date().isoformat(),
        )

        clip_path = os.path.join(full_path, video_name)

        create_directory(os.path.dirname(clip_path))
        move_file(event_clip, clip_path)
        self._logger.debug(f"Moved event clip to {clip_path}")

        with self._storage.get_session() as session:
            stmt = (
                update(Recordings)
                .where(Recordings.id == recording.id)
                .values(
                    clip_path=clip_path,
                )
            )
            session.execute(stmt)
            session.commit()

        recording.clip_path = clip_path
        self._refresh_thumbnail_from_clip(
            recording,
            clip_path,
            clip_start_timestamp=min(
                _utc_timestamp(fragment.creation_time) for fragment in fragments
            ),
        )
        self._vis.dispatch_event(
            EVENT_RECORDER_COMPLETE.format(camera_identifier=self._camera.identifier),
            EventRecorderData(
                camera=self._camera,
                recording=recording,
            ),
        )
        announce_recordings_changed(
            self._vis, self._camera.identifier, "clip"
        )

        return num_fragments

    def _refresh_thumbnail_from_clip(
        self,
        recording: Recording,
        clip_path: str,
        clip_start_timestamp: float | None = None,
    ) -> None:
        """Render the event thumbnail in HD from the event-clip MP4.

        The clip is cut from the mainstream (recording) segments, so it is the
        HD source. When start() drew the thumbnail from the SD detection frame
        (``recording.thumbnail_capture_time`` set), seek the clip to that exact
        wall-clock instant (clip t=0 is the first fragment's program-date-time)
        and redraw the same relative-coordinate boxes, so boxes stay aligned.
        A thumbnail that is already HD (mainstream still) is never touched; a
        missing one is backfilled without stale boxes.
        """
        if not self._save_thumbnail_to_disk():
            return
        thumbnail_path = os.path.join(
            self._camera.thumbnails_folder, f"{recording.id}.jpg"
        )
        thumbnail_exists = os.path.isfile(thumbnail_path)
        capture_time = recording.thumbnail_capture_time
        if thumbnail_exists and capture_time is None:
            return
        if not clip_path or not os.path.isfile(clip_path):
            return
        grab = getattr(self._camera, "_ffmpeg_still_from_source", None)
        try:
            clip_duration = _probe_clip_duration(clip_path)
            if capture_time is not None and clip_start_timestamp is not None:
                seek_seconds = _clamp_clip_seek(
                    capture_time - clip_start_timestamp, clip_duration
                )
            else:
                seek_seconds = _compute_clip_thumbnail_seek_seconds(
                    self.lookback,
                    CAMERA_SEGMENT_DURATION,
                    clip_duration,
                )
            frame = None
            ffmpeg_bin = find_ffmpeg_binary() or "ffmpeg"
            cmd = [
                ffmpeg_bin,
                "-hide_banner",
                "-loglevel",
                "error",
                "-ss",
                f"{seek_seconds:.3f}",
                "-i",
                clip_path,
                "-frames:v",
                "1",
                "-strict",
                "-1",
                "-f",
                "image2pipe",
                "-vcodec",
                "mjpeg",
                "-",
            ]
            completed = sp.run(  # noqa: S603
                cmd,
                check=False,
                capture_output=True,
                timeout=12,
            )
            if completed.returncode == 0 and completed.stdout:
                decode = getattr(self._camera, "_decode_jpeg_bytes", None)
                if callable(decode):
                    decoded = decode(completed.stdout)
                    if isinstance(decoded, np.ndarray) and decoded.size > 0:
                        frame = decoded
                if frame is None:
                    decoded = cv2.imdecode(
                        np.frombuffer(completed.stdout, dtype=np.uint8),
                        cv2.IMREAD_COLOR,
                    )
                    if isinstance(decoded, np.ndarray) and decoded.size > 0:
                        frame = decoded
            # The end-of-clip fallback is only a backfill; it is the wrong instant
            # to replace an existing thumbnail or redraw boxes on.
            if frame is None and callable(grab) and not thumbnail_exists:
                grabbed = grab(clip_path, from_file=True)
                if isinstance(grabbed, np.ndarray) and grabbed.size > 0:
                    frame = grabbed
            if not isinstance(frame, np.ndarray) or frame.size == 0:
                return
            if thumbnail_exists and not _is_resolution_upgrade(
                frame, recording.thumbnail, thumbnail_path
            ):
                recording.thumbnail_capture_time = None
                return
            objects = list(recording.thumbnail_objects or [])
            if not all(_has_relative_coords(obj) for obj in objects):
                objects = []
            prepared, _ = self.create_thumbnail(
                recording.id,
                frame,
                objects,
                update_latest=(
                    not thumbnail_exists
                    or self._latest_thumbnail_recording_id == recording.id
                ),
            )
            recording.thumbnail = prepared
            recording.thumbnail_capture_time = None
        except Exception:  # pylint: disable=broad-exception-caught
            self._logger.debug(
                "Failed refreshing thumbnail from clip for %s recording %s",
                self._camera.identifier,
                recording.id,
                exc_info=True,
            )

    @abstractmethod
    def _stop(self, recording: Recording):
        """Stop the recorder."""

    @property
    def idle_timeout(self):
        """Return idle timeout."""
        return self._config[CONFIG_RECORDER][CONFIG_IDLE_TIMEOUT]

    @property
    def active_recording(self) -> Recording | None:
        """Return active recording."""
        return self._active_recording

    @property
    def lookback(self) -> int:
        """Return lookback."""
        return self._config[CONFIG_RECORDER][CONFIG_LOOKBACK]

    @property
    def max_recording_time(self) -> int:
        """Return max_recording_time."""
        return self._config[CONFIG_RECORDER][CONFIG_MAX_RECORDING_TIME]

    @property
    def max_recording_time_exceeded(self) -> bool:
        """Return True if the maximum recording time has been exceeded."""
        if self._active_recording is None:
            return False
        return (
            utcnow() - self._active_recording.start_time
        ).total_seconds() > self.max_recording_time


class FailedCameraRecorder(RecorderBase):
    """Failed camera recorder.

    Provides access to the recordings for failed cameras.
    """

    @property
    def lookback(self) -> int:
        """Return lookback."""
        return self._config.get(CONFIG_RECORDER, {}).get(
            CONFIG_LOOKBACK, DEFAULT_LOOKBACK
        )


def get_recordings(
    get_session: Callable[[], Session],
    camera_identifier: str,
    utc_offset: datetime.timedelta,
    date: str | None = None,
    latest: bool = False,
    daily: bool = False,
    subpath: str = "",
) -> dict[str, dict[int, RecordingDict]]:
    """Return all recordings using PostgreSQL UTC offset conversion.

    Args:
        get_session: Callable that returns a database session
        camera_identifier: Identifier for the camera
        utc_offset: User's UTC offset as timedelta (e.g., timedelta(hours=-5))
        date: Optional date filter in user's local timezone (YYYY-MM-DD)
        latest: If True, return only the most recent recording(s)
        daily: If True and latest is True, return the latest recording for each day
        subpath: Subpath prefix for URLs (e.g., '/tns')

    Returns:
        Dictionary of recordings organized by date in user's local timezone
    """
    recordings: dict[str, dict[int, RecordingDict]] = {}

    local_timestamp = Recordings.start_time.local(utc_offset)
    local_date = func.date(local_timestamp).label("local_date")

    stmt = (
        select(Recordings, local_date)
        .where(Recordings.camera_identifier == camera_identifier)
        .order_by(local_date.desc(), local_timestamp.desc())
    )
    if date:
        stmt = stmt.where(local_date == date)

    if latest and daily:
        stmt = stmt.distinct(local_date)
    elif latest:
        stmt = stmt.limit(1)

    with get_session() as session:
        for row in session.execute(stmt):
            recording = row.Recordings
            _local_date = row.local_date.isoformat()

            if _local_date not in recordings:
                recordings[_local_date] = {}

            recordings[_local_date][recording.id] = _recording_file_dict(
                recording, subpath
            )

    return recordings


def _safe_remove_file(path: str | None) -> bool:
    """Safely remove a file from disk, never removing a header of the segments.

    Args:
        path: Filesystem path to remove.

    Returns:
        True if a file was removed from disk, False otherwise.
    """
    if not path:
        return False
    if is_init_file(path):
        return False
    last_err: OSError | None = None
    for attempt in range(3):
        try:
            os.remove(path)
            return True
        except FileNotFoundError:
            return False
        except OSError as err:
            last_err = err
            # WinError 32 / errno 13-ish sharing violation: brief retry.
            if getattr(err, "winerror", None) == 32 and attempt < 2:
                sleep(0.15 * (attempt + 1))
                continue
            break
    if last_err is not None:
        LOGGER.warning(
            f"Failed to remove file {path}: {last_err}; will retry once released"
        )
        _queue_pending_removal(path)
    return False


# On Windows any reader that opened a file without FILE_SHARE_DELETE (a playback
# request, a thumbnail or clip FFmpeg) blocks its deletion. Such files are
# retried later instead of being left behind as orphans whose rows are gone.
_PENDING_REMOVALS: set[str] = set()
_PENDING_REMOVALS_LOCK = threading.Lock()
MAX_PENDING_REMOVALS = 10_000


def _queue_pending_removal(path: str) -> None:
    with _PENDING_REMOVALS_LOCK:
        if len(_PENDING_REMOVALS) < MAX_PENDING_REMOVALS:
            _PENDING_REMOVALS.add(path)


def pending_file_removals() -> int:
    """Return how many files are waiting to be deleted once released."""
    with _PENDING_REMOVALS_LOCK:
        return len(_PENDING_REMOVALS)


def retry_pending_file_removals() -> int:
    """Try once more to delete files that were locked; return how many went."""
    with _PENDING_REMOVALS_LOCK:
        paths = list(_PENDING_REMOVALS)
        _PENDING_REMOVALS.clear()
    removed = 0
    still_locked: list[str] = []
    for path in paths:
        try:
            os.remove(path)
            removed += 1
        except FileNotFoundError:
            continue
        except OSError:
            still_locked.append(path)
    if still_locked:
        with _PENDING_REMOVALS_LOCK:
            _PENDING_REMOVALS.update(still_locked)
    if removed:
        LOGGER.info("Removed %d previously locked file(s)", removed)
    return removed


def get_continuous_recordings(
    get_session: Callable[[], Session],
    camera_identifier: str,
    utc_offset: datetime.timedelta,
    date: str | None = None,
    subpath: str = "",
    recording_format: str = "copy",
) -> dict[str, list[dict[str, Any]]]:
    """Return continuous 24/7 recording segments grouped by local date and hour.

    Args:
        get_session: Callable that returns a database session.
        camera_identifier: Identifier for the camera.
        utc_offset: User's UTC offset as timedelta (e.g., timedelta(hours=-5)).
        date: Optional date filter in user's local timezone (YYYY-MM-DD).
        subpath: Subpath prefix for URLs (e.g., '/tns').
        recording_format: Active recording format preset for the camera
            (``"copy"``, ``"mp4"``, ``"h265"``, or ``"h265_plus"``).

    Returns:
        Dictionary of hourly continuous recording blocks keyed by local date
        string (newest date first, newest hour first within each date).
    """
    stmt = (
        select(Files)
        .where(Files.camera_identifier == camera_identifier)
        .where(Files.category == TIER_CATEGORY_RECORDER)
        .where(Files.subcategory == TIER_SUBCATEGORY_SEGMENTS)
        .where(Files.filename.notin_(INIT_FILENAMES))
        .order_by(Files.orig_ctime.desc())
    )
    if date:
        time_from, _ = daterange_to_utc(date, utc_offset)
        next_day = time_from + datetime.timedelta(days=1)
        stmt = stmt.where(Files.orig_ctime >= time_from, Files.orig_ctime < next_day)

    with get_session() as session:
        rows = session.execute(stmt).scalars().all()

    grouped: dict[str, dict[int, list[Files]]] = {}
    seen_filenames: set[str] = set()
    for file_row in rows:
        if is_init_file(file_row.filename) or is_init_file(file_row.path):
            continue
        if file_row.filename in seen_filenames:
            continue
        seen_filenames.add(file_row.filename)

        orig_ctime = file_row.orig_ctime
        if orig_ctime.tzinfo is None:
            orig_ctime = orig_ctime.replace(tzinfo=datetime.timezone.utc)
        local_dt = orig_ctime + utc_offset
        date_str = local_dt.date().isoformat()
        if date and date_str != date:
            continue

        grouped.setdefault(date_str, {}).setdefault(local_dt.hour, []).append(file_row)

    now_utc = utcnow()
    now_local = now_utc + utc_offset
    current_local_date = now_local.date().isoformat()
    current_local_hour = now_local.hour

    result: dict[str, list[dict[str, Any]]] = {}
    for date_str in sorted(grouped.keys(), reverse=True):
        blocks: list[dict[str, Any]] = []
        hours_map = grouped[date_str]
        for hour in sorted(hours_map.keys(), reverse=True):
            bucket = hours_map[hour]
            earliest_dt: datetime.datetime | None = None
            latest_end_dt: datetime.datetime | None = None
            total_duration = 0.0
            has_duration = False
            total_size = 0

            for seg in bucket:
                seg_start = seg.orig_ctime
                if seg_start.tzinfo is None:
                    seg_start = seg_start.replace(tzinfo=datetime.timezone.utc)
                seg_dur = (
                    float(seg.duration)
                    if seg.duration is not None and seg.duration > 0
                    else 0.0
                )
                if seg_dur > 0:
                    total_duration += seg_dur
                    has_duration = True
                seg_end = seg_start + datetime.timedelta(seconds=seg_dur)
                if earliest_dt is None or seg_start < earliest_dt:
                    earliest_dt = seg_start
                if latest_end_dt is None or seg_end > latest_end_dt:
                    latest_end_dt = seg_end
                total_size += int(seg.size) if seg.size is not None else 0

            if earliest_dt is None or latest_end_dt is None:
                continue

            start_ts = math.floor(earliest_dt.timestamp())
            end_ts = max(math.ceil(latest_end_dt.timestamp()), start_ts + 1)
            end_dt_utc = (
                latest_end_dt.astimezone(datetime.timezone.utc)
                if latest_end_dt > earliest_dt
                else datetime.datetime.fromtimestamp(end_ts, tz=datetime.timezone.utc)
            )
            duration_seconds = (
                total_duration if has_duration else float(end_ts - start_ts)
            )

            # An hour with both streams has one joined file for each part
            joined = all(is_hourly_file(seg.filename) for seg in bucket)
            consolidated = len(bucket) == 1 and joined
            in_progress = (not joined) and (
                (date_str == current_local_date and hour == current_local_hour)
                or (now_utc.timestamp() - end_ts) < IN_PROGRESS_GRACE_SECONDS
            )
            video_url = to_files_url(subpath, bucket[0].path) if consolidated else None

            blocks.append(
                {
                    "id": f"continuous_{start_ts}_{end_ts}",
                    "camera_identifier": camera_identifier,
                    "date": date_str,
                    "hour": hour,
                    "start_time": earliest_dt.astimezone(
                        datetime.timezone.utc
                    ).isoformat(),
                    "end_time": end_dt_utc.isoformat(),
                    "start_timestamp": start_ts,
                    "end_timestamp": end_ts,
                    "duration_seconds": duration_seconds,
                    "segment_count": len(bucket),
                    "size_bytes": total_size,
                    "consolidated": consolidated,
                    "in_progress": in_progress,
                    "has_sub_stream": any(
                        is_sub_stream_file(seg.filename) for seg in bucket
                    ),
                    "video_url": video_url,
                    "recording_format": recording_format,
                    "hls_url": (
                        f"{subpath}/api/v1/hls/{camera_identifier}/index.m3u8"
                        f"?start_timestamp={start_ts}&end_timestamp={end_ts}"
                    ),
                    "thumbnail_path": continuous_thumbnail_url(
                        subpath, camera_identifier, start_ts
                    ),
                }
            )

        if blocks:
            result[date_str] = blocks

    return result


_CONTINUOUS_THUMBNAIL_CANDIDATES = 3
_CONTINUOUS_THUMBNAIL_LOCKS_GUARD = threading.Lock()
_CONTINUOUS_THUMBNAIL_LOCKS: dict[str, threading.Lock] = {}


def continuous_thumbnail_url(
    subpath: str, camera_identifier: str, start_timestamp: int
) -> str:
    """URL of the HD thumbnail of a continuous block (first recorded frame)."""
    return (
        f"{subpath}/api/v1/recordings/continuous/{camera_identifier}/thumbnail"
        f"?timestamp={int(start_timestamp)}"
    )


def _continuous_thumbnail_cache_dir(camera_identifier: str) -> str:
    return os.path.join(
        TEMP_DIR,
        CONTINUOUS_THUMBNAIL_DIR_NAME,
        sanitize_filename(camera_identifier),
    )


def _ffmpeg_first_frame(
    input_args: list[str], stdin_data: bytes | None = None
) -> np.ndarray | None:
    """Decode the first video frame of an FFmpeg input into a BGR array."""
    cmd = [
        find_ffmpeg_binary() or "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        *input_args,
        "-frames:v",
        "1",
        "-strict",
        "-1",
        "-f",
        "image2pipe",
        "-vcodec",
        "mjpeg",
        "-",
    ]
    try:
        completed = sp.run(  # noqa: S603
            cmd,
            input=stdin_data,
            check=False,
            capture_output=True,
            timeout=12,
        )
    except (OSError, sp.TimeoutExpired):
        return None
    if completed.returncode != 0 or not completed.stdout:
        return None
    frame = cv2.imdecode(
        np.frombuffer(completed.stdout, dtype=np.uint8), cv2.IMREAD_COLOR
    )
    if not isinstance(frame, np.ndarray) or frame.size == 0:
        return None
    return frame


def _segment_first_frame(
    file_row: Files, segments_folder: str | None
) -> np.ndarray | None:
    """Return the first HD frame of a recorded continuous segment file."""
    path = file_row.path
    if not path or not os.path.isfile(path):
        return None
    duration = float(file_row.duration) if file_row.duration else 0.0
    progressive = is_hourly_file(file_row.filename or "") or (
        duration > CAMERA_SEGMENT_DURATION * 4
    )
    if not progressive:
        init_name = init_filename(file_row.filename or "")
        init_candidates = [os.path.join(os.path.dirname(path), init_name)]
        if segments_folder:
            init_candidates += [
                os.path.join(segments_folder, CHUNKS_DIR_NAME, init_name),
                os.path.join(segments_folder, init_name),
            ]
        init_path = next((p for p in init_candidates if os.path.isfile(p)), None)
        if init_path is not None:
            playlist = generate_playlist(
                [
                    Fragment(
                        file_row.filename,
                        path,
                        duration or float(CAMERA_SEGMENT_DURATION),
                        file_row.orig_ctime,
                    )
                ],
                init_path,
                end=True,
                file_directive=True,
            )
            frame = _ffmpeg_first_frame(
                ["-f", "hls", "-protocol_whitelist", "file,pipe,fd", "-i", "-"],
                playlist.encode("utf-8"),
            )
            if frame is not None:
                return frame
    return _ffmpeg_first_frame(["-i", path])


def _prune_continuous_thumbnail_cache(cache_dir: str, oldest_timestamp: float) -> None:
    """Drop cached block thumbnails older than the oldest retained segment."""
    try:
        names = list_names(cache_dir)
    except OSError:
        return
    cutoff = oldest_timestamp - 3600
    for name in names:
        stem, ext = os.path.splitext(name)
        if ext.lower() != ".jpg" or not stem.isdigit():
            continue
        if int(stem) < cutoff:
            try:
                os.remove(os.path.join(cache_dir, name))
            except OSError:
                pass


def get_continuous_thumbnail(
    get_session: Callable[[], Session],
    camera_identifier: str,
    timestamp: int,
    segments_folder: str | None = None,
) -> bytes | None:
    """Return an HD JPEG of the first recorded frame of a continuous block.

    Extracted from the recorded mainstream segment (never the live camera), so
    the 24/7 card shows what was actually recorded at recording resolution.
    Cached per camera/block under the TNS temp dir; returns None when no
    readable segment exists so callers can fall back.
    """
    cache_dir = _continuous_thumbnail_cache_dir(camera_identifier)
    cache_path = os.path.join(cache_dir, f"{int(timestamp)}.jpg")
    key = f"{camera_identifier}:{int(timestamp)}"
    with _CONTINUOUS_THUMBNAIL_LOCKS_GUARD:
        lock = _CONTINUOUS_THUMBNAIL_LOCKS.setdefault(key, threading.Lock())
    try:
        with lock:
            if os.path.isfile(cache_path):
                with open(cache_path, "rb") as cached:
                    data = cached.read()
                if data:
                    return data

            segment_filter = (
                (Files.camera_identifier == camera_identifier)
                & (Files.category == TIER_CATEGORY_RECORDER)
                & (Files.subcategory == TIER_SUBCATEGORY_SEGMENTS)
                & (Files.filename.notin_(INIT_FILENAMES))
            )
            start_dt = datetime.datetime.fromtimestamp(
                int(timestamp), tz=datetime.timezone.utc
            )
            with get_session() as session:
                rows = (
                    session.execute(
                        select(Files)
                        .where(segment_filter)
                        .where(Files.orig_ctime >= start_dt)
                        .order_by(Files.orig_ctime.asc())
                        .limit(_CONTINUOUS_THUMBNAIL_CANDIDATES)
                    )
                    .scalars()
                    .all()
                )
                oldest = session.execute(
                    select(func.min(Files.orig_ctime)).where(segment_filter)
                ).scalar()

            frame: np.ndarray | None = None
            for row in rows:
                frame = _segment_first_frame(row, segments_folder)
                if frame is not None:
                    break
            if frame is None:
                return None

            prepared = _prepare_thumbnail_frame(frame, None)
            ok, encoded = cv2.imencode(
                ".jpg",
                prepared,
                [int(cv2.IMWRITE_JPEG_QUALITY), THUMBNAIL_JPEG_QUALITY],
            )
            if not ok:
                return None
            data = encoded.tobytes()
            try:
                os.makedirs(cache_dir, exist_ok=True)
                tmp_path = f"{cache_path}.tmp.{threading.get_ident()}"
                with open(tmp_path, "wb") as tmp_file:
                    tmp_file.write(data)
                os.replace(tmp_path, cache_path)
                if isinstance(oldest, datetime.datetime):
                    _prune_continuous_thumbnail_cache(cache_dir, _utc_timestamp(oldest))
            except OSError:
                pass
            return data
    finally:
        with _CONTINUOUS_THUMBNAIL_LOCKS_GUARD:
            if not lock.locked():
                _CONTINUOUS_THUMBNAIL_LOCKS.pop(key, None)


def delete_continuous_segments(
    get_session: Callable[[], Session],
    camera_identifier: str | Sequence[str] | None = None,
    utc_offset: datetime.timedelta = ZERO_UTC_OFFSET,
    date: str | None = None,
    start_timestamp: int | None = None,
    end_timestamp: int | None = None,
) -> dict[str, int]:
    """Delete continuous recording segments from database and disk.

    Locked segments stay.

    Args:
        get_session: Callable that returns a database session.
        camera_identifier: Optional camera identifier or sequence of identifiers.
        utc_offset: User's UTC offset as timedelta for local date filtering.
        date: Optional date filter in user's local timezone (YYYY-MM-DD).
        start_timestamp: Optional inclusive UTC epoch seconds lower bound.
        end_timestamp: Optional inclusive UTC epoch seconds upper bound.

    Returns:
        Dictionary containing deleted_segments and deleted_files_on_disk counts.
    """
    stmt = (
        select(Files.id, Files.path, Files.filename)
        .where(~file_is_locked())
        .where(Files.category == TIER_CATEGORY_RECORDER)
        .where(Files.subcategory == TIER_SUBCATEGORY_SEGMENTS)
        .where(Files.filename.notin_(INIT_FILENAMES))
    )

    if isinstance(camera_identifier, str):
        stmt = stmt.where(Files.camera_identifier == camera_identifier)
    elif camera_identifier is not None:
        cam_list = list(camera_identifier)
        if not cam_list:
            return {"deleted_segments": 0, "deleted_files_on_disk": 0}
        stmt = stmt.where(Files.camera_identifier.in_(cam_list))

    if date:
        time_from, _ = daterange_to_utc(date, utc_offset)
        next_day = time_from + datetime.timedelta(days=1)
        stmt = stmt.where(Files.orig_ctime >= time_from, Files.orig_ctime < next_day)

    if start_timestamp is not None:
        start_dt = datetime.datetime.fromtimestamp(
            start_timestamp, tz=datetime.timezone.utc
        )
        stmt = stmt.where(Files.orig_ctime >= start_dt)

    if end_timestamp is not None:
        end_dt = datetime.datetime.fromtimestamp(
            end_timestamp, tz=datetime.timezone.utc
        )
        stmt = stmt.where(Files.orig_ctime <= end_dt)

    with get_session() as session:
        rows = session.execute(stmt).all()
        matching_ids: list[int] = []
        paths_to_remove: list[str] = []
        for row in rows:
            if is_init_file(row.filename) or is_init_file(row.path):
                continue
            matching_ids.append(row.id)
            paths_to_remove.append(row.path)

    if not matching_ids:
        return {"deleted_segments": 0, "deleted_files_on_disk": 0}

    deleted_ids: list[int] = []
    disk_count = 0
    pending: list[tuple[int, str]] = list(zip(matching_ids, paths_to_remove))

    for attempt in range(2):
        if not pending:
            break
        if attempt > 0:
            sleep(0.5)
        still_pending: list[tuple[int, str]] = []
        newly_deleted: list[int] = []
        # A lock is added while holding this, so none can be added in between
        with SEGMENT_FILE_LOCK:
            with get_session() as session:
                allowed = set(
                    session.scalars(
                        select(Files.id).where(
                            Files.id.in_([file_id for file_id, _ in pending]),
                            ~file_is_locked(),
                        )
                    )
                )
            for file_id, path in pending:
                if file_id not in allowed:
                    continue
                if _safe_remove_file(path):
                    newly_deleted.append(file_id)
                    disk_count += 1
                elif not path or not os.path.exists(path):
                    # Already gone on disk — clear the DB row.
                    newly_deleted.append(file_id)
                else:
                    # Still locked (e.g. active recorder). Keep DB row for retry.
                    still_pending.append((file_id, path))

            if newly_deleted:
                with get_session() as session:
                    session.execute(delete(Files).where(Files.id.in_(newly_deleted)))
                    session.commit()
                deleted_ids.extend(newly_deleted)
        pending = still_pending

    if pending:
        LOGGER.warning(
            "Kept %d continuous segment DB row(s) because files were still locked "
            "on disk (sample: %s)",
            len(pending),
            [path for _, path in pending[:3]],
        )

    return {
        "deleted_segments": len(deleted_ids),
        "deleted_files_on_disk": disk_count,
    }


def _normalize_camera_list(
    camera_identifiers: Sequence[str] | str | None,
) -> list[str] | None:
    """Normalize camera identifier input to a list, or None for all cameras."""
    if camera_identifiers is None:
        return None
    if isinstance(camera_identifiers, str):
        return [camera_identifiers]
    cam_list = list(camera_identifiers)
    return cam_list if cam_list else []


def _wipe_files_under_directory(
    directory: str,
    before: float | None = None,
    keep: Container[str] = frozenset(),
) -> int:
    """Recursively delete files under directory; keep the folder itself.

    With ``before``, only files last modified before that epoch time go. Files in
    ``keep`` stay.
    """
    if not directory or not os.path.isdir(directory):
        return 0
    removed = 0
    for root, _dirs, files in os.walk(directory, topdown=False):
        for name in files:
            path = os.path.join(root, name)
            if path in keep:
                continue
            if before is not None:
                try:
                    if os.path.getmtime(path) >= before:
                        continue
                except OSError:
                    continue
            if _safe_remove_file(path):
                removed += 1
        for name in _dirs:
            dir_path = os.path.join(root, name)
            try:
                os.rmdir(dir_path)
            except OSError:
                pass
    return removed


_LIVE_WRITER_DIR_ATTRS = ("temp_segments_folder",)


def wipe_camera_media_directories(
    camera: AbstractCamera | FailedCamera,
    *,
    before: float | None = None,
    include_live_writer_dirs: bool = True,
    keep: Container[str] = frozenset(),
) -> int:
    """Wipe known on-disk media folders for a camera (DB may already be empty).

    ``include_live_writer_dirs=False`` leaves the running FFmpeg writer's
    working folder (init.mp4, index.m3u8, the open segment) alone so a purge
    can run without stopping the camera. ``before`` keeps files written after
    that epoch time, and ``keep`` those that are locked.
    """
    folders: list[str] = []
    for attr in (
        "segments_folder",
        "event_clips_folder",
        "event_clips_trespass_folder",
        "event_clips_people_counter_folder",
        "event_clips_license_plate_folder",
        "thumbnails_folder",
        *(_LIVE_WRITER_DIR_ATTRS if include_live_writer_dirs else ()),
        "snapshots_object_folder",
        "snapshots_face_folder",
        "snapshots_image_classification_folder",
        "snapshots_license_plate_folder",
        "snapshots_motion_folder",
        "snapshots_trespass_folder",
        "snapshots_people_counter_folder",
        "snapshots_license_plate_analytics_folder",
    ):
        path = getattr(camera, attr, None)
        if isinstance(path, str) and path:
            folders.append(path)

    identifier = getattr(camera, "identifier", None)
    if include_live_writer_dirs and isinstance(identifier, str) and identifier:
        folders.append(os.path.join(TEMP_DIR, "segments", identifier))

    protected: set[str] = set()
    if not include_live_writer_dirs:
        live_dirs = [getattr(camera, attr, None) for attr in _LIVE_WRITER_DIR_ATTRS]
        if isinstance(identifier, str) and identifier:
            live_dirs.append(os.path.join(TEMP_DIR, "segments", identifier))
        protected = {
            os.path.normcase(os.path.normpath(path))
            for path in live_dirs
            if isinstance(path, str) and path
        }

    removed = 0
    seen: set[str] = set()
    for folder in folders:
        normalized = os.path.normcase(os.path.normpath(folder))
        if normalized in seen or normalized in protected:
            continue
        seen.add(normalized)
        removed += _wipe_files_under_directory(folder, before=before, keep=keep)
        create_directory(folder)
    return removed


def delete_camera_snapshots(
    get_session: Callable[[], Session],
    camera_identifiers: Sequence[str] | str | None = None,
) -> dict[str, int]:
    """Delete analytics/object snapshot files for one or more cameras.

    Args:
        get_session: Callable that returns a database session.
        camera_identifiers: Optional camera identifier(s). None deletes all.

    Returns:
        Dictionary with deleted_snapshots and deleted_files_on_disk counts.
    """
    cam_list = _normalize_camera_list(camera_identifiers)
    if cam_list is not None and not cam_list:
        return {"deleted_snapshots": 0, "deleted_files_on_disk": 0}

    paths_to_remove: list[str] = []
    with get_session() as session:
        stmt = (
            delete(Files)
            .where(Files.category == TIER_CATEGORY_SNAPSHOTS)
            .where(~file_is_locked())
            .returning(Files.path)
        )
        if cam_list is not None:
            stmt = stmt.where(Files.camera_identifier.in_(cam_list))
        deleted_paths = session.execute(stmt).scalars().all()
        for path in deleted_paths:
            if path:
                paths_to_remove.append(path)
        session.commit()

    disk_count = 0
    for path in paths_to_remove:
        if _safe_remove_file(path):
            disk_count += 1

    return {
        "deleted_snapshots": len(paths_to_remove),
        "deleted_files_on_disk": disk_count,
    }


def _purge_detection_rows(
    get_session: Callable[[], Session],
    cam_list: list[str] | None,
) -> dict[str, int]:
    """Delete motion/object/post-processor/tripwire rows for the target cameras."""
    with get_session() as session:
        # What was detected in locked video stays with it
        motion_stmt = select(Motion.id).where(
            ~period_is_locked(
                Motion.camera_identifier,
                Motion.start_time,
                func.coalesce(Motion.end_time, Motion.start_time),
            )
        )
        objects_stmt, ppr_stmt, tripwire_stmt = (
            delete(table).where(~period_is_locked(table.camera_identifier, at, at))
            for table, at in (
                (Objects, Objects.created_at),
                (PostProcessorResults, PostProcessorResults.created_at),
                (TripwireEvents, TripwireEvents.crossed_at),
            )
        )
        if cam_list is not None:
            motion_stmt = motion_stmt.where(Motion.camera_identifier.in_(cam_list))
            objects_stmt = objects_stmt.where(Objects.camera_identifier.in_(cam_list))
            ppr_stmt = ppr_stmt.where(
                PostProcessorResults.camera_identifier.in_(cam_list)
            )
            tripwire_stmt = tripwire_stmt.where(
                TripwireEvents.camera_identifier.in_(cam_list)
            )

        motion_ids = list(session.execute(motion_stmt).scalars().all())
        deleted_contours = 0
        if motion_ids:
            contour_result = session.execute(
                delete(MotionContours).where(MotionContours.motion_id.in_(motion_ids))
            )
            deleted_contours = contour_result.rowcount or 0

        deleted_motion = 0
        if motion_ids:
            deleted_motion = (
                session.execute(delete(Motion).where(Motion.id.in_(motion_ids))).rowcount
                or 0
            )
        deleted_objects = session.execute(objects_stmt).rowcount or 0
        deleted_ppr = session.execute(ppr_stmt).rowcount or 0
        deleted_tripwire = session.execute(tripwire_stmt).rowcount or 0
        session.commit()

    return {
        "deleted_motion": int(deleted_motion),
        "deleted_motion_contours": int(deleted_contours),
        "deleted_objects": int(deleted_objects),
        "deleted_post_processor_results": int(deleted_ppr),
        "deleted_tripwire_events": int(deleted_tripwire),
    }


def delete_all_recordings(
    get_session: Callable[[], Session],
    utc_offset: datetime.timedelta = ZERO_UTC_OFFSET,
    camera_identifiers: Sequence[str] | str | None = None,
    include_continuous: bool = True,
    include_snapshots: bool = True,
    include_detection_rows: bool = True,
) -> dict[str, int]:
    """Delete event recordings, files, and optionally continuous/snapshot media.

    Full delete-all (no date filter) clears recorder + snapshot Files rows,
    related detection rows, and continuous segments so DB and disk stay aligned.
    Locked video stays, with its events and snapshots.

    Args:
        get_session: Callable that returns a database session.
        utc_offset: User's UTC offset as timedelta.
        camera_identifiers: Optional camera identifier(s) to restrict deletion.
            When None, deletes across all cameras.
        include_continuous: When True, also deletes continuous recording segments.
        include_snapshots: When True, also deletes snapshot Files rows.
        include_detection_rows: When True, also deletes motion/object/PPR rows.

    Returns:
        Dictionary with deleted_* counts.
    """
    cam_list = _normalize_camera_list(camera_identifiers)
    if cam_list is not None and not cam_list:
        return {
            "deleted_recordings": 0,
            "deleted_segments": 0,
            "deleted_files_on_disk": 0,
            "deleted_snapshots": 0,
            "deleted_motion": 0,
            "deleted_objects": 0,
            "deleted_tripwire_events": 0,
        }

    paths_to_remove: set[str] = set()
    with get_session() as session:
        file_is_free = ~file_is_locked()
        rec_stmt = (
            delete(Recordings).where(~recording_is_locked()).returning(Recordings)
        )
        if cam_list is not None:
            rec_stmt = rec_stmt.where(Recordings.camera_identifier.in_(cam_list))
        deleted_recordings = session.execute(rec_stmt).scalars().all()

        for rec in deleted_recordings:
            if rec.clip_path:
                paths_to_remove.add(rec.clip_path)
            if rec.thumbnail_path:
                paths_to_remove.add(rec.thumbnail_path)

        # Event clips + thumbnails always. Segments only when continuous is included.
        recorder_subcats = [TIER_SUBCATEGORY_EVENT_CLIPS, TIER_SUBCATEGORY_THUMBNAILS]
        if include_continuous:
            recorder_subcats.append(TIER_SUBCATEGORY_SEGMENTS)

        files_stmt = (
            delete(Files)
            .where(Files.category == TIER_CATEGORY_RECORDER)
            .where(Files.subcategory.in_(recorder_subcats))
            .where(file_is_free)
            .returning(Files.id, Files.path, Files.subcategory)
        )
        if cam_list is not None:
            files_stmt = files_stmt.where(Files.camera_identifier.in_(cam_list))
        deleted_file_rows = session.execute(files_stmt).all()
        segment_rows_removed = 0
        for row in deleted_file_rows:
            if row.path:
                paths_to_remove.add(row.path)
            if (
                row.subcategory == TIER_SUBCATEGORY_SEGMENTS
                and not is_init_file(row.path or "")
            ):
                segment_rows_removed += 1

        snapshot_count = 0
        if include_snapshots:
            snap_stmt = (
                delete(Files)
                .where(Files.category == TIER_CATEGORY_SNAPSHOTS)
                .where(file_is_free)
                .returning(Files.path)
            )
            if cam_list is not None:
                snap_stmt = snap_stmt.where(Files.camera_identifier.in_(cam_list))
            snap_paths = session.execute(snap_stmt).scalars().all()
            snapshot_count = len(snap_paths)
            for path in snap_paths:
                if path:
                    paths_to_remove.add(path)

        session.commit()

    disk_count = 0
    for path in paths_to_remove:
        if _safe_remove_file(path):
            disk_count += 1

    # Retry any continuous segments that stayed locked during the first pass.
    seg_count = segment_rows_removed
    if include_continuous:
        seg_result = delete_continuous_segments(
            get_session,
            camera_identifier=cam_list,
            utc_offset=utc_offset,
        )
        seg_count += seg_result["deleted_segments"]
        disk_count += seg_result["deleted_files_on_disk"]

    detection = {
        "deleted_motion": 0,
        "deleted_objects": 0,
        "deleted_post_processor_results": 0,
        "deleted_tripwire_events": 0,
    }
    if include_detection_rows:
        detection = _purge_detection_rows(get_session, cam_list)

    return {
        "deleted_recordings": len(deleted_recordings),
        "deleted_segments": seg_count,
        "deleted_files_on_disk": disk_count,
        "deleted_snapshots": snapshot_count,
        "deleted_motion": detection.get("deleted_motion", 0),
        "deleted_objects": detection.get("deleted_objects", 0),
        "deleted_post_processor_results": detection.get(
            "deleted_post_processor_results", 0
        ),
        "deleted_tripwire_events": detection.get("deleted_tripwire_events", 0),
    }


def delete_camera_recordings_with_counts(
    get_session: Callable[[], Session],
    camera_identifier: str,
    utc_offset: datetime.timedelta = ZERO_UTC_OFFSET,
    date: str | None = None,
) -> dict[str, int]:
    """Delete event recordings and continuous segments for a camera (and optional date).

    Args:
        get_session: Callable that returns a database session.
        camera_identifier: Identifier for the camera.
        utc_offset: User's UTC offset as timedelta.
        date: Optional date filter in user's local timezone (YYYY-MM-DD).

    Returns:
        Dictionary with deleted_recordings, deleted_segments, and
        deleted_files_on_disk counts.
    """
    if date is None:
        return delete_all_recordings(
            get_session,
            utc_offset=utc_offset,
            camera_identifiers=[camera_identifier],
            include_continuous=True,
        )

    deleted_recordings = delete_recordings(
        get_session,
        camera_identifier,
        utc_offset,
        date=date,
    )
    paths_to_remove: set[str] = set()
    for rec in deleted_recordings:
        if rec.clip_path:
            paths_to_remove.add(rec.clip_path)
        if rec.thumbnail_path:
            paths_to_remove.add(rec.thumbnail_path)

    if paths_to_remove:
        with get_session() as session:
            session.execute(
                delete(Files)
                .where(Files.camera_identifier == camera_identifier)
                .where(Files.category == TIER_CATEGORY_RECORDER)
                .where(
                    Files.subcategory.in_(
                        [TIER_SUBCATEGORY_EVENT_CLIPS, TIER_SUBCATEGORY_THUMBNAILS]
                    )
                )
                .where(Files.path.in_(list(paths_to_remove)))
            )
            session.commit()

    disk_count = 0
    for path in paths_to_remove:
        if _safe_remove_file(path):
            disk_count += 1

    seg_result = delete_continuous_segments(
        get_session,
        camera_identifier=camera_identifier,
        utc_offset=utc_offset,
        date=date,
    )
    return {
        "deleted_recordings": len(deleted_recordings),
        "deleted_segments": seg_result["deleted_segments"],
        "deleted_files_on_disk": disk_count + seg_result["deleted_files_on_disk"],
    }


def delete_recordings(
    get_session: Callable[[], Session],
    camera_identifier,
    utc_offset: datetime.timedelta,
    date=None,
    recording_id=None,
    include_continuous: bool = False,
) -> Sequence[Recordings]:
    """Delete recordings from the database.

    Returns the deleted recordings so that they can be deleted from disk. Locked ones
    stay.
    """
    stmt = (
        delete(Recordings)
        .where(Recordings.camera_identifier == camera_identifier)
        .where(~recording_is_locked())
        .returning(Recordings)
    )
    if date:
        stmt = stmt.where(func.date(Recordings.start_time.local(utc_offset)) == date)
    if recording_id:
        stmt = stmt.where(Recordings.id == recording_id)
    with get_session() as session:
        _deleted_recordings = session.execute(stmt).scalars().all()
        session.commit()
    if include_continuous and recording_id is None:
        delete_continuous_segments(
            get_session,
            camera_identifier=camera_identifier,
            utc_offset=utc_offset,
            date=date,
        )
    return _deleted_recordings


def _recording_file_dict(recording: Recordings, subpath: str = "") -> RecordingDict:
    """Return a dict with recording file information."""
    clip_url = (
        to_files_url(subpath, recording.clip_path) if recording.clip_path else None
    )
    return {
        "id": recording.id,
        "camera_identifier": recording.camera_identifier,
        "start_time": recording.start_time,
        "start_timestamp": recording.start_time.timestamp(),
        "end_time": recording.end_time,
        "end_timestamp": recording.end_time.timestamp() if recording.end_time else None,
        "trigger_type": recording.trigger_type,
        "initial_trigger_type": recording.initial_trigger_type,
        "trigger_direction": getattr(recording, "trigger_direction", None),
        "trigger_id": recording.trigger_id,
        "thumbnail_path": to_picture_url(subpath, recording.thumbnail_path),
        "hls_url": (
            # pylint: disable=line-too-long
            f"{subpath}/api/v1/hls/{recording.camera_identifier}/{recording.id}/index.m3u8"
        ),
        "video_url": clip_url,
    }


def record_tripwire_events(
    get_session: Callable[[], Session],
    camera_identifier: str,
    recording_id: int | None,
    events: Sequence[Any],
    *,
    logger: logging.Logger | None = None,
) -> int:
    """Persist one TripwireEvents row per crossing (fault-isolated)."""
    rows: list[dict[str, Any]] = []
    for ev in events:
        raw_dir = getattr(ev, "direction", None)
        norm_dir = raw_dir.lower() if isinstance(raw_dir, str) else ""
        if norm_dir not in VALID_CROSS_DIRECTIONS:
            continue
        raw_label = getattr(ev, "label", None)
        label = (
            str(raw_label).strip()[:64]
            if isinstance(raw_label, str) and raw_label.strip()
            else "person"
        )
        raw_ts = getattr(ev, "timestamp", None)
        if isinstance(raw_ts, datetime.datetime):
            crossed_at = (
                raw_ts.astimezone(datetime.timezone.utc)
                if raw_ts.tzinfo is not None
                else raw_ts.replace(tzinfo=datetime.timezone.utc)
            )
        elif isinstance(raw_ts, (int, float)) and not isinstance(raw_ts, bool):
            crossed_at = utc_from_timestamp(float(raw_ts))
        else:
            crossed_at = utcnow()
        rows.append(
            {
                "camera_identifier": camera_identifier,
                "recording_id": recording_id,
                "direction": norm_dir,
                "label": label,
                "crossed_at": crossed_at,
            }
        )
    if not rows:
        return 0
    log = logger or LOGGER
    try:
        with get_session() as session:
            session.execute(insert(TripwireEvents), rows)
            session.commit()
        return len(rows)
    except Exception:  # pylint: disable=broad-exception-caught
        log.warning(
            "Failed to persist %s tripwire event(s) for %s",
            len(rows),
            camera_identifier,
            exc_info=True,
        )
        return 0


def link_tripwire_events(
    get_session: Callable[[], Session],
    camera_identifier: str,
    recording_id: int,
    since: datetime.datetime,
    until: datetime.datetime | None = None,
    *,
    logger: logging.Logger | None = None,
) -> int:
    """Attach unlinked crossings inside a clip's window to that recording.

    Crossings are written the moment they happen (recording_id NULL), so a
    recording links the ones that fall inside its time range afterwards.
    """
    conditions = [
        TripwireEvents.camera_identifier == camera_identifier,
        TripwireEvents.recording_id.is_(None),
        TripwireEvents.crossed_at >= since,
    ]
    if until is not None:
        conditions.append(TripwireEvents.crossed_at <= until)
    try:
        with get_session() as session:
            result = session.execute(
                update(TripwireEvents)
                .where(*conditions)
                .values(recording_id=recording_id)
            )
            session.commit()
            return int(result.rowcount or 0)
    except Exception:  # pylint: disable=broad-exception-caught
        (logger or LOGGER).warning(
            "Failed to link tripwire events to recording %s for %s",
            recording_id,
            camera_identifier,
            exc_info=True,
        )
        return 0


def get_people_counter_counts(
    get_session: Callable[[], Session],
    camera_identifier: str,
    utc_offset: datetime.timedelta,
    *,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict[str, int]:
    """Aggregate persistent tripwire_events counts for a camera."""
    stmt = select(
        func.count(TripwireEvents.id),
        func.coalesce(
            func.sum(case((TripwireEvents.direction.in_(("in", "both")), 1), else_=0)),
            0,
        ),
        func.coalesce(
            func.sum(case((TripwireEvents.direction.in_(("out", "both")), 1), else_=0)),
            0,
        ),
    ).where(TripwireEvents.camera_identifier == camera_identifier)

    if start_date:
        start_utc, _ = daterange_to_utc(start_date, utc_offset)
        stmt = stmt.where(TripwireEvents.crossed_at >= start_utc)
    if end_date:
        end_start_utc, _ = daterange_to_utc(end_date, utc_offset)
        end_excl_utc = end_start_utc + datetime.timedelta(days=1)
        stmt = stmt.where(TripwireEvents.crossed_at < end_excl_utc)

    with get_session() as session:
        row = session.execute(stmt).one()
    return {
        "total": int(row[0] or 0),
        "in_count": int(row[1] or 0),
        "out_count": int(row[2] or 0),
    }


def reset_people_counter(
    get_session: Callable[[], Session],
    camera_identifier: str,
) -> int:
    """Delete all tripwire_events rows for one camera and return deleted count."""
    with get_session() as session:
        result = session.execute(
            delete(TripwireEvents).where(
                TripwireEvents.camera_identifier == camera_identifier
            )
        )
        deleted = int(result.rowcount or 0)
        session.commit()
    return deleted
