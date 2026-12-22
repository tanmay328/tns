"""Synthetic end-to-end camera lifecycle behavioral suite.

Uses purely synthetic cameras/attachments — zero real cameras, IPs, vendors, or
DB migrations — to verify ``0``/``1``/``N`` hot add/remove, strict reverse-phase
teardown, optional-attachment fault isolation, required-attachment rollback,
idle/wake state reset, refcounted weight swaps, and registry-driven custom clip
paths.
"""

from __future__ import annotations

import os
from types import SimpleNamespace
from typing import Any

from tns.domains.camera.lifecycle import (
    CameraLifecycleManager,
    CameraState,
)
from tns.domains.camera.recorder import AbstractRecorder
from tns.domains.events.registry import EventTypeSpec, get_event_type_registry
from tns.lifecycle_contract import (
    AttachmentStatus,
    ComponentAttachmentRegistry,
    ResourceBudget,
)


class _SyntheticAttachment:
    """Config-driven synthetic attachment that logs order and reset calls."""

    def __init__(
        self,
        name: str,
        domain: str,
        phase: int,
        optional: bool,
        log: list[tuple[str, int]],
    ) -> None:
        self.name = name
        self.domain = domain
        self.phase = phase
        self.optional = optional
        self._log = log
        self.reset_count = 0

    def resource_key(self, _cfg: dict[str, Any]):
        return None

    def resource_budget(self, _cfg: dict[str, Any]) -> ResourceBudget:
        return ResourceBudget()

    def capabilities(self, _cfg: dict[str, Any]) -> frozenset[str]:
        return frozenset()

    def attach(self, _camera: Any, cfg: dict[str, Any]) -> None:
        if cfg.get(f"fail_{self.name}"):
            raise RuntimeError(f"{self.name} attach boom")
        self._log.append(("attach", self.phase))

    def reconfigure(self, _camera: Any, _cfg: dict[str, Any]) -> None:
        pass

    def reset_state(self, _camera: Any) -> None:
        self.reset_count += 1
        self._log.append(("reset", self.phase))

    def detach(self, _camera: Any) -> None:
        self._log.append(("detach", self.phase))


def _registry_with(
    specs: list[tuple[str, str, int, bool]],
    log: list[tuple[str, int]],
    created: dict[tuple[str, str], _SyntheticAttachment],
) -> ComponentAttachmentRegistry:
    """Build a registry whose factories record created instances by (cam, name)."""
    registry = ComponentAttachmentRegistry()
    for name, domain, phase, optional in specs:

        def _factory(
            cam_id: str,
            _n: str = name,
            _d: str = domain,
            _p: int = phase,
            _o: bool = optional,
        ) -> _SyntheticAttachment:
            attachment = _SyntheticAttachment(_n, _d, _p, _o, log)
            created[(cam_id, _n)] = attachment
            return attachment

        registry.register(name, _factory, phase=phase, domain=domain)
    return registry


def test_zero_one_n_hot_add_and_remove() -> None:
    """0 cameras, hot-add 1, hot-add 15 more, remove 1 without disturbing others."""
    manager = CameraLifecycleManager(None)
    assert manager.snapshot_all() == {}

    first = manager.ensure_controller("cam_0")
    first.transition(CameraState.STARTING)
    first.transition(CameraState.RUNNING)
    assert set(manager.snapshot_all()) == {"cam_0"}

    for i in range(1, 16):
        ctrl = manager.ensure_controller(f"cam_{i}")
        ctrl.transition(CameraState.STARTING)
        ctrl.transition(CameraState.RUNNING)
    assert len(manager.snapshot_all()) == 16

    manager.remove("cam_7")
    snap = manager.snapshot_all()
    assert len(snap) == 15
    assert "cam_7" not in snap
    assert all(entry["state"] == "RUNNING" for entry in snap.values())


def test_reverse_phase_teardown_order() -> None:
    """Start runs 10->60; stop runs 60->10."""
    log: list[tuple[str, int]] = []
    created: dict[tuple[str, str], _SyntheticAttachment] = {}
    specs = [
        ("media", "ffmpeg", 10, True),
        ("stream", "go2rtc", 20, True),
        ("control", "onvif", 30, True),
        ("analyzer", "object_detector", 40, True),
        ("orchestrator", "nvr", 50, True),
        ("publisher", "mqtt", 60, True),
    ]
    registry = _registry_with(specs, log, created)
    manager = CameraLifecycleManager(None, registry)
    controller = manager.ensure_controller("cam")

    controller.start(SimpleNamespace(), {})
    assert controller.state == CameraState.RUNNING
    start_phases = [phase for action, phase in log if action == "attach"]
    assert start_phases == [10, 20, 30, 40, 50, 60]

    log.clear()
    controller.stop(SimpleNamespace())
    stop_phases = [phase for action, phase in log if action == "detach"]
    assert stop_phases == [60, 50, 40, 30, 20, 10]


