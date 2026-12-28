"""Object detector domain."""

from __future__ import annotations

import logging
import time
from abc import abstractmethod
from collections import deque
from dataclasses import dataclass
from queue import Empty, Queue, SimpleQueue
from typing import TYPE_CHECKING, Any

import voluptuous as vol
from sqlalchemy import insert

from tns.components.nvr.const import EVENT_SCAN_FRAMES, OBJECT_DETECTOR
from tns.components.storage.const import (
    COMPONENT as STORAGE_COMPONENT,
    LATEST_SNAPSHOT_FILENAME,
)
from tns.components.storage.models import Objects
from tns.const import INSERT, TNS_SIGNAL_SHUTDOWN
from tns.domains import AbstractDomain
from tns.domains.camera.const import (
    DOMAIN as CAMERA_DOMAIN,
    EVENT_CAMERA_EVENT_DB_OPERATION,
)
from tns.domains.camera.entity.image import LatestSnapshotImage
from tns.domains.camera.events import EventCameraEventData
from tns.domains.motion_detector.const import DOMAIN as MOTION_DETECTOR_DOMAIN
from tns.events import EventData
from tns.exceptions import DomainNotRegisteredError
from tns.helpers import apply_mask, fit_coordinates, generate_mask, generate_mask_image
from tns.helpers.filter import Filter
from tns.helpers.schemas import (
    COORDINATES_SCHEMA,
    FLOAT_MIN_ZERO,
    FLOAT_MIN_ZERO_MAX_ONE,
    FLOAT_POSITIVE,
)
from tns.helpers.validators import CameraIdentifier, Deprecated
from tns.tns_types import SnapshotDomain
from tns.watchdog.thread_watchdog import RestartableThread

from .binary_sensor import (
    ObjectDetectedBinarySensorFoV,
    ObjectDetectedBinarySensorFoVLabel,
)
from .const import (
    CONFIG_CAMERAS,
    CONFIG_COORDINATES,
    CONFIG_FPS,
    CONFIG_LABEL_CONFIDENCE,
    CONFIG_LABEL_HEIGHT_MAX,
    CONFIG_LABEL_HEIGHT_MIN,
    CONFIG_LABEL_LABEL,
    CONFIG_LABEL_MOTION_OVERLAP_THRESHOLD,
    CONFIG_LABEL_REQUIRE_MOTION,
    CONFIG_LABEL_REQUIRE_MOTION_OVERLAP,
    CONFIG_LABEL_STORE,
    CONFIG_LABEL_STORE_INTERVAL,
    CONFIG_LABEL_TRIGGER_EVENT_RECORDING,
    CONFIG_LABEL_TRIGGER_RECORDER,
    CONFIG_LABEL_WIDTH_MAX,
    CONFIG_LABEL_WIDTH_MIN,
    CONFIG_LABELS,
    CONFIG_LOG_ALL_OBJECTS,
    CONFIG_MASK,
    CONFIG_MAX_FRAME_AGE,
    CONFIG_SCAN_ON_MOTION_ONLY,
    CONFIG_TRIPWIRE,
    CONFIG_ZONE_NAME,
    CONFIG_ZONES,
    DEFAULT_FPS,
    DEFAULT_LABEL_CONFIDENCE,
    DEFAULT_LABEL_HEIGHT_MAX,
    DEFAULT_LABEL_HEIGHT_MIN,
    DEFAULT_LABEL_MOTION_OVERLAP_THRESHOLD,
    DEFAULT_LABEL_REQUIRE_MOTION,
    DEFAULT_LABEL_REQUIRE_MOTION_OVERLAP,
    DEFAULT_LABEL_STORE,
    DEFAULT_LABEL_STORE_INTERVAL,
    DEFAULT_LABEL_TRIGGER_EVENT_RECORDING,
    DEFAULT_LABEL_WIDTH_MAX,
    DEFAULT_LABEL_WIDTH_MIN,
    DEFAULT_LABELS,
    DEFAULT_LOG_ALL_OBJECTS,
    DEFAULT_MASK,
    DEFAULT_MAX_FRAME_AGE,
    DEFAULT_SCAN_ON_MOTION_ONLY,
    DEFAULT_ZONES,
    DEPRECATED_LABEL_TRIGGER_RECORDER,
    DESC_CAMERAS,
    DESC_COORDINATES,
    DESC_FPS,
    DESC_LABEL_CONFIDENCE,
    DESC_LABEL_HEIGHT_MAX,
    DESC_LABEL_HEIGHT_MIN,
    DESC_LABEL_LABEL,
    DESC_LABEL_MOTION_OVERLAP_THRESHOLD,
    DESC_LABEL_REQUIRE_MOTION,
    DESC_LABEL_REQUIRE_MOTION_OVERLAP,
    DESC_LABEL_STORE,
    DESC_LABEL_STORE_INTERVAL,
    DESC_LABEL_TRIGGER_EVENT_RECORDING,
    DESC_LABEL_TRIGGER_RECORDER,
    DESC_LABEL_WIDTH_MAX,
    DESC_LABEL_WIDTH_MIN,
    DESC_LABELS,
    DESC_LOG_ALL_OBJECTS,
    DESC_MASK,
    DESC_MAX_FRAME_AGE,
    DESC_SCAN_ON_MOTION_ONLY,
    DESC_TRIPWIRE,
    DESC_ZONE_NAME,
    DESC_ZONES,
    DOMAIN,
    EVENT_OBJECT_DETECTOR_RESULT,
    EVENT_OBJECT_DETECTOR_SCAN,
    EVENT_OBJECTS_IN_FOV,
    WARNING_LABEL_TRIGGER_RECORDER,
)
from .detected_object import DetectedObject, EventDetectedObjectsData
from .scan_pace import ScanPace, SlowDetection
from .sensor import ObjectDetectorFPSSensor
from .tripwire import TripwireTracker, build_tripwire_tracker
from .tripwire_capture import TripwireCaptureWriter, TripwireRecordingRequest
from .zone import Zone

