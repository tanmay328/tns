---
phase: 5.15
plan: 03
wave: 2
depends_on: ["01", "02"]
files_modified:
  - viseron/tns/domains/camera/lifecycle.py
  - viseron/tns/domains/camera/__init__.py
  - viseron/tns/components/nvr/nvr.py
  - viseron/tns/__init__.py
  - viseron/tns/components/webserver/api/v1/cameras.py
  - viseron/tns/components/webserver/api/v1/system.py
  - viseron/tests/domains/camera/test_lifecycle_health_api.py
autonomous: true
---

# Plan 5.15.03: Per-Camera Lifecycle State Machine & Manager

## Objective
Introduce `CameraLifecycleController` and `CameraLifecycleManager` providing one locked, deterministic state machine per camera with ordered `10 -> 60` attach / `60 -> 10` detach phases, per-attachment fault isolation (`RUNNING_DEGRADED`), and safe `0 / 1 / N` hot-add / edit / retry / remove coordination — wrapping existing `AbstractCamera`, `NVR`, `TNS.shutdown()`, and `remove_cameras_endpoint()` incrementally without breaking View-First idle, recording-only mode, `TripwireEvents`, or existing component configs.

## Context
- Plan `5.15.01` (`viseron/tns/lifecycle_contract.py`)
- `viseron/tns/domains/camera/__init__.py` (`AbstractCamera.start_camera`, `stop_camera`, `enter_view_first_idle`, `wake_from_view_first_idle`)
- `viseron/tns/components/nvr/nvr.py` (`NVR.stop()` recording-first stop order)
- `viseron/tns/__init__.py` (`TNS.__init__`, `TNS.shutdown()`)
- `viseron/tns/components/webserver/api/v1/cameras.py` (`remove_cameras_endpoint`)

## Tasks

<task type="auto">
  <name>Implement CameraState, CameraLifecycleController, and CameraLifecycleManager</name>
  <files>viseron/tns/domains/camera/lifecycle.py</files>
  <action>
    Create `viseron/tns/domains/camera/lifecycle.py`:
    - `CameraState` enum: `REGISTERED`, `STARTING`, `RUNNING`, `RECORDING_ONLY`, `IDLE`, `RUNNING_DEGRADED`, `RETRYING`, `STOPPING`, `STOPPED`, `FAILED`, `REMOVED`.
    - Explicit `ALLOWED_TRANSITIONS: dict[CameraState, frozenset[CameraState]]` validating transitions (raising `InvalidCameraTransitionError` on illegal jumps unless `force=True` during emergency teardown).
    - `CameraLifecycleController(camera_identifier, vis, registry)`:
      - Owns a per-camera `threading.RLock`, current `CameraState`, last error, retry count/backoff, and `attachments: dict[str, AttachmentHealth]`.
      - `start(camera, config, *, target_state=CameraState.RUNNING)`: executes registered attachments ascending (`phase 10 -> 60`). Optional attachment failure catches exception, records `AttachmentStatus.DEGRADED` + error string, and transitions camera to `RUNNING_DEGRADED` instead of crashing healthy attachments or other cameras. Required attachment failure (`optional=False`) rolls back already-attached phases in reverse order (`detach`) and transitions to `FAILED`.
      - `reconfigure_attachment(name, camera, new_cfg)`: reconfigures one attachment in place (calling `reset_state()` if requested), isolating errors to that attachment.
      - `enter_idle(camera)` / `wake(camera, config)`: calls `reset_state()` on stateful attachments (e.g., tripwire/door timers/fighting frame counters) so timers never misfire across idle gaps.
      - `stop(camera, *, timeout_per_phase=10.0)`: transitions to `STOPPING`, runs attached `detach()` strictly in reverse phase order (`60 -> 50 -> 40 -> 30 -> 20 -> 10`), catching & logging per-attachment errors so one hung plugin cannot skip tearing down lower phases.
      - `snapshot() -> dict[str, Any]` for health/diagnostics APIs.
    - `CameraLifecycleManager(vis, registry)`:
      - Dynamic `dict[str, CameraLifecycleController]` guarded by manager lock (works cleanly with `0`, `1`, or arbitrary `N` cameras).
      - `ensure_controller(cam_id)`, `get(cam_id)`, `remove(cam_id)` (runs `stop()` if still active, marks `REMOVED`, removes entry).
      - `stop_all()` iterates over a snapshot of controllers so concurrent removes never raise `RuntimeError: dictionary changed size`.
      - `snapshot_all() -> dict[str, dict[str, Any]]`.
    - AVOID: hardcoding camera IDs, counts, vendor names, or component names inside `lifecycle.py`.
  </action>
  <verify>.\.venv\Scripts\python.exe -c "from tns.domains.camera.lifecycle import CameraLifecycleManager, CameraState; m = CameraLifecycleManager(None); assert m.snapshot_all() == {}; c = m.ensure_controller('synth_1'); assert c.state == CameraState.REGISTERED; print('ok')"</verify>
  <done>`CameraLifecycleManager` cleanly initializes with 0 cameras, manages dynamic N controllers, validates transitions, isolates optional attachment failures, and tears down in strict reverse phase order.</done>
