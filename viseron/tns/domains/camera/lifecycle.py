"""Per-camera lifecycle state machine and manager.

Provides one locked, deterministic state machine per camera with ordered
``10 -> 60`` attach / ``60 -> 10`` detach phases, per-attachment fault isolation
(``RUNNING_DEGRADED``), and safe ``0``/``1``/``N`` hot-add / edit / retry /
remove coordination.

The module carries no hardcoded camera IDs, counts, vendor names, or component
names: attachments and their order come from a
:class:`~tns.lifecycle_contract.ComponentAttachmentRegistry`, and state is driven
by callers (the real camera wiring reflects reality; synthetic tests exercise the
full attach/detach machinery).
"""

from __future__ import annotations

import logging
import threading
import time
from enum import Enum
from typing import TYPE_CHECKING, Any

from tns.lifecycle_contract import (
    AttachmentHealth,
    AttachmentStatus,
    ComponentAttachmentRegistry,
    ResourceBudget,
)

if TYPE_CHECKING:
    from tns.lifecycle_contract import CameraAttachment

LOGGER = logging.getLogger(__name__)


class CameraState(Enum):
    """Lifecycle state of a single camera."""

    REGISTERED = "registered"
    STARTING = "starting"
    RUNNING = "running"
    RECORDING_ONLY = "recording_only"
    IDLE = "idle"
    RUNNING_DEGRADED = "running_degraded"
    RETRYING = "retrying"
    STOPPING = "stopping"
    STOPPED = "stopped"
    FAILED = "failed"
    REMOVED = "removed"


class InvalidCameraTransitionError(RuntimeError):
    """Raised when an illegal camera state transition is attempted."""


# Allowed transitions. ``force=True`` bypasses this map for emergency teardown.
ALLOWED_TRANSITIONS: dict[CameraState, frozenset[CameraState]] = {
    CameraState.REGISTERED: frozenset(
        {CameraState.STARTING, CameraState.STOPPED, CameraState.REMOVED}
    ),
    CameraState.STARTING: frozenset(
        {
            CameraState.RUNNING,
            CameraState.RUNNING_DEGRADED,
            CameraState.RECORDING_ONLY,
            CameraState.IDLE,
            CameraState.FAILED,
            CameraState.STOPPING,
        }
    ),
    CameraState.RUNNING: frozenset(
        {
            CameraState.RUNNING_DEGRADED,
            CameraState.RECORDING_ONLY,
            CameraState.IDLE,
            CameraState.RETRYING,
            CameraState.STOPPING,
            CameraState.FAILED,
        }
    ),
    CameraState.RECORDING_ONLY: frozenset(
        {
            CameraState.RUNNING,
            CameraState.RUNNING_DEGRADED,
            CameraState.IDLE,
            CameraState.RETRYING,
            CameraState.STOPPING,
            CameraState.FAILED,
        }
    ),
    CameraState.IDLE: frozenset(
        {
            CameraState.STARTING,
            CameraState.RUNNING,
            CameraState.RUNNING_DEGRADED,
            CameraState.RECORDING_ONLY,
            CameraState.STOPPING,
            CameraState.FAILED,
        }
    ),
    CameraState.RUNNING_DEGRADED: frozenset(
        {
            CameraState.RUNNING,
            CameraState.RECORDING_ONLY,
            CameraState.IDLE,
            CameraState.RETRYING,
            CameraState.STOPPING,
            CameraState.FAILED,
        }
    ),
    CameraState.RETRYING: frozenset(
        {
            CameraState.STARTING,
            CameraState.RUNNING,
            CameraState.RUNNING_DEGRADED,
            CameraState.RECORDING_ONLY,
            CameraState.FAILED,
            CameraState.STOPPING,
        }
    ),
    CameraState.STOPPING: frozenset({CameraState.STOPPED, CameraState.FAILED}),
    CameraState.STOPPED: frozenset(
        {CameraState.STARTING, CameraState.REGISTERED, CameraState.REMOVED}
    ),
    CameraState.FAILED: frozenset(
        {
            CameraState.STARTING,
            CameraState.RETRYING,
            CameraState.STOPPING,
            CameraState.STOPPED,
            CameraState.REMOVED,
        }
    ),
    CameraState.REMOVED: frozenset(),
}


