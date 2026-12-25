---
phase: 5.15
plan: 05
wave: 4
depends_on: ["01", "03", "04"]
files_modified:
  - viseron/tns/components/data_stream/delivery.py
  - viseron/tns/components/data_stream/subscriber.py
  - viseron/tns/domains/camera/lifecycle.py
  - viseron/tns/components/webserver/__init__.py
  - viseron/tns/components/webserver/api/handlers.py
  - viseron/tns/components/webserver/api/v1/hls.py
  - viseron/tns/components/webserver/api/v1/recordings.py
  - viseron/tests/components/data_stream/test_backpressure.py
  - viseron/tests/components/webserver/test_request_executors.py
autonomous: true
---

# Plan 5.15.05: Backpressure & Concurrency Contract

## Objective
Stop one slow consumer (a multi-second CPU YOLO scan, a GB-scale purge, a wedged subscriber) from starving everything else. Give the frame pipeline **bounded, drop-aware** per-subscriber queues driven by each attachment's `ResourceBudget` (from 5.15.01), and split the single shared Tornado executor into **request-class executors** so live-view HLS and auth never block behind analytics or disk I/O. This is the wave that fixes the observed live-view freeze, the simultaneous all-camera `motion_detector` timeouts, and the UI stalls during delete/save — none of which the lifecycle/isolation waves (01–04) address, because they are concurrency problems, not state problems.

## Context
- **Observed failure (12-camera+ CPU load, logged):** `object_detector` infer 4–20 s/scan → `frame_q=8–12` growing → `Failed to retrieve result for motion_detector after ~15s` for **all 16 cameras in the same second** → `-10054` RTSP resets → live HLS stalls. Root cause: shared DataStream dispatcher + shared GIL + shared Tornado default executor, with queues that grow instead of drop.
- `viseron/tns/components/data_stream/delivery.py` (`SerialDelivery` per-subscriber `_executor`/`_drain`; `Dispatcher` fan-out `ThreadPoolExecutor` + `__stage__` tagging).
- `viseron/tns/components/data_stream/subscriber.py` (subscriber model).
- `viseron/tns/lifecycle_contract.py` (`ResourceBudget`, `AttachmentHealth` telemetry counters — from 5.15.01).
- `viseron/tns/domains/camera/lifecycle.py` (`CameraLifecycleController.attachments` health records — from 5.15.03).
- `viseron/tns/components/webserver/api/handlers.py` (every handler calls the shared `self.run_in_executor(...)` — auth, json, path match, params, camera lookup all share one pool).
- Precedent already in tree: `recordings.py` `_PURGE_EXECUTOR` + fire-and-forget purge + `wait_pending_background_purges()` (this plan generalizes that ad-hoc fix into a named-pool contract).
- **Non-negotiable:** zero hardcoded camera/component names; budgets come from attachments, pools are generic; `0`/`1`/`N` safe; fault-isolated.

## Tasks

<task type="auto">
  <name>Bounded, drop-aware per-subscriber delivery driven by ResourceBudget</name>
  <files>viseron/tns/components/data_stream/delivery.py, viseron/tns/components/data_stream/subscriber.py</files>
  <action>
    Make `SerialDelivery` enforce a bounded queue with an explicit drop policy instead of unbounded accumulation:
    - Accept an optional `ResourceBudget` (default `ResourceBudget()` → `max_frames_in_flight=1`, `drop_policy="drop_oldest"`). `max_frames_in_flight=0` means unbounded (publishers/control subscribers that must never drop, via `ResourceBudget.unlimited()`).
    - On enqueue, enforce the cap per `drop_policy`:
      - `"drop_oldest"`: discard the oldest queued item(s) to make room (freshest-frame-wins — correct for live analytics/preview).
      - `"drop_newest"`: reject the incoming item when full.
      - `"block"`: current behavior (bounded wait / unbounded) — only for must-not-drop subscribers.
    - When `max_latency_ms` is set, drop any dequeued item whose enqueue timestamp is older than the budget **before** invoking the callback (stale frames are worthless for live analytics and only deepen the backlog).
    - Count every drop and the last processing latency; expose them for the subscriber's `AttachmentHealth` (`frames_in`, `frames_dropped`, `last_latency_ms`). Do NOT log per drop — aggregate and log at most once per N seconds per subscriber (the current code already risks log floods).
    - Keep `__stage__` tagging and clean `Dispatcher.shutdown()` behavior intact (Item 79 shutdown hygiene must not regress).
    - `subscriber.py`: let a subscriber carry its `ResourceBudget` (default unchanged) so `Dispatcher` constructs each `SerialDelivery` with the right budget. Subscribers that don't set one behave exactly as today except the queue is now bounded at a safe default instead of unbounded.
    - AVOID naming any component; the budget is data supplied by the subscriber/attachment.
  </action>
  <verify>.\.venv\Scripts\pytest.exe viseron/tests/components/data_stream/test_backpressure.py -q</verify>
  <done>A slow subscriber's queue never grows past its `max_frames_in_flight`; `drop_oldest` keeps the freshest frame; stale frames past `max_latency_ms` are dropped pre-callback; drop/latency counters increment; a fast sibling subscriber is unaffected by a slow one.</done>
</task>

