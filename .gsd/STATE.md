---
updated: 2026-12-23T12:00:00+05:30
---

# Project State

## Current Position

**Milestone:** v1.0-native  
**Completed Through:** Phase 5.10 (verified) + Post-Phase 5 Items 38–72 + **Phase 5.15 (executed, synthetic-verified; real-camera 16ch live-load confirmation deferred to on-site)**  
**Active Phase:** **Phase 5.11** user roles & permissions **executed (2026-12-23)**: A0 secure first run, 3 roles + per-user switches, operator PTZ; plus Part C (tripwire snapshot pop-up, grid crop fix). Next: Step 3 (evidence export / backup-restore / audit trail), then Step 3b, Step 6, go2rtc lockdown, Step 2. Plan: `.gsd/phases/5.11/PLAN.md` + the session plan's Part B
**Sequence:** `Phase 5.15 (DONE) → Phase 5.11 RBAC (DONE, on-site E2E owed) → Step 3 evidence/backup/audit → Step 3b service → Step 6 alarms + disk-full → go2rtc lockdown → Step 2 audio → Step 1/4 on-site → Linux Gate → Phase 6`

## Completed Phases Summary

- **Phases 1–4:** Backend rebrand (`viseron` → `tns`/`TNS`), cross-platform multiprocessing & paths, native Tornado `:8888` + `go2rtc` `:1984` + managed PostgreSQL `55432`, 25 components + 8 domains, `"TNS Surveillance"` frontend, `/components` explorer.
- **Phase 5:** Live Grid Matrix, 3-tier RBAC + Access Requests, Enhanced Logs, `/settings/health`.
- **Phases 5.5–5.8:** Multi-vendor NVR/DVR presets + hot-add, Recording & Storage (7 modes), LAN ONVIF, Stream-Through-ONVIF, exclusive ONVIF mode, OSD channel names.
- **Phase 5.9 & Items 38–67:** Lazy SQLAlchemy pools, in-process Fragmenter/`frame_reader`, RTSP throttle, Option C View-First Smart Idle, canvas JPEG cache, card unification, virtual fMP4 HLS, MSE watchdog, ONVIF encoder, live auto-retry.
- **Phase 5.10:** Global FFmpeg hwaccel + all-camera CPU fallback, nokey/GOP/scale guards, retention/download audit, async thumbnails + event coalescing, ONVIF `PullMessages` motion + demand-gated readers, YOLO tiering, health telemetry, 7-mode e2e.
- **Note (2026-12-19):** Phase folders `.gsd/phases/5.12/`, `5.13/`, and `5.14/` were removed at user request. Uncommitted analytics/tripwire/compute/recordings code remains in `viseron/` untouched unless explicitly reverted.

## This Session Summary (2026-12-23) — Phase 5.11 + Part C

- **Phase 5.11 executed:** login always on (only `webserver: auth: false` disables it); first-run Super Admin from the local machine or with the one-time setup code (`<STORAGE_PATH>/setup_code.txt`, also logged); `python -m tns reset-admin`; `permissions.py` (roles admin/write/read + PTZ/Live snapshot/Export switches) enforced on REST (`requires_permission`), websocket and `/files`; operator PTZ API + pad; `usePermissions()` across the UI; Extra-permissions switches in the Users dialogs. Guard test over every route.
- **Part C:** tripwire snapshot pop-ups on the camera's own tile (`TripwireSnapshotOverlay.tsx`, event now carries `snapshot_url`/`filename`/`seq`); grid presets no longer crop (`chooseObjectFit` in `video-rtc.js`, ≤ 8% trim or contain).
- **Windows slowness + logouts fixed:** pages and the API took 1.5–12 s on Windows because every `/cameras` request made 16–32 blocking go2rtc `/api/streams` calls on the Tornado loop; it now serves a cached stream list refreshed off the loop, single flight every 2 s (`components/go2rtc/__init__.py`). Measured median 8 ms. The 'logged out after restart' symptom was really a refresh-token rotation race at the 30-minute refresh; fixed client-side in `lib/tokens.ts` `refreshTokens` (single-flight, Web Locks, 401 → one refresh + one retry, websocket shares it).
- **Tests:** `tests/components/webserver` 644 passed; `tests/domains/object_detector` 134 passed; new frontend tests (permissions, usePermissions, ExtraPermissions, OperatorPtzController, TripwireSnapshotOverlay, videoFit).
- **This machine:** auth store is empty, so the next TNS start shows **Create Super Admin** (open it on this PC). Not committed. On-site checks owed: log in as each role; operator PTZ on a PTZ camera; tripwire walk test with the pop-up; custom-layout picture check.

## Previous Session Summary (2026-12-22) — Phase 5.15 executed

