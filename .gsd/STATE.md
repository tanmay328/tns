---
updated: 2026-12-10T12:00:10+05:30
---

# Project State

## Current Position

**Milestone:** v1.0-native
**Phase:** 5.9 - Multi-Channel NVR Scalability, Option C View-First Smart Idle & Resource Optimization
**Status:** Active (resumed 2026-12-10T12:00:10+05:30) — Waves 1–3 (`5.9-1`, `5.9-2`, `5.9-3`) committed; Wave 4 (`5.9-4`) Task 1 partially written in working tree before transient 429 quota error
**Plan:** `5.9-4-PLAN.md` (Tasks 1–3 remaining: test files partially drafted in working tree, full checks + `frontend/dist` build, Dual-OS GSD sync)

## Last Action

- Phase 5 (`5-1` through `5-5`) completed and independently verified (`gsd-verifier`: `10/10` must-haves PASS in `.gsd/phases/5/VERIFICATION.md`):
  - Wave 1 (`bf01c77`, `c743fac5`, `e463c636`): `SurveillanceGridMatrix` `4/8/16/32/48/64` in `Live.tsx`, backend `[Role.ADMIN, Role.WRITE]` playback RBAC + `access_requests` APIs, enhanced `Logs.tsx` filters & Live Refresh.
  - Wave 2 (`bf658705`, `46e44a29`, `f9ccd2f0`): Frontend `Super Admin` / `Live View + Playback` / `Live View Only` labels, `RequestAccessDialog`, `ApproveRequestDialog`, `Users` Access Requests tab, `Drawer` & `App` playback guards.
  - Wave 3 (`c7936d13`, `5605cf37`, `89eb9ad8`): Native `/api/v1/system/health` & `/api/v1/health`, `Health.tsx` dashboard, `Header.tsx` offline camera counter, full backend/frontend verification + `viseron/frontend/dist` build.

- **Phase 5.6 Complete (`Recording, Storage Directory & Playback Settings`, Plans `5.6.1`–`5.6.7`):**
  - Wave 1 (`c2186dc`, `32e7301`, `2244515`): Cross-platform `filesystem_browser.py`, 7-mode `recording_config.py`, `.tns/recording_settings` store, and `test_recording_config.py`.
  - Wave 2 (`2544319`, `0e72b0a`, `2d08d53`, `59a2a16`, `525ad31`, `4c2f3e6`, `c9e3061`): `RecordingAPIHandler` (`/api/v1/recording/*`), camera/NVR default trigger sync, Tornado API tests, frontend API hooks, `DirectoryPickerDialog`, `RecordingScheduleSection`, and MSW handlers.
  - Wave 3 (`17de1c3`, `1448194`, `631db58`, `622b402`, `6b98b00`, `b3651b2`, `0840c9a`, `a94cbc7`): `RecordingSettings.tsx` (`/settings/recording` + Settings card), `RecordingModeBanner.tsx`, playback defaults & smart empty-state/disabled-recording guidance on `Events.tsx`/`PlayerCard.tsx`/`EventTable.tsx`/`TimelineTable.tsx`/`Recordings.tsx`, and synced defaults/mode switches in `AddCameraDialog.tsx` and `AddNvrDialog.tsx`.
  - Wave 4 (`056c82d` + doc sync): Added `RecordingSettings.test.tsx` & `PlaybackGuidance.test.tsx`, passed all `45/45` frontend Vitest files (`265/265` tests), `tsc --noEmit`, `npm run build` (fresh `viseron/frontend/dist/`), `ruff check tns tests`, and `97/97` Phase 5.6/reload backend pytest tests (full suite: `2,183` passed, with `47` failures / `5` errors in pre-existing Linux-only `forkserver`/`SIGHUP`/`NamedTemporaryFile`/POSIX-slash tests and missing optional `pytest_alembic`/`hailo_platform`).
  - Documented full file list & Phase 6 installer notes in `.gsd/POST_PHASE_5_CHANGES.md` (Item 15).
