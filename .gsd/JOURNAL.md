# JOURNAL.md — Project History

## 2026-12-03 — Project Initialized, Phases 1–2 Complete
- Cloned Viseron v3.7.x base into `viseron/`, saved `assets/tns-logo.png`, configured GSD governance.
- Completed Phase 1 (`viseron` -> `tns`/`TNS` rebrand, `platform.py`, `spawn`/`forkserver` multiprocessing) and Phase 2 (native Tornado `:8888`, `/live` WS proxy, `go2rtc` `:1984`, PostgreSQL 16 bootstrap).

## 2026-12-04 to 2026-12-10 — Phases 3–5.9 & Unified Repo Complete
- Unified `tanmay328/tns` repository (`[DECISION-008]`), set dedicated managed PostgreSQL port `55432`, and added OS platform guides (`WINDOWS_GUIDE.md`, `LINUX_GUIDE.md`, `DEBUG.md`).
- Completed Phase 3 (25 components + 8 domains native parity), Phase 4 (`"TNS Surveillance"` frontend + Components UI), Phase 5 (Live 4–64 Grid Matrix, 3-tier RBAC, Logs, Health), Phase 5.5 (Multi-Vendor NVR/DVR bulk import & non-disruptive hot-add), Phase 5.6 (Recording & Storage settings + 7 modes), Phases 5.7–5.8 (LAN ONVIF WS-Discovery, Stream-Through-ONVIF, OSD names), and Phase 5.9 (Option C View-First Smart Idle, in-process threads, lazy DB pools, zero-burst `<canvas>` cache) + stabilization Items 38–45.

## 2026-12-11 — Roadmap Locked & GSD Cleanup (`5.10 -> 5.11 -> Linux Gate -> 6`)
- Finalized sequence and architecture decisions (`[DECISION-009]`–`[DECISION-012]`): Phase 5.10 (Recording Audit), Phase 5.11 (Per-user granular RBAC checkboxes on top of 3 base roles), Ubuntu Linux verification gate, and Phase 6 (Electron desktop app + 100% offline CUDA-ready `.exe` & `.deb`/`.AppImage` bundles).
- Consolidated documentation: removed redundant `POST_PHASE_5_CHANGES.md` and cleaned stale Phase 1 entries across `STATE.md`, `TODO.md`, `SPEC.md`, `REQUIREMENTS.md`, `ARCHITECTURE.md`, and `STACK.md`.

## 2026-12-14 → 2026-12-15 — Phase 5.10 Complete + Fresh Clone Bootstrap
- Completed Phase 5.10 verification (`phases/5.10/VERIFICATION.md`); dual-OS guides and DEBUG index synced.
- Committed fresh-clone / dual-OS bootstrap (`b26a3bb`): machine-agnostic paths, `scripts/setup-windows.ps1` / `setup-linux.sh`, `requirements_native.txt`, container-only `/config` heuristics; removed duplicate client/server trees (`d2bc6d5`).

## Session: 2026-12-15 → 2026-12-17 — Phase 5.12 Analytics / Tripwire / Compute

### Objective
Ship analytics event recording + tripwire UX + Compute & Accelerators, then document for cross-IDE handoff.

### Accomplished
- Analytics (trespass / people counter / LPR) off-by-default; event clips under `event_clips/{kind}/<camera>/`; Alembic trigger enums.
- Tripwire runtime + `AnalyticsConfigCard` draw on per-camera overrides using `GET .../snapshot?hd=1`.
- Fixed Person-overlay bug: clean cache path excludes `object_detector` annotated stills; HD grab seeds clean cache + memory fallback.
- Compute & Accelerators tab; prefs in recording store (`DECISION-013`); legacy YAML `compute:` migrated/stripped.
- Recordings Clips/Snapshots toggle/grid + Trespassing / People Counter / License Plate filters.
- `/settings` redirects to `/settings/recording`; settings index hub removed.
- Reverted folder-rename-by-display-name (`DECISION-015`).
- Ops: multi-instance `WinError 10048` → safe mode; ONVIF `GetStreamUri` timeout classified non-fatal.
- Removed debug instrumentation; wrote the 5.12 handoff file (removed on 2026-12-19) + synced STATE/ROADMAP/guides/DEBUG/DECISIONS.

