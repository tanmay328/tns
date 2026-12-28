"""Tell what looks for motion in the video of a camera right now."""

from __future__ import annotations

from typing import TYPE_CHECKING

from tns.domain_registry import DomainState
from tns.domains.motion_detector.const import DOMAIN as MOTION_DETECTOR_DOMAIN

if TYPE_CHECKING:
    from tns import TNS

NOTHING = "none"
SILENT = "silent"


def motion_in_use(vis: TNS | None, identifier: str) -> str:
    """Return ``onvif``, ``mog2_fallback`` or the component that analyses the video.

    ``silent`` is a camera without events that this PC may not analyse either.
    """
    registry = getattr(vis, "domain_registry", None)
    entry = registry.get(MOTION_DETECTOR_DOMAIN, identifier) if registry else None
    if entry is None or entry.state not in (DomainState.LOADED, DomainState.LOADING):
        return NOTHING
    active = getattr(entry.instance, "active_motion_backend", None)
    if entry.state is DomainState.LOADED and isinstance(active, str) and active:
        return SILENT if active == "onvif_unsupported" else active
    return str(entry.component_name or NOTHING)