def test_optional_attachment_fault_isolation() -> None:
    """An optional phase-40 failure degrades only that camera; sibling stays RUNNING."""
    log: list[tuple[str, int]] = []
    created: dict[tuple[str, str], _SyntheticAttachment] = {}
    specs = [
        ("media", "ffmpeg", 10, True),
        ("stream", "go2rtc", 20, True),
        ("analyzer", "object_detector", 40, True),
        ("orchestrator", "nvr", 50, True),
    ]
    registry = _registry_with(specs, log, created)
    manager = CameraLifecycleManager(None, registry)

    bad = manager.ensure_controller("cam_bad")
    bad.start(SimpleNamespace(), {"fail_analyzer": True})
    assert bad.state == CameraState.RUNNING_DEGRADED
    assert bad.attachments["analyzer"].status == AttachmentStatus.DEGRADED
    assert bad.attachments["analyzer"].error
    for name in ("media", "stream", "orchestrator"):
        assert bad.attachments[name].status == AttachmentStatus.ATTACHED

    good = manager.ensure_controller("cam_good")
    good.start(SimpleNamespace(), {})
    assert good.state == CameraState.RUNNING


def test_required_attachment_rollback() -> None:
    """A required phase-20 failure rolls back phase 10 and ends FAILED."""
    log: list[tuple[str, int]] = []
    created: dict[tuple[str, str], _SyntheticAttachment] = {}
    specs = [
        ("media", "ffmpeg", 10, True),
        ("stream", "go2rtc", 20, False),  # required
        ("analyzer", "object_detector", 40, True),
    ]
    registry = _registry_with(specs, log, created)
    manager = CameraLifecycleManager(None, registry)
    controller = manager.ensure_controller("cam")

    controller.start(SimpleNamespace(), {"fail_stream": True})
    assert controller.state == CameraState.FAILED
    # Phase 10 attached then detached during rollback; phase 40 never attached.
    assert ("attach", 10) in log
    assert ("detach", 10) in log
    assert ("attach", 40) not in log


def test_idle_wake_resets_stateful_attachments() -> None:
    """reset_state runs on each attachment during enter_idle() and wake()."""
    log: list[tuple[str, int]] = []
    created: dict[tuple[str, str], _SyntheticAttachment] = {}
    specs = [("analyzer", "object_detector", 40, True)]
    registry = _registry_with(specs, log, created)
    manager = CameraLifecycleManager(None, registry)
    controller = manager.ensure_controller("cam")
    controller.start(SimpleNamespace(), {})

    attachment = created[("cam", "analyzer")]
    assert attachment.reset_count == 0

    controller.enter_idle(SimpleNamespace())
    assert controller.state == CameraState.IDLE
    assert attachment.reset_count == 1

    controller.wake(SimpleNamespace(), {})
    assert controller.state == CameraState.RUNNING
    assert attachment.reset_count == 2


class _ModelAttachment:
    """Synthetic analyzer holding refcounted weights from a shared pool."""

    name = "model"
    domain = "object_detector"
    phase = 40
    optional = True

    def __init__(self, pool: Any, disposed: list[str]) -> None:
        self._pool = pool
        self._disposed = disposed
        self._key: str | None = None

    def resource_key(self, cfg: dict[str, Any]):
        return cfg.get("model_key")

    def resource_budget(self, _cfg: dict[str, Any]) -> ResourceBudget:
        return ResourceBudget()

    def capabilities(self, _cfg: dict[str, Any]) -> frozenset[str]:
        return frozenset()

    def _build(self, key: str) -> str:
        if "broken" in key:
            raise RuntimeError("bad weights")
        return f"model:{key}"

    def _dispose(self, value: str) -> None:
        self._disposed.append(value)

    def attach(self, _camera: Any, cfg: dict[str, Any]) -> None:
        self._key = cfg["model_key"]
        self._pool.acquire(self._key, lambda: self._build(self._key))

    def reconfigure(self, _camera: Any, cfg: dict[str, Any]) -> None:
        new_key = cfg["model_key"]
        self._pool.swap(
            self._key, new_key, lambda: self._build(new_key), disposer=self._dispose
        )
        self._key = new_key

    def reset_state(self, _camera: Any) -> None:
        pass

    def detach(self, _camera: Any) -> None:
        if self._key is not None:
            self._pool.release(self._key, disposer=self._dispose)
            self._key = None