_SLOW_SCAN_WARN_SECONDS = 4.0

if TYPE_CHECKING:
    from collections.abc import Callable

    from tns import Event, TNS
    from tns.components.nvr.nvr import EventFrameToScan, EventScanFrames
    from tns.domains.camera import AbstractCamera
    from tns.domains.camera.shared_frames import SharedFrame


def ensure_min_max(label: dict) -> dict:
    """Ensure min values are not larger than max values."""
    if label["height_min"] >= label["height_max"]:
        raise vol.Invalid("height_min may not be larger or equal to height_max")
    if label["width_min"] >= label["width_max"]:
        raise vol.Invalid("width_min may not be larger or equal to width_max")
    return label


LABEL_SCHEMA = vol.Schema(
    vol.All(
        {
            vol.Required(
                CONFIG_LABEL_LABEL,
                description=DESC_LABEL_LABEL,
            ): str,
            vol.Optional(
                CONFIG_LABEL_CONFIDENCE,
                default=DEFAULT_LABEL_CONFIDENCE,
                description=DESC_LABEL_CONFIDENCE,
            ): FLOAT_MIN_ZERO_MAX_ONE,
            vol.Optional(
                CONFIG_LABEL_HEIGHT_MIN,
                default=DEFAULT_LABEL_HEIGHT_MIN,
                description=DESC_LABEL_HEIGHT_MIN,
            ): FLOAT_MIN_ZERO_MAX_ONE,
            vol.Optional(
                CONFIG_LABEL_HEIGHT_MAX,
                default=DEFAULT_LABEL_HEIGHT_MAX,
                description=DESC_LABEL_HEIGHT_MAX,
            ): FLOAT_MIN_ZERO_MAX_ONE,
            vol.Optional(
                CONFIG_LABEL_WIDTH_MIN,
                default=DEFAULT_LABEL_WIDTH_MIN,
                description=DESC_LABEL_WIDTH_MIN,
            ): FLOAT_MIN_ZERO_MAX_ONE,
            vol.Optional(
                CONFIG_LABEL_WIDTH_MAX,
                default=DEFAULT_LABEL_WIDTH_MAX,
                description=DESC_LABEL_WIDTH_MAX,
            ): FLOAT_MIN_ZERO_MAX_ONE,
            Deprecated(
                CONFIG_LABEL_TRIGGER_RECORDER,
                description=DESC_LABEL_TRIGGER_RECORDER,
                message=DEPRECATED_LABEL_TRIGGER_RECORDER,
                warning=WARNING_LABEL_TRIGGER_RECORDER,
            ): bool,
            vol.Optional(
                CONFIG_LABEL_TRIGGER_EVENT_RECORDING,
                default=DEFAULT_LABEL_TRIGGER_EVENT_RECORDING,
                description=DESC_LABEL_TRIGGER_EVENT_RECORDING,
            ): bool,
            vol.Optional(
                CONFIG_LABEL_STORE,
                default=DEFAULT_LABEL_STORE,
                description=DESC_LABEL_STORE,
            ): bool,
            vol.Optional(
                CONFIG_LABEL_STORE_INTERVAL,
                default=DEFAULT_LABEL_STORE_INTERVAL,
                description=DESC_LABEL_STORE_INTERVAL,
            ): int,
            vol.Optional(
                CONFIG_LABEL_REQUIRE_MOTION,
                default=DEFAULT_LABEL_REQUIRE_MOTION,
                description=DESC_LABEL_REQUIRE_MOTION,
            ): bool,
            vol.Optional(
                CONFIG_LABEL_REQUIRE_MOTION_OVERLAP,
                default=DEFAULT_LABEL_REQUIRE_MOTION_OVERLAP,
                description=DESC_LABEL_REQUIRE_MOTION_OVERLAP,
            ): bool,
            vol.Optional(
                CONFIG_LABEL_MOTION_OVERLAP_THRESHOLD,
                default=DEFAULT_LABEL_MOTION_OVERLAP_THRESHOLD,
                description=DESC_LABEL_MOTION_OVERLAP_THRESHOLD,
            ): FLOAT_MIN_ZERO_MAX_ONE,
        },
        ensure_min_max,
    )
)

