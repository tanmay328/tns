"""Base recorder."""

from __future__ import annotations

import datetime
import logging
import math
import os
import shutil
from abc import ABC, abstractmethod
from dataclasses import dataclass
from time import sleep
from typing import TYPE_CHECKING, Any, TypedDict

import cv2
from sqlalchemy import delete, func, insert, select, update

from tns.components.storage.const import (
    COMPONENT as STORAGE_COMPONENT,
    TIER_CATEGORY_RECORDER,
    TIER_SUBCATEGORY_EVENT_CLIPS,
    TIER_SUBCATEGORY_SEGMENTS,
    TIER_SUBCATEGORY_THUMBNAILS,
)
from tns.components.storage.models import Files, Recordings
from tns.components.storage.queries import get_recording_fragments
from tns.const import CAMERA_SEGMENT_DURATION
from tns.domains.camera.fragmenter import Fragment
from tns.domains.camera.hourly_compactor import HOURLY_FILENAME_RE
from tns.domains.camera.schedule import resolve_timezone
from tns.events import EventData
from tns.helpers import (
    create_directory,
    daterange_to_utc,
    draw_objects,
    get_utc_offset,
    utcnow,
)
from tns.helpers.platform import sanitize_filename, to_files_url
from tns.helpers.validators import UNDEFINED
from tns.watchdog.thread_watchdog import RestartableThread

from .const import (
    CONFIG_CREATE_EVENT_CLIP,
    CONFIG_FILENAME_PATTERN,
    CONFIG_IDLE_TIMEOUT,
    CONFIG_LOOKBACK,
    CONFIG_MAX_RECORDING_TIME,
    CONFIG_RECORDER,
    CONFIG_SAVE_TO_DISK,
    CONFIG_SCHEDULE,
    CONFIG_THUMBNAIL,
    DEFAULT_LOOKBACK,
    DOMAIN,
    EVENT_RECORDER_COMPLETE,
    EVENT_RECORDER_START,
    EVENT_RECORDER_STOP,
)
from .entity.binary_sensor import RecorderBinarySensor
from .entity.image import ThumbnailImage

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    import numpy as np
    from sqlalchemy.orm import Session

    from tns import TNS
    from tns.components.storage.models import TriggerTypes
    from tns.domains.camera import AbstractCamera, FailedCamera
    from tns.domains.object_detector.detected_object import DetectedObject

    from .shared_frames import SharedFrame

LOGGER = logging.getLogger(__name__)
INIT_SEGMENT_FILENAME = "init.mp4"
IN_PROGRESS_GRACE_SECONDS = 120
ZERO_UTC_OFFSET = datetime.timedelta(0)


