"""Test the read-only camera_lifecycle surface on /api/v1/system/health."""

from __future__ import annotations

from types import SimpleNamespace

from tns.components.webserver.api.v1.system import _collect_camera_lifecycle
from tns.domains.camera.lifecycle import (
    CameraLifecycleManager,
    CameraState,
)
from tns.lifecycle_contract import AttachmentHealth, AttachmentStatus


def test_absent_manager_returns_empty_not_error():
    """No camera_lifecycle attribute degrades to {} rather than raising."""
    assert _collect_camera_lifecycle(None) == {}
    assert _collect_camera_lifecycle(SimpleNamespace()) == {}


def test_zero_cameras_is_empty_map():
    """With 0 controllers the lifecycle map is empty."""
    vis = SimpleNamespace(camera_lifecycle=CameraLifecycleManager(None))
    assert _collect_camera_lifecycle(vis) == {}


def test_degraded_camera_reports_attachment_error_and_sibling_running():
    """A degraded controller surfaces its attachment error; a sibling stays RUNNING."""
    manager = CameraLifecycleManager(None)

    degraded = manager.ensure_controller("cam_degraded")
    degraded.transition(CameraState.STARTING)
    degraded.transition(CameraState.RUNNING_DEGRADED, force=True)
    degraded.attachments["object_detector"] = AttachmentHealth(
        name="object_detector",
        domain="object_detector",
        phase=40,
        status=AttachmentStatus.DEGRADED,
        error="corrupt weights",
        frames_dropped=480,
        last_latency_ms=14000.0,
    )
    degraded.attachments["media"] = AttachmentHealth(
        name="media", domain="ffmpeg", phase=10, status=AttachmentStatus.ATTACHED
    )

    sibling = manager.ensure_controller("cam_ok")
    sibling.transition(CameraState.STARTING)
    sibling.transition(CameraState.RUNNING)

    vis = SimpleNamespace(camera_lifecycle=manager)
    payload = _collect_camera_lifecycle(vis)

    assert payload["cam_ok"]["state"] == "RUNNING"
    assert payload["cam_degraded"]["state"] == "RUNNING_DEGRADED"

    attachments = {a["name"]: a for a in payload["cam_degraded"]["attachments"]}
    assert attachments["object_detector"]["status"] == "DEGRADED"
    assert attachments["object_detector"]["error"] == "corrupt weights"
    assert attachments["object_detector"]["frames_dropped"] == 480
    assert attachments["media"]["status"] == "ATTACHED"
