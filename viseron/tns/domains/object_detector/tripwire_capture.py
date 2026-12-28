"""Save tripwire crossing evidence the moment it happens, independent of recording.

For every crossing the tracker reports, the object-detector thread calls
``TripwireCaptureWriter.process`` which:

1. writes one proof snapshot per enabled kind folder from the crossing's own
   frame: the line (and its dashed extension in extended mode), the crosser
   highlighted in its IN (green) / OUT (red) colour, other people crossing in
   the same frame marked thinly in their own colour, everyone else faded;
2. inserts the ``tripwire_events`` row with ``recording_id`` NULL (a recording
   links the rows that fall inside its window afterwards);
3. returns a recording request for kinds whose "trigger event recording" is
   on; the NVR merges those into a recording start or extension.

Disk and database work runs on the shared bounded snapshot executor so a slow
disk or database never stalls detection, and each crossing is isolated: one
failed write never affects another crossing or camera.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
import itertools
import logging
import os
import threading
from typing import TYPE_CHECKING, Any

from tns.domains.camera.recordings_changed import announce_recordings_changed
from tns.domains.object_detector.const import EVENT_TRIPWIRE_CROSSING
from tns.domains.object_detector.tripwire import (
    LINE_MODE_EXTENDED,
    PendingCrossingCapture,
    effective_line,
)
from tns.events import EventData
from tns.helpers.platform import set_file_time, to_files_url

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from tns import TNS
    from tns.domains.object_detector.detected_object import DetectedObject

LOGGER = logging.getLogger(__name__)

TRIPWIRE_SNAPSHOT_PREFIX = "tw_"

_SEQ_LOCK = threading.Lock()
_SEQ = itertools.count(1)
_BBOX_MATCH_EPS = 1e-4


def tripwire_snapshot_filename(crossed_at: float, seq: int, direction: str) -> str:
    """``tw_<epoch_ms>_<seq>_<in|out>.jpg`` (time first so names sort by time)."""
    return f"{TRIPWIRE_SNAPSHOT_PREFIX}{round(crossed_at * 1000)}_{seq}_{direction}.jpg"


def _next_seq() -> int:
    with _SEQ_LOCK:
        return next(_SEQ)


@dataclass
class TripwireCrossingEventData(EventData):
    """Websocket notice that a crossing was saved.

    The UI refreshes counters from it, and the live tile shows the saved
    evidence snapshot (the same file Recordings lists) as a pop-up.
    """

    camera_identifier: str
    direction: str | None
    crossed_at: float
    snapshot_url: str | None = None
    filename: str | None = None
    seq: int | None = None

    def as_dict(self) -> dict[str, Any]:
        """Serialize for the websocket event stream."""
        return {
            "camera_identifier": self.camera_identifier,
            "direction": self.direction,
            "crossed_at": self.crossed_at,
            "snapshot_url": self.snapshot_url,
            "filename": self.filename,
            "seq": self.seq,
        }


@dataclass
class TripwireRecordingRequest:
    """Ask the NVR to start or extend a clip for one crossing."""

    kinds: list[str]
    direction: str | None
    timestamp: float
    shared_frame: Any = None
    objects: list[DetectedObject] = field(default_factory=list)


def resolve_snapshot_folder(camera: Any, kind: str) -> str | None:
    """Folder for an analytics kind's snapshots, via the event-type registry."""
    from tns.domains.events.registry import get_event_type_registry  # noqa: PLC0415

    registry = get_event_type_registry()
    normalized = registry.normalize_event_type(kind)
    spec = registry.get(normalized) if normalized else None
    if spec is None or not spec.supports_snapshots or not spec.storage_subdir:
        return None
    folder = getattr(camera, f"snapshots_{spec.storage_subdir}_folder", None)
    return folder if isinstance(folder, str) and folder else None


def _same_bbox(obj: Any, bbox: tuple[float, float, float, float]) -> bool:
    try:
        coords = (obj.rel_x1, obj.rel_y1, obj.rel_x2, obj.rel_y2)
        return all(
            abs(float(a) - b) < _BBOX_MATCH_EPS
            for a, b in zip(coords, bbox, strict=True)
        )
    except (AttributeError, TypeError, ValueError):
        return False


def render_crossing_snapshot(frame: Any, capture: PendingCrossingCapture) -> None:
    """Draw the line, context people, co-crossers and the crosser onto frame."""
    from tns.helpers import (  # noqa: PLC0415
        draw_co_crosser,
        draw_crossing_highlight,
        draw_faded_objects,
        draw_tripwire_line,
    )

    height, width = frame.shape[:2]
    resolution = (width, height)
    if capture.line is not None:
        extended = (
            effective_line(capture.line, capture.line_mode)
            if capture.line_mode == LINE_MODE_EXTENDED
            else None
        )
        draw_tripwire_line(frame, capture.line, resolution, extended_line=extended)

    marked = [capture.crosser_bbox, *(bbox for bbox, _d in capture.co_crossers)]
    context = [
        obj
        for obj in capture.objects
        if not any(bbox is not None and _same_bbox(obj, bbox) for bbox in marked)
    ]
    if context:
        draw_faded_objects(frame, context, resolution=resolution)
    for bbox, direction in capture.co_crossers:
        draw_co_crosser(frame, bbox, direction, resolution=resolution)
    if capture.crosser_bbox is not None:
        draw_crossing_highlight(
            frame, capture.crosser_bbox, capture.direction, resolution=resolution
        )