ZONE_SCHEMA = vol.Schema(
    {
        vol.Required(CONFIG_ZONE_NAME, description=DESC_ZONE_NAME): str,
        vol.Required(
            CONFIG_COORDINATES, description=DESC_COORDINATES
        ): COORDINATES_SCHEMA,
        vol.Optional(CONFIG_LABELS, default=DEFAULT_LABELS, description=DESC_LABELS): [
            LABEL_SCHEMA
        ],
    }
)

CAMERA_SCHEMA = vol.Schema(
    {
        vol.Optional(
            CONFIG_FPS, default=DEFAULT_FPS, description=DESC_FPS
        ): FLOAT_POSITIVE,
        vol.Optional(
            CONFIG_SCAN_ON_MOTION_ONLY,
            default=DEFAULT_SCAN_ON_MOTION_ONLY,
            description=DESC_SCAN_ON_MOTION_ONLY,
        ): bool,
        vol.Optional(CONFIG_LABELS, default=DEFAULT_LABELS, description=DESC_LABELS): [
            LABEL_SCHEMA
        ],
        vol.Optional(
            CONFIG_MAX_FRAME_AGE,
            default=DEFAULT_MAX_FRAME_AGE,
            description=DESC_MAX_FRAME_AGE,
        ): FLOAT_MIN_ZERO,
        vol.Optional(
            CONFIG_LOG_ALL_OBJECTS,
            default=DEFAULT_LOG_ALL_OBJECTS,
            description=DESC_LOG_ALL_OBJECTS,
        ): bool,
        vol.Optional(CONFIG_MASK, default=DEFAULT_MASK, description=DESC_MASK): [
            {
                vol.Required(
                    CONFIG_COORDINATES, description=DESC_COORDINATES
                ): COORDINATES_SCHEMA
            }
        ],
        vol.Optional(CONFIG_ZONES, default=DEFAULT_ZONES, description=DESC_ZONES): [
            ZONE_SCHEMA
        ],
        vol.Optional(CONFIG_TRIPWIRE, description=DESC_TRIPWIRE): dict,
    },
)