def test_hot_reconfigure_refcounted_weight_swap() -> None:
    """A bad swap keeps the old weights; a good swap releases them; stop disposes."""
    from tns.helpers.resource_pool import SharedResourcePool

    pool: SharedResourcePool[str, str] = SharedResourcePool()
    disposed: list[str] = []
    created: dict[str, _ModelAttachment] = {}

    registry = ComponentAttachmentRegistry()

    def _factory(cam_id: str) -> _ModelAttachment:
        attachment = _ModelAttachment(pool, disposed)
        created[cam_id] = attachment
        return attachment

    registry.register("model", _factory, phase=40, domain="object_detector")
    manager = CameraLifecycleManager(None, registry)

    cam_a = manager.ensure_controller("cam_a")
    cam_b = manager.ensure_controller("cam_b")
    cam_a.start(SimpleNamespace(), {"model_key": "model_v1.pt"})
    cam_b.start(SimpleNamespace(), {"model_key": "model_v1.pt"})
    assert pool.stats()["model_v1.pt"] == 2

    # Bad swap: old weights intact, refcount unchanged, attachment degraded.
    cam_a.reconfigure_attachment("model", SimpleNamespace(), {"model_key": "broken_v2.pt"})
    assert pool.stats()["model_v1.pt"] == 2
    assert "broken_v2.pt" not in pool.stats()
    assert cam_a.attachments["model"].status == AttachmentStatus.DEGRADED

    # Good swap: v1 drops to 1 (still held by B), v2 acquired.
    cam_a.reconfigure_attachment("model", SimpleNamespace(), {"model_key": "model_v2.pt"})
    stats = pool.stats()
    assert stats["model_v1.pt"] == 1
    assert stats["model_v2.pt"] == 1
    assert cam_a.attachments["model"].status == AttachmentStatus.ATTACHED

    # B stops: last holder of v1 releases, weights disposed exactly once.
    cam_b.stop(SimpleNamespace())
    assert "model:model_v1.pt" in disposed
    assert "model_v1.pt" not in pool.stats()


def test_backpressure_telemetry_folds_into_health_and_degrades() -> None:
    """An attachment's budget is captured; sustained drops degrade only it."""
    log: list[tuple[str, int]] = []
    created: dict[tuple[str, str], _SyntheticAttachment] = {}
    specs = [
        ("media", "ffmpeg", 10, True),
        ("analyzer", "object_detector", 40, True),
    ]
    registry = _registry_with(specs, log, created)
    manager = CameraLifecycleManager(None, registry)
    controller = manager.ensure_controller("cam")
    controller.start(SimpleNamespace(), {})

    # The default synthetic budget is captured for the attachment.
    assert controller.budget_for("analyzer") == ResourceBudget()

    controller.apply_backpressure(
        "analyzer",
        frames_in=1000,
        frames_dropped=480,
        last_latency_ms=14000.0,
        degraded=True,
    )
    assert controller.state == CameraState.RUNNING_DEGRADED
    assert controller.attachments["analyzer"].status == AttachmentStatus.DEGRADED
    assert controller.attachments["analyzer"].frames_dropped == 480
    # Sibling attachment stays attached/healthy.
    assert controller.attachments["media"].status == AttachmentStatus.ATTACHED


def test_custom_event_type_resolves_clip_path(tmp_path) -> None:
    """A registered custom type resolves <clips_root>/<subdir>/<cam> via the registry."""
    registry = get_event_type_registry()
    registry.register(
        EventTypeSpec(
            "custom_door_open",
            "Door Open",
            "custom",
            storage_subdir="door_open",
        ),
        allow_override=True,
    )
    try:
        clips_root = str(tmp_path)
        camera = SimpleNamespace(
            event_clips_folder=clips_root, identifier="synth_cam"
        )
        stub = SimpleNamespace(_camera=camera)
        resolved = AbstractRecorder._resolve_event_clips_root(stub, "custom_door_open")
        assert resolved == os.path.join(clips_root, "door_open", "synth_cam")
        assert os.path.isdir(resolved)
    finally:
        registry.unregister("custom_door_open")
