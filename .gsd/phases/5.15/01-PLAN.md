---
phase: 5.15
plan: 01
wave: 1
depends_on: []
files_modified:
  - viseron/tns/lifecycle_contract.py
  - viseron/tns/helpers/resource_pool.py
  - viseron/tns/components/yolo/object_detector.py
  - viseron/tests/helpers/test_resource_pool.py
autonomous: true
---

# Plan 5.15.01: Generic Component Attachment Contract & Refcounted Resource Pool

## Objective
Define the component-agnostic `CameraAttachment` lifecycle contract (ordered phases `10 -> 60`, `attach / reconfigure / reset_state / detach`, optional `resource_key`) and extract a reusable thread-safe refcounted `SharedResourcePool` modeled on `viseron/tns/components/yolo/object_detector.py`'s existing `_model_pool` — so all 25 backend components and any future plugin (custom YOLO weights, pose/action models, door-state analyzers, etc.) share resources cleanly and coordinate with per-camera lifecycles with zero hardcoded component names.

## Context
- `.agents/rules/viseron-native.md` (Section 6: Commercial VMS / Zero-Hardcoding & Component Isolation)
- `viseron/tns/components/yolo/object_detector.py` (existing `_model_pool` & `_MODEL_POOL_LOCK` pattern to preserve behaviorally)
- `viseron/tests/components/yolo/test_runtime_tiering.py` (existing YOLO pooling tests that must remain green)

## Tasks

<task type="auto">
  <name>Create CameraAttachment contract and phase constants</name>
  <files>viseron/tns/lifecycle_contract.py</files>
  <action>
    Create `viseron/tns/lifecycle_contract.py` containing:
    - Ordered phase constants:
      - `PHASE_MEDIA = 10` (`ffmpeg`, `gstreamer`)
      - `PHASE_STORAGE_STREAM = 20` (`storage` tier/watcher handles, `go2rtc` stream keys)
      - `PHASE_DEVICE_CONTROL = 30` (`onvif` PTZ/PullMessages/OSD)
      - `PHASE_ANALYZERS = 40` (`motion_detector`, `object_detector`, `face_recognition`, `license_plate_recognition`, `image_classification`, custom analytics rules)
      - `PHASE_ORCHESTRATOR = 50` (`nvr` recording/event coordination)
      - `PHASE_PUBLISHERS = 60` (`mqtt`, `webhook`, `discord`, `gotify`, `telegram`)
    - `AttachmentStatus` enum: `DETACHED`, `ATTACHING`, `ATTACHED`, `DEGRADED`, `DETACHING`.
    - `AttachmentHealth` dataclass: `name`, `domain`, `phase`, `status`, `error: str | None`, `updated_at: float`, `optional: bool = True`, plus live telemetry counters surfaced to the health API in Plan 5.15.03: `frames_in: int = 0`, `frames_dropped: int = 0`, `last_latency_ms: float = 0.0`, `restarts: int = 0`. (These default to 0 and are only mutated by the backpressure layer in Plan 5.15.05 — defining them here keeps `AttachmentHealth` the single stable health record so later waves add behavior, not new types.)
    - `ResourceBudget` frozen dataclass (the per-attachment concurrency contract, consumed by Plan 5.15.05; defined here so attachments are budget-aware from day one): `max_frames_in_flight: int = 1`, `max_latency_ms: float | None = None` (drop frames older than this before processing; `None` = never drop on age), `drop_policy: str = "drop_oldest"` (`"drop_oldest" | "drop_newest" | "block"`), `cpu_weight: float = 1.0` (relative scheduling hint). Include a `ResourceBudget.unlimited()` classmethod for publishers/control attachments that must never drop (`max_frames_in_flight=0` meaning unbounded, `drop_policy="block"`).
    - `CameraAttachment` Protocol (runtime_checkable) with:
      - `name: str`, `domain: str`, `phase: int`, `optional: bool`
      - `resource_key(effective_cfg: dict[str, Any]) -> Hashable | None`
      - `resource_budget(effective_cfg: dict[str, Any]) -> ResourceBudget` (default implementations return `ResourceBudget()`; analyzers override with a real frame cap + age drop — this is the hook the dispatcher/frame-reader read in 5.15.05 so backpressure is declared per attachment, never hardcoded per component)
      - `capabilities(effective_cfg: dict[str, Any]) -> frozenset[str]` (namespaced capability tokens this attachment provides or requires, e.g. `"analytics.line_cross"`, `"edge.motion_events"`, `"control.encoder"`, `"control.ptz"`; empty by default. Forward hook for the Camera Control Plane (5.16+ gates UI by capability) and edge-analytics offload (5.19 prefers `edge.*` events over on-VMS analytics). Defining the method now means later phases register capabilities through the same contract rather than bolting on a parallel system.)
      - `attach(camera: Any, effective_cfg: dict[str, Any]) -> None`
      - `reconfigure(camera: Any, new_cfg: dict[str, Any]) -> None`
      - `reset_state(camera: Any) -> None` (called on camera disconnect/idle/restart so stateful timers/counters never misfire across gaps)
      - `detach(camera: Any) -> None` (must be idempotent)
    - `ComponentAttachmentRegistry` storing registered attachment factories keyed by component/attachment name (thread-safe via `threading.RLock`), returning attachments sorted by `(phase, name)` for start and reversed for stop. Add `capabilities_index() -> dict[str, frozenset[str]]` (attachment name → declared capabilities) so the manager and future control plane can answer "which attachment provides `control.encoder`?" without hardcoding component names.
    - AVOID: importing or naming any specific component (`yolo`, `ffmpeg`, `nvr`, `mqtt`) inside `lifecycle_contract.py`. `ResourceBudget` and `capabilities()` carry NO component-specific logic — only generic primitives later waves populate.
  </action>
  <verify>.\.venv\Scripts\python.exe -c "from tns.lifecycle_contract import ComponentAttachmentRegistry, ResourceBudget, PHASE_MEDIA, PHASE_ORCHESTRATOR; r = ComponentAttachmentRegistry(); assert PHASE_MEDIA < PHASE_ORCHESTRATOR; b = ResourceBudget(); assert b.max_frames_in_flight == 1 and b.drop_policy == 'drop_oldest'; assert ResourceBudget.unlimited().drop_policy == 'block'; print('ok')"</verify>
  <done>`viseron/tns/lifecycle_contract.py` imports cleanly with zero component-specific imports and exports phase constants, `AttachmentStatus`, `AttachmentHealth` (with telemetry counters), `ResourceBudget`, `CameraAttachment` (with `resource_budget()` + `capabilities()`), and `ComponentAttachmentRegistry` (with `capabilities_index()`).</done>