- Executed all 5 Phase 5.15 plans (4 waves) from `.gsd/phases/5.15/`. New: `lifecycle_contract.py`, `helpers/resource_pool.py`, `domains/events/` registry + migration `a1b2c3d4e5f6` (`VARCHAR(64)` trigger types, single Alembic HEAD off `f3b8d5c2a1e4`), `domains/camera/lifecycle.py` (state machine + manager), read-only `camera_lifecycle` on `/system/health`, registry-driven recorder clip dirs + analytics-snapshot kind, dynamic `RecordingTypeFilter` via `useEventTypes()`, budget-driven bounded drop-aware `SerialDelivery`, webserver request-class executor pools (`hls_live`/`media_api`/`config_api`) + shared `run_background()`.
- 33 new tests pass; existing camera/nvr/yolo/tripwire/analytics/data_stream/recordings suites remain green (6 pre-existing Windows-path/MagicMock failures in `test_camera.py` and 1 in `test_async_recorder_thumbnails.py` confirmed unrelated via stash). `dist/` rebuilt; tsc clean.
- Not committed (user must request). Deferred: real-camera live-view-freeze-under-16ch confirmation (needs on-site cameras).
- **Windows backend suite green (2026-12-22):** 54 failures + 2 errors fixed or `skipif(win32)` (POSIX-only); 5 product bugs fixed (Windows timestamp range in events/queries, analytics snapshot tier-move `KeyError`, mixed-separator `search_file` DB lookup, components-API YAML comment loss, `Filter` first-store clock tie). Full run: 2612 passed / 12 skipped / 0 failed; 2 collection errors need `hailort` (CI-only) + `pytest-alembic` installed. The earlier "pre-existing" `test_camera.py` / `test_async_recorder_thumbnails.py` failures are resolved.
- **Tripwire rewrite (2026-12-22):** new tracker (Hungarian + scale gate, tentative/confirmed, lost TTL, two-stage confidence) with a segment-intersection + hysteresis rule; per-camera `line_mode` (segment default / extended) and `jitter_sensitivity` (1-100); crossing snapshots `tw_<ms>_<seq>_<dir>.jpg` + `tripwire_events` rows are written at the crossing by `object_detector/tripwire_capture.py`, independent of recording; NVR only links clips. New `helpers/accelerators.py` picks the best YOLO device (OpenVINO Iris Xe here, 18.8 ms/frame vs 86 ms torch CPU); `openvino` added to requirements. Pending on-site: restart → confirm tier `openvino`/`xpu:0` on `/settings/health`, then raise ch14 YOLO fps 1→5 in Recording Settings; walk-test IN/OUT. Not committed.

## Last Session Summary (2026-12-21)

- **Post-Phase 5 Item 86** — Clean snapshots + reliable people-counter + exact-moment tripwire capture: *(items 2-3 superseded 2026-12-22 by the tripwire rewrite: loosening, ghost inference and the ring buffer were removed)*
  1. `show_filter=False` parameter added to `draw_object` / `draw_objects` / `put_object_label_relative` / `_get_object_text` in `viseron/tns/helpers/__init__.py`; all saved analytics snapshots, thumbnails, and `?hd=1` user snapshots (`recorder.py`, `domains/camera/__init__.py`) now omit the internal `Filter: <name>` tuning overlay. Live MJPEG debug streams unchanged.
  2. `TripwireTracker` auto-loosens on `people_counter_enabled` (max_missed 15, feet_match_distance 0.85). Added `_infer_missed_crossings()` to recover crossings YOLO missed completely on the line via ghost-track ↔ brand-new-track pairing within 1.75s. `recording_config.py` auto-bumps YOLO fps to `MIN_YOLO_FPS_FOR_TRIPWIRE=5.0` when any tripwire analytic is on.
  3. `TripwireTracker` gained a 16-frame ring buffer. On each crossing, `_pick_exact_crossing()` picks whichever buffered frame has feet nearest the tripwire line as the `PendingCrossingCapture.shared_frame`, and now emits **one capture per crossing** (not per frame) so simultaneous opposite crossings each get their own `_in.jpg` / `_out.jpg` exact-moment snapshot.
- Tests: 17 tripwire, 49 analytics/recording_config suites pass. Updated 2 tests to the per-crossing semantics; added 3 new tests. Both `.gsd/WINDOWS_GUIDE.md` Section 7 and `.gsd/LINUX_GUIDE.md` Section 8 updated per mandatory sync rule.
- Not committed per project rule (user must request).

## Prior Session Summary (2026-12-17)

- Fixed tripwire “Person XX%” overlay by excluding object-detector annotated caches from HD/clean snapshot paths.
- Hardened HD grab → seed clean cache → clean memory fallbacks.
- Diagnosed `WinError 10048` / safe mode as multi-instance port bind; cleaned zombies and restarted single `npm run dev`.
- Clarified ONVIF `GetStreamUri` timeouts as non-fatal when RTSP/live works.
- Removed all session debug instrumentation.
- Updated GSD catch-up docs for another IDE AI.

## In-Progress Work

- **Uncommitted on `win`:** The afternoon `2026-12-19` migrations `e2a7c4b9d1f3` (`trigger_direction`) and `f3b8d5c2a1e4` (`tripwire_events`) plus analytics/compute/tripwire/recordings edits are preserved; Phase 5.15's migration `a1b2c3d4e5f6` chains directly off `f3b8d5c2a1e4`; `5e3769490133` (widen `files.size` to BIGINT) chains off it and is now the single Alembic HEAD. All Phase 5.15 work is uncommitted (user must request a commit).
- **Frontend `dist/`:** Rebuild before Tornado-only UI serve after UI changes.

