"""Sensor that represents NVR state of operation."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

from tns.domains.camera.entity.sensor import CameraSensor

from .const import EVENT_OPERATION_STATE

if TYPE_CHECKING:
    from tns import Event, TNS
    from tns.components.nvr.nvr import EventOperationState

    from .nvr import NVR

MIN_OPERATION_STATE_INTERVAL_SECONDS = 2.0


class OperationStateSensor(CameraSensor):
    """Entity that shows the current state of operation for nvr."""

    def __init__(
        self,
        vis: TNS,
        nvr: NVR,
    ) -> None:
        super().__init__(vis, nvr.camera)
        self.nvr = nvr

        self.entity_category = "diagnostic"
        self.object_id = f"{nvr.camera.identifier}_operation_state"
        self.name = f"{nvr.camera.name} Operation State"
        self._last_published_state: str | None = None
        self._last_published_attributes: dict[Any, Any] | None = None
        self._last_non_recording_broadcast_monotonic: float | None = None
        self._min_state_interval: float = MIN_OPERATION_STATE_INTERVAL_SECONDS

    def setup(self) -> None:
        """Set up event listener."""
        self._event_listeners.append(
            self._vis.listen_event(
                EVENT_OPERATION_STATE.format(
                    camera_identifier=self.nvr.camera.identifier
                ),
                self.handle_event,
            )
        )

    def set_state(self) -> None:
        """Publish state with dedup and 2s non-recording WS throttle."""
        if self.vis is None:
            super().set_state()
            return

        current_attrs = dict(self.attributes)
        if (
            self.state == self._last_published_state
            and current_attrs == self._last_published_attributes
        ):
            return

        now = time.monotonic()
        entering_recording = self.state == "recording"
        leaving_recording = (
            self._last_published_state == "recording" and self.state != "recording"
        )
        if (
            not entering_recording
            and not leaving_recording
            and self._last_non_recording_broadcast_monotonic is not None
            and (now - self._last_non_recording_broadcast_monotonic)
            < self._min_state_interval
        ):
            return

        if not entering_recording:
            self._last_non_recording_broadcast_monotonic = now

        self._last_published_state = self.state
        self._last_published_attributes = current_attrs
        super().set_state()

    def flush_if_due(self) -> None:
        """Publish pending non-recording state once the 2s throttle window elapses."""
        if (
            self._last_published_state is not None
            and (
                self._state != self._last_published_state
                or dict(self.attributes) != self._last_published_attributes
            )
        ):
            self.set_state()

    def handle_event(self, event_data: Event[EventOperationState]) -> None:
        """Update sensor state."""
        self._state = (
            event_data.data.operation_state.value
            if event_data.data.operation_state
            else "unknown"
        )
        self.set_state()