class TripwireCaptureWriter:
    """Per-camera writer for crossing snapshots and event rows."""

    def __init__(
        self,
        camera: Any,
        get_session: Callable[[], Session] | None,
        logger: logging.Logger | None = None,
        *,
        vis: TNS | None = None,
    ) -> None:
        """Bind the camera (frames + folders) and the storage session factory."""
        self._camera = camera
        self._get_session = get_session
        self._logger = logger or LOGGER
        self._vis = vis

    def process(
        self, captures: list[PendingCrossingCapture]
    ) -> list[TripwireRecordingRequest]:
        """Persist every crossing; return recording requests for the NVR."""
        requests: list[TripwireRecordingRequest] = []
        for capture in captures:
            try:
                self._submit(capture)
            except Exception:  # noqa: BLE001
                self._logger.warning(
                    "Could not queue tripwire crossing evidence for %s",
                    getattr(self._camera, "identifier", "?"),
                    exc_info=True,
                )
            if capture.trigger_recording and capture.recording_kinds:
                requests.append(
                    TripwireRecordingRequest(
                        kinds=list(capture.recording_kinds),
                        direction=capture.direction,
                        timestamp=capture.timestamp,
                        shared_frame=capture.shared_frame,
                        objects=list(capture.objects),
                    )
                )
        return requests

    def _submit(self, capture: PendingCrossingCapture) -> None:
        from tns.domains.camera.recorder import (  # noqa: PLC0415
            _submit_thumbnail_future,
        )

        direction = capture.direction if capture.direction in ("in", "out") else None
        folders = [
            folder
            for folder in dict.fromkeys(
                resolve_snapshot_folder(self._camera, kind) for kind in capture.kinds
            )
            if folder
        ]
        seq = _next_seq() if direction else None
        filename = (
            tripwire_snapshot_filename(capture.timestamp, seq, direction)
            if direction and seq is not None
            else None
        )
        if (
            _submit_thumbnail_future(self._write, capture, folders, filename, seq)
            is None
        ):
            self._write(capture, folders, filename, seq)

    def _write(
        self,
        capture: PendingCrossingCapture,
        folders: list[str],
        filename: str | None,
        seq: int | None = None,
    ) -> None:
        camera_id = getattr(self._camera, "identifier", "?")
        if self._get_session is not None and capture.events:
            from tns.domains.camera.recorder import (  # noqa: PLC0415
                record_tripwire_events,
            )

            try:
                record_tripwire_events(
                    self._get_session,
                    camera_id,
                    None,
                    capture.events,
                    logger=self._logger,
                )
            except Exception:  # noqa: BLE001
                self._logger.warning(
                    "Tripwire event row failed for %s", camera_id, exc_info=True
                )

        saved_path = None
        if folders and filename and capture.shared_frame is not None:
            saved_path = self._write_snapshot(capture, folders, filename, camera_id)
        self._notify(capture, camera_id, saved_path, seq)

    def _notify(
        self,
        capture: PendingCrossingCapture,
        camera_id: str,
        saved_path: str | None = None,
        seq: int | None = None,
    ) -> None:
        if self._vis is None:
            return
        # The counter changes also if no picture could be saved
        announce_recordings_changed(self._vis, camera_id, "tripwire")
        try:
            self._vis.dispatch_event(
                EVENT_TRIPWIRE_CROSSING.format(camera_identifier=camera_id),
                TripwireCrossingEventData(
                    camera_identifier=camera_id,
                    direction=capture.direction,
                    crossed_at=capture.timestamp,
                    # Without the subpath: the browser adds its own base path.
                    snapshot_url=to_files_url("", saved_path) if saved_path else None,
                    filename=os.path.basename(saved_path) if saved_path else None,
                    seq=seq if saved_path else None,
                ),
                store=False,
            )
        except Exception:  # noqa: BLE001
            self._logger.debug("Tripwire crossing notice failed", exc_info=True)

    def _write_snapshot(
        self,
        capture: PendingCrossingCapture,
        folders: list[str],
        filename: str,
        camera_id: str,
    ) -> str | None:
        """Write the snapshot to every folder; return the first saved path."""
        try:
            frame = self._camera.shared_frames.get_decoded_frame_rgb(
                capture.shared_frame
            )
            render_crossing_snapshot(frame, capture)
        except Exception:  # noqa: BLE001
            self._logger.warning(
                "Tripwire snapshot render failed for %s", camera_id, exc_info=True
            )
            return None

        from tns.domains.camera.recorder import _write_jpeg_atomic  # noqa: PLC0415

        saved_path = None
        for folder in folders:
            path = os.path.join(folder, filename)
            try:
                if _write_jpeg_atomic(path, frame, self._logger):
                    set_file_time(path, capture.timestamp)
                    saved_path = saved_path or path
            except Exception:  # noqa: BLE001
                self._logger.warning(
                    "Tripwire snapshot write failed: %s", path, exc_info=True
                )
        if saved_path:
            self._improve_snapshot(capture, folders, filename)
        return saved_path

    def _improve_snapshot(
        self, capture: PendingCrossingCapture, folders: list[str], filename: str
    ) -> None:
        """Replace the proof with the same moment in HD, once it is recorded."""
        from tns.domains.camera.hd_picture import (  # noqa: PLC0415
            replace_picture,
            save_in_hd_later,
        )

        def write(frame: Any) -> None:
            render_crossing_snapshot(frame, capture)
            for folder in folders:
                replace_picture(os.path.join(folder, filename), frame, self._logger)

        save_in_hd_later(
            self._camera, capture.shared_frame, write, bbox=capture.crosser_bbox
        )
