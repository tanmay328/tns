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
    - `AttachmentHealth` dataclass: `name`, `domain`, `phase`, `status`, `error: str | None`, `updated_at: float`, `optional: bool = True`.
    - `CameraAttachment` Protocol (runtime_checkable) with:
      - `name: str`, `domain: str`, `phase: int`, `optional: bool`
      - `resource_key(effective_cfg: dict[str, Any]) -> Hashable | None`
      - `attach(camera: Any, effective_cfg: dict[str, Any]) -> None`
      - `reconfigure(camera: Any, new_cfg: dict[str, Any]) -> None`
      - `reset_state(camera: Any) -> None` (called on camera disconnect/idle/restart so stateful timers/counters never misfire across gaps)
      - `detach(camera: Any) -> None` (must be idempotent)
    - `ComponentAttachmentRegistry` storing registered attachment factories keyed by component/attachment name (thread-safe via `threading.RLock`), returning attachments sorted by `(phase, name)` for start and reversed for stop.
    - AVOID: importing or naming any specific component (`yolo`, `ffmpeg`, `nvr`, `mqtt`) inside `lifecycle_contract.py`.
  </action>
  <verify>.\.venv\Scripts\python.exe -c "from tns.lifecycle_contract import ComponentAttachmentRegistry, PHASE_MEDIA, PHASE_ORCHESTRATOR; r = ComponentAttachmentRegistry(); assert PHASE_MEDIA < PHASE_ORCHESTRATOR; print('ok')"</verify>
  <done>`viseron/tns/lifecycle_contract.py` imports cleanly with zero component-specific imports and exports phase constants, `AttachmentStatus`, `AttachmentHealth`, `CameraAttachment`, and `ComponentAttachmentRegistry`.</done>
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
- [ ] `SharedResourcePool` supports atomic `swap()` rollback on factory failure and safe concurrent `acquire()`/`release()`.
- [ ] Existing `yolo` runtime tiering tests remain green without breaking uncommitted afternoon edits.