class CameraLifecycleController:
    """One locked, deterministic state machine for a single camera."""

    def __init__(
        self,
        camera_identifier: str,
        vis: Any,
        registry: ComponentAttachmentRegistry,
    ) -> None:
        self._camera_identifier = camera_identifier
        self._vis = vis
        self._registry = registry
        self._lock = threading.RLock()
        self._state = CameraState.REGISTERED
        self._last_error: str | None = None
        self._retry_count = 0
        self.attachments: dict[str, AttachmentHealth] = {}
        self._attached_order: list[CameraAttachment] = []
        self._instances: dict[str, CameraAttachment] = {}
        self._budgets: dict[str, ResourceBudget] = {}
        self._updated_at = time.time()

    @property
    def camera_identifier(self) -> str:
        """Return this controller's camera identifier."""
        return self._camera_identifier

    @property
    def state(self) -> CameraState:
        """Return the current camera state."""
        with self._lock:
            return self._state

    @property
    def retry_count(self) -> int:
        """Return the current retry count."""
        with self._lock:
            return self._retry_count

    @property
    def last_error(self) -> str | None:
        """Return the last recorded error string, if any."""
        with self._lock:
            return self._last_error

    def transition(self, new_state: CameraState, *, force: bool = False) -> None:
        """Transition to ``new_state``, validating unless ``force`` is set."""
        with self._lock:
            if new_state == self._state:
                self._updated_at = time.time()
                return
            if not force and new_state not in ALLOWED_TRANSITIONS.get(
                self._state, frozenset()
            ):
                raise InvalidCameraTransitionError(
                    f"{self._camera_identifier}: illegal transition "
                    f"{self._state.value} -> {new_state.value}"
                )
            self._state = new_state
            self._updated_at = time.time()

    def _effective_cfg(self, config: dict[str, Any] | None) -> dict[str, Any]:
        return config if isinstance(config, dict) else {}

    def start(
        self,
        camera: Any,
        config: dict[str, Any] | None = None,
        *,
        target_state: CameraState = CameraState.RUNNING,
    ) -> CameraState:
        """Attach all registered attachments ascending by phase.

        Optional attachment failures are isolated (``RUNNING_DEGRADED``); a
        required attachment failure rolls back already-attached phases in reverse
        order and transitions to ``FAILED``.
        """
        effective_cfg = self._effective_cfg(config)
        with self._lock:
            self.transition(CameraState.STARTING)
            attachments = self._registry.build_start_order(self._camera_identifier)
            self._attached_order = []
            self._instances = {}
            degraded = False

            for attachment in attachments:
                health = AttachmentHealth(
                    name=attachment.name,
                    domain=attachment.domain,
                    phase=attachment.phase,
                    status=AttachmentStatus.ATTACHING,
                    optional=attachment.optional,
                )
                self.attachments[attachment.name] = health
                self._instances[attachment.name] = attachment
                try:
                    attachment.attach(camera, effective_cfg)
                except Exception as err:  # noqa: BLE001
                    health.status = AttachmentStatus.DEGRADED
                    health.error = str(err)
                    health.updated_at = time.time()
                    if attachment.optional:
                        degraded = True
                        LOGGER.warning(
                            "Optional attachment %s degraded on %s: %s",
                            attachment.name,
                            self._camera_identifier,
                            err,
                        )
                        continue
                    self._last_error = (
                        f"required attachment {attachment.name} failed: {err}"
                    )
                    LOGGER.error(
                        "Required attachment %s failed on %s; rolling back: %s",
                        attachment.name,
                        self._camera_identifier,
                        err,
                    )
                    self._rollback(camera)
                    self.transition(CameraState.FAILED, force=True)
                    return self._state
                else:
                    health.status = AttachmentStatus.ATTACHED
                    health.error = None
                    health.updated_at = time.time()
                    self._attached_order.append(attachment)
                    # Capture the attachment's declared budget so whoever wires
                    # its frame subscription applies the right backpressure
                    # (the budget is data from the attachment, never per-component
                    # branching here).
                    try:
                        self._budgets[attachment.name] = attachment.resource_budget(
                            effective_cfg
                        )
                    except Exception:  # noqa: BLE001
                        self._budgets[attachment.name] = ResourceBudget()

            final_state = CameraState.RUNNING_DEGRADED if degraded else target_state
            self.transition(final_state, force=True)
            return self._state

    def _rollback(self, camera: Any) -> None:
        """Detach already-attached attachments in strict reverse phase order."""
        for attachment in reversed(self._attached_order):
            self._safe_detach(camera, attachment)
        self._attached_order = []

    def reconfigure_attachment(
        self,
        name: str,
        camera: Any,
        new_cfg: dict[str, Any],
        *,
        reset: bool = False,
    ) -> None:
        """Reconfigure one attachment in place, isolating errors to it."""
        with self._lock:
            attachment = self._instances.get(name)
            health = self.attachments.get(name)
            if attachment is None:
                return
            try:
                attachment.reconfigure(camera, self._effective_cfg(new_cfg))
                if reset:
                    attachment.reset_state(camera)
            except Exception as err:  # noqa: BLE001
                if health is not None:
                    health.status = AttachmentStatus.DEGRADED
                    health.error = str(err)
                    health.updated_at = time.time()
                self._maybe_degrade()
                LOGGER.warning(
                    "Reconfigure of %s on %s failed: %s",
                    name,
                    self._camera_identifier,
                    err,
                )
            else:
                if health is not None:
                    health.status = AttachmentStatus.ATTACHED
                    health.error = None
                    health.updated_at = time.time()

    def _maybe_degrade(self) -> None:
        if self._state in (CameraState.RUNNING, CameraState.RECORDING_ONLY):
            self.transition(CameraState.RUNNING_DEGRADED, force=True)

    def enter_idle(self, camera: Any) -> None:
        """Enter idle, resetting stateful attachment timers/counters."""
        with self._lock:
            for attachment in self._attached_order:
                self._safe_reset(camera, attachment)
            self.transition(CameraState.IDLE, force=True)

    def wake(self, camera: Any, config: dict[str, Any] | None = None) -> None:
        """Wake from idle, resetting stateful attachments so timers are clean."""
        with self._lock:
            for attachment in self._attached_order:
                self._safe_reset(camera, attachment)
            target = (
                CameraState.RUNNING_DEGRADED
                if any(
                    h.status == AttachmentStatus.DEGRADED
                    for h in self.attachments.values()
                )
                else CameraState.RUNNING
            )
            self.transition(target, force=True)

    def stop(self, camera: Any, *, timeout_per_phase: float = 10.0) -> CameraState:
        """Detach attachments in strict reverse phase order (``60 -> 10``)."""
        with self._lock:
            if self._state in (CameraState.STOPPED, CameraState.REMOVED):
                return self._state
            self.transition(CameraState.STOPPING, force=True)
            for attachment in reversed(self._attached_order):
                self._safe_detach(camera, attachment)
            self._attached_order = []
            self.transition(CameraState.STOPPED, force=True)
            return self._state

    def _safe_detach(self, camera: Any, attachment: CameraAttachment) -> None:
        try:
            attachment.detach(camera)
        except Exception as err:  # noqa: BLE001
            LOGGER.warning(
                "Error detaching %s on %s (continuing teardown): %s",
                attachment.name,
                self._camera_identifier,
                err,
            )
        else:
            health = self.attachments.get(attachment.name)
            if health is not None:
                health.status = AttachmentStatus.DETACHED
                health.updated_at = time.time()

    def _safe_reset(self, camera: Any, attachment: CameraAttachment) -> None:
        try:
            attachment.reset_state(camera)
        except Exception as err:  # noqa: BLE001
            LOGGER.debug(
                "reset_state of %s on %s raised: %s",
                attachment.name,
                self._camera_identifier,
                err,
            )

    def budget_for(self, name: str) -> ResourceBudget | None:
        """Return the captured ResourceBudget for an attached attachment."""
        with self._lock:
            return self._budgets.get(name)

    def apply_backpressure(
        self,
        name: str,
        *,
        frames_in: int | None = None,
        frames_dropped: int | None = None,
        last_latency_ms: float | None = None,
        restarts: int | None = None,
        degraded: bool = False,
    ) -> None:
        """Fold backpressure telemetry into an attachment's health record.

        Surfaces live drop/latency counters through ``/system/health``. Sustained
        overload (``degraded=True``) flips only that attachment to ``DEGRADED``
        and the camera to ``RUNNING_DEGRADED`` — siblings are untouched.
        """
        with self._lock:
            health = self.attachments.get(name)
            if health is None:
                return
            if frames_in is not None:
                health.frames_in = frames_in
            if frames_dropped is not None:
                health.frames_dropped = frames_dropped
            if last_latency_ms is not None:
                health.last_latency_ms = last_latency_ms
            if restarts is not None:
                health.restarts = restarts
            health.updated_at = time.time()
            if degraded:
                health.status = AttachmentStatus.DEGRADED
                self._maybe_degrade()

    def note_retry(self) -> int:
        """Increment and return the retry counter and move to ``RETRYING``."""
        with self._lock:
            self._retry_count += 1
            self.transition(CameraState.RETRYING, force=True)
            return self._retry_count

    def snapshot(self) -> dict[str, Any]:
        """Return a cheap read-only snapshot for health/diagnostics."""
        with self._lock:
            return {
                "state": self._state.name,
                "retry_count": self._retry_count,
                "last_error": self._last_error,
                "updated_at": self._updated_at,
                "attachments": [
                    {
                        "name": h.name,
                        "domain": h.domain,
                        "phase": h.phase,
                        "status": h.status.name,
                        "error": h.error,
                        "optional": h.optional,
                        "frames_in": h.frames_in,
                        "frames_dropped": h.frames_dropped,
                        "last_latency_ms": h.last_latency_ms,
                        "restarts": h.restarts,
                    }
                    for h in sorted(
                        self.attachments.values(), key=lambda x: (x.phase, x.name)
                    )
                ],
            }


