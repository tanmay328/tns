"""Events domain: extensible event-type registry.

Re-exports the registry primitives so components and plugins can register custom
event/trigger types without a DB migration.
"""

from __future__ import annotations

from tns.domains.events.registry import (
    EventTypeRegistry,
    EventTypeSpec,
    get_event_type_registry,
)

__all__ = [
    "EventTypeRegistry",
    "EventTypeSpec",
    "get_event_type_registry",
]