### Verification
- [x] Live HD clean-snapshot path exercised during debug (Person boxes gone when cache clean).
- [x] Unit/Vitest files added for compute/analytics/tripwire/snapshots.
- [ ] Formal Phase 5.12 commit + full pytest/Vitest/Linux gate package.
- [ ] Frontend `dist/` production rebuild for Tornado-only serve.

### Paused Because
GSD catch-up requested so another IDE AI can resume; Phase 5.12 code still uncommitted on `win`.

### Handoff Notes
Start at the 5.12 handoff file (removed on 2026-12-19). Next planned product phase is **5.11 Granular RBAC** (not analytics). Commit 5.12 when the user asks.

## 2026-12-27 — Old content of STATE.md, moved here unchanged

> **History, not the current state.** It was written between 2026-12-17 and 2026-12-26. Words like "uncommitted" or "next" are from then; all of it has been committed since.

### Current Position

**Milestone:** v1.0-native  
**Completed Through:** Phase 5.10 (verified) + Post-Phase 5 Items 38–72 + **Phase 5.15 (executed, synthetic-verified; real-camera 16ch live-load confirmation deferred to on-site)**  
**Active Phase:** **Phase 5.11** user roles & permissions **executed (2026-12-23)**: A0 secure first run, 3 roles + per-user switches, operator PTZ; plus Part C (tripwire snapshot pop-up, grid crop fix). Next: Step 3 (evidence export / backup-restore / audit trail), then Step 3b, Step 6, go2rtc lockdown, Step 2. Plan: `.gsd/phases/5.11/PLAN.md` + the session plan's Part B
**Sequence:** `Phase 5.15 (DONE) → Phase 5.11 RBAC (DONE, on-site E2E owed) → Step 3 evidence/backup/audit → Step 3b service → Step 6 alarms + disk-full → go2rtc lockdown → Step 2 audio → Step 1/4 on-site → Linux Gate → Phase 6`

### Completed Phases Summary

- **Phases 1–4:** Backend rebrand (`viseron` → `tns`/`TNS`), cross-platform multiprocessing & paths, native Tornado `:8888` + `go2rtc` `:1984` + managed PostgreSQL `55432`, 25 components + 8 domains, `"TNS Surveillance"` frontend, `/components` explorer.
- **Phase 5:** Live Grid Matrix, 3-tier RBAC + Access Requests, Enhanced Logs, `/settings/health`.
- **Phases 5.5–5.8:** Multi-vendor NVR/DVR presets + hot-add, Recording & Storage (7 modes), LAN ONVIF, Stream-Through-ONVIF, exclusive ONVIF mode, OSD channel names.
- **Phase 5.9 & Items 38–67:** Lazy SQLAlchemy pools, in-process Fragmenter/`frame_reader`, RTSP throttle, Option C View-First Smart Idle, canvas JPEG cache, card unification, virtual fMP4 HLS, MSE watchdog, ONVIF encoder, live auto-retry.
- **Phase 5.10:** Global FFmpeg hwaccel + all-camera CPU fallback, nokey/GOP/scale guards, retention/download audit, async thumbnails + event coalescing, ONVIF `PullMessages` motion + demand-gated readers, YOLO tiering, health telemetry, 7-mode e2e.
- **Note (2026-12-19):** Phase folders `.gsd/phases/5.12/`, `5.13/`, and `5.14/` were removed at user request. Uncommitted analytics/tripwire/compute/recordings code remains in `viseron/` untouched unless explicitly reverted.

### Session Summary (2026-12-26, afternoon) — tests on the real cameras

- **On TNSPL_1:** 15 of 16 cameras complete for 12 minutes without a gap. Channel 16 saved only sound (fixed, `DEBUG.md` RECORDING-WITHOUT-A-PICTURE). **On ceoitbox at 14:42:** the router itself answered up to 1.0 s late with only TNS on the network, and most cameras lost video. The PC had gone back to ceoitbox by itself at 13:27.
- **Built, uncommitted, `frontend/dist` rebuilt:** full tiles in every Live layout, recordings that must have a picture, no false "losing video" for cameras with a rhythm. Top entry of the OS guides.
- **Almost all continuous recordings from before 14:28 on 26 December are gone:** the drive fell below the reserve of 50 GB, and "delete the oldest" was on (both set in the app at 11:53). 6.5 GB of the drive were test recordings of the assistant (deleted since). What else took the space is not known.
- **Owed on TNSPL_1:** Live for 5 minutes, one hour of playback, two cameras in the timeline, unplug one camera, lock and proof, one event recording with proof. Stage 3: the recorder of channels 1–14 and 16 offers ONVIF search and replay, the device of channel 15 does not; no camera with a card was checked.
- **Set aside by the user:** phase 5.25 (camera time stamps, full speed, old rules).