<task type="auto">
  <name>Feed analyzer attachments their ResourceBudget and publish backpressure telemetry to health</name>
  <files>viseron/tns/domains/camera/lifecycle.py, viseron/tns/components/data_stream/subscriber.py</files>
  <action>
    Close the loop between the contract (01), the lifecycle (03), and delivery (this plan):
    - When `CameraLifecycleController.start()` attaches an analyzer that subscribes to frames, read `attachment.resource_budget(effective_cfg)` and apply it to that subscription's `SerialDelivery`. Analyzers (`object_detector`, `motion_detector`, …) get a real cap (e.g. `max_frames_in_flight=2`, `max_latency_ms≈250`, `drop_oldest`); media/orchestrator/publisher phases default to safe or unlimited budgets. Budgets come from the attachment — never a per-component `if` in `lifecycle.py`.
    - Periodically (or on each drain tick) fold the delivery counters into the attachment's `AttachmentHealth` (`frames_in`, `frames_dropped`, `last_latency_ms`, `restarts`) so the `/api/v1/system/health` `camera_lifecycle` surface from 5.15.03 shows live backpressure per camera/attachment — the operator can see "ch14 object_detector dropped 480 frames, latency 14s" instead of guessing from logs.
    - A sustained-drop / rising-latency attachment flips to `AttachmentStatus.DEGRADED` (and the camera to `RUNNING_DEGRADED`) via the existing isolation path — it must NOT crash or stall siblings.
    - Keep everything `0`/`1`/`N` safe and idempotent on reconfigure/reset.
  </action>
  <verify>.\.venv\Scripts\pytest.exe viseron/tests/domains/camera/test_camera_lifecycle.py viseron/tests/domains/camera/test_lifecycle_health_api.py -q</verify>
  <done>Analyzer subscriptions receive their attachment's `ResourceBudget`; backpressure counters surface through `AttachmentHealth` to the health API; sustained overload marks only that attachment `DEGRADED` while siblings and other cameras stay healthy.</done>
</task>

<task type="auto">
  <name>Split the shared Tornado executor into request-class pools</name>
  <files>viseron/tns/components/webserver/__init__.py, viseron/tns/components/webserver/api/handlers.py, viseron/tns/components/webserver/api/v1/hls.py</files>
  <action>
    Today every handler shares one Tornado default `ThreadPoolExecutor`, so a slow DB/disk call (purge, config save, analytics query) starves auth and live-view HLS on the same pool. Introduce named, bounded, generic request-class pools owned by the webserver and route handlers to them:
    - Define pools (generic names, sizes from CPU count, created once): `hls_live` (serves `/api/v1/hls/*` segment/playlist reads — must stay responsive), `media_api` (recordings listing, downloads, snapshots), `config_api` (settings/camera config writes), and reuse the existing dedicated `_PURGE_EXECUTOR` for purges. A small default pool remains for everything else.
    - Add a thin `self.run_in_executor(fn, *args, pool="hls_live")` selector on the base handler (default pool = current behavior, so untouched handlers are unchanged). Route the HLS handler's blocking reads through `hls_live`; route recordings/download/snapshot reads through `media_api`; route config/camera writes through `config_api`.
    - Generalize the fire-and-forget precedent: factor the `recordings.py` pattern (`asyncio.create_task` + tracked set + `wait_pending_background_purges()`) into a small reusable helper (e.g. `run_background(coro, registry)` in the webserver) and have `delete_all_recordings` / `reset_people_counter_api` use it — behavior identical, just no longer a one-off. NOTE: this wave runs AFTER 5.15.04 (which also edits `recordings.py`); preserve 04's registry-driven snapshot/clip changes — only swap the inline fire-and-forget blocks for the shared helper, keep `wait_pending_background_purges()` exported for the existing tests.
    - Pools shut down cleanly on `Webserver.stop()` with bounded waits (preserve Item 79 shutdown hygiene; no 5 s per-stage stalls).
    - AVOID hardcoding sizes to a specific machine; derive from `os.cpu_count()` with sane floors/caps and allow env override.
  </action>
  <verify>.\.venv\Scripts\pytest.exe viseron/tests/components/webserver/test_request_executors.py -q</verify>
  <done>HLS live reads run on a dedicated pool that stays responsive while `media_api`/`config_api`/purge pools are saturated; the fire-and-forget helper is shared (not duplicated); webserver shuts the pools down cleanly with no regression to existing handler behavior or Item 79 shutdown timing.</done>
</task>

## Success Criteria
- [ ] Frame queues are bounded per subscriber; under overload the system **drops** frames (freshest-wins) instead of growing queues, and a slow consumer never mass-times-out siblings.
- [ ] Each analyzer's drop policy comes from its attachment `ResourceBudget` (01) — zero per-component branching in the pipeline.
- [ ] Live-view HLS, auth, and config APIs no longer share one executor with analytics/purge/disk I/O; HLS stays responsive under load.
- [ ] Backpressure telemetry (`frames_in`/`frames_dropped`/`last_latency_ms`) is visible per camera/attachment via `/api/v1/system/health`.
- [ ] Fire-and-forget background work is a shared helper, not copy-pasted per endpoint.
- [ ] `0`/`1`/`N` safe, fault-isolated, zero hardcoded camera/component names; `.gsd/WINDOWS_GUIDE.md` & `.gsd/LINUX_GUIDE.md` updated on execution.

## Notes
- This wave is **independent of camera-side control** (Phase 5.16+). It fixes TNS-side concurrency so the app holds up under multi-camera load regardless of camera encoder settings. The complementary camera-side fix (substream GOP/FPS via ONVIF, so live view starts fast) lands in the Camera Control Plane phases.
- Does not attempt per-camera OS-process isolation (a larger architectural change). If GIL contention persists after bounded queues + GPU inference, a future phase can add an optional multiprocess analyzer host; the `CameraAttachment` contract already allows it.
