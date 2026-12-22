"""Component-agnostic per-camera attachment lifecycle contract.

Defines the generic primitives every backend component and future plugin uses to
participate in a camera's lifecycle: ordered start/stop phases, a health record,
a per-attachment concurrency budget, namespaced capability tokens, the
``CameraAttachment`` protocol, and a thread-safe registry of attachment factories.

This module MUST stay free of any specific component/camera/vendor name. Phase
constants map *kinds* of work to an order; the concrete components that run in
each phase register themselves elsewhere.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import threading
import time
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

if TYPE_CHECKING:
    from collections.abc import Callable, Hashable

# Ordered lifecycle phases. Attachments start ascending (media first, publishers
# last) and stop in the exact reverse order. Values leave gaps so future kinds of
# work can slot between existing phases without renumbering.
PHASE_MEDIA = 10
PHASE_STORAGE_STREAM = 20
PHASE_DEVICE_CONTROL = 30
PHASE_ANALYZERS = 40
PHASE_ORCHESTRATOR = 50
PHASE_PUBLISHERS = 60


class AttachmentStatus(Enum):
    """Lifecycle status of a single attachment on one camera."""

    DETACHED = "detached"
    ATTACHING = "attaching"
    ATTACHED = "attached"
    DEGRADED = "degraded"
    DETACHING = "detaching"


@dataclass
class AttachmentHealth:
    """Single stable health record for one attachment on one camera.

    The telemetry counters default to ``0``/``0.0`` and are only mutated by the
    backpressure layer; defining them here keeps this the one health type so
    later waves add behavior, not new types.
    """

    name: str
    domain: str
    phase: int
    status: AttachmentStatus
    error: str | None = None
    updated_at: float = field(default_factory=time.time)
    optional: bool = True
    frames_in: int = 0
    frames_dropped: int = 0
    last_latency_ms: float = 0.0
    restarts: int = 0


@dataclass(frozen=True)
class ResourceBudget:
    """Per-attachment concurrency contract consumed by the backpressure layer.

    Attachments declare how many frames may be in flight, whether stale frames
    should be dropped, and the drop policy when the queue is full. Carrying this
    on the contract means backpressure is declared per attachment, never
    hardcoded per component.
    """

    max_frames_in_flight: int = 1
    max_latency_ms: float | None = None
    drop_policy: str = "drop_oldest"
    cpu_weight: float = 1.0

    @classmethod
    def unlimited(cls) -> ResourceBudget:
        """Return a budget that never drops (publishers/control attachments)."""
        return cls(max_frames_in_flight=0, max_latency_ms=None, drop_policy="block")


@runtime_checkable
class CameraAttachment(Protocol):
    """One component's participation in a single camera's lifecycle.

    Implementations are component-specific; this protocol stays generic. All
    hooks receive the effective (merged) camera config so an attachment never
    reaches back into global state.
    """

    name: str
    domain: str
    phase: int
    optional: bool

    def resource_key(self, effective_cfg: dict[str, Any]) -> Hashable | None:
        """Return a shared-resource key (e.g. model weights) or ``None``."""
        ...

    def resource_budget(self, effective_cfg: dict[str, Any]) -> ResourceBudget:
        """Return this attachment's concurrency budget (generic default)."""
        ...

    def capabilities(self, effective_cfg: dict[str, Any]) -> frozenset[str]:
        """Return namespaced capability tokens this attachment provides/requires."""
        ...

    def attach(self, camera: Any, effective_cfg: dict[str, Any]) -> None:
        """Start this attachment for the given camera."""
        ...

    def reconfigure(self, camera: Any, new_cfg: dict[str, Any]) -> None:
        """Apply a new config to this attachment in place."""
        ...

    def reset_state(self, camera: Any) -> None:
        """Clear stateful timers/counters so they never misfire across gaps."""
        ...

    def detach(self, camera: Any) -> None:
        """Stop this attachment. Must be idempotent."""
        ...


class ComponentAttachmentRegistry:
    """Thread-safe registry of attachment factories keyed by attachment name.

    Returns attachments ordered by ``(phase, name)`` for start and reversed for
    stop, and can answer which attachment provides a given capability without
    hardcoding component names.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._factories: dict[str, Callable[[str], CameraAttachment]] = {}
        self._meta: dict[str, tuple[int, str, frozenset[str]]] = {}

    def register(
        self,
        name: str,
        factory: Callable[[str], CameraAttachment],
        *,
        phase: int,
        domain: str,
        capabilities: frozenset[str] | None = None,
        allow_override: bool = False,
    ) -> None:
        """Register an attachment factory.

        Raises ``ValueError`` on a conflicting re-registration unless
        ``allow_override`` is set.
        """
        with self._lock:
            if name in self._factories and not allow_override:
                raise ValueError(f"Attachment already registered: {name}")
            self._factories[name] = factory
            self._meta[name] = (int(phase), str(domain), capabilities or frozenset())

    def unregister(self, name: str) -> None:
        """Remove an attachment factory. Safe if absent."""
        with self._lock:
            self._factories.pop(name, None)
            self._meta.pop(name, None)

    def _sorted_names(self) -> list[str]:
        return sorted(self._meta, key=lambda n: (self._meta[n][0], n))

    def build_start_order(self, camera_identifier: str) -> list[CameraAttachment]:
        """Build attachments for a camera ordered ascending by ``(phase, name)``."""
        with self._lock:
            names = self._sorted_names()
            factories = {n: self._factories[n] for n in names}
        return [factories[n](camera_identifier) for n in names]

    def build_stop_order(self, camera_identifier: str) -> list[CameraAttachment]:
        """Build attachments for a camera ordered descending (teardown order)."""
        return list(reversed(self.build_start_order(camera_identifier)))

    def names_in_order(self) -> list[str]:
        """Return registered attachment names ascending by ``(phase, name)``."""
        with self._lock:
            return self._sorted_names()

    def capabilities_index(self) -> dict[str, frozenset[str]]:
        """Return attachment name -> declared capability tokens."""
        with self._lock:
            return {name: meta[2] for name, meta in self._meta.items()}