- **Platform-Specific GSD Guides Created (Item 17):** Added dedicated `.gsd/LINUX_GUIDE.md` and `.gsd/WINDOWS_GUIDE.md` documenting OS setup, paths, env vars, ports, all 25 components, all features through Phase 5.6, and test/verification procedures, and bound them into `.gemini/rules/viseron-native.md` so every future change updates both OS guides alongside `.gsd/POST_PHASE_5_CHANGES.md`.
- **Phase 5.7 Complete (`ONVIF Discovery, Stream-Through-ONVIF & Global ONVIF Enablement`, Plans `5.7.1`–`5.7.4`):**
  - Wave 1 (`ada13c7`, `8a5c052`, `504fba0`, `276b41f`): Hardened `tns/components/onvif/__init__.py` (graceful per-camera setup, hot-reload existing camera attachment, unload cleanup) and built `tns/helpers/onvif_discovery.py` + unit tests (`test_onvif_discovery.py`, `test_init.py`).
  - Wave 2 (`b21d227`, `c101373`, `e5ee090`, `30d1e97`): Added `OnvifAPIHandler` (`/api/v1/onvif/discover`, `/api/v1/onvif/profiles`, `/api/v1/onvif/enable-all`), defaulted ONVIF on in `POST /api/v1/cameras` and `POST /api/v1/nvr/bulk` with auto-port resolution & per-channel RTSP overrides, and added backend API tests.
  - Wave 3 (`1d88d65`, `f98f87e`, `80fbf26`): Added frontend `onvif.ts` API hooks/types, updated `cameras.ts` / `nvr.ts` & MSW handlers, and upgraded `AddCameraDialog.tsx` with LAN ONVIF scan, auto/manual ONVIF port, Stream-through-ONVIF profile fetch, and default-ON Enable ONVIF switch.
  - Wave 4 (`7a28103`, `d779e00`, `602e0ae`, `cee8d32`): Upgraded `AddNvrDialog.tsx` and `Cameras.tsx` (1-click Enable ONVIF), extended Vitest coverage, verified full backend + frontend build (`viseron/frontend/dist`), and synced `.gsd/POST_PHASE_5_CHANGES.md`, `.gsd/LINUX_GUIDE.md`, and `.gsd/WINDOWS_GUIDE.md`.
  - Independent verification (`gsd-verifier`): `12/12` must-haves PASS in `.gsd/phases/5.7/VERIFICATION.md`.
- **Debug Fix (`Post-Phase 5 Item 33` — Safe Mode from Unresolved `!secret` Tags):** Diagnosed Safe Mode boot caused by Components UI saving `registry.py`'s `!secret onvif_user`/`!secret onvif_pass` starter template without `secrets.yaml`; added unresolved-`!secret` HTTP `400` guard in `ComponentsAPIHandler.update_component()`, replaced `!secret` in all 6 starter `yaml_template` entries (`registry.py`), ordered `storage` before `webserver` in `activate_safe_mode()`, repaired local `%LOCALAPPDATA%\TNS\config\config.yaml`, and synced `.gsd/DEBUG.md`, `.gsd/POST_PHASE_5_CHANGES.md`, `.gsd/LINUX_GUIDE.md`, and `.gsd/WINDOWS_GUIDE.md`.
- **Phase 5.8 Complete (`5.8-1`, `5.8-2`, `5.8-3`):**
  - Wave 1 (`3a240cf`, `265535d`, `7d2c912`): Fixed IP-sorted ONVIF discovery, excluded `video_source_token=None` bogus profiles, grouped before natural numeric channel ordering, ranked `Main`/`Sub` hints over `0x0` resolution, extracted `GetOSDs` `channel_name` + `rtsp_port`, and added explicit `channel_paths` / optional `path_template` in `nvr_presets.py` & `nvr.py`.
  - Wave 2 (`d9aad07`, `92eb648`, `67fb114`, `1ceddf1`): Upgraded `AddNvrDialog.tsx` and `AddCameraDialog.tsx` with exclusive `ONVIF` (default) vs `Manual RTSP` toggle, searchable `Autocomplete` device & profile selectors, full device/profile switch sync & reset, OSD channel names, `Search Channels`, single-line aligned toolbars, and explicit `channel_paths` probing/submission.
  - Wave 3 (`31ba65c`, `890c8eb`, `204e91c`, `047c1ad`): Added comprehensive backend unit/API tests (`41/41` passed, Ruff `0` errors) and frontend Vitest coverage (`49/49` files, `294/294` tests passed), passed Prettier/ESLint/`tsc --noEmit`/`npm run build` (`viseron/frontend/dist/`), and synced `.gsd/POST_PHASE_5_CHANGES.md` (Item 34), `.gsd/LINUX_GUIDE.md`, and `.gsd/WINDOWS_GUIDE.md`.
  - Independent verification (`gsd-verifier`): `14/14` must-haves PASS in `.gsd/phases/5.8/VERIFICATION.md`.