BASE_CONFIG_SCHEMA = vol.Schema(
    {
        vol.Required(CONFIG_CAMERAS, description=DESC_CAMERAS): {
            CameraIdentifier(): CAMERA_SCHEMA
        },
    }
)


@dataclass
class EventObjectDetectorScannerResult(EventData):
    """Event data for object detector scanner result event."""

    camera_identifier: str
    objects: list[DetectedObject]


class AbstractObjectDetector(AbstractDomain):
    """Abstract Object Detector."""

    def __init__(
        self,
        vis: TNS,
        component: str,
        config: dict[Any, Any],
        camera_identifier: str,
    ) -> None:
        self._vis = vis
        self._storage = vis.data[STORAGE_COMPONENT]
        self._config = config
        self._camera_identifier = camera_identifier
        self._camera: AbstractCamera = vis.get_registered_domain(
            CAMERA_DOMAIN, camera_identifier
        )
        self._logger = logging.getLogger(f"{self.__module__}.{camera_identifier}")

        self._objects_in_fov: list[DetectedObject] = []
        self.object_filters: dict[str, Filter] = {}

        self._preproc_fps: deque[float] = deque(maxlen=50)
        self._inference_fps: deque[float] = deque(maxlen=50)
        self._theoretical_max_fps: deque[float] = deque(maxlen=50)
        self._pace = ScanPace()

        self._active_frame_deadline: float | None = None
        self._scan_stage: str = "idle"
        self._scan_stage_started_at: float = time.monotonic()
        self._last_frame_age_s: float = 0.0
        self._last_preproc_s: float = 0.0
        self._last_infer_s: float = 0.0
        self._last_post_s: float = 0.0
        self._last_store_s: float = 0.0

        self._mask = []
        if config[CONFIG_CAMERAS][camera_identifier][CONFIG_MASK]:
            self._mask = generate_mask(
                config[CONFIG_CAMERAS][camera_identifier][CONFIG_MASK]
            )
            self._mask = [
                fit_coordinates(polygon, self._camera) for polygon in self._mask
            ]
            self._mask_image = generate_mask_image(self._mask, self._camera.resolution)

        if config[CONFIG_CAMERAS][camera_identifier][CONFIG_LABELS]:
            for object_filter in config[CONFIG_CAMERAS][camera_identifier][
                CONFIG_LABELS
            ]:
                self.object_filters[object_filter[CONFIG_LABEL_LABEL]] = Filter(
                    self._camera.resolution,
                    object_filter,
                    self._mask,
                )
                vis.add_entity(
                    component,
                    ObjectDetectedBinarySensorFoVLabel(
                        vis, object_filter[CONFIG_LABEL_LABEL], self._camera
                    ),
                    DOMAIN,
                    camera_identifier,
                )

        self.zones: list[Zone] = []
        for zone in config[CONFIG_CAMERAS][camera_identifier][CONFIG_ZONES]:
            self.zones.append(Zone(vis, component, camera_identifier, zone, self._mask))

        self.tripwire: TripwireTracker | None = build_tripwire_tracker(
            config[CONFIG_CAMERAS][camera_identifier]
        )
        # Detector thread -> NVR thread hand-off; SimpleQueue so no crossing is
        # lost between a producer append and a consumer drain.
        self.tripwire_recording_requests: SimpleQueue[TripwireRecordingRequest] = (
            SimpleQueue()
        )
        self._tripwire_capture: TripwireCaptureWriter | None = (
            TripwireCaptureWriter(
                self._camera, self._storage.get_session, self._logger, vis=vis
            )
            if self.tripwire is not None
            else None
        )

        if not self.zones and not self.object_filters and self.tripwire is None:
            self._logger.warning(
                "No labels or zones configured. No objects will be detected"
            )

        min_label_conf = min(
            (label.confidence for label in self.concat_labels()),
            default=1.0,
        )
        if self.tripwire is not None:
            # Low-confidence detections may still extend an existing tripwire
            # track (ByteTrack second pass), so detectors must report them.
            self._min_confidence = min(min_label_conf, self.tripwire.low_confidence)
        else:
            self._min_confidence = min_label_conf

        self._latest_snapshot_entity = LatestSnapshotImage(
            vis, self._camera, SnapshotDomain.OBJECT_DETECTOR
        )
        vis.add_entity(
            component, self._latest_snapshot_entity, DOMAIN, camera_identifier
        )

        self._kill_received = False
        self.object_detection_queue: Queue[Event[EventFrameToScan]] = Queue(maxsize=1)
        self._object_detection_thread = RestartableThread(
            target=self._object_detection,
            name=f"{camera_identifier}.object_detection",
            register=True,
            daemon=True,
        )
        self._object_detection_thread.start()
        self._listeners: list[Callable] = []
        self._listeners.append(
            vis.listen_event(
                EVENT_OBJECT_DETECTOR_SCAN.format(camera_identifier=camera_identifier),
                self.object_detection_queue,
            )
        )
        self._listeners.append(
            vis.listen_event(
                EVENT_SCAN_FRAMES.format(
                    camera_identifier=camera_identifier, scanner_name=OBJECT_DETECTOR
                ),
                self.handle_stop_scan,
            )
        )
        self._listeners.append(
            vis.register_signal_handler(TNS_SIGNAL_SHUTDOWN, self.stop)
        )

        self._scan_on_motion_only = self._config[CONFIG_CAMERAS][
            self._camera.identifier
        ][CONFIG_SCAN_ON_MOTION_ONLY]
        if self.tripwire is not None:
            # Tripwire runs independently of motion detection (ONVIF / MOG2).
            if self._scan_on_motion_only:
                self._logger.info(
                    "Tripwire active for %s; running object detection "
                    "independently of motion detector",
                    camera_identifier,
                )
            self._scan_on_motion_only = False
        elif self.scan_on_motion_only:
            try:
                vis.get_registered_domain(MOTION_DETECTOR_DOMAIN, camera_identifier)
            except DomainNotRegisteredError:
                self._logger.warning(
                    "scan_on_motion_only is enabled but no motion detector is "
                    "configured. Disabling scan_on_motion_only"
                )
                self._scan_on_motion_only = False

        vis.add_entity(
            component,
            ObjectDetectedBinarySensorFoV(vis, self._camera),
            DOMAIN,
            camera_identifier,
        )
        vis.add_entity(
            component,
            ObjectDetectorFPSSensor(vis, self, self._camera),
            DOMAIN,
            camera_identifier,
        )

    def __post_init__(self, *args, **kwargs):
        """Post init hook."""
        self._vis.register_domain(DOMAIN, self._camera_identifier, self)

    def concat_labels(self) -> list[Filter]:
        """Return a concatenated list of global filters + all filters in each zone."""
        zone_filters = []
        for zone in self.zones:
            zone_filters += list(zone.object_filters.values())

        return list(self.object_filters.values()) + zone_filters

    def filter_fov(
        self, shared_frame: SharedFrame, objects: list[DetectedObject]
    ) -> None:
        """Filter field of view."""
        objects_in_fov = []
        for obj in objects:
            if self.object_filters.get(obj.label) and self.object_filters[
                obj.label
            ].filter_object(obj):
                obj.relevant = True
                objects_in_fov.append(obj)

                if self.object_filters[obj.label].trigger_event_recording:
                    obj.trigger_event_recording = True
                self.object_filters[obj.label].should_store(obj)

        self._objects_in_fov_setter(shared_frame, objects_in_fov)
        if self._config[CONFIG_CAMERAS][self._camera.identifier][
            CONFIG_LOG_ALL_OBJECTS
        ]:
            self._logger.debug(
                "All objects: %s",
                [obj.formatted for obj in objects],
            )
        else:
            self._logger.debug(
                "Objects: %s", [obj.formatted for obj in self.objects_in_fov]
            )

    @property
    def objects_in_fov(self):
        """Return all objects in field of view."""
        return self._objects_in_fov

    def _insert_object(
        self, obj: DetectedObject, snapshot_path: str | None, zone=None
    ) -> None:
        """Insert object into database."""
        with self._storage.get_session() as session:
            stmt = insert(Objects).values(
                camera_identifier=self._camera.identifier,
                label=obj.label,
                confidence=obj.confidence,
                width=obj.rel_width,
                height=obj.rel_height,
                x1=obj.rel_x1,
                y1=obj.rel_y1,
                x2=obj.rel_x2,
                y2=obj.rel_y2,
                snapshot_path=snapshot_path,
                zone=zone,
            )
            session.execute(stmt)
            session.commit()

    def _insert_objects(
        self, shared_frame: SharedFrame, objects: list[DetectedObject]
    ) -> None:
        """Insert objects into database."""
        for obj in objects:
            if obj.store:
                snapshot_path = None
                if shared_frame:
                    snapshot_path = self._save_snapshot(shared_frame, obj)
                self._insert_object(obj, snapshot_path)
                self._vis.dispatch_event(
                    EVENT_CAMERA_EVENT_DB_OPERATION.format(
                        camera_identifier=self._camera.identifier,
                        domain=DOMAIN,
                        operation=INSERT,
                    ),
                    EventCameraEventData(
                        camera_identifier=self._camera.identifier,
                        domain=DOMAIN,
                        operation=INSERT,
                        data=obj,
                    ),
                )

    def _save_snapshot(self, shared_frame: SharedFrame, obj: DetectedObject) -> str:
        """Save a snapshot and update the latest snapshot file and entity."""
        frame = self._camera.build_snapshot_frame(
            shared_frame,
            zoom_coordinates=(obj.rel_x1, obj.rel_y1, obj.rel_x2, obj.rel_y2),
            detected_object=obj,
        )
        snapshot_path = self._camera.write_snapshot(
            frame, SnapshotDomain.OBJECT_DETECTOR
        )
        self._camera.write_snapshot(
            frame, SnapshotDomain.OBJECT_DETECTOR, filename=LATEST_SNAPSHOT_FILENAME
        )
        self._latest_snapshot_entity.update_snapshot(frame, snapshot_path)
        return snapshot_path

    def _objects_in_fov_setter(
        self, shared_frame: SharedFrame | None, objects: list[DetectedObject]
    ) -> None:
        """Set objects in field of view."""
        if objects == self._objects_in_fov:
            return

        self._objects_in_fov = objects
        self._vis.dispatch_event(
            EVENT_OBJECTS_IN_FOV.format(camera_identifier=self._camera.identifier),
            EventDetectedObjectsData(
                camera_identifier=self._camera.identifier,
                shared_frame=shared_frame,
                objects=objects,
            ),
        )

    def filter_zones(
        self, shared_frame: SharedFrame, objects: list[DetectedObject]
    ) -> None:
        """Filter all zones."""
        for zone in self.zones:
            zone.filter_zone(shared_frame, objects)
            self._logger.debug(
                "Objects in zone %s: %s",
                zone.name,
                [obj.formatted for obj in zone.objects_in_zone],
            )

    @abstractmethod
    def preprocess(self, frame):
        """Perform preprocessing of frame before running detection."""

    def _dispatch_scanner_result(self, camera_identifier: str) -> None:
        """Notify NVR result queue immediately so scanner_results never stalls."""
        self._vis.dispatch_event(
            EVENT_OBJECT_DETECTOR_RESULT.format(camera_identifier=camera_identifier),
            EventObjectDetectorScannerResult(
                camera_identifier=camera_identifier,
                objects=self.objects_in_fov,
            ),
            store=False,
        )

    def _set_scan_stage(self, stage: str) -> None:
        """Record the active object detection pipeline stage for diagnostics."""
        self._scan_stage = stage
        self._scan_stage_started_at = time.monotonic()

    def scan_diagnostics(self) -> str:
        """Return compact runtime timing and queue diagnostics for NVR timeouts."""
        elapsed = max(0.0, time.monotonic() - self._scan_stage_started_at)
        try:
            q_size = self.object_detection_queue.qsize()
        except Exception:  # noqa: BLE001
            q_size = -1
        return (
            f"stage={self._scan_stage} elapsed={elapsed:.2f}s od_q={q_size} "
            f"age={self._last_frame_age_s:.2f}s "
            f"last_preproc={self._last_preproc_s:.2f}s "
            f"last_infer={self._last_infer_s:.2f}s "
            f"last_post={self._last_post_s:.2f}s "
            f"last_store={self._last_store_s:.2f}s"
        )

    def _object_detection(self) -> None:
        """Object detection thread."""
        while not self._kill_received:
            try:
                frame_to_scan = self.object_detection_queue.get(timeout=1)
            except Empty:
                continue

            shared_frame = frame_to_scan.data.shared_frame
            frame_time = time.time()
            max_frame_age = self._config[CONFIG_CAMERAS][
                shared_frame.camera_identifier
            ][CONFIG_MAX_FRAME_AGE]
            frame_age = frame_time - shared_frame.capture_time
            self._last_frame_age_s = max(0.0, frame_age)
            if frame_age > max_frame_age:
                self._logger.debug(f"Frame is {frame_age} seconds old. Discarding")
                self._dispatch_scanner_result(shared_frame.camera_identifier)
                continue

            self._active_frame_deadline = shared_frame.capture_time + max_frame_age
            try:
                self._detect(shared_frame, frame_time)
            except Exception:  # noqa: BLE001
                self._logger.exception(
                    "Error during object detection for camera %s",
                    shared_frame.camera_identifier,
                )
                self._dispatch_scanner_result(shared_frame.camera_identifier)
            finally:
                self._active_frame_deadline = None
                self._set_scan_stage("idle")

        self._logger.debug("Object detection thread stopped")

    def _run_tripwire(
        self, objects: list[DetectedObject], shared_frame: SharedFrame
    ) -> None:
        """Track crossings on raw detector output and persist their evidence.

        Fed only by tripwire label + its own confidence floor so the tripwire
        never depends on the camera's labels[] settings. Snapshots and event
        rows are written here at the crossing moment; only recording requests
        go to the NVR.
        """
        tripwire = self.tripwire
        if tripwire is None:
            return
        tw_label = tripwire.label.lower()
        low_conf = tripwire.low_confidence
        tripwire_objects = [
            obj
            for obj in objects
            if str(getattr(obj, "label", "")).lower() == tw_label
            and float(getattr(obj, "confidence", 0.0)) >= low_conf
        ]
        tripwire.update(tripwire_objects, shared_frame=shared_frame)
        captures = tripwire.consume_pending_crossings()
        if not captures or self._tripwire_capture is None:
            return
        for request in self._tripwire_capture.process(captures):
            self.tripwire_recording_requests.put(request)

    def _detect(self, shared_frame: SharedFrame, frame_time: float):
        """Perform object detection and publish data."""
        self._set_scan_stage("preproc")
        decoded_frame = self._camera.shared_frames.get_decoded_frame_rgb(shared_frame)
        if self._mask:
            apply_mask(decoded_frame, self._mask_image)
        preprocessed_frame = self.preprocess(decoded_frame)
        preproc_s = max(time.time() - frame_time, 1e-6)
        self._last_preproc_s = preproc_s
        self._preproc_fps.append(1 / preproc_s)

        self._set_scan_stage("infer")
        infer_started = time.time()
        objects = self.return_objects(preprocessed_frame)
        if objects is None:
            self._dispatch_scanner_result(shared_frame.camera_identifier)
            return

        self._pace.looked(shared_frame.capture_time)
        infer_s = max(time.time() - infer_started, 1e-6)
        self._last_infer_s = infer_s
        self._inference_fps.append(1 / infer_s)

        self._set_scan_stage("post")
        post_started = time.time()
        self.filter_fov(shared_frame, objects)
        self.filter_zones(shared_frame, objects)
        if self.tripwire is not None:
            self._run_tripwire(objects, shared_frame)
        post_s = max(time.time() - post_started, 1e-6)
        self._last_post_s = post_s

        # Notify NVR before writing snapshots / DB rows so disk or PostgreSQL
        # latency cannot stall scanner_results().
        self._dispatch_scanner_result(shared_frame.camera_identifier)

        self._set_scan_stage("store")
        store_started = time.time()
        self._insert_objects(shared_frame, objects)
        store_s = max(time.time() - store_started, 1e-6)
        self._last_store_s = store_s

        total_scan_s = preproc_s + infer_s + post_s
        if (
            total_scan_s >= _SLOW_SCAN_WARN_SECONDS
            or store_s >= _SLOW_SCAN_WARN_SECONDS
        ):
            self._logger.warning(
                "Slow object detection scan for %s: preproc=%.2fs infer=%.2fs "
                "post=%.2fs store=%.2fs age=%.2fs",
                shared_frame.camera_identifier,
                preproc_s,
                infer_s,
                post_s,
                store_s,
                self._last_frame_age_s,
            )

        elapsed = max(time.time() - infer_started, 1e-6)
        self._theoretical_max_fps.append(1 / elapsed)

    @abstractmethod
    def return_objects(self, frame) -> list[DetectedObject] | None:
        """Perform object detection."""

    @property
    def fps(self):
        """Return object detector fps."""
        return self._config[CONFIG_CAMERAS][self._camera_identifier][CONFIG_FPS]

    @property
    def slow_detection(self) -> SlowDetection | None:
        """Return if fewer pictures are looked at than needed."""
        return self._pace.judge(float(self.fps), counts=self.tripwire is not None)

    @property
    def scan_on_motion_only(self):
        """Return if scanning should only be done when there is motion."""
        return self._scan_on_motion_only

    @property
    def mask(self):
        """Return object detection mask."""
        return self._mask

    @property
    def min_confidence(self) -> float:
        """Return the minimum confidence of all tracked labels."""
        return self._min_confidence

    @staticmethod
    def _avg_fps(fps_deque: deque):
        """Calculate the average fps from a deuqe of measurements."""
        if fps_deque:
            return round(sum(fps_deque) / len(fps_deque), 1)
        return 0

    @property
    def preproc_fps(self):
        """Return the image preprocessor average fps."""
        return self._avg_fps(self._preproc_fps)

    @property
    def inference_fps(self):
        """Return the detector inferenace average fps."""
        return self._avg_fps(self._inference_fps)

    @property
    def theoretical_max_fps(self):
        """Return the theoretical max average fps."""
        return self._avg_fps(self._theoretical_max_fps)

    def handle_stop_scan(self, event_data: Event[EventScanFrames]) -> None:
        """Handle event when stopping frame scans."""
        if event_data.data.scan is False:
            self._objects_in_fov_setter(None, [])
            for zone in self.zones:
                zone.objects_in_zone_setter(None, [])

    def result_failed_callback(self):
        """Detector result failed callback.

        Called when the NVR component does not receive a result from the object
        detector.
        """

    def unload(self) -> None:
        """Unload object detector."""
        for unsubscribe in self._listeners:
            unsubscribe()
        self.stop()

    def stop(self) -> None:
        """Stop object detector."""
        self._kill_received = True
        self._object_detection_thread.stop()
        self._object_detection_thread.join(timeout=5)
        if self._object_detection_thread.is_alive():
            self._logger.warning("Object detection thread did not stop in time")