</task>

<task type="auto">
  <name>Wire CameraLifecycleManager into TNS, AbstractCamera, NVR.stop, and camera remove endpoint</name>
  <files>viseron/tns/__init__.py, viseron/tns/domains/camera/__init__.py, viseron/tns/components/nvr/nvr.py, viseron/tns/components/webserver/api/v1/cameras.py</files>
  <action>
    Wire minimally and non-destructively (preserving every existing public method signature and test contract):
    - In `TNS.__init__()` (`viseron/tns/__init__.py`): attach `self.camera_lifecycle = CameraLifecycleManager(self)` (starts empty — works cleanly with 0 cameras). In `TNS.shutdown()`, invoke `self.camera_lifecycle.stop_all()` after NVR/camera stops to finalize any remaining unstopped controllers without duplicating `stop_camera()` calls (idempotent!).
    - In `AbstractCamera` (`viseron/tns/domains/camera/__init__.py`):
      - Expose `self.lifecycle_state` property reading from `vis.camera_lifecycle` when available (safe `None` fallback for minimal unit test stubs that instantiate cameras with bare mocks!).
      - Transition state inside `start_camera()`, `enter_view_first_idle()`, `wake_from_view_first_idle()`, and `stop_camera()` (also guarding duplicate stop calls safely).
    - In `NVR.stop()` (`viseron/tns/components/nvr/nvr.py`): keep recording-first stop order intact (`_nvr_thread.stop` -> `stop_recorder(force=True)` -> `_camera.stop_camera()`) and notify the camera controller of `STOPPING -> STOPPED` transition so lifecycle state always reflects reality.
    - In `remove_cameras_endpoint()` (`viseron/tns/components/webserver/api/v1/cameras.py`): after config removal, explicitly mark/stop/remove matching controllers via `self._vis.camera_lifecycle.remove(identifier)` (ignoring missing controllers if camera failed/idle) before/with `reload_config()` so no stale controller state leaks after hot-remove.
  </action>
  <verify>.\.venv\Scripts\pytest.exe viseron/tests/domains/camera/test_camera.py viseron/tests/domains/camera/test_view_first_idle.py viseron/tests/components/nvr/test_nvr.py -q</verify>
  <done>All existing camera, View-First idle, and NVR tests pass with `CameraLifecycleManager` active and zero regression to recording-first shutdown.</done>
</task>

<task type="auto">
  <name>Expose per-camera lifecycle + attachment health to the operator</name>
  <files>viseron/tns/components/webserver/api/v1/system.py, viseron/tests/domains/camera/test_lifecycle_health_api.py</files>
  <action>
    A VMS must show the operator which camera (and which attachment) is degraded and why — today the state machine knows but nothing surfaces it. Expose it read-only (no new state, no control actions here):
    - Add `camera_lifecycle` to the existing `/api/v1/system/health` payload (do NOT break current fields): `{"camera_lifecycle": {"<cam_id>": {"state": "RUNNING_DEGRADED", "retry_count": 1, "attachments": [{"name", "domain", "phase", "status", "error", "optional", "frames_in", "frames_dropped", "last_latency_ms", "restarts"}], "updated_at": ...}, ...}}` sourced directly from `vis.camera_lifecycle.snapshot_all()`. When `camera_lifecycle` is absent (minimal boot / tests), emit `{}` — never raise.
    - RBAC: same roles as the rest of `/system/health` (`ADMIN`, `WRITE`, `READ`). This is diagnostics, read-only.
    - Keep it cheap: `snapshot_all()` reads cached `AttachmentHealth` records under the manager lock; it must NOT probe cameras, touch the DB, or block the IOLoop.
    - Note: the Camera Health **UI panel** that consumes this (badges on the Live grid + a Health page section) is wired in a later frontend wave / Phase 5.16; this task only guarantees the data is available and stable.
    - Add `viseron/tests/domains/camera/test_lifecycle_health_api.py`: with 0 cameras the key is `{}`; with a synthetic `RUNNING_DEGRADED` controller the payload reports the degraded attachment name + error string and leaves a sibling `RUNNING`; absent manager → `{}` not a 500.
  </action>
  <verify>.\.venv\Scripts\pytest.exe viseron/tests/domains/camera/test_lifecycle_health_api.py -q</verify>
  <done>`/api/v1/system/health` includes a read-only `camera_lifecycle` map reflecting per-camera state and per-attachment status/error/telemetry, degrades to `{}` safely, and never blocks the IOLoop.</done>
</task>

## Success Criteria
- [ ] `0`, `1`, and `N` cameras work cleanly on `TNS.camera_lifecycle` with zero stale entries after hot-remove.
- [ ] Minimal unit test mocks without full `TNS` bootstrap do not crash (`getattr` / safe fallback).
- [ ] State transitions, `RUNNING_DEGRADED` attachment isolation, and `reset_state()` on idle/wake are enforced cleanly.
- [ ] `/api/v1/system/health` surfaces per-camera lifecycle + attachment health read-only without blocking the IOLoop or breaking existing health fields.