- **Phase 5.9 (`5.9-1`, `5.9-2`, `5.9-3` Committed; `5.9-4` In Progress):**
  - Wave 1 (`5.9-1` ✅ `fbbf266`, `c9ab7ec`, `17abc3e`): Lazy SQLAlchemy engine (`get_engine()`/`get_worker_engine()`/`dispose_engines()`), lightweight in-process `FragmenterThreadPoolWorker` + FFmpeg `frame_reader` `RestartableThread` & `queue.Queue(maxsize=2)` (`AbstractMotionDetectorScanner` untouched), max-3 per-host RTSP `acquire_host_slot` throttle, and shared `ONVIFClient` + WSDL cache + `ThreadWatchDog` clean `unload()`.
  - Wave 2 (`5.9-2` ✅ `75ece8a`, `2ddd494`, `06c4e44`, `92beeeb`, `f766599`, `c2d4f03`): Option C View-First Smart Idle lifecycle + skipped boot `ffprobe` (`Stream(..., lazy_probe=True)` waking via `ensure_probed()`), zero-burst cached `GET /snapshot` + browser JPEG upload `POST /snapshot/cache`, lazy `Fragmenter._log_pipe_ffmpeg`, ONVIF password-digest cache key, `probe_nvr_channels()` `3s` timeout cap for `>8` channels, `system.py` `view_first_idle` telemetry, `cameras.py` `substream_path` credentials edit + Everything Off defaults, NVR Everything Off defaults, and `recording_config.py` `"off"` / `"none"` baseline + bidirectional `"none"` engine sync.
  - Wave 3 (`5.9-3` ✅ `cf81e5b`, `365e53e`, `f809250`, `9305d13`): Minimal `AddCameraDialog` & `AddNvrDialog` (no `Enable Live View (go2rtc)` switch, ONVIF/RTSP + ID + `Enable ONVIF` visible, Detection/Recording/Substream collapsed in `"Advanced Recording & AI"` accordion Off by default), zero-interval View-First `CameraCard` (`"Live Only"` / `"Active"` badge, `"Live View Ready"` cold placeholder, all card buttons intact), browser `<canvas>` last-preview upload in `LivePlayer`, `"Starting recording..."` manual wake feedback in `CustomControls`, `Substream Path` in `EditCredentialsDialog`, `"Live Ready"` status in `Health.tsx`, and `RecordingSettings` View-First tip + preset deactivation (`engine: "none"` + `scan_on_motion_only: false`).
  - Wave 4 (`5.9-4` 🔄): Started Task 1 test creation (`viseron/tests/components/onvif/test_init.py`, `test_lazy_engine.py`, `test_nvr_stagger.py` in working tree) before subagent hit a transient HTTP 429 quota error. Remaining: finish Task 1–2 test suites & full `ruff`/`pytest`/`prettier`/`eslint`/`tsc`/`vitest`/`vite build`, then sync `.gsd/POST_PHASE_5_CHANGES.md`, `.gsd/LINUX_GUIDE.md`, and `.gsd/WINDOWS_GUIDE.md` + run `/verify 5.9`.

## Next Steps