class RecordingDict(TypedDict):
    """Recording dict."""

    id: int
    camera_identifier: str
    start_time: datetime.datetime
    start_timestamp: float
    end_time: datetime.datetime | None
    end_timestamp: float | None
    trigger_type: TriggerTypes | None
    trigger_id: int | None
    thumbnail_path: str
    hls_url: str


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

        create_directory(self._camera.event_clips_folder)
        create_directory(self._camera.segments_folder)
        create_directory(self._camera.temp_segments_folder)
        create_directory(self._camera.thumbnails_folder)

        vis.add_entity(
            component,
            RecorderBinarySensor(vis, self._camera),
            DOMAIN,
            camera.identifier,
        )
        vis.add_entity(
            component,
            ThumbnailImage(vis, self._camera),
            DOMAIN,
            camera.identifier,
        )

    def as_dict(self) -> dict[str, dict[int, RecordingDict]]:
        """Return recorder information as dict."""
        return self.get_recordings(get_utc_offset())

    def create_thumbnail(
        self,
        recording_id: int,
        frame: np.ndarray,
        objects: list[DetectedObject],
    ) -> tuple[np.ndarray, str]:
        """Create thumbnails, sent to MQTT and/or saved to disk based on config."""
        self._logger.debug(f"Saving thumbnail in {self._camera.thumbnails_folder}")
        thumbnail_name = f"{recording_id}.jpg"
        thumbnail_path = os.path.join(self._camera.thumbnails_folder, thumbnail_name)

        if objects:
            draw_objects(
                frame,
                objects,
            )
        if not cv2.imwrite(thumbnail_path, frame, [int(cv2.IMWRITE_JPEG_QUALITY), 100]):
            self._logger.error(f"Failed saving thumbnail {thumbnail_path} to disk")

        if self._config[CONFIG_RECORDER][CONFIG_THUMBNAIL][CONFIG_SAVE_TO_DISK]:
            if not cv2.imwrite(
                os.path.join(self._camera.thumbnails_folder, "latest_thumbnail.jpg"),
                frame,
                [int(cv2.IMWRITE_JPEG_QUALITY), 100],
            ):
                self._logger.error("Failed saving latest_thumbnail.jpg to disk")
        return frame, thumbnail_path

    def start(
        self,
        shared_frame: SharedFrame,
        objects_in_fov: list[DetectedObject],
        trigger_type: TriggerTypes,
    ) -> Recording:
        """Start recording."""
        self._logger.info("Starting recorder")
        self.is_recording = True
        start_time = utcnow()

        with self._storage.get_session() as session:
            stmt = (
                insert(Recordings)
                .values(
                    camera_identifier=self._camera.identifier,
                    trigger_type=trigger_type,
                    start_time=start_time,
                    adjusted_start_time=start_time
                    - datetime.timedelta(seconds=self.lookback)
                    - datetime.timedelta(seconds=CAMERA_SEGMENT_DURATION),
                )
                .returning(Recordings.id)
            )
            result = session.execute(stmt).scalars()
            recording_id = result.one()
            thumbnail, thumbnail_path = self.create_thumbnail(
                recording_id,
                self._camera.shared_frames.get_decoded_frame_rgb(shared_frame).copy(),
                objects_in_fov,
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

        recording = Recording(
            id=recording_id,
            start_time=start_time,
            start_timestamp=start_time.timestamp(),
            end_time=None,
            end_timestamp=None,
            date=start_time.date().isoformat(),
            thumbnail=thumbnail,
            thumbnail_path=(
                thumbnail_path
                if self._config[CONFIG_RECORDER][CONFIG_THUMBNAIL][CONFIG_SAVE_TO_DISK]
                else None
            ),
            clip_path=None,
            objects=objects_in_fov,
            trigger_type=trigger_type,
        )

        self._start(recording, shared_frame, objects_in_fov)
        self._active_recording = recording
        self._vis.dispatch_event(
            EVENT_RECORDER_START.format(camera_identifier=self._camera.identifier),
            EventRecorderData(
                camera=self._camera,
                recording=recording,
            ),
        )
        return recording

    @abstractmethod
    def _start(
        self,
        recording: Recording,
        shared_frame: SharedFrame,
        objects_in_fov: list[DetectedObject],
    ):
        """Start the recorder."""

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

        self._stop(recording)
        self._active_recording = None
        self._vis.dispatch_event(
            EVENT_RECORDER_STOP.format(camera_identifier=self._camera.identifier),
            EventRecorderData(
                camera=self._camera,
                recording=recording,
            ),
        )
        self.is_recording = False

        if self._config[CONFIG_RECORDER][CONFIG_CREATE_EVENT_CLIP]:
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

    def video_name(self, start_time: datetime.datetime) -> str:
        """Return video name."""
        filename_pattern = (start_time + get_utc_offset()).strftime(
            self._config[CONFIG_RECORDER][CONFIG_FILENAME_PATTERN]
        )
        return f"{sanitize_filename(filename_pattern)}.{self._camera.extension}"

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
            self._logger.error("No fragments available")
            return None
        event_clip = self._camera.fragmenter.concatenate_fragments(fragments)
        if not event_clip:
            return None

        # Create filename
        video_name = self.video_name(recording.start_time)

        # Create foldername using server-local date (consistent with filename)
        full_path = os.path.join(
            self._camera.event_clips_folder,
            (recording.start_time + get_utc_offset()).date().isoformat(),
        )

        clip_path = os.path.join(full_path, video_name)

        create_directory(os.path.dirname(clip_path))
        shutil.move(
            event_clip,
            clip_path,
        )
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
        self._vis.dispatch_event(
            EVENT_RECORDER_COMPLETE.format(camera_identifier=self._camera.identifier),
            EventRecorderData(
                camera=self._camera,
                recording=recording,
            ),
        )

        return num_fragments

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
    """Safely remove a file from disk, never removing init.mp4.

    Args:
        path: Filesystem path to remove.

    Returns:
        True if a file was removed from disk, False otherwise.
    """
    if not path:
        return False
    if os.path.basename(path) == INIT_SEGMENT_FILENAME:
        return False
    try:
        os.remove(path)
    except FileNotFoundError:
        return False
    except OSError as err:
        LOGGER.warning(f"Failed to remove file {path}: {err}")
        return False
    return True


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
        .where(Files.filename != INIT_SEGMENT_FILENAME)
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
        if (
            file_row.filename == INIT_SEGMENT_FILENAME
            or os.path.basename(file_row.path) == INIT_SEGMENT_FILENAME
        ):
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

            consolidated = len(bucket) == 1 and bool(
                HOURLY_FILENAME_RE.match(bucket[0].filename)
            )
            in_progress = (not consolidated) and (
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
                    "video_url": video_url,
                    "recording_format": recording_format,
                    "hls_url": (
                        f"{subpath}/api/v1/hls/{camera_identifier}/index.m3u8"
                        f"?start_timestamp={start_ts}&end_timestamp={end_ts}"
                    ),
                    "thumbnail_path": (
                        f"{subpath}/api/v1/camera/{camera_identifier}/snapshot"
                    ),
                }
            )

        if blocks:
            result[date_str] = blocks

    return result


