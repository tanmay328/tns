"""Camera domain."""

from __future__ import annotations

import logging
import os
import secrets
import subprocess
import threading
from abc import abstractmethod
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from http import HTTPStatus
from threading import Event, Timer
from typing import TYPE_CHECKING, Any, Final, Literal
from uuid import uuid4

import cv2
import imutils
import numpy as np
import requests
from apscheduler.jobstores.base import JobLookupError
from sqlalchemy import or_, select
from typing_extensions import assert_never

from tns.components.go2rtc.const import (
    COMPONENT as GO2RTC_COMPONENT,
    GO2RTC_API_URL,
)
from tns.helpers.go2rtc_streams import make_substream_id
from tns.components.storage.config import validate_tiers
from tns.components.storage.const import (
    COMPONENT as STORAGE_COMPONENT,
    LATEST_SNAPSHOT_FILENAME,
    TIER_CATEGORY_RECORDER,
    TIER_CATEGORY_SNAPSHOTS,
    TIER_SUBCATEGORY_SEGMENTS,
    TIER_SUBCATEGORY_THUMBNAILS,
)
from tns.components.storage.models import Files, TriggerTypes
from tns.components.webserver.const import COMPONENT as WEBSERVER_COMPONENT
from tns.const import TEMP_DIR
from tns.domain_registry import DomainEntry, DomainState
from tns.domains import AbstractDomain
from tns.domains.camera.const import CHUNKS_DIR_NAME, DOMAIN
from tns.domains.camera.entity.sensor import (
    CameraAccessTokenSensor,
    CameraNotificationsPausedSensor,
)
from tns.domains.camera.fragmenter import Fragmenter
from tns.domains.camera.hd_picture import replace_picture, save_in_hd_later
from tns.domains.camera.recorder import FailedCameraRecorder
from tns.events import EventData, EventEmptyData
from tns.helpers import (
    annotate_frame,
    calculate_absolute_coords,
    create_directory,
    draw_objects,
    escape_string,
    utcnow,
    zoom_boundingbox,
)
from tns.helpers.logs import SensitiveInformationFilterTracker
from tns.helpers.memory import look_at_everything_again
from tns.helpers.notifications import notifications_configured
from tns.helpers.platform import find_ffmpeg_binary, list_names, set_file_time
from tns.helpers.recording_files import is_init_file
from tns.tns_types import SnapshotDomain

from .const import (
    CONFIG_MJPEG_STREAMS,
    CONFIG_NAME,
    CONFIG_PASSWORD,
    CONFIG_REFRESH_INTERVAL,
    CONFIG_STILL_IMAGE,
    CONFIG_STILL_IMAGE_HEIGHT,
    CONFIG_STILL_IMAGE_WIDTH,
    CONFIG_STORAGE,
    CONFIG_URL,
    DEFAULT_OUTPUT_FPS,
    EVENT_CAMERA_STARTED,
    EVENT_CAMERA_STATUS,
    EVENT_CAMERA_STATUS_CONNECTED,
    EVENT_CAMERA_STATUS_DISCONNECTED,
    EVENT_CAMERA_STILL_IMAGE_AVAILABLE,
    EVENT_CAMERA_STOPPED,
    MAX_ACCESS_TOKENS,
    UPDATE_TOKEN_INTERVAL_MINUTES,
    VIDEO_CONTAINER,
)
from .entity.binary_sensor import (
    ConnectionStatusBinarySensor,
    StillImageAvailableBinarySensor,
)
from .entity.toggle import CameraConnectionToggle
from .shared_frames import SharedFrames

if TYPE_CHECKING:
    from collections.abc import Callable

    from sqlalchemy.orm import Session

    from apscheduler.job import Job

    from tns import TNS
    from tns.components.nvr.nvr import FrameIntervalCalculator
    from tns.domains.object_detector.detected_object import DetectedObject

    from .recorder import AbstractRecorder
    from .shared_frames import SharedFrame


LOGGER = logging.getLogger(__name__)

RECORDED_PICTURE_WIDTH: Final = 640


@dataclass
class EventFrameBytesData(EventData):
    """Hold information on camera frame bytes event."""

    json_serializable = False
    camera_identifier: str
    shared_frame: SharedFrame


@dataclass
class EventCameraStatusData(EventData):
    """Hold information on camera status event."""

    status: str


@dataclass
class EventCameraStillImageAvailable(EventData):
    """Hold information on camera still image available event."""

    available: bool


EVENT_FRAME_BYTES_TOPIC = "{camera_identifier}/camera/frame_bytes"


def _reflect_lifecycle_state(camera: Any, state_name: str) -> None:
    """Reflect a lifecycle state on the manager, if one is available.

    Module-level (not an instance method) so partial unit-test stubs that borrow
    ``AbstractCamera.start_camera`` / ``stop_camera`` as bare functions keep
    working. Safe no-op when ``vis`` is a bare mock without ``camera_lifecycle``.
    """
    vis = getattr(camera, "_vis", None)
    manager = getattr(vis, "camera_lifecycle", None)
    if manager is None or not hasattr(manager, "set_state"):
        return
    try:
        from tns.domains.camera.lifecycle import CameraState  # noqa: PLC0415

        manager.set_state(camera.identifier, CameraState[state_name])
    except Exception:  # noqa: BLE001
        pass


