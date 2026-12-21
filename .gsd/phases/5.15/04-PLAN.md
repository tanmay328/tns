---
phase: 5.15
plan: 04
wave: 3
depends_on: ["01", "02", "03"]
files_modified:
  - viseron/tns/domains/camera/recorder.py
  - viseron/tns/components/webserver/api/v1/recordings.py
  - viseron/frontend/src/lib/api/recordings.ts
  - viseron/frontend/src/components/recording/RecordingTypeFilter.tsx
  - viseron/tests/domains/camera/test_camera_lifecycle.py
  - viseron/frontend/tests/components/recording/RecordingTypeFilter.test.tsx
autonomous: true
---

# Plan 5.15.04: Generic Consumer Wiring & Synthetic Lifecycle Verification Suite

## Objective
Route recorder clip folder selection and Recordings UI filter metadata through `EventTypeRegistry` (eliminating hardcoded analytics-type branches while keeping existing `trespass`, `people_counter`, `license_plate`, `trigger_direction`, and `get_people_counter_counts()` 100% intact), and add comprehensive synthetic tests verifying `0`/`1`/`N` hot add/remove, fault isolation, reverse-phase teardown, and custom event type extensibility without real cameras or DB migrations.

## Context
- Plans `5.15.01`, `5.15.02`, `5.15.03`
- `viseron/tns/domains/camera/recorder.py` (lines 1364–1382: currently hardcoded `if/elif` for `trespass` / `people_counter` / `license_plate`)
- `viseron/tns/components/webserver/api/v1/recordings.py` (`get_people_counter`, analytics snapshots)
- `viseron/frontend/src/lib/api/recordings.ts` & `viseron/frontend/src/components/recording/RecordingTypeFilter.tsx`

## Tasks

<task type="auto">
  <name>Drive recorder clip directory resolution from EventTypeRegistry</name>
  <files>viseron/tns/domains/camera/recorder.py, viseron/tns/components/webserver/api/v1/recordings.py</files>
  <action>
    - In `recorder.py` (around lines 1364–1382): replace the hardcoded `if trigger_val == "trespass" / elif "people_counter" / elif "license_plate"` chain with a registry lookup helper:
      - Normalize `trigger_val` via `get_event_type_registry().normalize_event_type(...)` (mapping legacy alias `"license_plate_recognition"` -> `"license_plate"`).
      - Look up `spec = registry.get(trigger_val)`.
      - If `spec` has `storage_subdir`, check existing camera attribute `event_clips_<subdir>_folder` first (preserving custom configured tier folders & existing paths!), otherwise fall back cleanly to `os.path.join(clips_root, spec.storage_subdir, self._camera.identifier)` (creating the directory lazily via `create_directory`).
      - Preserve `trigger_direction`, `initial_trigger_type`, `get_people_counter_counts()`, and `SnapshotDomain` handling unchanged.
    - In `recordings.py`: validate analytics snapshot `kind` against registered `supports_snapshots=True` event types from `EventTypeRegistry` instead of only a closed literal frozenset (keeping `trespass`, `people_counter`, `license_plate` working identically).
  </action>
  <verify>.\.venv\Scripts\pytest.exe viseron/tests/domains/camera/test_async_recorder_thumbnails.py viseron/tests/components/webserver/api/v1/test_analytics_snapshots.py viseron/tests/components/webserver/api/v1/test_tripwire_events_and_people_counter.py -q</verify>
  <done>Existing `trespass`/`people_counter`/`license_plate` clip paths, snapshots, and people-counter endpoints behave identically, AND registering a new synthetic event type resolves its clip directory automatically via the registry.</done>
</task>