def delete_continuous_segments(
    get_session: Callable[[], Session],
    camera_identifier: str | Sequence[str] | None = None,
    utc_offset: datetime.timedelta = ZERO_UTC_OFFSET,
    date: str | None = None,
    start_timestamp: int | None = None,
    end_timestamp: int | None = None,
) -> dict[str, int]:
    """Delete continuous recording segments from database and disk.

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
        .where(Files.category == TIER_CATEGORY_RECORDER)
        .where(Files.subcategory == TIER_SUBCATEGORY_SEGMENTS)
        .where(Files.filename != INIT_SEGMENT_FILENAME)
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
            if (
                row.filename == INIT_SEGMENT_FILENAME
                or os.path.basename(row.path) == INIT_SEGMENT_FILENAME
            ):
                continue
            matching_ids.append(row.id)
            paths_to_remove.append(row.path)

        if not matching_ids:
            return {"deleted_segments": 0, "deleted_files_on_disk": 0}

        disk_count = 0
        for path in paths_to_remove:
            if _safe_remove_file(path):
                disk_count += 1

        session.execute(delete(Files).where(Files.id.in_(matching_ids)))
        session.commit()

    return {
        "deleted_segments": len(matching_ids),
        "deleted_files_on_disk": disk_count,
    }


def delete_all_recordings(
    get_session: Callable[[], Session],
    utc_offset: datetime.timedelta = ZERO_UTC_OFFSET,
    camera_identifiers: Sequence[str] | str | None = None,
    include_continuous: bool = True,
) -> dict[str, int]:
    """Delete event recordings and optionally continuous segments.

    Args:
        get_session: Callable that returns a database session.
        utc_offset: User's UTC offset as timedelta.
        camera_identifiers: Optional camera identifier(s) to restrict deletion.
            When None, deletes across all cameras.
        include_continuous: When True, also deletes continuous recording segments.

    Returns:
        Dictionary with deleted_recordings, deleted_segments, and
        deleted_files_on_disk counts.
    """
    cam_list: list[str] | None
    if camera_identifiers is None:
        cam_list = None
    elif isinstance(camera_identifiers, str):
        cam_list = [camera_identifiers]
    else:
        cam_list = list(camera_identifiers)
        if not cam_list:
            return {
                "deleted_recordings": 0,
                "deleted_segments": 0,
                "deleted_files_on_disk": 0,
            }

    paths_to_remove: set[str] = set()
    with get_session() as session:
        rec_stmt = delete(Recordings).returning(Recordings)
        if cam_list is not None:
            rec_stmt = rec_stmt.where(Recordings.camera_identifier.in_(cam_list))
        deleted_recordings = session.execute(rec_stmt).scalars().all()

        for rec in deleted_recordings:
            if rec.clip_path:
                paths_to_remove.add(rec.clip_path)
            if rec.thumbnail_path:
                paths_to_remove.add(rec.thumbnail_path)

        files_stmt = (
            delete(Files)
            .where(Files.category == TIER_CATEGORY_RECORDER)
            .where(
                Files.subcategory.in_(
                    [TIER_SUBCATEGORY_EVENT_CLIPS, TIER_SUBCATEGORY_THUMBNAILS]
                )
            )
            .returning(Files.path)
        )
        if cam_list is not None:
            files_stmt = files_stmt.where(Files.camera_identifier.in_(cam_list))
        deleted_file_paths = session.execute(files_stmt).scalars().all()
        for file_path in deleted_file_paths:
            if file_path:
                paths_to_remove.add(file_path)

        session.commit()

    disk_count = 0
    for path in paths_to_remove:
        if _safe_remove_file(path):
            disk_count += 1

    seg_count = 0
    if include_continuous:
        seg_result = delete_continuous_segments(
            get_session,
            camera_identifier=cam_list,
            utc_offset=utc_offset,
        )
        seg_count = seg_result["deleted_segments"]
        disk_count += seg_result["deleted_files_on_disk"]

    return {
        "deleted_recordings": len(deleted_recordings),
        "deleted_segments": seg_count,
        "deleted_files_on_disk": disk_count,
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

    Returns the deleted recordings so that they can be deleted from disk.
    """
    stmt = (
        delete(Recordings)
        .where(Recordings.camera_identifier == camera_identifier)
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
    return {
        "id": recording.id,
        "camera_identifier": recording.camera_identifier,
        "start_time": recording.start_time,
        "start_timestamp": recording.start_time.timestamp(),
        "end_time": recording.end_time,
        "end_timestamp": recording.end_time.timestamp() if recording.end_time else None,
        "trigger_type": recording.trigger_type,
        "trigger_id": recording.trigger_id,
        "thumbnail_path": to_files_url(subpath, recording.thumbnail_path),
        "hls_url": (
            # pylint: disable=line-too-long
            f"{subpath}/api/v1/hls/{recording.camera_identifier}/{recording.id}/index.m3u8"
        ),
    }
