"""nvr domain.

This domain is NOT meant to be subclassed or implemented by other components.
The reason for using a domain instead of a component is to use the domain dependencies
built into domain setup.
"""

from __future__ import annotations

import datetime
import logging
import threading
import time
from dataclasses import dataclass
from enum import Enum
from queue import Empty, Queue
from typing import TYPE_CHECKING, Any, Literal

from tns.components.ffmpeg.camera import camera_requires_ffmpeg_pipeline
from tns.components.nvr.const import COMPONENT
from tns.components.nvr.sensor import OperationStateSensor
from tns.components.nvr.toggle import ManualRecordingToggle
from tns.components.storage.models import TriggerTypes
from tns.const import EVENT_STATE_CHANGED, TNS_SIGNAL_SHUTDOWN
from tns.domains.camera.const import (
    CONFIG_CONTINUOUS_RECORDING,
    CONFIG_RECORDER,
    CONFIG_SCHEDULE,
    CONFIG_SCHEDULE_EVENTS,
    DEFAULT_MAX_RECORDING_TIME,
    DOMAIN as CAMERA_DOMAIN,
)
from tns.domains.camera.schedule import resolve_timezone, schedule_active
from tns.domains.motion_detector import AbstractMotionDetectorScanner
from tns.domains.motion_detector.const import (
    EVENT_MOTION_DETECTED,
    EVENT_MOTION_DETECTOR_RESULT,
    EVENT_MOTION_DETECTOR_SCAN,
)
from tns.domains.nvr import AbstractNVR
from tns.domains.object_detector.const import (
    EVENT_OBJECT_DETECTOR_RESULT,
    EVENT_OBJECT_DETECTOR_SCAN,
)
from tns.events import EventData
from tns.exceptions import DomainNotRegisteredError
from tns.helpers import object_motion_overlap, utcnow
from tns.helpers.validators import UNDEFINED
from tns.tns_types import Domain
from tns.watchdog.thread_watchdog import RestartableThread