### Session Summary (2026-12-26) — Phase 5.24 Stage 4: evidence

- **All three parts built, uncommitted, `frontend/dist` rebuilt:** activity log, locked recordings, downloads with proof. Plan and results: `.gsd/phases/5.24/`. Tried with fake cameras on the isolated copy; the user asked not to be stopped for tests in between. **Owed:** one lock and one download with proof on real cameras.
- **Every new way of deleting recordings must ask `components/storage/locks.py`.**
- **Next:** Stage 3 (5.23) needs the user's OK and a real camera with a memory card. After all stages, remind the user of the page refresh fix (`DEBUG.md`, PAGES-CANNOT-BE-REFRESHED).
- **The real recordings of this PC from before 24 December, 22:04 are gone:** a test run deleted them (`DEBUG.md`, TESTS-DELETED-REAL-RECORDINGS). Told to the user on 26 December. Tests can not reach the installed TNS any more.

### Session Summary (2026-12-25) — Phase 5.22 Stage 2: alerts, and follow-ups to Stage 1

- **Executed, uncommitted, `frontend/dist` rebuilt.** Bell with alerts for offline cameras, lost video, cameras that are not recorded and full drives; optional sending through Telegram, Discord, Gotify and MQTT; optional deletion of the oldest continuous recordings when a drive gets full (off by default). Details: top two entries of the OS guides.
- **Follow-ups to Stage 1:** shorter memory clean-ups, one player with the same buttons for all hours, cards that line up, percentage of downloads, conversions longer than 10 minutes, conversions that end when the page is closed.
- **Checked with fake cameras** on an isolated copy. Suites: backend 3322 passed and one failure from a race in `HangWatchdog.start`, fixed and that group passed 6 of 6 times; frontend 531 passed.
- **Tried by the user with fake cameras (2026-12-25, evening):** one camera, all cameras, drive almost full: all as planned. Four things came out of it and are built: alerts in the bell within about 15 s, alerts that close as soon as the video is back, a PC that stays awake while it records and tells when it slept, and pages that do not restart running cameras. Details: top entry of the OS guides, `DEBUG.md` OLD-CAMERA-STATUS-RESTARTS-CAMERAS. Last full run (2026-12-26): backend 3368 passed (13 skipped) and one failure, frontend 535 passed and one failure. Both were time limits under load and pass on their own; the backend one loaded PyTorch within a 5 s request and does not any more.
- **Messages to phones are not set up until the user asks for them** (the user's decision).
- **Owed:** tried by the user too, with a real sleep of 41 minutes and one of 6 hours. A camera whose sub stream fails stays online while it is recorded and gets an alert of its own, and every warning names its cameras (both asked for by the user); on site: unplug one camera, and the checks of Stage 1.
- **Open:** rare pauses without CPU time (`DEBUG.md`, MEMORY-CLEAN-UPS-STOP-ALL-THREADS). Question to the user: cards of record-only cameras show the picture of the last live view.
- **Next:** Stage 3 needs the user's OK for a check on a real camera with a memory card. Stage 4 (evidence) can be built with fake cameras.

### Session Summary (2026-12-24) — Phase 5.21 Stage 1: notice lost video, handle a slow network

- **Executed, uncommitted, `frontend/dist` rebuilt.** TNS measures whether recordings are complete, says why they are not (banner, badge, Health), loses less, and can record the sub stream while the network is too slow (off by default). Also: joining, exports and times corrected, far fewer pauses of the web server, playback gets past damaged pictures. Details: the four top entries of the OS guides; causes and open points: top sessions of `DEBUG.md`.
- **Checked with fake cameras only**, on an isolated copy: speed limits from 0.5 to 15 Mbps, switches, restarts, a decoder that dies, load bursts, playback, timeline, downloads and clips. All suites pass: backend 3230 (13 skipped), frontend 521.
- **Owed on-site, when this PC is on the camera network (the user says when):** (1) quiet on the good network (TNSPL_1); (2) a banner with the right reason on the weak one (ceoitbox), about 10 minutes each; (3) compare the saved frames with the "before" figures; (4) one download and one playback of a real hour. Settings stay as they are; only the user changes them.
- **Pauses of all live pictures:** main cause found and fixed: on Windows, `os.listdir` and `os.utime` stop every thread while the drive hangs. It fits the 14–16 s freezes too, but that cannot be proven afterwards (`DEBUG.md`, WEB-SERVER-PAUSES).
- **Next:** Stage 2 (alerts, camera offline, disk filling) starts after the user has tried Stage 1. The go2rtc test plan is separate and not approved.

### Session Summary (2026-12-23) — Phase 5.20 Direct cameras + Device tools

- **Executed, uncommitted:** sites without an NVR (one Add Devices button, direct wizard, move NVR channels to direct with undo) and Device tools (set up new cameras, change password / IP / clock, find moved cameras). Details: top two entries of the OS guides.
- **Overlap with 5.16:** NTP / clock and password changes are done here (`helpers/onvif_admin.py`, `camera_provisioning.py`); 5.16 should reuse them, not rebuild them.
- **On-site checks owed:** channel addresses from the real recorder and whether its cameras are reachable; ONVIF direct add; activation of one factory-new camera per brand (the feature stays marked Beta until then); password, IP and clock change on a real direct camera.
- **Known limits:** Dahua-firmware cameras need their first password set on their own page; undo of a move lasts until TNS restarts.

### This Session Summary (2026-12-23) — Phase 5.11 + Part C

- **Phase 5.11 executed:** login always on (only `webserver: auth: false` disables it); first-run Super Admin from the local machine or with the one-time setup code (`<STORAGE_PATH>/setup_code.txt`, also logged); `python -m tns reset-admin`; `permissions.py` (roles admin/write/read + PTZ/Live snapshot/Export switches) enforced on REST (`requires_permission`), websocket and `/files`; operator PTZ API + pad; `usePermissions()` across the UI; Extra-permissions switches in the Users dialogs. Guard test over every route.
- **Part C:** tripwire snapshot pop-ups on the camera's own tile (`TripwireSnapshotOverlay.tsx`, event now carries `snapshot_url`/`filename`/`seq`); grid presets no longer crop (`chooseObjectFit` in `video-rtc.js`, ≤ 8% trim or contain).
- **Windows slowness + logouts fixed:** pages and the API took 1.5–12 s on Windows because every `/cameras` request made 16–32 blocking go2rtc `/api/streams` calls on the Tornado loop; it now serves a cached stream list refreshed off the loop, single flight every 2 s (`components/go2rtc/__init__.py`). Measured median 8 ms. The 'logged out after restart' symptom was really a refresh-token rotation race at the 30-minute refresh; fixed client-side in `lib/tokens.ts` `refreshTokens` (single-flight, Web Locks, 401 → one refresh + one retry, websocket shares it).
- **Tests:** `tests/components/webserver` 644 passed; `tests/domains/object_detector` 134 passed; new frontend tests (permissions, usePermissions, ExtraPermissions, OperatorPtzController, TripwireSnapshotOverlay, videoFit).
- **This machine:** auth store is empty, so the next TNS start shows **Create Super Admin** (open it on this PC). Not committed. On-site checks owed: log in as each role; operator PTZ on a PTZ camera; tripwire walk test with the pop-up; custom-layout picture check.

### Previous Session Summary (2026-12-22) — Phase 5.15 executed

- Executed all 5 Phase 5.15 plans (4 waves) from `.gsd/phases/5.15/`. New: `lifecycle_contract.py`, `helpers/resource_pool.py`, `domains/events/` registry + migration `a1b2c3d4e5f6` (`VARCHAR(64)` trigger types, single Alembic HEAD off `f3b8d5c2a1e4`), `domains/camera/lifecycle.py` (state machine + manager), read-only `camera_lifecycle` on `/system/health`, registry-driven recorder clip dirs + analytics-snapshot kind, dynamic `RecordingTypeFilter` via `useEventTypes()`, budget-driven bounded drop-aware `SerialDelivery`, webserver request-class executor pools (`hls_live`/`media_api`/`config_api`) + shared `run_background()`.
- 33 new tests pass; existing camera/nvr/yolo/tripwire/analytics/data_stream/recordings suites remain green (6 pre-existing Windows-path/MagicMock failures in `test_camera.py` and 1 in `test_async_recorder_thumbnails.py` confirmed unrelated via stash). `dist/` rebuilt; tsc clean.
- Not committed (user must request). Deferred: real-camera live-view-freeze-under-16ch confirmation (needs on-site cameras).
- **Windows backend suite green (2026-12-22):** 54 failures + 2 errors fixed or `skipif(win32)` (POSIX-only); 5 product bugs fixed (Windows timestamp range in events/queries, analytics snapshot tier-move `KeyError`, mixed-separator `search_file` DB lookup, components-API YAML comment loss, `Filter` first-store clock tie). Full run: 2612 passed / 12 skipped / 0 failed; 2 collection errors need `hailort` (CI-only) + `pytest-alembic` installed. The earlier "pre-existing" `test_camera.py` / `test_async_recorder_thumbnails.py` failures are resolved.
- **Tripwire rewrite (2026-12-22):** new tracker (Hungarian + scale gate, tentative/confirmed, lost TTL, two-stage confidence) with a segment-intersection + hysteresis rule; per-camera `line_mode` (segment default / extended) and `jitter_sensitivity` (1-100); crossing snapshots `tw_<ms>_<seq>_<dir>.jpg` + `tripwire_events` rows are written at the crossing by `object_detector/tripwire_capture.py`, independent of recording; NVR only links clips. New `helpers/accelerators.py` picks the best YOLO device (OpenVINO Iris Xe here, 18.8 ms/frame vs 86 ms torch CPU); `openvino` added to requirements. Pending on-site: restart → confirm tier `openvino`/`xpu:0` on `/settings/health`, then raise ch14 YOLO fps 1→5 in Recording Settings; walk-test IN/OUT. Not committed.

### Last Session Summary (2026-12-21)

- **Post-Phase 5 Item 86** — Clean snapshots + reliable people-counter + exact-moment tripwire capture: *(items 2-3 superseded 2026-12-22 by the tripwire rewrite: loosening, ghost inference and the ring buffer were removed)*
  1. `show_filter=False` parameter added to `draw_object` / `draw_objects` / `put_object_label_relative` / `_get_object_text` in `viseron/tns/helpers/__init__.py`; all saved analytics snapshots, thumbnails, and `?hd=1` user snapshots (`recorder.py`, `domains/camera/__init__.py`) now omit the internal `Filter: <name>` tuning overlay. Live MJPEG debug streams unchanged.
  2. `TripwireTracker` auto-loosens on `people_counter_enabled` (max_missed 15, feet_match_distance 0.85). Added `_infer_missed_crossings()` to recover crossings YOLO missed completely on the line via ghost-track ↔ brand-new-track pairing within 1.75s. `recording_config.py` auto-bumps YOLO fps to `MIN_YOLO_FPS_FOR_TRIPWIRE=5.0` when any tripwire analytic is on.
  3. `TripwireTracker` gained a 16-frame ring buffer. On each crossing, `_pick_exact_crossing()` picks whichever buffered frame has feet nearest the tripwire line as the `PendingCrossingCapture.shared_frame`, and now emits **one capture per crossing** (not per frame) so simultaneous opposite crossings each get their own `_in.jpg` / `_out.jpg` exact-moment snapshot.
- Tests: 17 tripwire, 49 analytics/recording_config suites pass. Updated 2 tests to the per-crossing semantics; added 3 new tests. Both `.gsd/WINDOWS_GUIDE.md` Section 7 and `.gsd/LINUX_GUIDE.md` Section 8 updated per mandatory sync rule.
- Not committed per project rule (user must request).

### Prior Session Summary (2026-12-17)

- Fixed tripwire “Person XX%” overlay by excluding object-detector annotated caches from HD/clean snapshot paths.
- Hardened HD grab → seed clean cache → clean memory fallbacks.
- Diagnosed `WinError 10048` / safe mode as multi-instance port bind; cleaned zombies and restarted single `npm run dev`.
- Clarified ONVIF `GetStreamUri` timeouts as non-fatal when RTSP/live works.
- Removed all session debug instrumentation.
- Updated GSD catch-up docs for another IDE AI.

### In-Progress Work

- **Uncommitted on `win`:** The afternoon `2026-12-19` migrations `e2a7c4b9d1f3` (`trigger_direction`) and `f3b8d5c2a1e4` (`tripwire_events`) plus analytics/compute/tripwire/recordings edits are preserved; Phase 5.15's migration `a1b2c3d4e5f6` chains directly off `f3b8d5c2a1e4`; `5e3769490133` (widen `files.size` to BIGINT) chains off it and is now the single Alembic HEAD. All Phase 5.15 work is uncommitted (user must request a commit).
- **Frontend `dist/`:** Rebuild before Tornado-only UI serve after UI changes.

### Blockers

- None for Step 3 (offline-buildable).
- Linux Verification Gate still required before Phase 6 packaging.

### Context Dump

#### Decisions Made (recent)
- Compute prefs → recording settings store, never YAML root (`DECISION-013`).
- Tripwire/home idle snapshots must be clean frames only (`DECISION-014`).
- Camera folder paths stay identifiers; display-name rename reverted (`DECISION-015`).
- Phase ID: Analytics/Compute = **5.12**; RBAC remains **5.11**.

#### Approaches Tried
- Annotated OD `latest_snapshot` as HD fallback → caused Person boxes on tripwire → rejected.
- Folder rename to channel display names → reverted (identifiers only).
- Treating 10048 as compute-save schema failure → rejected (port conflict).

#### Files of Interest
- `viseron/tns/helpers/compute_config.py`, `recording_config.py`
- `viseron/tns/domains/object_detector/tripwire.py`
- `viseron/tns/components/webserver/api/v1/camera.py` (`?hd=1`)
- `viseron/tns/domains/camera/__init__.py` (`get_cached_snapshot_path`)
- `viseron/frontend/src/components/recording/AnalyticsConfigCard.tsx`, `ComputeAcceleratorsPanel.tsx`
- `viseron/frontend/src/pages/settings/RecordingSettings.tsx`

### Next Steps

0. **Live grid WebRTC-first (2026-12-22, uncommitted):** every grid size now negotiates WebRTC alone and falls back to MSE on the same socket (`video-rtc.js`, `streamUtils.ts`; `dist/` rebuilt). Confirm on-site: reload the live grid, check go2rtc `/api/streams` shows `webrtc` consumers per substream, then rerun the soak (scratchpad script writes per-stream stalls only at the end — make it stream results before reusing). Note: Step L's `ResourceBudget` is plumbed into `subscribe_data` but no production subscriber sets one yet.
1. **On-site (probe done 2026-12-22):** NVR is a CP Plus **Uniview OEM**; substream GOP already 2–3.3 s with immediate first keyframe, so no GOP write was made — remaining live-view slowness points at host load (CPU YOLO / concurrent pulls). Still to try by hand: **Credentials / IP** on the NVR panel, and a 30-min live grid soak with motion-gated YOLO.
2. **Step 1 remainder (re-scoped 5.16)** — capability-gate existing ONVIF tuning via `CameraAttachment.capabilities()`, desired-state/read-back/reconcile for image/OSD/NTP/PTZ, TNS service user, push masks/zones, then GOP auto-apply on add/reconnect. (Device tree + detection-source selector done.)
3. **`/plan 5.11`** — Granular Per-User RBAC (`DECISION-010`, `REQ-20`).
4. **Linux Verification Gate** — `.gsd/LINUX_VERIFICATION.md`.
5. **Phase 6** — Electron offline installers.

### Active Decisions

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

### Open Concerns

- **Linux Test Verification Pending (`.gsd/LINUX_VERIFICATION.md`):** Full Windows `pytest` historically had Linux-only / CRT / timing failures; must pass on Ubuntu before Phase 6.
- **Native Python Version:** Pin Python `3.12` (`.venv` and Phase 6 portable bundles).