class AbstractCamera(AbstractDomain):
    """Represent a camera."""

    unloading = False

    def __init__(self, vis: TNS, component: str, config: dict, identifier: str) -> None:
        self._vis = vis
        self._config = config
        self._identifier = identifier

        self._logger = logging.getLogger(f"{self.__module__}.{self.identifier}")

        if self._config[CONFIG_STORAGE]:
            validate_tiers(self._config)

        self._connected: bool = False
        self._connected_since: float | None = None
        self._still_image_available: bool = False
        self._still_image_width: int | None = None
        self._still_image_height: int | None = None
        self._view_first_idle: bool = False
        self.stopped = Event()
        self.stopped.set()
        self.current_frame: SharedFrame | None = None
        self.shared_frames = SharedFrames()
        self.frame_bytes_topic = EVENT_FRAME_BYTES_TOPIC.format(
            camera_identifier=self.identifier
        )

        self._sensitive_string_tracker = SensitiveInformationFilterTracker()
        self.access_tokens: deque = deque(maxlen=MAX_ACCESS_TOKENS)
        access_token = self.generate_token()
        self._sensitive_string_tracker.add_sensitive_string(access_token)
        self.access_tokens.append(access_token)

        self._clear_cache_timer: Timer | None = None
        vis.add_entity(
            component,
            ConnectionStatusBinarySensor(vis, self),
            DOMAIN,
            identifier=self.identifier,
        )
        vis.add_entity(
            component,
            StillImageAvailableBinarySensor(vis, self),
            DOMAIN,
            identifier=self.identifier,
        )
        vis.add_entity(
            component,
            CameraConnectionToggle(vis, self),
            DOMAIN,
            identifier=self.identifier,
        )
        self._access_token_entity = vis.add_entity(
            component,
            CameraAccessTokenSensor(vis, self),
            DOMAIN,
            identifier=self.identifier,
        )

        self._update_token_job = self._vis.background_scheduler.add_job(
            self.update_token, "interval", minutes=UPDATE_TOKEN_INTERVAL_MINUTES
        )

        self._notifications_paused = False
        self._notifications_paused_until: datetime | None = None
        self._notifications_resume_job: Job | None = None
        self._notifications_paused_entity = vis.add_entity(
            component,
            CameraNotificationsPausedSensor(vis, self),
            DOMAIN,
            identifier=self.identifier,
        )

        self._storage = vis.data[STORAGE_COMPONENT]
        self.event_clips_folder: str = self._storage.get_event_clips_path(self)
        self.event_clips_trespass_folder: str = (
            self._storage.get_analytics_event_clips_path(self, "trespass")
        )
        self.event_clips_people_counter_folder: str = (
            self._storage.get_analytics_event_clips_path(self, "people_counter")
        )
        self.event_clips_license_plate_folder: str = (
            self._storage.get_analytics_event_clips_path(self, "license_plate")
        )
        for _analytics_folder in (
            self.event_clips_trespass_folder,
            self.event_clips_people_counter_folder,
            self.event_clips_license_plate_folder,
        ):
            create_directory(_analytics_folder)
        self.segments_folder: str = self._storage.get_segments_path(self)
        self.thumbnails_folder: str = self._storage.get_thumbnails_path(self)
        self.temp_segments_folder: str = os.path.join(
            TEMP_DIR, "segments", self.identifier
        )
        self.snapshots_object_folder: str = self._storage.get_snapshots_path(
            self, SnapshotDomain.OBJECT_DETECTOR
        )
        self.snapshots_face_folder: str = self._storage.get_snapshots_path(
            self, SnapshotDomain.FACE_RECOGNITION
        )
        self.snapshots_image_classification_folder: str = (
            self._storage.get_snapshots_path(self, SnapshotDomain.IMAGE_CLASSIFICATION)
        )
        self.snapshots_license_plate_folder: str = self._storage.get_snapshots_path(
            self, SnapshotDomain.LICENSE_PLATE_RECOGNITION
        )
        self.snapshots_motion_folder: str = self._storage.get_snapshots_path(
            self, SnapshotDomain.MOTION_DETECTOR
        )
        self.snapshots_trespass_folder: str = self._storage.get_snapshots_path(
            self, SnapshotDomain.TRESPASS
        )
        self.snapshots_people_counter_folder: str = self._storage.get_snapshots_path(
            self, SnapshotDomain.PEOPLE_COUNTER
        )
        self.snapshots_license_plate_analytics_folder: str = (
            self._storage.get_snapshots_path(self, SnapshotDomain.LICENSE_PLATE)
        )
        for _analytics_snap_folder in (
            self.snapshots_trespass_folder,
            self.snapshots_people_counter_folder,
            self.snapshots_license_plate_analytics_folder,
        ):
            create_directory(_analytics_snap_folder)
        self.timelapse_folder: str | None = self._storage.get_timelapse_path(self)
        self.temp_timelapse_folder: str | None = (
            os.path.join(TEMP_DIR, "timelapse", self.identifier)
            if self.timelapse_folder
            else None
        )

        self.fragmenter: Fragmenter = Fragmenter(vis, self)
        if self.config[CONFIG_PASSWORD]:
            self._sensitive_string_tracker.add_sensitive_string(
                self.config[CONFIG_PASSWORD]
            )
            self._sensitive_string_tracker.add_sensitive_string(
                escape_string(self._config[CONFIG_PASSWORD])
            )

        cached_snapshot = self.get_cached_snapshot_path()
        if self.still_image_configured or (
            cached_snapshot and os.path.isfile(cached_snapshot)
        ):
            self._logger.debug(
                "Still image is configured or cached, setting availability."
            )
            self.still_image_available = True

        self._ptz_support: str | None = None

    def __post_init__(self, *args: Any, **kwargs: Any) -> None:
        """Post init hook."""
        self._vis.register_domain(DOMAIN, self._identifier, self)

    def as_dict(self) -> dict[str, Any]:
        """Return camera information as dict."""
        return {
            "identifier": self.identifier,
            "name": self.name,
            "width": self.resolution[0],
            "height": self.resolution[1],
            "access_token": self.access_token,
            "mainstream": {
                "width": self.mainstream_resolution[0],
                "height": self.mainstream_resolution[1],
            },
            "still_image": {
                "refresh_interval": self.still_image[CONFIG_REFRESH_INTERVAL],
                "available": self.still_image_available,
                "width": self.still_image_width,
                "height": self.still_image_height,
            },
            "is_on": self.is_on,
            "connected": self.connected,
            "connected_since": self.connected_since,
            "view_first_idle": self.view_first_idle,
            "live_stream_available": self.live_stream_available,
            "live_substream_available": self.live_substream_available,
            "is_recording": self.is_recording,
            "is_manual_recording": self.is_manual_recording,
            "ptz_support": self.ptz_support,
            "notifications_configured": notifications_configured(
                self._vis, self.identifier
            ),
            "notifications_paused": self.notifications_paused,
            "notifications_paused_until": (
                self.notifications_paused_until.isoformat()
                if self.notifications_paused_until
                else None
            ),
            "timelapse": self.timelapse_folder is not None,
        }

    @property
    def notifications_paused(self) -> bool:
        """Return if notifications for this camera are paused."""
        if not self._notifications_paused:
            return False
        # The resume job can lag behind, so the deadline is checked directly
        return (
            self._notifications_paused_until is None
            or self._notifications_paused_until > utcnow()
        )

    @property
    def notifications_paused_until(self) -> datetime | None:
        """Return when paused notifications resume, None if not timed."""
        return self._notifications_paused_until if self.notifications_paused else None

    def pause_notifications(self, until: datetime | None = None) -> None:
        """Pause notifications until a point in time, or until resumed if None."""
        self._cancel_notifications_resume_job()
        self._notifications_paused = True
        self._notifications_paused_until = until
        if until is not None:
            self._notifications_resume_job = self._vis.background_scheduler.add_job(
                self.resume_notifications,
                "date",
                run_date=until,
            )
        self._logger.debug(
            "Notifications paused until %s",
            self._notifications_paused_until or "resumed",
        )
        self._notifications_paused_entity.set_state()

    def resume_notifications(self) -> None:
        """Resume paused notifications."""
        self._cancel_notifications_resume_job()
        self._notifications_paused = False
        self._notifications_paused_until = None
        self._logger.debug("Notifications resumed")
        self._notifications_paused_entity.set_state()

    def _cancel_notifications_resume_job(self) -> None:
        if self._notifications_resume_job is None:
            return
        try:
            self._notifications_resume_job.remove()
        except JobLookupError:
            # Already ran
            pass
        self._notifications_resume_job = None

    def generate_token(self) -> str:
        """Generate a new access token."""
        return secrets.token_hex(64)

    def update_token(self) -> None:
        """Update access token."""
        old_access_token = None
        if len(self.access_tokens) == MAX_ACCESS_TOKENS:
            old_access_token = self.access_tokens[0]

        new_access_token = self.generate_token()
        self._sensitive_string_tracker.add_sensitive_string(new_access_token)

        self.access_tokens.append(new_access_token)

        if old_access_token:
            self._sensitive_string_tracker.remove_sensitive_string(
                old_access_token,
            )
        self._access_token_entity.set_state()

    def calculate_output_fps(self, scanners: list[FrameIntervalCalculator]) -> None:
        """Calculate the camera output fps based on registered frame scanners.

        When no scanners require frames (e.g. only an external, event-driven
        motion detector is configured) the output fps is set to
        ``DEFAULT_OUTPUT_FPS`` so we don't decode frames that nothing consumes.
        """
        if not scanners:
            self.output_fps = DEFAULT_OUTPUT_FPS
            return
        highest_fps = max(scanner.scan_fps for scanner in scanners)
        self.output_fps = highest_fps

    @property
    def lifecycle_state(self) -> str | None:
        """Return the camera's current lifecycle state name, if tracked."""
        manager = getattr(self._vis, "camera_lifecycle", None)
        if manager is None:
            return None
        controller = manager.get(self.identifier)
        return controller.state.name if controller is not None else None

    def start_camera(self) -> None:
        """Start camera streaming."""
        if getattr(self, "_recording_writers_paused", False):
            self._logger.debug(
                "Ignoring start_camera for %s while recording writers are paused",
                self.identifier,
            )
            return
        if self.unloading:
            self._logger.debug("Ignoring start_camera, the camera is unloaded")
            return
        self._view_first_idle = False
        self.stopped.clear()
        self.fragmenter.start()
        self._start_camera()
        _reflect_lifecycle_state(self, "RUNNING")
        self._vis.dispatch_event(
            EVENT_CAMERA_STARTED.format(camera_identifier=self.identifier),
            EventEmptyData(),
        )

    @abstractmethod
    def _start_camera(self) -> None:
        """Start camera streaming."""

    def stop_camera(self) -> None:
        """Stop active recordings first, then camera streaming and fragmenter."""
        self._view_first_idle = False
        if self.is_recording:
            self.stop_recorder()
        self._stop_camera()
        self.connected = False
        cached_snapshot = self.get_cached_snapshot_path()
        self.still_image_available = self.still_image_configured or bool(
            cached_snapshot and os.path.isfile(cached_snapshot)
        )
        self.stopped.set()
        self.fragmenter.stop()
        _reflect_lifecycle_state(self, "STOPPED")
        self._vis.dispatch_event(
            EVENT_CAMERA_STOPPED.format(camera_identifier=self.identifier),
            EventEmptyData(),
        )
        self.current_frame = None

    def enter_view_first_idle(self) -> None:
        """Enter View-First Smart Idle without starting FFmpeg or fragmenter."""
        self._view_first_idle = True
        self.stopped.clear()
        self.connected = True
        cached_snapshot = self.get_cached_snapshot_path()
        if self.still_image_configured or (
            cached_snapshot and os.path.isfile(cached_snapshot)
        ):
            self.still_image_available = True
        _reflect_lifecycle_state(self, "IDLE")
        self._vis.dispatch_event(
            EVENT_CAMERA_STARTED.format(camera_identifier=self.identifier),
            EventEmptyData(),
        )

    def wake_from_view_first_idle(self) -> None:
        """Wake camera from View-First Smart Idle and start FFmpeg."""
        self._view_first_idle = False
        self.start_camera()

    @abstractmethod
    def _stop_camera(self) -> None:
        """Stop camera streaming."""

    @abstractmethod
    def start_recorder(
        self,
        shared_frame: SharedFrame,
        objects_in_fov: list[DetectedObject] | None,
        trigger_type: TriggerTypes,
    ) -> None:
        """Start camera recorder."""

    @abstractmethod
    def stop_recorder(self) -> None:
        """Stop camera recorder."""

    def pause_recording_writers(self) -> bool:
        """Temporarily stop continuous segment writers for a safe purge.

        Returns True when writers were paused and must later be resumed.
        Default implementation is a no-op for camera backends without writers.
        """
        return False

    def resume_recording_writers(self) -> None:
        """Resume continuous segment writers after a purge."""

    @property
    def name(self) -> str:
        """Return camera name."""
        return self._config[CONFIG_NAME] or self.identifier

    @property
    def identifier(self) -> str:
        """Return camera identifier."""
        return self._identifier

    @property
    def mjpeg_streams(self) -> dict[str, Any]:
        """Return mjpeg streams."""
        return self._config[CONFIG_MJPEG_STREAMS]

    @property
    def access_token(self) -> str:
        """Return access token."""
        return self.access_tokens[-1]

    @property
    @abstractmethod
    def output_fps(self) -> int:
        """Return stream output fps."""

    @output_fps.setter
    def output_fps(self, fps: int) -> None:
        """Set stream output fps."""

    @property
    def source_fps(self) -> float:
        """Highest fps the camera can deliver to scanners.

        Scanner fps is capped at this, not at ``output_fps``: output_fps is
        derived from the scanners, so after a hot reload it still holds the
        previous setting and would pin a raised scanner fps to the old value.
        """
        return self.output_fps

    @property
    @abstractmethod
    def resolution(self) -> tuple[int, int]:
        """Return stream resolution."""

    @property
    @abstractmethod
    def mainstream_resolution(self) -> tuple[int, int]:
        """Return mainstream resolution.

        Only applicable for components that support substreams.
        """

    @property
    def extension(self) -> str:
        """Return recording file extension."""
        return VIDEO_CONTAINER

    @property
    @abstractmethod
    def recorder(self) -> AbstractRecorder:
        """Return recorder."""

    @property
    @abstractmethod
    def is_recording(self) -> bool:
        """Return recording status."""

    @property
    def is_manual_recording(self) -> bool:
        """Return if the active recording is a manual recording."""
        return (
            self.is_recording
            and self.recorder.active_recording is not None
            and self.recorder.active_recording.trigger_type == TriggerTypes.MANUAL
        )

    @property
    def is_on(self) -> bool:
        """Return if camera is on.

        Not the same as self.connected below.
        A camera can be on (or armed) while still being disconnected, eg during
        network outages.
        """
        return not self.stopped.is_set()

    @property
    def connected(self) -> bool:
        """Return if connected to camera."""
        return self._connected

    @property
    def connected_since(self) -> float | None:
        """Return UTC epoch timestamp when camera connected, or None."""
        return self._connected_since

    @connected.setter
    def connected(self, connected: bool) -> None:
        if connected == self._connected:
            return

        self._connected = connected
        self._connected_since = utcnow().timestamp() if connected else None
        self._vis.dispatch_event(
            EVENT_CAMERA_STATUS.format(camera_identifier=self.identifier),
            EventCameraStatusData(
                status=EVENT_CAMERA_STATUS_CONNECTED
                if connected
                else EVENT_CAMERA_STATUS_DISCONNECTED
            ),
        )

    @property
    def receives_pictures(self) -> bool | None:
        """Return if detection gets pictures, None if it does not need any.

        A camera can record its main stream while its sub stream for detection fails.
        """
        return None

    @property
    def saves_video_unchanged(self) -> bool:
        """Return if recordings hold exactly the frames the camera sends.

        Converted recordings do not, lost frames are filled up with copies there.
        """
        return False

    @property
    def records_camera_times(self) -> bool:
        """Return if the spacing of recorded frames comes from the camera."""
        return False

    @property
    def recording_epoch(self) -> int | None:
        """Return what the times inside recorded files count from, None if unknown."""
        return None

    def give_up_camera_times(self) -> None:
        """Record with arrival times, because those of the camera are useless."""

    @property
    def can_record_sub_stream(self) -> bool:
        """Return if the sub stream can be recorded in place of the main stream."""
        return False

    @property
    def records_sub_stream(self) -> bool:
        """Return if the sub stream is recorded in place of the main stream."""
        return False

    def record_sub_stream(self, enabled: bool) -> None:
        """Record the sub stream in place of the main stream, or the main one again.

        Only called when ``can_record_sub_stream`` is true.
        """
        raise NotImplementedError

    @property
    def view_first_idle(self) -> bool:
        """Return whether camera is in View-First Smart Idle."""
        return self._view_first_idle

    @property
    def still_image(self) -> dict[str, Any]:
        """Return still image config."""
        return self._config[CONFIG_STILL_IMAGE]

    @property
    def still_image_configured(self) -> bool:
        """Return if still image is configured."""
        return bool(self._config[CONFIG_STILL_IMAGE][CONFIG_URL])

    @property
    def still_image_width(self) -> int:
        """Return still image width."""
        if self.still_image[CONFIG_STILL_IMAGE_WIDTH]:
            return self.still_image[CONFIG_STILL_IMAGE_WIDTH]
        if self._still_image_width:
            return self._still_image_width
        return self.resolution[0]

    @property
    def still_image_height(self) -> int:
        """Return still image height."""
        if self.still_image[CONFIG_STILL_IMAGE_HEIGHT]:
            return self.still_image[CONFIG_STILL_IMAGE_HEIGHT]
        if self._still_image_height:
            return self._still_image_height
        return self.resolution[1]

    def get_cached_snapshot_path(self) -> str | None:
        """Return path to cached latest snapshot JPEG on disk.

        Prefer clean camera caches only. Never use
        ``snapshots_object_detector`` — that folder stores YOLO-annotated
        ``Person XX%`` stills and must not back the tripwire draw UI / Home
        idle cards.
        """
        for attr in (
            "snapshots_folder",
            "temp_segments_folder",
            "segments_folder",
        ):
            folder = getattr(self, attr, None)
            if isinstance(folder, (str, os.PathLike)):
                folder_str = os.fspath(folder)
                if folder_str:
                    return os.path.join(folder_str, LATEST_SNAPSHOT_FILENAME)
        return None

    def cache_latest_snapshot(
        self, jpeg_bytes: bytes, taken_at: float | None = None
    ) -> str | None:
        """Atomically persist latest snapshot JPEG bytes to disk.

        The time of the file says when the picture was taken.
        """
        if not jpeg_bytes:
            return None
        cache_path = self.get_cached_snapshot_path()
        if not cache_path:
            return None

        os.makedirs(os.path.dirname(cache_path), exist_ok=True)
        tmp_path = f"{cache_path}.tmp.{os.getpid()}.{threading.get_ident()}"
        try:
            with open(tmp_path, "wb") as snapshot_file:
                snapshot_file.write(jpeg_bytes)
            if taken_at is not None:
                set_file_time(tmp_path, taken_at)
            os.replace(tmp_path, cache_path)
        except Exception:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
            raise

        try:
            arr = np.frombuffer(jpeg_bytes, dtype=np.uint8)
            decoded = cv2.imdecode(arr, cv2.IMREAD_UNCHANGED)
            min_image_ndim = 2
            if decoded is not None and decoded.ndim >= min_image_ndim:
                height, width = decoded.shape[:2]
                if width > 0 and height > 0:
                    self._still_image_width = int(width)
                    self._still_image_height = int(height)
        except Exception:  # noqa: BLE001
            pass

        self.still_image_available = True
        return cache_path

    def cached_snapshot_time(self) -> float | None:
        """Return when the cached picture was taken, None if there is none."""
        path = self.get_cached_snapshot_path()
        try:
            return os.path.getmtime(path) if path else None
        except OSError:
            return None

    def cache_recorded_picture(self) -> bool:
        """Cache a picture of the newest recording, unless a newer one is there.

        For cameras that only record: their video is not decoded otherwise.
        """
        path = self._newest_mainstream_segment_path()
        if path is None:
            return False
        try:
            taken_at = os.path.getmtime(path)
        except OSError:
            return False
        cached_at = self.cached_snapshot_time()
        if cached_at is not None and cached_at >= taken_at:
            return False
        frame = self._ffmpeg_still_from_source(path, from_file=True)
        if frame is None:
            return False
        height, width = frame.shape[:2]
        if width > RECORDED_PICTURE_WIDTH:
            size = RECORDED_PICTURE_WIDTH, height * RECORDED_PICTURE_WIDTH // width
            frame = cv2.resize(frame, size, interpolation=cv2.INTER_AREA)
        encoded, jpg = cv2.imencode(".jpg", frame)
        if not encoded:
            return False
        self.cache_latest_snapshot(jpg.tobytes(), taken_at)
        return True

    @property
    def still_image_available(self) -> bool:
        """Return if still image is available."""
        return self._still_image_available

    @still_image_available.setter
    def still_image_available(self, available: bool) -> None:
        """Set still image availability."""
        if available == self._still_image_available:
            return

        self._still_image_available = available
        self._vis.dispatch_event(
            EVENT_CAMERA_STILL_IMAGE_AVAILABLE.format(
                camera_identifier=self.identifier
            ),
            EventCameraStillImageAvailable(available=available),
        )

    @property
    def live_stream_available(self) -> bool:
        """Return if live stream is available."""
        go2rtc = self._vis.data.get(GO2RTC_COMPONENT, None)
        return bool(go2rtc and self.identifier in go2rtc.configured_cameras())

    @property
    def live_substream_available(self) -> bool:
        """Return if a dedicated go2rtc substream is available for Live View."""
        go2rtc = self._vis.data.get(GO2RTC_COMPONENT, None)
        if not go2rtc:
            return False
        sub_id = make_substream_id(self.identifier)
        go2rtc_cfg = getattr(go2rtc, "_config", None)
        if isinstance(go2rtc_cfg, dict):
            comp_cfg = go2rtc_cfg.get(GO2RTC_COMPONENT)
            if isinstance(comp_cfg, dict):
                streams = comp_cfg.get("streams")
                if isinstance(streams, dict) and sub_id in streams:
                    return True
        return sub_id in go2rtc.configured_cameras()

    @property
    def config(self) -> dict[str, Any]:
        """Return camera config."""
        return self._config

    @property
    def ptz_support(self) -> str | None:
        """Return PTZ support type."""
        return self._ptz_support

    @ptz_support.setter
    def ptz_support(self, value: str | None) -> None:
        """Set PTZ support."""
        self._ptz_support = value

    @staticmethod
    def _clear_snapshot_cache(clear_cache: Callable[[], None]) -> None:
        """Clear snapshot cache."""
        clear_cache()

    @lru_cache(maxsize=2)  # noqa: B019
    def get_snapshot(
        self,
        current_frame: SharedFrame,
        width: int | None = None,
        height: int | None = None,
    ) -> tuple[Literal[True], bytes] | tuple[Literal[False], None]:
        """Return current frame as jpg bytes.

        current_frame is passed in instead of taken from self.current_frame to allow
        the use of lru_cache
        """
        if self._clear_cache_timer:
            self._clear_cache_timer.cancel()

        decoded_frame = self.shared_frames.get_decoded_frame_rgb(current_frame)
        if width and height:
            decoded_frame = cv2.resize(
                decoded_frame, (width, height), interpolation=cv2.INTER_AREA
            )
        elif width or height:
            decoded_frame = imutils.resize(decoded_frame, width, height)

        ret, jpg = cv2.imencode(
            ".jpg", decoded_frame, [int(cv2.IMWRITE_JPEG_QUALITY), 100]
        )

        # Start a timer to clear the cache after some time.
        # This is done to avoid storing a frame in memory after its no longer valid
        self._clear_cache_timer = Timer(
            self.output_fps * 2,
            self._clear_snapshot_cache,
            (self.get_snapshot.cache_clear,),
        )
        self._clear_cache_timer.start()

        if ret:
            return ret, jpg.tobytes()
        return ret, None

    def _get_folder(self, domain: SnapshotDomain) -> str:
        if domain is SnapshotDomain.OBJECT_DETECTOR:
            return self.snapshots_object_folder
        if domain is SnapshotDomain.FACE_RECOGNITION:
            return self.snapshots_face_folder
        if domain is SnapshotDomain.IMAGE_CLASSIFICATION:
            return self.snapshots_image_classification_folder
        if domain is SnapshotDomain.LICENSE_PLATE_RECOGNITION:
            return self.snapshots_license_plate_folder
        if domain is SnapshotDomain.MOTION_DETECTOR:
            return self.snapshots_motion_folder
        if domain is SnapshotDomain.TRESPASS:
            return self.snapshots_trespass_folder
        if domain is SnapshotDomain.PEOPLE_COUNTER:
            return self.snapshots_people_counter_folder
        if domain is SnapshotDomain.LICENSE_PLATE:
            return self.snapshots_license_plate_analytics_folder
        assert_never(domain)

    def get_session(self) -> Session:
        """Return a new session of the database."""
        return self._storage.get_session()

    def build_snapshot_frame(
        self,
        shared_frame: SharedFrame,
        zoom_coordinates: tuple[float, float, float, float] | None = None,
        detected_object: DetectedObject | None = None,
        bbox: tuple[float, float, float, float] | None = None,
        text: str | None = None,
    ) -> np.ndarray:
        """Build an annotated snapshot frame without writing it to disk."""
        return self._annotate_snapshot(
            self.shared_frames.get_decoded_frame_rgb(shared_frame),
            zoom_coordinates=zoom_coordinates,
            detected_object=detected_object,
            bbox=bbox,
            text=text,
        )

    @staticmethod
    def _annotate_snapshot(
        frame: np.ndarray,
        *,
        zoom_coordinates: tuple[float, float, float, float] | None = None,
        detected_object: DetectedObject | None = None,
        bbox: tuple[float, float, float, float] | None = None,
        text: str | None = None,
    ) -> np.ndarray:
        """Draw on a frame of any size, and cut out what matters."""
        resolution = frame.shape[1], frame.shape[0]
        if detected_object:
            # User-facing snapshot — omit the internal "Filter: <name>" line.
            draw_objects(
                frame, [detected_object], resolution=resolution, show_filter=False
            )
        if bbox:
            annotate_frame(
                frame, calculate_absolute_coords(bbox, resolution), text or None
            )
        if zoom_coordinates:
            return zoom_boundingbox(
                frame,
                calculate_absolute_coords(zoom_coordinates, resolution),
                crop_correction_factor=1.2,
            )
        return frame

    def improve_snapshot(
        self,
        path: str,
        shared_frame: SharedFrame,
        *,
        zoom_coordinates: tuple[float, float, float, float] | None = None,
        detected_object: DetectedObject | None = None,
        bbox: tuple[float, float, float, float] | None = None,
        text: str | None = None,
    ) -> None:
        """Replace a saved snapshot with the same one in HD, once it is recorded.

        Everything that saves the frame of a detection calls this, see hd_picture.py.
        """
        save_in_hd_later(
            self,
            shared_frame,
            lambda frame: replace_picture(
                path,
                self._annotate_snapshot(
                    frame,
                    zoom_coordinates=zoom_coordinates,
                    detected_object=detected_object,
                    bbox=bbox,
                    text=text,
                ),
                self._logger,
            ),
            bbox=zoom_coordinates or bbox,
        )

    @staticmethod
    def _decode_jpeg_bytes(data: bytes) -> np.ndarray | None:
        """Decode JPEG bytes into a BGR frame for cv2.imwrite."""
        if not data:
            return None
        frame = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
        if frame is None or getattr(frame, "size", 0) == 0:
            return None
        return frame

    def _newest_mainstream_segment_path(self) -> str | None:
        """Return newest standalone mainstream MP4 used for HD still extraction.

        While the sub stream is recorded instead, the newest piece is one of those: a
        still must show the present, even if it is smaller.
        """
        folders: list[str] = []
        temp_folder = getattr(self, "temp_segments_folder", None)
        segments_folder = getattr(self, "segments_folder", None)
        if isinstance(temp_folder, str) and temp_folder:
            folders.append(temp_folder)
        if isinstance(segments_folder, str) and segments_folder:
            folders.append(os.path.join(segments_folder, CHUNKS_DIR_NAME))
            folders.append(segments_folder)

        newest_path: str | None = None
        newest_mtime = -1.0
        for folder in folders:
            if not os.path.isdir(folder):
                continue
            try:
                names = list_names(folder)
            except OSError:
                continue
            for name in names:
                lower = name.lower()
                if not lower.endswith(".mp4") or is_init_file(lower):
                    continue
                path = os.path.join(folder, name)
                try:
                    mtime = os.path.getmtime(path)
                except OSError:
                    continue
                if mtime > newest_mtime:
                    newest_mtime = mtime
                    newest_path = path
        return newest_path

    def _ffmpeg_still_from_source(
        self, source: str, *, from_file: bool
    ) -> np.ndarray | None:
        """Grab one JPEG frame from a video file or RTSP URL via FFmpeg."""
        ffmpeg_bin = find_ffmpeg_binary() or "ffmpeg"
        cmd = [
            ffmpeg_bin,
            "-hide_banner",
            "-loglevel",
            "error",
        ]
        if from_file:
            # Recorded pieces do not start at 0. Without the first option FFmpeg adds
            # their start to their end, and finds nothing there.
            cmd.extend(["-seek_timestamp", "1", "-sseof", "-1"])
        else:
            cmd.extend(["-rtsp_transport", "tcp"])
            cmd.extend(["-probesize", "32", "-analyzeduration", "0"])
        cmd.extend(
            [
                "-i",
                source,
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
        )
        try:
            completed = subprocess.run(  # noqa: S603
                cmd,
                check=False,
                capture_output=True,
                timeout=8,
            )
        except (OSError, subprocess.TimeoutExpired) as err:
            self._logger.debug(
                "HD still FFmpeg failed for %s: %s", source, err
            )
            return None
        if completed.returncode != 0 or not completed.stdout:
            return None
        return self._decode_jpeg_bytes(completed.stdout)

    def _still_from_go2rtc_jpeg(self) -> np.ndarray | None:
        """Try go2rtc /api/frame.jpeg from the mainstream stream (needs MJPEG)."""
        url = f"{GO2RTC_API_URL}/api/frame.jpeg"
        try:
            response = requests.get(
                url,
                params={"src": self.identifier},
                timeout=2,
            )
            if response.status_code != HTTPStatus.OK or not response.content:
                return None
            return self._decode_jpeg_bytes(response.content)
        except requests.RequestException as err:
            self._logger.debug(
                "go2rtc frame.jpeg unavailable for %s: %s", self.identifier, err
            )
            return None

    def _still_from_go2rtc_restream(self) -> np.ndarray | None:
        """Grab one HD frame from the local go2rtc mainstream RTSP restream."""
        vis_data = getattr(getattr(self, "_vis", None), "data", None)
        if not isinstance(vis_data, dict):
            return None
        go2rtc = vis_data.get(GO2RTC_COMPONENT)
        getter = getattr(go2rtc, "get_restream_rtsp_url", None)
        if not callable(getter):
            return None
        restream_url = getter(self.identifier)
        if not isinstance(restream_url, str) or not restream_url:
            return None
        return self._ffmpeg_still_from_source(restream_url, from_file=False)

    def grab_mainstream_still(self) -> np.ndarray | None:
        """Return one HD mainstream still (BGR), or None if unavailable.

        Motion analysis uses the SD substream / scaled frame. Snapshots should
        use mainstream HD instead. Prefer an already-written segment, then
        go2rtc JPEG, then a one-frame grab from the local go2rtc restream.
        """
        segment_path = self._newest_mainstream_segment_path()
        if segment_path:
            frame = self._ffmpeg_still_from_source(segment_path, from_file=True)
            if frame is not None:
                return frame

        frame = self._still_from_go2rtc_jpeg()
        if frame is not None:
            return frame

        return self._still_from_go2rtc_restream()

    def write_snapshot(
        self,
        frame: np.ndarray,
        domain: SnapshotDomain,
        subfolder: str | None = None,
        filename: str | None = None,
    ) -> str:
        """Write a prepared snapshot frame to disk."""
        folder = self._get_folder(domain)

        if subfolder:
            folder = os.path.join(folder, subfolder)

        if filename is None:
            filename = f"{utcnow().strftime('%Y-%m-%d-%H-%M-%S-')}{uuid4()!s}.jpg"

        path = os.path.join(folder, filename)
        self._logger.debug(f"Saving snapshot to {path}")
        create_directory(folder)
        cv2.imwrite(path, frame, [int(cv2.IMWRITE_JPEG_QUALITY), 100])
        return path

    def save_snapshot(
        self,
        shared_frame: SharedFrame,
        domain: SnapshotDomain,
        zoom_coordinates: tuple[float, float, float, float] | None = None,
        detected_object: DetectedObject | None = None,
        bbox: tuple[float, float, float, float] | None = None,
        text: str | None = None,
        subfolder: str | None = None,
        filename: str | None = None,
    ) -> str:
        """Save snapshot to disk."""
        snapshot_frame = self.build_snapshot_frame(
            shared_frame,
            zoom_coordinates=zoom_coordinates,
            detected_object=detected_object,
            bbox=bbox,
            text=text,
        )
        path = self.write_snapshot(
            snapshot_frame, domain, subfolder=subfolder, filename=filename
        )
        self.improve_snapshot(
            path,
            shared_frame,
            zoom_coordinates=zoom_coordinates,
            detected_object=detected_object,
            bbox=bbox,
            text=text,
        )
        return path

    def unload(self) -> None:
        """Unload camera."""
        self.unloading = True
        if self._clear_cache_timer:
            self._clear_cache_timer.cancel()

        try:
            self._update_token_job.remove()
        except Exception:  # pylint: disable=broad-except
            self._logger.exception("Failed to remove update token job.")
        self._cancel_notifications_resume_job()
        self.stop_camera()
        self.fragmenter.unload()
        self._sensitive_string_tracker.clear_sensitive_strings()

        self.get_snapshot.cache_clear()
        look_at_everything_again()


class FailedCamera:
    """Failed camera.

    This class is instantiated when a camera fails to initialize.
    It allows us to expose the camera to the frontend, so that the user can
    see that the camera has failed.
    It also gives access to the cameras recordings.
    """

    def __init__(self, vis: TNS, entry: DomainEntry) -> None:
        """Initialize failed camera."""
        # Local import to avoid circular import
        # pylint: disable=import-outside-toplevel
        from tns.components.storage.tier_handler import (  # noqa: PLC0415
            add_file_handler,
        )

        self._vis = vis
        self._entry = entry
        self._config: dict[str, Any] = entry.config[entry.identifier]

        self._storage = vis.data[STORAGE_COMPONENT]
        self._webserver = vis.data[WEBSERVER_COMPONENT]
        self._recorder = FailedCameraRecorder(vis, self._config, self)

        # Try to guess the path to the camera recordings
        with self._storage.get_session() as session:
            recorder_dir_stmt = (
                select(Files)
                .distinct(Files.directory)
                .where(Files.camera_identifier == self.identifier)
                .where(Files.category == TIER_CATEGORY_RECORDER)
                .where(Files.subcategory == TIER_SUBCATEGORY_SEGMENTS)
                .order_by(Files.directory, Files.created_at.desc())
            )
            for file in session.execute(recorder_dir_stmt).scalars():
                add_file_handler(
                    vis,
                    self._webserver,
                    file.directory,
                    rf"{file.directory}/(.*.m4s$)",
                    self,
                    TIER_CATEGORY_RECORDER,
                    TIER_SUBCATEGORY_SEGMENTS,
                )
                add_file_handler(
                    vis,
                    self._webserver,
                    file.directory,
                    rf"{file.directory}/(.*.mp4$)",
                    self,
                    TIER_CATEGORY_RECORDER,
                    TIER_SUBCATEGORY_SEGMENTS,
                )

        # Try to guess the path to the camera snapshots and thumbnails
        with self._storage.get_session() as session:
            jpg_dir_stmt = (
                select(Files)
                .distinct(Files.directory)
                .where(Files.camera_identifier == self.identifier)
                .where(
                    or_(
                        Files.category == TIER_CATEGORY_SNAPSHOTS,
                        Files.subcategory == TIER_SUBCATEGORY_THUMBNAILS,
                    )
                )
                .order_by(Files.directory, Files.created_at.desc())
            )
            for file in session.execute(jpg_dir_stmt).scalars():
                add_file_handler(
                    vis,
                    self._webserver,
                    file.directory,
                    rf"{file.directory}/(.*.jpg$)",
                    self,
                    file.category,
                    file.subcategory,
                )

    def as_dict(self) -> dict[str, Any]:
        """Return camera as dict."""
        return {
            "name": self.name,
            "identifier": self.identifier,
            "width": self.width,
            "height": self.height,
            "mainstream": {
                "width": self.width,
                "height": self.height,
            },
            "error": self.error,
            "retrying": self.retrying,
            "failed": True,
        }

    @property
    def config(self) -> dict[str, Any]:
        """Return camera config."""
        return self._config

    @property
    def name(self) -> str:
        """Return camera name."""
        return self._config.get(CONFIG_NAME, self._entry.identifier)

    @property
    def identifier(self) -> str:
        """Return camera identifier."""
        return self._entry.identifier

    @property
    def width(self) -> int:
        """Return width."""
        return 1920

    @property
    def height(self) -> int:
        """Return height."""
        return 1080

    @property
    def extension(self) -> str:
        """Return recording file extension."""
        return VIDEO_CONTAINER

    @property
    def error(self) -> str | None:
        """Return error."""
        return self._entry.error

    @property
    def retrying(self) -> bool:
        """Return retrying."""
        return self._entry.state == DomainState.RETRYING

    @property
    def recorder(self) -> FailedCameraRecorder:
        """Return recorder."""
        return self._recorder


def setup_failed(vis: TNS, entry: DomainEntry) -> FailedCamera:
    """Handle failed setup."""
    return FailedCamera(vis, entry)