from .const import (
    DOMAIN,
    EVENT_OPERATION_STATE,
    EVENT_PROCESSED_FRAME_TOPIC,
    EVENT_SCAN_FRAMES,
    MOTION_DETECTOR,
    OBJECT_DETECTOR,
    SCANNER_RESULT_RETRIES,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from tns import TNS
    from tns.domains.camera import AbstractCamera, EventFrameBytesData
    from tns.domains.camera.recorder import ManualRecording, Recording
    from tns.domains.camera.shared_frames import SharedFrame
    from tns.domains.motion_detector import AbstractMotionDetector, Contours
    from tns.domains.object_detector import AbstractObjectDetector
    from tns.domains.object_detector.detected_object import DetectedObject
    from tns.domains.post_processor import AbstractPostProcessor
    from tns.events import Event
    from tns.helpers.filter import Filter

LOGGER = logging.getLogger(__name__)
CONTINUOUS_EVENT_IDLE_FLOOR_SECONDS = 20
CONTINUOUS_EVENT_REOPEN_WINDOW_SECONDS = 15
_MOTION_OBJECT_SCAN_LEASE = "nvr_motion_object_scan"
# Keep YOLO scanning after motion clears when tripwire analytics are active so a
# fast walk across the line still produces detections.
TRIPWIRE_OBJECT_SCAN_WARM_WINDOW_SEC = 5.0
_FRAME_READER_COOLDOWN_SECONDS = 15.0
_EMPTY_QUEUE_WAIT_SECONDS = 0.5


class _WakeableFrameQueue(Queue["Event[EventFrameBytesData]"]):
    """Bounded frame queue that wakes NVR._run immediately on put."""

    def __init__(self, maxsize: int, wake_event: threading.Event) -> None:
        super().__init__(maxsize=maxsize)
        self._wake_event = wake_event

    def put(
        self,
        item: Event[EventFrameBytesData],
        block: bool = True,
        timeout: float | None = None,
    ) -> None:
        super().put(item, block=block, timeout=timeout)
        self._wake_event.set()


def _ensure_utc(value: datetime.datetime) -> datetime.datetime:
    """Normalize a naive or aware datetime into UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=datetime.timezone.utc)
    return value.astimezone(datetime.timezone.utc)


def setup(vis: TNS, config: dict[str, Any], identifier: str) -> bool:
    """Set up the edgetpu object_detector domain."""
    object_detector: AbstractObjectDetector | Literal[False] = False
    if vis.domain_registry.is_configured(OBJECT_DETECTOR, identifier):
        try:
            object_detector = vis.get_registered_domain(OBJECT_DETECTOR, identifier)
        except DomainNotRegisteredError:
            object_detector = False

    motion_detector: AbstractMotionDetector | Literal[False] = False
    if vis.domain_registry.is_configured(MOTION_DETECTOR, identifier):
        try:
            motion_detector = vis.get_registered_domain(MOTION_DETECTOR, identifier)
        except DomainNotRegisteredError:
            motion_detector = False

    NVR(vis, config, identifier, object_detector, motion_detector)

    return True


@dataclass
class EventProcessedFrame(EventData):
    """Processed frame that is sent on EVENT_PROCESSED_FRAME_TOPIC."""

    shared_frame: SharedFrame
    objects_in_fov: list[DetectedObject] | None
    motion_contours: Contours | None


@dataclass
class EventOperationState(EventData):
    """Hold information of current state of operation."""

    camera_identifier: str
    operation_state: OperationState | None


@dataclass
class EventFrameToScan(EventData):
    """Event dispatched when a frame is marked for scanning."""

    shared_frame: SharedFrame
    camera_identifier: str
    scanner_name: str


@dataclass
class EventScanFrames(EventData):
    """Event dispatched on starting/stopping scan of frames."""

    camera_identifier: str
    scan: bool


class FrameIntervalCalculator:
    """Mark frames for scanning.

    This class is used to mark frames for scanning. The class will calculate the
    interval between frames that should be scanned. The interval is calculated based
    on the output FPS and the scan FPS.

    Note: This class should be refactored and moved into the Camera domain.
    """

    def __init__(
        self,
        vis: TNS,
        camera_identifier: str,
        name: str,
        logger: logging.Logger,
        output_fps: int,
        scan_fps: int,
        topic_scan: str,
        topic_result: str,
        domain_instance: AbstractObjectDetector | AbstractMotionDetectorScanner | None,
    ) -> None:
        self._vis = vis
        self._camera_identifier = camera_identifier
        self._name = name
        self._topic_scan = topic_scan
        self._domain_instance = domain_instance
        if scan_fps > output_fps:
            logger.warning(
                f"FPS for {name} is too high, highest possible FPS is {output_fps}"
            )
            scan_fps = output_fps
        self._scan: bool = False
        self._scan_fps: int = scan_fps
        self._scan_interval: int = 0
        self._scan_error: bool = False

        self._frame_number = 0
        self.result_queue: Queue = Queue(maxsize=1)

        self._listeners: list[Callable] = []
        self._listeners.append(self._vis.listen_event(topic_result, self.result_queue))

        self.calculate_scan_interval(output_fps)

    def _drain_stale_results(self) -> None:
        """Discard any unread late scan results before starting a fresh scan."""
        while not self.result_queue.empty():
            try:
                self.result_queue.get_nowait()
            except Empty:
                break

    def check_scan_interval(self, shared_frame: SharedFrame) -> bool:
        """Check if frame should be marked for scanning."""
        if self.scan:
            if self._frame_number % self._scan_interval == 0:
                self._frame_number = 1
                if self.scan_error:
                    self._drain_stale_results()
                self._vis.dispatch_event(
                    self._topic_scan,
                    EventFrameToScan(
                        shared_frame=shared_frame,
                        camera_identifier=self._camera_identifier,
                        scanner_name=self._name,
                    ),
                    store=False,
                )
                return True
            self._frame_number += 1
        else:
            self._frame_number = 0
        return False

    def calculate_scan_interval(self, output_fps: float) -> None:
        """Calculate the frame scan interval."""
        self._scan_interval = round(output_fps / self.scan_fps)

    @property
    def scan(self) -> bool:
        """Return if frames should be scanned."""
        return self._scan

    @scan.setter
    def scan(self, value: bool) -> None:
        self._scan = value
        self._vis.dispatch_event(
            EVENT_SCAN_FRAMES.format(
                camera_identifier=self._camera_identifier, scanner_name=self._name
            ),
            EventScanFrames(camera_identifier=self._camera_identifier, scan=value),
            store=False,
        )

    @property
    def scan_fps(self) -> int:
        """Return scan fps of scanner."""
        return self._scan_fps

    @property
    def scan_interval(self) -> int:
        """Return scan interval of scanner."""
        return self._scan_interval

    @property
    def scan_error(self) -> bool:
        """Return if the last scan failed."""
        return self._scan_error

    @scan_error.setter
    def scan_error(self, value: bool) -> None:
        self._scan_error = value

    @property
    def domain_instance(
        self,
    ) -> AbstractObjectDetector | AbstractMotionDetectorScanner | None:
        """Return domain instance of scanner."""
        return self._domain_instance

    def unload(self) -> None:
        """Unload frame interval calculator."""
        for unsubscribe in self._listeners:
            unsubscribe()


class OperationState(Enum):
    """Enum for NVR state of operation."""

    IDLE = "idle"
    SCANNING_FOR_MOTION = "scanning_for_motion"
    SCANNING_FOR_OBJECTS = "scanning_for_objects"
    RECORDING = "recording"
    ERROR_SCANNING_FRAME = "error_scanning_frame"


class NVR(AbstractNVR):
    """NVR class that orchestrates all handling of camera streams."""

    def __init__(
        self,
        vis: TNS,
        config: dict,
        camera_identifier: str,
        object_detector: AbstractObjectDetector | Literal[False],
        motion_detector: AbstractMotionDetector | Literal[False],
    ) -> None:
        super().__init__(vis, config, camera_identifier)
        self._camera: AbstractCamera = vis.get_registered_domain(
            CAMERA_DOMAIN, camera_identifier
        )

        self._logger = logging.getLogger(__name__ + "." + camera_identifier)
        self._logger.debug(f"Initializing NVR for camera {self._camera.name}")

        self._trigger_type: TriggerTypes | None = None
        self._start_recorder = False
        self._recording_purge_active = False
        self._stop_recorder_at: datetime.datetime | None = None
        self._seconds_left = 0
        self._manual_recording: ManualRecording | None = None
        self._start_manual_recording = False
        self._woke_for_manual_recording = False
        self._woke_for_event_recording = False
        self._kill_received = False
        self._operation_state: OperationState | None = None
        self._last_closed_recording: Recording | None = None
        self._last_closed_at: datetime.datetime | None = None
        self._tripwire_od_warm_until: float = 0.0
        self._analytics_snapshot_kinds: list[str] = []
        self._analytics_trigger_direction: str | None = None
        self._analytics_trigger_line: (
            tuple[tuple[float, float], tuple[float, float]] | None
        ) = None
        self._analytics_trigger_crosser_bbox: (
            tuple[float, float, float, float] | None
        ) = None
        self._analytics_trigger_events: list[Any] = []
        self._analytics_trigger_objects: list[DetectedObject] = []
        self._analytics_trigger_frame: SharedFrame | None = None
        self._analytics_extra_crossings: list[Any] = []

        self._frame_scanners: dict[str, FrameIntervalCalculator] = {}
        self._current_frame_scanners: dict[str, FrameIntervalCalculator] = {}
        self._frame_scanner_errors: list[str] = []

        self._motion_only_frames = 0
        self._motion_recorder_keepalive_reached = False
        self._motion_detector = motion_detector
        self._motion_is_scanner = isinstance(
            self._motion_detector, AbstractMotionDetectorScanner
        )
        if self._motion_detector and isinstance(
            self._motion_detector, AbstractMotionDetectorScanner
        ):
            self._frame_scanners[MOTION_DETECTOR] = FrameIntervalCalculator(
                vis,
                self._camera.identifier,
                MOTION_DETECTOR,
                self._logger,
                self._camera.output_fps,
                self._motion_detector.fps,
                EVENT_MOTION_DETECTOR_SCAN.format(
                    camera_identifier=self._camera.identifier
                ),
                EVENT_MOTION_DETECTOR_RESULT.format(
                    camera_identifier=self._camera.identifier
                ),
                self._motion_detector,
            )
        elif self._motion_detector:
            self._logger.info("Motion detector is event-driven")
        else:
            self._logger.info("Motion detector is disabled")

        self._object_detector = object_detector
        if self._object_detector:
            self._frame_scanners[OBJECT_DETECTOR] = FrameIntervalCalculator(
                vis,
                self._camera.identifier,
                OBJECT_DETECTOR,
                self._logger,
                self._camera.output_fps,
                self._object_detector.fps,
                EVENT_OBJECT_DETECTOR_SCAN.format(
                    camera_identifier=self._camera.identifier
                ),
                EVENT_OBJECT_DETECTOR_RESULT.format(
                    camera_identifier=self._camera.identifier
                ),
                self._object_detector,
            )
        else:
            self._logger.info("Object detector is disabled")

        match True:
            case _ if (
                self._motion_detector
                and self._object_detector
                and self._object_detector.scan_on_motion_only
            ):
                if self._motion_is_scanner:
                    self._frame_scanners[MOTION_DETECTOR].scan = True
                self._frame_scanners[OBJECT_DETECTOR].scan = False

            case _ if self._object_detector and self._motion_detector:
                self._frame_scanners[OBJECT_DETECTOR].scan = True
                if self._motion_is_scanner:
                    # Motion has to be scanned when it triggers recordings, or
                    # when a label needs motion to overlap the object, otherwise
                    # no motion contours would ever be produced for the overlap
                    # check.
                    self._frame_scanners[MOTION_DETECTOR].scan = (
                        self._motion_detector.trigger_event_recording
                        or self._any_filter_requires_motion_overlap()
                    )

            case _ if self._object_detector:
                self._frame_scanners[OBJECT_DETECTOR].scan = True

            case _ if self._motion_detector and self._motion_is_scanner:
                self._frame_scanners[MOTION_DETECTOR].scan = True

        # Check if any filter in self._object_detector.object_filters requires motion
        # and warn if motion detector is not configured
        if not self._motion_detector and self._object_detector:
            for filter_name, filter_obj in self._object_detector.object_filters.items():
                if filter_obj.require_motion:
                    self._logger.warning(
                        f"Object filter for '{filter_name}' requires motion detection, "
                        "but motion detector is not configured. Either remove "
                        "'require_motion' or configure a motion detector."
                    )
                    filter_obj.require_motion = False
                filter_obj.require_motion_overlap = False

        self._post_processors: dict[Domain, AbstractPostProcessor] = {}
        self.set_post_processors()

        self._wake_event = threading.Event()
        self._external_event_pending = threading.Event()
        self._frame_queue: Queue[Event[EventFrameBytesData]] = _WakeableFrameQueue(
            maxsize=100,
            wake_event=self._wake_event,
        )
        self._listeners: list[Callable] = []
        self._listeners.append(
            self._vis.listen_event(self._camera.frame_bytes_topic, self._frame_queue)
        )
        if self._motion_detector:
            self._listeners.append(
                self._vis.listen_event(
                    EVENT_MOTION_DETECTED.format(
                        camera_identifier=self._camera.identifier
                    ),
                    self._on_external_motion_event,
                )
            )
            self._listeners.append(
                self._vis.listen_event(
                    EVENT_STATE_CHANGED,
                    self._on_state_changed_event,
                )
            )
            if isinstance(
                getattr(self._motion_detector, "_motion_callbacks", None), list
            ) and callable(
                getattr(self._motion_detector, "register_state_listener", None)
            ):
                self._listeners.append(
                    self._motion_detector.register_state_listener(
                        self._on_direct_motion_state
                    )
                )
        self._first_frame_log = True
        self._operation_state_sensor: OperationStateSensor | None = None
        self._nvr_thread = RestartableThread(
            name=str(self),
            target=self.run,
            stop_target=self.stop,
            daemon=False,
            register=True,
        )
        self._nvr_thread.start()

        self.calculate_output_fps(list(self._frame_scanners.values()))

        self._operation_state_sensor = OperationStateSensor(vis, self)
        vis.add_entity(
            COMPONENT, self._operation_state_sensor, DOMAIN, self._camera.identifier
        )
        vis.add_entity(
            COMPONENT, ManualRecordingToggle(vis, self), DOMAIN, self._camera.identifier
        )
        self._listeners.append(
            vis.register_signal_handler(TNS_SIGNAL_SHUTDOWN, self.stop)
        )

        has_active_scanner = any(
            scanner.scan for scanner in self._frame_scanners.values()
        )
        has_active_lease = self._camera_has_active_frame_reader_lease()
        if (
            has_active_scanner
            or has_active_lease
            or camera_requires_ffmpeg_pipeline(
                vis, self._camera.identifier, self._camera.config
            )
        ):
            self._camera.start_camera()
        elif hasattr(self._camera, "enter_view_first_idle"):
            self._camera.enter_view_first_idle()
        else:
            self._camera.start_camera()
        self._logger.info(f"NVR for camera {self._camera.name} initialized")

    def __repr__(self) -> str:
        """Return string representation."""
        return f"NVR_{self._camera.identifier}"

    def set_post_processors(self) -> None:
        """Set post processors."""
        for domain in Domain.post_processors():
            try:
                post_processor = self._vis.get_registered_domain(
                    domain, self._camera.identifier
                )
            except DomainNotRegisteredError:
                continue
            self._post_processors[domain] = post_processor

    def calculate_output_fps(self, scanners: list[FrameIntervalCalculator]) -> None:
        """Calculate output fps based on fps of all scanners."""
        self._camera.calculate_output_fps(scanners)
        for scanner in scanners:
            scanner.calculate_scan_interval(self._camera.output_fps)

    @property
    def operation_state(self) -> OperationState | None:
        """Return state of operation."""
        return self._operation_state

    @operation_state.setter
    def operation_state(self, value: OperationState | None) -> None:
        """Set state of operation."""
        if value == self._operation_state:
            return

        self._operation_state = value
        self._vis.dispatch_event(
            EVENT_OPERATION_STATE.format(camera_identifier=self._camera.identifier),
            EventOperationState(
                camera_identifier=self._camera.identifier,
                operation_state=value,
            ),
        )

    def update_operation_state(self) -> None:
        """Update operation state."""
        operation_state = OperationState.IDLE
        if self._frame_scanner_errors:
            operation_state = OperationState.ERROR_SCANNING_FRAME
        elif self._camera.is_recording:
            operation_state = OperationState.RECORDING
        elif not self._camera.is_on:
            operation_state = OperationState.IDLE
        elif self._object_detector and self._frame_scanners[OBJECT_DETECTOR].scan:
            operation_state = OperationState.SCANNING_FOR_OBJECTS
        elif self._motion_detector and (
            self._motion_is_scanner and self._frame_scanners[MOTION_DETECTOR].scan
        ):
            operation_state = OperationState.SCANNING_FOR_MOTION

        previous_state = self._operation_state
        self.operation_state = operation_state
        if (
            previous_state == operation_state
            and isinstance(self._operation_state_sensor, OperationStateSensor)
        ):
            self._operation_state_sensor.flush_if_due()

    def check_intervals(self, shared_frame: SharedFrame) -> None:
        """Check all registered frame intervals."""
        self._current_frame_scanners = {}

        for scanner, frame_scanner in self._frame_scanners.items():
            if frame_scanner.check_scan_interval(shared_frame):
                self._current_frame_scanners[scanner] = frame_scanner

    def scanner_results(self) -> None:
        """Wait for scanner to return results."""
        self._frame_scanner_errors = []
        for name, frame_scanner in self._current_frame_scanners.items():
            frame_scanner.scan_error = False
            wait_started = time.monotonic()
            retry_count = 0
            while retry_count < SCANNER_RESULT_RETRIES and not self._kill_received:
                try:
                    # Wait for scanner to return.
                    # We dont care about the result since its referenced directly
                    # from the scanner instead of storing it locally
                    frame_scanner.result_queue.get(timeout=1)
                    break
                except Empty:  # Make sure we dont wait forever
                    retry_count += 1
                    if retry_count == SCANNER_RESULT_RETRIES:
                        wait_elapsed = time.monotonic() - wait_started
                        diag = ""
                        domain = frame_scanner.domain_instance
                        diag_fn = (
                            getattr(domain, "scan_diagnostics", None)
                            if domain
                            else None
                        )
                        if callable(diag_fn):
                            diag = f" ({diag_fn()})"
                        try:
                            frame_q = self._frame_queue.qsize()
                        except Exception:  # noqa: BLE001
                            frame_q = -1
                        self._logger.error(
                            f"Failed to retrieve result for {name} after "
                            f"{wait_elapsed:.2f}s (frame_q={frame_q}){diag}"
                        )
                        frame_scanner.scan_error = True
                        self._frame_scanner_errors.append(name)
                        if domain and hasattr(domain, "result_failed_callback"):
                            domain.result_failed_callback()

    def _event_recording_scheduled(self) -> bool:
        """Return if event recording is currently allowed by the schedule."""
        schedule = self._camera.config[CONFIG_RECORDER][CONFIG_SCHEDULE]
        if not schedule or schedule == UNDEFINED:
            return True
        return schedule_active(
            schedule[CONFIG_SCHEDULE_EVENTS], resolve_timezone(schedule)
        )

    def _camera_has_active_frame_reader_lease(self) -> bool:
        """Return True if the camera currently holds any frame_reader lease."""
        leases = getattr(self._camera, "_frame_reader_leases", None)
        return isinstance(leases, set) and len(leases) > 0

    def _wake_external_event(self) -> None:
        """Wake NVR._run immediately for external motion or manual recording."""
        self._external_event_pending.set()
        self._wake_event.set()

    def _on_external_motion_event(self, _event: Event[Any]) -> None:
        """Handle EVENT_MOTION_DETECTED for this camera."""
        self._wake_external_event()

    def _on_direct_motion_state(self, _detected: bool) -> None:
        """Handle direct motion detector state listener callback."""
        self._wake_external_event()

    def _on_state_changed_event(self, event: Event[Any]) -> None:
        """Handle EVENT_STATE_CHANGED when it concerns this camera's motion sensor."""
        entity_id = getattr(getattr(event, "data", None), "entity_id", None)
        if not isinstance(entity_id, str):
            return
        expected_prefix = f"binary_sensor.{self._camera.identifier}"
        if entity_id.startswith(expected_prefix) and "motion" in entity_id:
            self._wake_external_event()

    def _return_to_view_first_idle(self) -> None:
        """Stop FFmpeg pipeline and return camera to View-First Smart Idle."""
        if not self._woke_for_manual_recording and not self._woke_for_event_recording:
            return
        self._woke_for_manual_recording = False
        self._woke_for_event_recording = False
        shutdown_ev = getattr(self._vis, "shutdown_event", None)
        if shutdown_ev is not None and shutdown_ev.is_set():
            return
        has_active_scanner = any(
            scanner.scan for scanner in self._frame_scanners.values()
        )
        if (
            not has_active_scanner
            and not self._camera_has_active_frame_reader_lease()
            and not camera_requires_ffmpeg_pipeline(
                self._vis, self._camera.identifier, self._camera.config
            )
            and hasattr(self._camera, "enter_view_first_idle")
        ):
            self._camera.stop_camera()
            self._camera.enter_view_first_idle()

    def start_manual_recording(self, manual_recording: ManualRecording) -> None:
        """Start a manual recording with a set duration."""
        self._logger.debug(
            "Received request to start manual recording with duration: "
            f"{manual_recording.duration}"
        )
        self._manual_recording = manual_recording
        self._start_manual_recording = True
        if getattr(self._camera, "view_first_idle", False) is True and hasattr(
            self._camera, "wake_from_view_first_idle"
        ):
            self._woke_for_manual_recording = True
            try:
                self._camera.wake_from_view_first_idle()
            except Exception:
                self._manual_recording = None
                self._start_manual_recording = False
                self._woke_for_manual_recording = False
                if hasattr(self._camera, "stop_camera"):
                    self._camera.stop_camera()
                if hasattr(self._camera, "enter_view_first_idle"):
                    self._camera.enter_view_first_idle()
                raise
        self._wake_external_event()

    def stop_manual_recording(self) -> None:
        """Stop manual recording."""
        self._logger.debug("Received request to stop manual recording")
        self._manual_recording = None
        if self._woke_for_manual_recording and not self._camera.is_recording:
            self._start_manual_recording = False
            self._return_to_view_first_idle()
        self._wake_external_event()

    def process_manual_recording(self) -> None:
        """Process manual recording."""
        if not self._manual_recording:
            return

        if not self._start_manual_recording:
            return

        if self._camera.is_recording:
            self._logger.info(
                "Event recording in progress, starting manual recording instead"
            )
            self.stop_recorder(force=True)

        self._start_manual_recording = False
        self._trigger_type = TriggerTypes.MANUAL
        self._request_start_recorder()
        if self._manual_recording.duration:
            self._stop_recorder_at = utcnow() + datetime.timedelta(
                seconds=self._manual_recording.duration
            )

    @property
    def manual_recording_ended(self) -> bool:
        """Return if manual recording should end."""
        if not self._manual_recording:
            return True

        if self.camera.recorder.active_recording is None:
            return True

        if self._manual_recording.duration is None:
            return False

        return (
            utcnow() - self.camera.recorder.active_recording.start_time
        ).total_seconds() > self._manual_recording.duration

    def _any_filter_requires_motion_overlap(self) -> bool:
        """Return True if any configured label requires motion to overlap objects."""
        if not self._object_detector:
            return False
        return any(
            filter_obj.require_motion_overlap
            for filter_obj in self._object_detector.concat_labels()
        )

    def _object_has_motion_overlap(
        self, obj: DetectedObject, filter_obj: Filter
    ) -> bool:
        """Return True if obj's bbox overlaps motion contours above threshold."""
        if not filter_obj.require_motion_overlap:
            return bool(self._motion_detector and self._motion_detector.motion_detected)

        if not self._motion_detector or not self._motion_detector.motion_detected:
            return False

        motion_contours = self._motion_detector.motion_contours
        if not motion_contours or not motion_contours.rel_contours:
            return True

        overlap = object_motion_overlap(
            (obj.rel_x1, obj.rel_y1, obj.rel_x2, obj.rel_y2),
            motion_contours.rel_contours,
        )
        return overlap >= filter_obj.motion_overlap_threshold

    def event_over_check_motion(
        self, obj: DetectedObject, object_filters: dict[str, Filter]
    ) -> bool:
        """Check if motion should stop the recorder."""
        filter_obj = object_filters.get(obj.label)
        if filter_obj and (
            filter_obj.require_motion or filter_obj.require_motion_overlap
        ):
            if self._motion_detector and self._object_has_motion_overlap(
                obj, filter_obj
            ):
                self._motion_recorder_keepalive_reached = False
                self._motion_only_frames = 0
                return False
        else:
            self._motion_recorder_keepalive_reached = False
            self._motion_only_frames = 0
            return False
        return True

    def event_over_check_object(
        self, obj: DetectedObject, object_filters: dict[str, Filter]
    ) -> bool:
        """Check if object should stop the recorder."""
        if obj.trigger_event_recording:
            if self._motion_detector:
                if not self.event_over_check_motion(obj, object_filters):
                    return False
            else:
                return False
        return True

    def event_over(self) -> bool:
        """Return if ongoing motion and/or object detection is over."""
        if (
            self._object_detector
            and self._frame_scanners[OBJECT_DETECTOR].scan
            and not self._frame_scanners[OBJECT_DETECTOR].scan_error
        ):
            for obj in self._object_detector.objects_in_fov:
                if not self.event_over_check_object(
                    obj, self._object_detector.object_filters
                ):
                    return False

            for zone in self._object_detector.zones:
                for obj in zone.objects_in_zone:
                    if not self.event_over_check_object(obj, zone.object_filters):
                        return False

        if (
            self._motion_detector
            and (
                not self._motion_is_scanner
                or (
                    self._frame_scanners[MOTION_DETECTOR].scan
                    and not self._frame_scanners[MOTION_DETECTOR].scan_error
                )
            )
            and self._motion_detector.recorder_keepalive
            and self._motion_detector.motion_detected
        ):
            # Only allow motion to keep event active for a specified period of time
            if (
                self._motion_detector.max_recorder_keepalive
                and self._motion_only_frames
                >= (
                    self._camera.output_fps
                    * self._motion_detector.max_recorder_keepalive
                )
            ):
                if not self._motion_recorder_keepalive_reached:
                    self._motion_recorder_keepalive_reached = True
                    self._logger.debug(
                        "Motion has kept recorder alive for longer than "
                        "max_recorder_keepalive "
                        f"({self._motion_detector.max_recorder_keepalive}s), "
                        "event considered over anyway"
                    )
                return True
            self._motion_only_frames += 1
            return False
        return True

    def trigger_event_recording(
        self, obj: DetectedObject, object_filters: dict[str, Filter]
    ) -> bool:
        """Check if object should start the recorder."""
        # Discard object if it requires motion but motion is not detected
        filter_obj = object_filters.get(obj.label)
        if (
            obj.trigger_event_recording
            and filter_obj
            and (filter_obj.require_motion or filter_obj.require_motion_overlap)
            and self._motion_detector
            and not self._object_has_motion_overlap(obj, filter_obj)
        ):
            return False

        return obj.trigger_event_recording

    @staticmethod
    def _resolve_analytics_trigger(
        recording_kinds: list[str], snapshot_kinds: list[str]
    ) -> tuple[TriggerTypes, list[str]]:
        """Map analytics kind names to primary TriggerTypes and snapshot kinds."""
        primary_kind = recording_kinds[0] if recording_kinds else (
            snapshot_kinds[0] if snapshot_kinds else ""
        )
        if primary_kind == "trespass":
            return TriggerTypes.TRESPASS, list(snapshot_kinds)
        if primary_kind == "people_counter":
            return TriggerTypes.PEOPLE_COUNTER, list(snapshot_kinds)
        if primary_kind == "license_plate":
            return TriggerTypes.LICENSE_PLATE, list(snapshot_kinds)
        return TriggerTypes.OBJECT, []

    @staticmethod
    def _call_analytics_promoter(
        promoter: Callable[..., Any],
        *,
        trigger_type: TriggerTypes,
        shared_frame: SharedFrame | None,
        objects_in_fov: list[DetectedObject],
        snapshot_kinds: list[str],
        capture_time: datetime.datetime | None = None,
        trigger_direction: str | None = None,
        crossing_events: list[Any] | None = None,
        tripwire_line: tuple[tuple[float, float], tuple[float, float]] | None = None,
        crosser_bbox: tuple[float, float, float, float] | None = None,
    ) -> None:
        """Invoke recorder.promote_active_recording_analytics compatibly."""
        kwargs: dict[str, Any] = {
            "trigger_type": trigger_type,
            "shared_frame": shared_frame,
            "objects_in_fov": objects_in_fov,
            "snapshot_kinds": snapshot_kinds,
        }
        if capture_time is not None:
            kwargs["capture_time"] = capture_time
        if trigger_direction is not None:
            kwargs["trigger_direction"] = trigger_direction
        if crossing_events:
            kwargs["crossing_events"] = crossing_events
        if tripwire_line is not None:
            kwargs["tripwire_line"] = tripwire_line
        if crosser_bbox is not None:
            kwargs["crosser_bbox"] = crosser_bbox
        try:
            promoter(**kwargs)
        except TypeError:
            kwargs.pop("tripwire_line", None)
            kwargs.pop("crosser_bbox", None)
            try:
                promoter(**kwargs)
            except TypeError:
                kwargs.pop("crossing_events", None)
                try:
                    promoter(**kwargs)
                except TypeError:
                    kwargs.pop("trigger_direction", None)
                    promoter(**kwargs)

    def _flush_crossing_captures(
        self,
        captures: list[Any],
        fallback_frame: SharedFrame | None,
        fallback_objects: list[DetectedObject] | None,
    ) -> None:
        """Promote/write every queued tripwire crossing onto the active recording."""
        promoter = getattr(
            self._camera.recorder,
            "promote_active_recording_analytics",
            None,
        )
        if not callable(promoter):
            return
        for capture in captures:
            kinds = list(getattr(capture, "kinds", []) or [])
            rec_kinds = list(getattr(capture, "recording_kinds", []) or kinds)
            cap_trigger, resolved_kinds = self._resolve_analytics_trigger(
                rec_kinds, kinds
            )
            cap_frame = getattr(capture, "shared_frame", None)
            if cap_frame is None:
                cap_frame = fallback_frame
            cap_objects = list(getattr(capture, "objects", []) or [])
            if not cap_objects and fallback_objects:
                cap_objects = list(fallback_objects)
            cap_ts = getattr(capture, "timestamp", None)
            cap_dt = (
                datetime.datetime.fromtimestamp(
                    float(cap_ts), tz=datetime.timezone.utc
                )
                if isinstance(cap_ts, (int, float))
                else None
            )
            self._call_analytics_promoter(
                promoter,
                trigger_type=cap_trigger,
                shared_frame=cap_frame,
                objects_in_fov=cap_objects,
                snapshot_kinds=resolved_kinds,
                capture_time=cap_dt,
                trigger_direction=getattr(capture, "direction", None),
                crossing_events=list(getattr(capture, "events", []) or []),
                tripwire_line=getattr(capture, "line", None),
                crosser_bbox=getattr(capture, "crosser_bbox", None),
            )

    def _handle_pending_crossings(
        self,
        pending_crossings_od: list[Any],
        cam_triggers: list[str],
        shared_frame: SharedFrame | None,
        *,
        allow_recording: bool = True,
    ) -> bool:
        """Consume pending tripwire crossings and flush or start a recording."""
        crossings = list(pending_crossings_od)
        pending_crossings_od.clear()
        pending_od = getattr(self._object_detector, "pending_analytics_triggers", None)
        if isinstance(pending_od, list):
            pending_od.clear()
        tripwire = getattr(self._object_detector, "tripwire", None)
        if tripwire is not None:
            tripwire.last_trigger_objects = []
            if hasattr(tripwire, "last_trigger_shared_frame"):
                tripwire.last_trigger_shared_frame = None

        if cam_triggers:
            for capture in crossings:
                existing_kinds = list(getattr(capture, "kinds", []) or [])
                existing_rec = list(getattr(capture, "recording_kinds", []) or [])
                for kind in cam_triggers:
                    if kind not in existing_kinds:
                        existing_kinds.append(kind)
                    if kind not in existing_rec:
                        existing_rec.append(kind)
                capture.kinds = existing_kinds
                capture.recording_kinds = existing_rec

        if self._camera.is_recording:
            self._flush_crossing_captures(
                crossings,
                shared_frame,
                list(self._object_detector.objects_in_fov),
            )
            if any(getattr(c, "trigger_recording", True) for c in crossings):
                self._stop_recorder_at = None
                self._seconds_left = 0
            return True

        rec_crossings = (
            [c for c in crossings if getattr(c, "trigger_recording", True)]
            if allow_recording
            else []
        )
        if not rec_crossings:
            no_rec_events = [
                ev
                for capture in crossings
                for ev in (getattr(capture, "events", []) or [])
            ]
            if no_rec_events:
                storage = getattr(getattr(self._camera, "recorder", None), "_storage", None)
                get_session = getattr(storage, "get_session", None)
                if callable(get_session):
                    from tns.domains.camera.recorder import (  # noqa: PLC0415
                        record_tripwire_events,
                    )

                    record_tripwire_events(
                        get_session,
                        self._camera.identifier,
                        None,
                        no_rec_events,
                        logger=self._logger,
                    )
            return False

        primary = rec_crossings[0]
        kinds = list(getattr(primary, "kinds", []) or [])
        rec_kinds = list(getattr(primary, "recording_kinds", []) or kinds)
        analytics_trigger, resolved_kinds = self._resolve_analytics_trigger(
            rec_kinds, kinds
        )
        snap_objects = list(getattr(primary, "objects", []) or []) or list(
            self._object_detector.objects_in_fov
        )
        snap_frame = getattr(primary, "shared_frame", None)
        if snap_frame is None:
            snap_frame = shared_frame
        self._analytics_snapshot_kinds = resolved_kinds
        self._analytics_trigger_direction = getattr(primary, "direction", None)
        self._analytics_trigger_line = getattr(primary, "line", None)
        self._analytics_trigger_crosser_bbox = getattr(primary, "crosser_bbox", None)
        self._analytics_trigger_events = list(getattr(primary, "events", []) or [])
        self._trigger_type = analytics_trigger
        self._analytics_trigger_objects = snap_objects
        self._analytics_trigger_frame = snap_frame
        self._analytics_extra_crossings = [c for c in crossings if c is not primary]
        self._request_start_recorder()
        return True

    def process_object_event(
        self, shared_frame: SharedFrame | None = None
    ) -> None:
        """Process any detected objects to see if recorder should start."""
        # Only process objects if object detection is enabled
        if not self._object_detector:
            return

        schedule_allows_recording = self._event_recording_scheduled()
        scanner = self._frame_scanners[OBJECT_DETECTOR]

        # Always drain queued tripwire crossings even when recording is off
        # schedule or the previous scan timed out (scan_error=True) so
        # tripwire_events counting never drops completed crossings.
        pending_crossings_od = getattr(
            self._object_detector, "pending_crossing_captures", None
        )
        pending_cam = getattr(self._camera, "pending_analytics_triggers", None)
        cam_triggers: list[str] = []
        if isinstance(pending_cam, list) and pending_cam:
            cam_triggers = [str(k) for k in pending_cam if k]
            pending_cam.clear()

        if isinstance(pending_crossings_od, list) and pending_crossings_od:
            if self._handle_pending_crossings(
                pending_crossings_od,
                cam_triggers,
                shared_frame,
                allow_recording=schedule_allows_recording,
            ):
                return
            if not schedule_allows_recording or not scanner.scan or scanner.scan_error:
                return

        # Only process non-crossing objects if event recording is currently allowed
        if not schedule_allows_recording:
            return

        # Only process non-crossing objects if actively scanning without error
        if not scanner.scan or scanner.scan_error:
            return

        pending_od = getattr(self._object_detector, "pending_analytics_triggers", None)
        pending: list[str] = []
        if isinstance(pending_od, list) and pending_od:
            pending.extend(str(k) for k in pending_od if k)
            pending_od.clear()
        for kind in cam_triggers:
            if kind not in pending:
                pending.append(kind)
        if pending:
            # One recording; fan out annotated stills to every pending kind folder.
            kinds = list(dict.fromkeys(pending))
            analytics_trigger, kinds = self._resolve_analytics_trigger(kinds, kinds)

            tripwire = getattr(self._object_detector, "tripwire", None)
            frozen = (
                getattr(tripwire, "last_trigger_objects", None) if tripwire else None
            )
            frozen_frame = (
                getattr(tripwire, "last_trigger_shared_frame", None)
                if tripwire
                else None
            )
            if isinstance(frozen, list) and frozen and frozen_frame is not None:
                snap_objects = list(frozen)
                snap_frame = frozen_frame
            elif isinstance(frozen, list) and frozen and frozen_frame is None:
                # Backward-compatible test/mock path where update() had no shared_frame.
                snap_objects = list(frozen)
                snap_frame = shared_frame
            else:
                snap_objects = list(self._object_detector.objects_in_fov)
                snap_frame = shared_frame
            if tripwire is not None:
                tripwire.last_trigger_objects = []
                if hasattr(tripwire, "last_trigger_shared_frame"):
                    tripwire.last_trigger_shared_frame = None

            if self._camera.is_recording:
                promoter = getattr(
                    self._camera.recorder,
                    "promote_active_recording_analytics",
                    None,
                )
                if callable(promoter):
                    promoter(
                        trigger_type=analytics_trigger,
                        shared_frame=snap_frame,
                        objects_in_fov=snap_objects,
                        snapshot_kinds=kinds,
                    )
                self._stop_recorder_at = None
                self._seconds_left = 0
                return

            self._analytics_snapshot_kinds = kinds
            self._analytics_trigger_direction = None
            self._analytics_trigger_events = []
            self._trigger_type = analytics_trigger
            self._analytics_trigger_objects = snap_objects
            self._analytics_trigger_frame = snap_frame
            self._request_start_recorder()
            return

        # Collect triggering objects even while recording so Motion-started clips
        # with empty initial boxes capture the person + bbox once YOLO detects them.
        trigger_objects: list[Any] = [
            obj
            for obj in self._object_detector.objects_in_fov
            if self.trigger_event_recording(obj, self._object_detector.object_filters)
        ]
        if not trigger_objects:
            for zone in self._object_detector.zones:
                for obj in zone.objects_in_zone:
                    if self.trigger_event_recording(obj, zone.object_filters):
                        trigger_objects.append(obj)

        if self._camera.is_recording:
            if trigger_objects and shared_frame is not None:
                active_rec = getattr(self._camera.recorder, "active_recording", None)
                if active_rec is not None and not getattr(active_rec, "objects", None):
                    updater = getattr(
                        self._camera.recorder,
                        "update_active_recording_objects_thumbnail",
                        None,
                    )
                    if callable(updater):
                        snap_objs = (
                            list(self._object_detector.objects_in_fov)
                            or trigger_objects
                        )
                        updater(shared_frame=shared_frame, objects_in_fov=snap_objs)
            return

        if trigger_objects:
            self._trigger_type = TriggerTypes.OBJECT
            self._request_start_recorder()
            return

    def process_motion_event(self) -> None:
        """Process motion to see if it has started or stopped."""
        # Only process motion if motion detection is enabled
        if not self._motion_detector:
            return

        # Only process motion if we are not already recording
        if self._camera.is_recording:
            return

        # Only process motion if we are actively scanning for motion and the last
        # scan did not return an error. External (event-driven) motion detectors
        # do not have a frame scanner, so this gate is skipped for them.
        if (
            self._motion_detector
            and self._motion_is_scanner
            and (
                not self._frame_scanners[MOTION_DETECTOR].scan
                or self._frame_scanners[MOTION_DETECTOR].scan_error
            )
        ):
            return

        if self._motion_detector and self._motion_detector.motion_detected:
            if self._object_detector and self._object_detector.scan_on_motion_only:
                if not self._frame_scanners[OBJECT_DETECTOR].scan:
                    self._frame_scanners[OBJECT_DETECTOR].scan = True
                    self._logger.debug("Starting object detector")
                if getattr(self._object_detector, "tripwire", None) is not None:
                    self._tripwire_od_warm_until = (
                        time.time() + TRIPWIRE_OBJECT_SCAN_WARM_WINDOW_SEC
                    )
                if not self._motion_is_scanner:
                    acquire = getattr(self._camera, "acquire_frame_reader", None)
                    if callable(acquire):
                        acquire(_MOTION_OBJECT_SCAN_LEASE)
            elif (
                not self._motion_is_scanner
                and self._motion_detector.trigger_event_recording
                and getattr(self._camera, "view_first_idle", False) is True
                and self._event_recording_scheduled()
            ):
                wake_ev = getattr(self._camera, "wake_for_event_recording", None)
                if callable(wake_ev):
                    self._woke_for_event_recording = True
                    wake_ev()

            if (
                self._motion_detector.trigger_event_recording
                and not self._camera.is_recording
                and not self._start_recorder
                and self._event_recording_scheduled()
            ):
                self._trigger_type = TriggerTypes.MOTION
                self._request_start_recorder()
                self._motion_only_frames = 0
                self._motion_recorder_keepalive_reached = False

        else:
            if (
                self._object_detector
                and self._frame_scanners[OBJECT_DETECTOR].scan
                and not self._start_recorder
                and not self._camera.is_recording
                and self._object_detector.scan_on_motion_only
            ):
                warm_active = (
                    getattr(self._object_detector, "tripwire", None) is not None
                    and time.time() < self._tripwire_od_warm_until
                )
                if warm_active:
                    self._logger.debug(
                        "Motion cleared; keeping object detector warm for tripwire"
                    )
                else:
                    self._logger.debug("Not recording, pausing object detector")
                    self._frame_scanners[OBJECT_DETECTOR].scan = False
            if (
                not self._motion_is_scanner
                and not self._start_recorder
                and not self._camera.is_recording
            ):
                release = getattr(self._camera, "release_frame_reader", None)
                if callable(release):
                    release(
                        _MOTION_OBJECT_SCAN_LEASE,
                        cooldown_sec=_FRAME_READER_COOLDOWN_SECONDS,
                    )
                if self._woke_for_event_recording:
                    self._return_to_view_first_idle()

    def _continuous_event_coalescing_enabled(self) -> bool:
        """Return True when continuous recording merges nearby event windows.

        Coalescing still applies when ``create_event_clip`` is on so each
        concatenated MP4 under ``event_clips/`` covers a longer motion window
        instead of one tiny file per flicker.
        """
        camera_config = getattr(self._camera, "config", None)
        if not isinstance(camera_config, dict):
            return False
        recorder_cfg = camera_config.get(CONFIG_RECORDER, {})
        if not isinstance(recorder_cfg, dict):
            return False
        return bool(recorder_cfg.get(CONFIG_CONTINUOUS_RECORDING))

    def start_recorder(
        self, shared_frame: SharedFrame | None, trigger_type: TriggerTypes
    ) -> None:
        """Start recorder."""
        now = utcnow()
        if self._stop_recorder_at and self._stop_recorder_at < now:
            self._stop_recorder_at = None

        reopened = False
        if (
            self._continuous_event_coalescing_enabled()
            and trigger_type in (TriggerTypes.MOTION, TriggerTypes.OBJECT)
            and self._last_closed_recording is not None
            and self._last_closed_at is not None
        ):
            closed_rec = self._last_closed_recording
            closed_rec_id = getattr(closed_rec, "id", None)
            if isinstance(closed_rec_id, int) and not isinstance(closed_rec_id, bool):
                since_closed = (
                    _ensure_utc(now) - _ensure_utc(self._last_closed_at)
                ).total_seconds()
                total_duration = (
                    _ensure_utc(now) - _ensure_utc(closed_rec.start_time)
                ).total_seconds()
                raw_max_time = getattr(
                    self._camera.recorder,
                    "max_recording_time",
                    DEFAULT_MAX_RECORDING_TIME,
                )
                max_rec_time = (
                    float(raw_max_time)
                    if isinstance(raw_max_time, (int, float))
                    and not isinstance(raw_max_time, bool)
                    else float(DEFAULT_MAX_RECORDING_TIME)
                )
                if (
                    0 <= since_closed <= CONTINUOUS_EVENT_REOPEN_WINDOW_SECONDS
                    and closed_rec.trigger_type == trigger_type
                    and total_duration < max_rec_time
                    and hasattr(self._camera.recorder, "extend_or_reopen_recording")
                ):
                    reopened = bool(
                        self._camera.recorder.extend_or_reopen_recording(closed_rec_id)
                    )

        self._last_closed_recording = None
        self._last_closed_at = None

        objects_for_start = (
            self._object_detector.objects_in_fov if self._object_detector else None
        )
        frame_for_start = shared_frame
        if (
            trigger_type
            in (
                TriggerTypes.TRESPASS,
                TriggerTypes.PEOPLE_COUNTER,
                TriggerTypes.LICENSE_PLATE,
            )
            and self._analytics_trigger_objects
        ):
            objects_for_start = list(self._analytics_trigger_objects)
            if self._analytics_trigger_frame is not None:
                frame_for_start = self._analytics_trigger_frame

        if reopened:
            active_rec = getattr(self._camera.recorder, "active_recording", None)
            if (
                active_rec is not None
                and not getattr(active_rec, "objects", None)
                and objects_for_start
                and frame_for_start is not None
            ):
                updater = getattr(
                    self._camera.recorder,
                    "update_active_recording_objects_thumbnail",
                    None,
                )
                if callable(updater):
                    updater(
                        shared_frame=frame_for_start,
                        objects_in_fov=list(objects_for_start),
                    )
        else:
            # Recorder reads this for multi-kind still fan-out, then clears it.
            setattr(
                self._camera,
                "_analytics_snapshot_kinds",
                list(self._analytics_snapshot_kinds),
            )
            setattr(
                self._camera,
                "_analytics_trigger_direction",
                self._analytics_trigger_direction,
            )
            setattr(
                self._camera,
                "_analytics_trigger_events",
                list(self._analytics_trigger_events),
            )
            setattr(
                self._camera,
                "_analytics_trigger_line",
                self._analytics_trigger_line,
            )
            setattr(
                self._camera,
                "_analytics_trigger_crosser_bbox",
                self._analytics_trigger_crosser_bbox,
            )
            self._camera.start_recorder(
                frame_for_start,
                objects_for_start,
                trigger_type,
            )
        self._analytics_snapshot_kinds = []
        self._analytics_trigger_direction = None
        self._analytics_trigger_line = None
        self._analytics_trigger_crosser_bbox = None
        self._analytics_trigger_events = []
        self._analytics_trigger_objects = []
        self._analytics_trigger_frame = None
        extra_crossings = list(self._analytics_extra_crossings)
        self._analytics_extra_crossings = []
        if extra_crossings:
            self._flush_crossing_captures(
                extra_crossings,
                shared_frame,
                objects_for_start,
            )

        if (
            self._motion_detector
            and self._motion_is_scanner
            and self._motion_detector.recorder_keepalive
            and not self._frame_scanners[MOTION_DETECTOR].scan
        ):
            self._frame_scanners[MOTION_DETECTOR].scan = True
            self._logger.info("Starting motion detector")

    def _request_start_recorder(self) -> None:
        """Queue recorder start unless a recording purge is in progress."""
        if self._recording_purge_active:
            self._logger.debug(
                "Ignoring recorder start request during recording purge"
            )
            return
        self._start_recorder = True

    def begin_recording_purge(self) -> None:
        """Stop active recording and block new starts until purge completes."""
        self._recording_purge_active = True
        self._start_recorder = False
        self._start_manual_recording = False
        if self._camera.is_recording:
            self.stop_recorder(force=True)

    def end_recording_purge(self) -> None:
        """Allow recorders to start again after a purge."""
        self._recording_purge_active = False

    def stop_recorder(self, *, force: bool = False) -> None:
        """Stop recorder."""

        def _stop() -> None:
            self._stop_recorder_at = None
            self._seconds_left = 0
            closing_recording = self._camera.recorder.active_recording
            self._camera.stop_recorder()
            if (
                not force
                and self._continuous_event_coalescing_enabled()
                and closing_recording is not None
                and getattr(closing_recording, "trigger_type", None)
                in (TriggerTypes.MOTION, TriggerTypes.OBJECT)
            ):
                self._last_closed_recording = closing_recording
                self._last_closed_at = utcnow()
            else:
                self._last_closed_recording = None
                self._last_closed_at = None
            if (
                not self._motion_is_scanner
                and (
                    not self._motion_detector
                    or not self._motion_detector.motion_detected
                )
            ):
                if (
                    self._object_detector
                    and self._object_detector.scan_on_motion_only
                    and self._frame_scanners[OBJECT_DETECTOR].scan
                ):
                    self._frame_scanners[OBJECT_DETECTOR].scan = False
                release = getattr(self._camera, "release_frame_reader", None)
                if callable(release):
                    release(
                        _MOTION_OBJECT_SCAN_LEASE,
                        cooldown_sec=_FRAME_READER_COOLDOWN_SECONDS,
                    )

            if (
                self._woke_for_manual_recording and not self._start_manual_recording
            ) or self._woke_for_event_recording:
                if self._woke_for_manual_recording and not self._start_manual_recording:
                    self._manual_recording = None
                self._return_to_view_first_idle()

        if force:
            _stop()
            return

        if not self._stop_recorder_at:
            idle_timeout = self._camera.recorder.idle_timeout
            if self._continuous_event_coalescing_enabled():
                idle_timeout = max(idle_timeout, CONTINUOUS_EVENT_IDLE_FLOOR_SECONDS)
            self._stop_recorder_at = utcnow() + datetime.timedelta(
                seconds=idle_timeout
            )

        if self._stop_recorder_at:
            seconds_left = max(
                round((self._stop_recorder_at - utcnow()).total_seconds()), 0
            )
            if seconds_left != self._seconds_left:
                self._logger.debug(f"Stopping recording in: {seconds_left}s")
                self._seconds_left = seconds_left

        if utcnow() >= self._stop_recorder_at:
            if (
                self._motion_detector
                and self._motion_is_scanner
                and self._object_detector
                and not self._object_detector.scan_on_motion_only
                and not self._motion_detector.trigger_event_recording
                and not self._any_filter_requires_motion_overlap()
            ):
                self._frame_scanners[MOTION_DETECTOR].scan = False
                self._logger.info("Pausing motion detector")
            _stop()

    def process_frame(self, shared_frame: SharedFrame) -> None:
        """Process frame."""
        self.check_intervals(shared_frame)
        self.scanner_results()
        self.process_object_event(shared_frame)
        self.process_motion_event()
        self.process_manual_recording()

    def process_recorder(self, shared_frame: SharedFrame | None) -> None:
        """Check if we should start or stop the recorder."""
        if self._recording_purge_active:
            self._start_recorder = False
            return
        if self._start_recorder and self._trigger_type:
            self.start_recorder(shared_frame, self._trigger_type)
            self._trigger_type = None
            self._start_recorder = False
        # Stop recording if max_recording_time is exceeded
        elif (
            self._camera.is_recording
            and self._camera.recorder.max_recording_time_exceeded
        ):
            self._logger.info("Max recording time exceeded, stopping recorder")
            self.stop_recorder(force=True)
        elif (
            self._camera.is_recording
            and self._camera.recorder.active_recording
            and self._camera.recorder.active_recording.trigger_type
            == TriggerTypes.MANUAL
        ):
            # Nested if in order to not end up in the block below
            if self.manual_recording_ended:
                self._logger.info("Manual recording stopped or time exceeded")
                self.stop_recorder(force=True)
                return
        elif self._camera.is_recording and self.event_over():
            self.stop_recorder()
        else:
            self._stop_recorder_at = None
            self._seconds_left = 0

    def run(self) -> None:
        """Frame processing loop."""
        self._logger.debug("Waiting for first frame")
        self._first_frame_log = True

        while not self._kill_received:
            self._run()

        self._logger.debug("NVR thread stopped")

    def _run(self) -> None:
        """Process frames or external motion/manual-recording events."""
        self.update_operation_state()
        self._wake_event.clear()
        frame: Event[EventFrameBytesData] | None
        try:
            frame = self._frame_queue.get_nowait()
        except Empty:
            if not self._external_event_pending.is_set():
                self._wake_event.wait(timeout=_EMPTY_QUEUE_WAIT_SECONDS)
                self._wake_event.clear()
            try:
                frame = self._frame_queue.get_nowait()
            except Empty:
                frame = None

        if frame is None:
            if (
                self._external_event_pending.is_set()
                or self._camera.is_recording
                or self._start_manual_recording
                or self._manual_recording is not None
                or self._start_recorder
                or self._woke_for_event_recording
                or (
                    self._motion_detector
                    and not self._motion_is_scanner
                    and (
                        self._motion_detector.motion_detected
                        or (
                            self._object_detector
                            and self._object_detector.scan_on_motion_only
                            and self._frame_scanners[OBJECT_DETECTOR].scan
                        )
                    )
                )
            ):
                self._external_event_pending.clear()
                self.process_motion_event()
                self.process_manual_recording()
                self.process_recorder(shared_frame=None)
            return

        if self._first_frame_log:
            self._logger.debug("First frame received")
            self._first_frame_log = False

        shared_frame = frame.data.shared_frame
        if (frame_age := time.time() - shared_frame.capture_time) > 1:
            self._logger.debug(f"Frame is {frame_age} seconds old. Discarding")
            return

        self.process_frame(shared_frame)
        self.process_recorder(shared_frame)
        self._vis.dispatch_event(
            EVENT_PROCESSED_FRAME_TOPIC.format(
                camera_identifier=self._camera.identifier
            ),
            EventProcessedFrame(
                shared_frame=shared_frame,
                objects_in_fov=self._object_detector.objects_in_fov
                if self._object_detector
                else None,
                motion_contours=self._motion_detector.motion_contours
                if self._motion_detector
                else None,
            ),
            store=False,
        )

    def unload(self) -> None:
        """Unload nvr."""
        for unsubscribe in self._listeners:
            unsubscribe()
        for scanner in self._frame_scanners.values():
            scanner.unload()
        self._nvr_thread.stop()  # indirectly calls self.stop thru stop_target

    def stop(self) -> None:
        """Stop NVR loop, active recordings first, then camera and fragmenter."""
        self._logger.info("Stopping NVR thread")
        self._kill_received = True
        self._wake_event.set()

        # Reflect teardown intent before the recording-first stop order runs;
        # stop_camera() below finalizes the controller to STOPPED.
        manager = getattr(self._vis, "camera_lifecycle", None)
        if manager is not None:
            try:
                from tns.domains.camera.lifecycle import CameraState  # noqa: PLC0415

                manager.set_state(self._camera.identifier, CameraState.STOPPING)
            except Exception as err:  # noqa: BLE001
                self._logger.debug("lifecycle STOPPING reflect failed: %s", err)

        # Stop NVR loop first so no new event/manual recordings can start.
        if (
            self._nvr_thread.is_alive()
            and threading.current_thread() is not self._nvr_thread
        ):
            self._nvr_thread.join(timeout=5)

        # Finalize any active recording (event, manual, analytics, coalesced)
        # while camera streams, fragmenter, data_stream, and DB are still alive.
        self._start_recorder = False
        self._start_manual_recording = False
        self._stop_recorder_at = None
        if self._camera.is_recording:
            self.stop_recorder(force=True)
        self._manual_recording = None

        # Now stop camera FFmpeg pipelines and drain fragmenter.
        self._camera.stop_camera()

    @property
    def camera(self) -> AbstractCamera:
        """Return camera."""
        return self._camera

    @property
    def object_detector(self) -> AbstractObjectDetector | Literal[False]:
        """Return object_detector."""
        return self._object_detector

    @property
    def motion_detector(self) -> AbstractMotionDetector | Literal[False]:
        """Return motion_detector."""
        return self._motion_detector

    @property
    def post_processors(self) -> dict[Domain, AbstractPostProcessor]:
        """Return post_processors."""
        return self._post_processors
