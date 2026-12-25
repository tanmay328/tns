"""Extensible event-type registry.

Replaces the closed PostgreSQL ``triggertypes`` enum bottleneck with a dynamic,
plugin-friendly registry so future AI scenarios (``fighting``, ``door_open``,
``fall_detected``, custom customer plugins) plug in with zero DB migrations.

The registry is component-agnostic: built-in types are pre-registered on first
use, and any component or plugin may register/unregister its own types at
runtime. ``normalize_event_type`` accepts the legacy ``TriggerTypes`` enum,
uppercase PostgreSQL labels, or lowercase slugs and always returns the canonical
lowercase key.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import re
import threading

_SLUG_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")


@dataclass(frozen=True)
class EventTypeSpec:
    """Immutable description of one event/trigger type."""

    event_type: str
    display_name: str
    category: str  # "core" | "analytics" | "custom"
    storage_subdir: str | None = None
    source_component: str = ""
    supports_snapshots: bool = False
    supports_direction: bool = False
    default_enabled: bool = False


class EventTypeRegistry:
    """Thread-safe registry of :class:`EventTypeSpec` keyed by event type slug."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._specs: dict[str, EventTypeSpec] = {}

    def register(self, spec: EventTypeSpec, *, allow_override: bool = False) -> None:
        """Register an event type.

        Raises ``ValueError`` on an invalid slug or a conflicting re-registration
        (same slug, different spec) unless ``allow_override`` is set.
        """
        if not isinstance(spec, EventTypeSpec) or not _SLUG_RE.match(spec.event_type):
            raise ValueError(f"Invalid event type slug: {spec.event_type!r}")
        with self._lock:
            existing = self._specs.get(spec.event_type)
            if existing is not None and existing != spec and not allow_override:
                raise ValueError(
                    f"Event type already registered with a different spec: "
                    f"{spec.event_type!r}"
                )
            self._specs[spec.event_type] = spec

    def unregister(self, event_type: str) -> None:
        """Remove an event type. Safe on plugin unload / unknown slug."""
        with self._lock:
            self._specs.pop(event_type, None)

    def get(self, event_type: str) -> EventTypeSpec | None:
        """Return the spec for ``event_type`` or ``None``."""
        key = self.normalize_event_type(event_type)
        if key is None:
            return None
        with self._lock:
            return self._specs.get(key)

    def list_all(self) -> list[EventTypeSpec]:
        """Return all registered specs sorted by event type slug."""
        with self._lock:
            return sorted(self._specs.values(), key=lambda s: s.event_type)

    def normalize_event_type(self, value: str | Enum | None) -> str | None:
        """Normalize an enum / uppercase label / slug to its lowercase key."""
        if value is None:
            return None
        if isinstance(value, Enum):
            raw = value.value if isinstance(value.value, str) else value.name
        else:
            raw = value
        if not isinstance(raw, str):
            return None
        normalized = raw.strip().lower()
        return normalized or None


_DEFAULT_REGISTRY: EventTypeRegistry | None = None
_DEFAULT_REGISTRY_LOCK = threading.Lock()


def _build_builtin_registry() -> EventTypeRegistry:
    """Build a registry pre-populated with the 6 existing built-in types."""
    registry = EventTypeRegistry()
    registry.register(
        EventTypeSpec("motion", "Motion", "core", source_component="motion_detector")
    )
    registry.register(
        EventTypeSpec("object", "Object", "core", source_component="object_detector")
    )
    registry.register(EventTypeSpec("manual", "Manual", "core", source_component="nvr"))
    registry.register(
        EventTypeSpec(
            "trespass",
            "Trespass",
            "analytics",
            storage_subdir="trespass",
            source_component="object_detector",
            supports_snapshots=True,
        )
    )
    registry.register(
        EventTypeSpec(
            "people_counter",
            "People Counter",
            "analytics",
            storage_subdir="people_counter",
            source_component="object_detector",
            supports_snapshots=True,
            supports_direction=True,
        )
    )
    registry.register(
        EventTypeSpec(
            "license_plate",
            "License Plate",
            "analytics",
            storage_subdir="license_plate",
            source_component="license_plate_recognition",
            supports_snapshots=True,
        )
    )
    return registry


def get_event_type_registry() -> EventTypeRegistry:
    """Return the process-wide default registry (lazily built with built-ins)."""
    global _DEFAULT_REGISTRY  # noqa: PLW0603
    if _DEFAULT_REGISTRY is None:
        with _DEFAULT_REGISTRY_LOCK:
            if _DEFAULT_REGISTRY is None:
                _DEFAULT_REGISTRY = _build_builtin_registry()
    return _DEFAULT_REGISTRY