</task>

<task type="auto">
  <name>Create reusable refcounted SharedResourcePool and add synthetic tests</name>
  <files>viseron/tns/helpers/resource_pool.py, viseron/tests/helpers/test_resource_pool.py</files>
  <action>
    Create `viseron/tns/helpers/resource_pool.py` implementing `SharedResourcePool[K, V]`:
    - Thread-safe via `threading.RLock` (never holds the pool lock during slow factory creation/warmup for distinct keys; uses per-key init lock or inflight placeholder so two cameras requesting the same key build it once, while a camera requesting a different custom weight key never blocks on another camera's key).
    - `acquire(key, factory) -> V` (increments refcount; creates/warms once per unique key).
    - `release(key, disposer=None) -> bool` (decrements refcount; invokes `disposer(value)` and removes entry ONLY when refcount reaches 0; safe/no-op if key already absent).
    - `swap(old_key, new_key, factory, disposer=None) -> V` (acquires `new_key` FIRST; if `factory` raises, `old_key` remains intact and refcount unchanged — atomic rollback on bad custom weights!).
    - `stats() -> dict[K, int]` and `clear(disposer=None) -> None` for graceful app shutdown.
    - Add `viseron/tests/helpers/test_resource_pool.py` testing:
      1. 5 holders sharing 1 key invoke factory exactly once; releasing 4 keeps resource alive; releasing 5th calls disposer once.
      2. Distinct keys (e.g., `yolov8n.pt` vs `custom_fight.pt`) are isolated and never block/evict each other.
      3. `swap()` when new factory raises leaves old resource active with original refcount (negative test).
      4. Concurrent `acquire()` calls for the same key create only one instance (no duplicate load race).
      5. Double `release()` is idempotent and does not raise or go negative.
    - Do NOT refactor `yolo/object_detector.py` internals aggressively — keep existing `vis.data["yolo"]["_model_pool"]` contract and `test_runtime_tiering.py` passing; optionally delegate or expose a thin helper adapter only if non-breaking.
  </action>
  <verify>.\.venv\Scripts\pytest.exe viseron/tests/helpers/test_resource_pool.py viseron/tests/components/yolo/test_runtime_tiering.py -q</verify>
  <done>All pool tests (sharing, distinct custom keys, atomic swap rollback, concurrent acquire, idempotent release) and existing `test_runtime_tiering.py` pass.</done>
</task>

## Success Criteria
- [ ] `lifecycle_contract.py` has zero hardcoded component or camera names.
- [ ] Contract is forward-compatible with later waves: `AttachmentHealth` carries telemetry counters (5.15.03 API + 5.15.05 backpressure), `CameraAttachment` exposes `resource_budget()` (5.15.05) and `capabilities()` (5.16+ control plane, 5.19 edge offload) with safe generic defaults.
- [ ] `SharedResourcePool` supports atomic `swap()` rollback on factory failure and safe concurrent `acquire()`/`release()`.
- [ ] Existing `yolo` runtime tiering tests remain green without breaking uncommitted afternoon edits.