1. Finish Wave 4 (`5.9-4-PLAN.md` Tasks 1–3) — complete Option C unit/API/frontend tests, run full checks + `npm run build` (`viseron/frontend/dist/`), sync Dual-OS GSD docs, and run `/verify 5.9`.
2. **Linux Workstation Bootstrap & Verification Gate:** When pulling onto Ubuntu Linux, read `.gsd/LINUX_GUIDE.md` first for full setup (Python 3.11/3.12 venv, `apt` deps, `opencv-python`, `go2rtc` Linux binary, `frontend/dist` build, non-root PostgreSQL `55432`), then follow `.gsd/LINUX_VERIFICATION.md` — ensure `localhost:55432` has no live PostgreSQL running during `pytest`, run `cd viseron && pytest tests` (plus `test_migrations.py` with `pytest-alembic` and `test_hailo_process.py` where applicable), and verify all `47 failed, 5 errors` deferred Windows checks pass on Linux.
3. When ready for packaging, run `/plan 6` (or `/research-phase 6`) — **must read `.gsd/POST_PHASE_5_CHANGES.md`, `.gsd/LINUX_GUIDE.md`, `.gsd/WINDOWS_GUIDE.md`, and `.gsd/LINUX_VERIFICATION.md` alongside Phases 1–5.8** — to plan **Phase 6: Windows & Ubuntu Linux Installers** (`TNS-Surveillance-Setup.exe` and `tns-surveillance.deb` / `install.sh` + `systemd`).

## Active Decisions

| Decision | Choice | Made | Affects |
|----------|--------|------|---------|
| Workspace layout | **Single unified repo** (`tanmay328/tns` at root) containing `.gsd/`, rules, `assets/`, `installers/`, and `viseron/` app code (`viseron_old/` gitignored; supersedes dual-repo split) | 2026-12-04 | All phases |
| Replace Nginx natively | Serve `frontend/dist` and `/live` WS proxy directly from Tornado on port `8888` | 2026-12-03 | Phase 2, 4, 5 |
| Windows multiprocessing | Use `spawn` on `win32` and `forkserver` on POSIX via `child_process_context.py` | 2026-12-03 | Phase 1 |
| Native DB strategy | Support native local PostgreSQL 16 service (`tns` DB on dedicated default port `55432` to avoid host `5432` conflicts) + external `POSTGRES_DATABASE_URL` | 2026-12-04 | Phase 2, 5, 6 |
| TNS Rebrand | Backend `viseron` -> `tns`/`TNS` in Plan 1.1; Frontend `"TNS Surveillance"` + `assets/tns-logo.png` in Phase 4 | 2026-12-03 | Phase 1, 4, 5 |
| Default native AI detector | Keep `darknet` for legacy `.weights`/`.cfg`, but default native configs/installers to `yolo` (`yolov8n.pt`, auto-downloads via `ultralytics`) so missing Darknet weights never block `nvr` | 2026-12-04 | Phase 6 |
| Native binaries & URL paths | Bundle `go2rtc` in `<app>/bin` or `<CONFIG_DIR>/bin`; escape/normalize Windows paths in Tornado `/files` regexes (`4b23aaac`); percent-encode `@` (`%40`) in `go2rtc` RTSP URLs | 2026-12-04 | Phase 6 |

## Blockers

- None for Phase 1 execution.
- Host has global Python `3.15.0`; ML wheels in `viseron/requirements.txt` target Python `3.10–3.12` (provision a 3.11/3.12 venv for Phase 3/5).

## Concerns

- Renaming `viseron` -> `tns` touches ~232 backend files + `tests/`; Plan 1.1 must run AST/symbol-aware replacement and verify with `ruff` + `pytest` so zero broken imports remain.
- `SharedMemory` lifecycle on Windows (`mprt_monkeypatch.py`) must be tested explicitly in Phase 1.
- **Linux Test Verification Pending (`.gsd/LINUX_VERIFICATION.md`):** Full Windows `pytest` run (`task-380`) had `47 failed, 5 errors` (`19` failed + `5` errors in Linux-only `forkserver`/`SIGHUP`/Orin tests, `9` Windows `NamedTemporaryFile` locks, `12` POSIX `/` path/filename assumptions, and `7` host/CRT/timing/filter items: `test_events.py`, `test_hls.py`, `test_tune.py`, `test_abstract_object_detector.py`, `test_filter.py::test_should_store`) plus `2` ignored collection files (`test_migrations.py`, `test_hailo_process.py`); verify all on Ubuntu Linux before signing off Phase 6 Linux support.

## Session Context

- Brand logo saved at `assets/tns-logo.png`.
- Upstream source at `viseron/` (v3.7.x base, 72 frontend files + 232 backend files referencing `viseron`).