<task type="auto">
  <name>Wire dynamic event types into RecordingTypeFilter with built-in fallback</name>
  <files>viseron/frontend/src/lib/api/recordings.ts, viseron/frontend/src/components/recording/RecordingTypeFilter.tsx, viseron/frontend/tests/components/recording/RecordingTypeFilter.test.tsx</files>
  <action>
    - In `viseron/frontend/src/lib/api/recordings.ts`: add `EventTypeInfo` type and `useEventTypes()` TanStack Query hook calling `GET /api/v1/events/types` (with `staleTime` caching and graceful fallback to the existing built-in filter options if the endpoint is unavailable/loading).
    - In `RecordingTypeFilter.tsx`: keep existing layout/props/filter keys intact while dynamically appending any additional registered custom analytics/event types (e.g., `fighting`, `door_open`) returned by `useEventTypes()` with their `display_name` (never duplicating built-in chips).
    - Add `RecordingTypeFilter.test.tsx` verifying:
      1. Built-in chips render identically when only built-ins are returned (and on API error fallback).
      2. A synthetic custom type returned by the API (e.g., `custom_door_open` -> `"Door Open"`) renders dynamically without frontend code changes.
    - Note: after frontend edits, run `npm run lint`, `npm run test` (for touched file), and `npm run build` inside `viseron/frontend/`.
  </action>
  <verify>Set-Location .\viseron\frontend; npm run test -- tests/components/recording/RecordingTypeFilter.test.tsx --run</verify>
  <done>Dynamic custom event types appear cleanly in `RecordingTypeFilter` with zero duplicates and safe fallback when the API is unreachable.</done>
</task>

<task type="auto">
  <name>Add synthetic end-to-end camera lifecycle behavioral pytest suite</name>
  <files>viseron/tests/domains/camera/test_camera_lifecycle.py</files>
  <action>
    Create `viseron/tests/domains/camera/test_camera_lifecycle.py` using purely synthetic cameras/attachments (zero real cameras, zero hardcoded IPs/vendors):
    1. **0 / 1 / N lifecycle:** Start manager with 0 cameras (`snapshot_all() == {}`), hot-add 1, hot-add 15 more (16 total), remove 1 mid-run without disturbing the other 15.
    2. **Reverse-phase teardown order:** Register synthetic attachments at phases `10, 20, 30, 40, 50, 60`; assert start log is `[10, 20, 30, 40, 50, 60]` and stop log is `[60, 50, 40, 30, 20, 10]`.
    3. **Optional attachment fault isolation:** Phase `40` optional analyzer raises `RuntimeError("corrupt weights")`; assert camera transitions to `RUNNING_DEGRADED`, phase `10/20/50` remain `ATTACHED`, and sibling camera stays `RUNNING`.
    4. **Required attachment rollback:** Phase `10` succeeds, Phase `20` (`optional=False`) raises; assert Phase `10` `detach()` ran automatically and camera state is `FAILED`.
    5. **Idle / wake timer reset:** Verify `reset_state()` runs on stateful attachment during `enter_idle()` and `wake()`.
    6. **Hot reconfigure with refcounted weights swap:** Two cameras share `model_v1.pt`; Camera A swaps to bad `broken_v2.pt` (keeps `model_v1.pt`, refcount stays 2); Camera A swaps to valid `model_v2.pt` (`model_v1.pt` refcount drops to 1 and stays loaded for Camera B); Camera B stops (`model_v1.pt` disposed).
    7. **Custom event type clip path:** Register synthetic `custom_door_open` (`storage_subdir="door_open"`), verify recorder resolves `<clips_root>/door_open/<cam_id>` cleanly without editing `recorder.py` or running migrations.
  </action>
  <verify>.\.venv\Scripts\pytest.exe viseron/tests/domains/camera/test_camera_lifecycle.py -q</verify>
  <done>All 7 synthetic behavioral tests pass with real assertions on ordering, refcounts, fault isolation, rollback, and dynamic clip path resolution.</done>
</task>

## Success Criteria
- [ ] All backend pytest suites (`test_resource_pool`, `test_event_type_registry`, `test_camera_lifecycle`, plus existing `camera`, `nvr`, `yolo`, `tripwire_events`, `analytics_snapshots`) pass.
- [ ] Frontend `RecordingTypeFilter.test.tsx`, `npm run lint`, and `npm run build` pass.
- [ ] Zero hardcoded camera/vendor/IP/count/component names introduced; `.gsd/LINUX_GUIDE.md` & `.gsd/WINDOWS_GUIDE.md` updated upon execution.