## Blockers

- None for Step 3 (offline-buildable).
- Linux Verification Gate still required before Phase 6 packaging.

## Context Dump

### Decisions Made (recent)
- Compute prefs → recording settings store, never YAML root (`DECISION-013`).
- Tripwire/home idle snapshots must be clean frames only (`DECISION-014`).
- Camera folder paths stay identifiers; display-name rename reverted (`DECISION-015`).
- Phase ID: Analytics/Compute = **5.12**; RBAC remains **5.11**.

### Approaches Tried
- Annotated OD `latest_snapshot` as HD fallback → caused Person boxes on tripwire → rejected.
- Folder rename to channel display names → reverted (identifiers only).
- Treating 10048 as compute-save schema failure → rejected (port conflict).

### Files of Interest
- `viseron/tns/helpers/compute_config.py`, `recording_config.py`
- `viseron/tns/domains/object_detector/tripwire.py`
- `viseron/tns/components/webserver/api/v1/camera.py` (`?hd=1`)
- `viseron/tns/domains/camera/__init__.py` (`get_cached_snapshot_path`)
- `viseron/frontend/src/components/recording/AnalyticsConfigCard.tsx`, `ComputeAcceleratorsPanel.tsx`
- `viseron/frontend/src/pages/settings/RecordingSettings.tsx`

## Next Steps

0. **Live grid WebRTC-first (2026-12-22, uncommitted):** every grid size now negotiates WebRTC alone and falls back to MSE on the same socket (`video-rtc.js`, `streamUtils.ts`; `dist/` rebuilt). Confirm on-site: reload the live grid, check go2rtc `/api/streams` shows `webrtc` consumers per substream, then rerun the soak (scratchpad script writes per-stream stalls only at the end — make it stream results before reusing). Note: Step L's `ResourceBudget` is plumbed into `subscribe_data` but no production subscriber sets one yet.
1. **On-site (probe done 2026-12-22):** NVR is a CP Plus **Uniview OEM**; substream GOP already 2–3.3 s with immediate first keyframe, so no GOP write was made — remaining live-view slowness points at host load (CPU YOLO / concurrent pulls). Still to try by hand: **Credentials / IP** on the NVR panel, and a 30-min live grid soak with motion-gated YOLO.
2. **Step 1 remainder (re-scoped 5.16)** — capability-gate existing ONVIF tuning via `CameraAttachment.capabilities()`, desired-state/read-back/reconcile for image/OSD/NTP/PTZ, TNS service user, push masks/zones, then GOP auto-apply on add/reconnect. (Device tree + detection-source selector done.)
3. **`/plan 5.11`** — Granular Per-User RBAC (`DECISION-010`, `REQ-20`).
4. **Linux Verification Gate** — `.gsd/LINUX_VERIFICATION.md`.
5. **Phase 6** — Electron offline installers.

## Active Decisions

| Decision | Choice | Made | Affects |
|----------|--------|------|---------|
| Workspace layout | Unified single repo (`tanmay328/tns`) (`[DECISION-008]`) | 2026-12-04 | All phases |
| Native serving & DB | Tornado `:8888` + `go2rtc` `:1984` + managed PostgreSQL `55432` | 2026-12-04 | Runtime & Phase 6 |
| Multiprocessing | `spawn` on Windows, `forkserver` on POSIX; in-process Fragmenter & `frame_reader` | 2026-12-10 | Core runtime |
| Default AI & Idle | `yolo` tiered CUDA→OpenVINO→CPU; Option C View-First Smart Idle Off-by-default; ONVIF-first motion | 2026-12-14 | Phase 5.10, 6 |
| Granular RBAC | 3 base roles + per-user checkboxes (`[DECISION-010]`) | 2026-12-11 | Phase 5.11 |
| Installable Software | Electron + 100% offline CUDA bundles (`[DECISION-011]`) | 2026-12-11 | Phase 6 |
| GSD Documentation | OS guides + `DEBUG.md` living changelog (`[DECISION-012]`) | 2026-12-11 | All sessions |
| Compute prefs storage | Recording store `compute:`, not YAML root (`[DECISION-013]`) | 2026-12-16 | Phase 5.12 |
| Clean HD snapshots | Never OD-annotated for tripwire/idle (`[DECISION-014]`) | 2026-12-17 | Phase 5.12 |
| Camera folder names | Identifiers only; display-name rename reverted (`[DECISION-015]`) | 2026-12-16 | Storage paths |
| Commercial VMS rule | Cross-IDE zero-hardcoding & component-isolation mandate (`[DECISION-016]`) | 2026-12-19 | All sessions / all IDEs |

## Open Concerns

- **Linux Test Verification Pending (`.gsd/LINUX_VERIFICATION.md`):** Full Windows `pytest` historically had Linux-only / CRT / timing failures; must pass on Ubuntu before Phase 6.
- **Native Python Version:** Pin Python `3.12` (`.venv` and Phase 6 portable bundles).