class CameraLifecycleManager:
    """Dynamic registry of per-camera lifecycle controllers (``0``/``1``/``N``)."""

    def __init__(
        self, vis: Any, registry: ComponentAttachmentRegistry | None = None
    ) -> None:
        self._vis = vis
        self._registry = registry or ComponentAttachmentRegistry()
        self._lock = threading.RLock()
        self._controllers: dict[str, CameraLifecycleController] = {}

    @property
    def registry(self) -> ComponentAttachmentRegistry:
        """Return the shared attachment registry."""
        return self._registry

    def ensure_controller(self, cam_id: str) -> CameraLifecycleController:
        """Return the controller for ``cam_id``, creating it if absent."""
        with self._lock:
            controller = self._controllers.get(cam_id)
            if controller is None:
                controller = CameraLifecycleController(
                    cam_id, self._vis, self._registry
                )
                self._controllers[cam_id] = controller
            return controller

    def get(self, cam_id: str) -> CameraLifecycleController | None:
        """Return the controller for ``cam_id`` or ``None``."""
        with self._lock:
            return self._controllers.get(cam_id)

    def set_state(
        self, cam_id: str, state: CameraState, *, force: bool = True
    ) -> None:
        """Reflect a camera state (ensures a controller exists).

        Defaults to ``force=True`` because the real camera wiring reports reality
        rather than enforcing the strict machine (which tests exercise directly).
        """
        self.ensure_controller(cam_id).transition(state, force=force)

    def remove(self, cam_id: str) -> None:
        """Stop (if active) and remove a camera's controller; mark ``REMOVED``."""
        with self._lock:
            controller = self._controllers.pop(cam_id, None)
        if controller is None:
            return
        if controller.state not in (CameraState.STOPPED, CameraState.REMOVED):
            try:
                controller.stop(None)
            except Exception as err:  # noqa: BLE001
                LOGGER.debug("Error stopping controller %s on remove: %s", cam_id, err)
        controller.transition(CameraState.REMOVED, force=True)

    def stop_all(self) -> None:
        """Stop every controller over a snapshot (safe against concurrent removes)."""
        with self._lock:
            controllers = list(self._controllers.values())
        for controller in controllers:
            try:
                controller.stop(None)
            except Exception as err:  # noqa: BLE001
                LOGGER.debug(
                    "Error stopping controller %s: %s",
                    controller.camera_identifier,
                    err,
                )

    def snapshot_all(self) -> dict[str, dict[str, Any]]:
        """Return a read-only snapshot of every controller."""
        with self._lock:
            controllers = dict(self._controllers)
        return {cam_id: ctrl.snapshot() for cam_id, ctrl in controllers.items()}
