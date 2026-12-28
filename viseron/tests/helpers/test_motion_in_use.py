"""Tests for telling what looks for motion right now."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from tns.domain_registry import DomainState
from tns.helpers.motion_in_use import motion_in_use


@pytest.mark.parametrize(
    ("state", "active", "expected"),
    [
        (DomainState.LOADED, "onvif", "onvif"),
        (DomainState.LOADED, "mog2_fallback", "mog2_fallback"),
        (DomainState.LOADED, "onvif_unsupported", "silent"),
        (DomainState.LOADED, None, "mog2"),
        (DomainState.LOADING, None, "mog2"),
        (DomainState.FAILED, None, "none"),
    ],
)
def test_motion_in_use(state: DomainState, active: str | None, expected: str) -> None:
    """The detector itself knows best, then its component."""
    entry = SimpleNamespace(
        state=state,
        component_name="mog2",
        instance=SimpleNamespace(active_motion_backend=active),
    )
    registry = SimpleNamespace(get=lambda _domain, _identifier: entry)
    vis = SimpleNamespace(domain_registry=registry)
    assert motion_in_use(vis, "cam") == expected


def test_without_a_detector() -> None:
    """A camera without motion detection, and no TNS at all."""
    vis = SimpleNamespace(
        domain_registry=SimpleNamespace(get=lambda _domain, _identifier: None)
    )
    assert motion_in_use(vis, "cam") == "none"
    assert motion_in_use(None, "cam") == "none"
