---
updated: 2026-12-21T12:30:00+05:30
---

# Project State

## Current Position

**Milestone:** v1.0-native  
**Completed Through:** Phase 5.10 (verified) + Post-Phase 5 Items 38–72  
**Active Phase:** **Phase 5.15** — Camera Lifecycle & Extensible Event Registry (**Planned: 4 plans across 3 waves, ready for `/execute 5.15`**) · Next: **Phase 5.11** Granular Per-User RBAC (`/plan 5.11`)  
**Sequence:** `Phase 5.10 → Phase 5.15 (planned) → Phase 5.11 (Granular RBAC) → Linux Verification Gate → Phase 6 (Electron Offline Installers)`

## Completed Phases Summary

- **Phases 1–4:** Backend rebrand (`viseron` → `tns`/`TNS`), cross-platform multiprocessing & paths, native Tornado `:8888` + `go2rtc` `:1984` + managed PostgreSQL `55432`, 25 components + 8 domains, `"TNS Surveillance"` frontend, `/components` explorer.
- **Phase 5:** Live Grid Matrix, 3-tier RBAC + Access Requests, Enhanced Logs, `/settings/health`.
- **Phases 5.5–5.8:** Multi-vendor NVR/DVR presets + hot-add, Recording & Storage (7 modes), LAN ONVIF, Stream-Through-ONVIF, exclusive ONVIF mode, OSD channel names.
- **Phase 5.9 & Items 38–67:** Lazy SQLAlchemy pools, in-process Fragmenter/`frame_reader`, RTSP throttle, Option C View-First Smart Idle, canvas JPEG cache, card unification, virtual fMP4 HLS, MSE watchdog, ONVIF encoder, live auto-retry.
- **Phase 5.10:** Global FFmpeg hwaccel + all-camera CPU fallback, nokey/GOP/scale guards, retention/download audit, async thumbnails + event coalescing, ONVIF `PullMessages` motion + demand-gated readers, YOLO tiering, health telemetry, 7-mode e2e.
- **Note (2026-12-19):** Phase folders `.gsd/phases/5.12/`, `5.13/`, and `5.14/` were removed at user request. Uncommitted analytics/tripwire/compute/recordings code remains in `viseron/` untouched unless explicitly reverted.

## Last Session Summary (2026-12-21)

- **Post-Phase 5 Item 86** — Clean snapshots + reliable people-counter + exact-moment tripwire capture:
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

- **Uncommitted on `win` (coordinated in Phase 5.15 plans):** Working tree contains afternoon `2026-12-19` migrations `e2a7c4b9d1f3` (`trigger_direction`) and `f3b8d5c2a1e4` (`tripwire_events`, current Alembic HEAD), `test_tripwire_events_and_people_counter.py`, plus analytics/compute/tripwire/recordings edits (`c4a91e2b7d10`, `d8f1a2c3e4b5`, `uv.lock`). Phase 5.15 chains directly off `f3b8d5c2a1e4` and preserves all of them.
- **Frontend `dist/`:** Rebuild before Tornado-only UI serve after UI changes.

## Blockers

- None for starting Phase 5.11 planning.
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

1. **`/execute 5.15`** — Execute the 4 Phase 5.15 plans across 3 waves (Camera Lifecycle + Extensible Event Registry, coordinated with `f3b8d5c2a1e4` & `trigger_direction`).
2. **`/plan 5.11`** — Granular Per-User RBAC (`DECISION-010`, `REQ-20`).
3. **Linux Verification Gate** — `.gsd/LINUX_VERIFICATION.md`.
4. **Phase 6** — Electron offline installers.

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
