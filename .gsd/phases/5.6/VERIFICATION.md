---
phase: 5.6
verified: 2026-12-04T23:00:41.0308817+05:30
status: passed
score: 22/22 must-haves verified
is_re_verification: false
---

# Phase 5.6 Verification

## Phase Goal
Deliver full admin UI and API control over recording modes, storage directory selection, retention/quotas, recording schedules, per-camera overrides, and playback window configuration via **Settings → Recording & Storage** (`/settings/recording`) backed by `/api/v1/recording/*`:
1. Cross-platform server-side filesystem directory picker (`filesystem_browser.py` + `DirectoryPickerDialog.tsx`) writing `storage.recorder.tiers` / `storage.snapshots.tiers` in `config.yaml` while preserving comments and `!secret` tags.
2. Complete 7 recording mode presets (`off`, `motion_only`, `continuous_only`, `continuous_motion`, `ai_yolo`, `continuous_ai`, `motion_ai_hybrid`) + `custom` inference, Motion Detector (`background_subtractor` / `mog2` / `none`, `trigger_event_recording`), YOLO AI labels/confidence/model/device, Lookback/Idle Timeout/Event Clip timing, retention quotas (`max_age` + `max_size`), Recording Schedule (`RecordingScheduleSection.tsx`), per-camera zero-restart overrides, and actionable **Restart Required** + **Restart TNS Now** (`restart_tns` WS command).
3. Playback window preferences (`default_tab`, `default_playback_speed`, `lookback_adjust`, `group_cameras`, `show_mode_banner`) persisted in `.tns/recording_settings`, applied to `Events.tsx` and `PlayerCard.tsx`, with active mode/retention badges (`RecordingModeBanner.tsx`) and smart empty-state/disabled-recording guidance across `EventTable.tsx`, `TimelineTable.tsx`, and `Recordings.tsx` respecting 3-tier RBAC (`Role.ADMIN` vs `Role.WRITE`).
4. Synced recording defaults and motion/continuous switches in `+ Add Camera` (`AddCameraDialog.tsx` / `POST /api/v1/cameras`) and `+ Add NVR / DVR` (`AddNvrDialog.tsx` / `POST /api/v1/nvr/bulk`).
5. Comprehensive backend/frontend test suites, fresh production `viseron/frontend/dist/` bundle for Tornado `:8888`, and synchronized GSD documentation (`.gsd/POST_PHASE_5_CHANGES.md` Item 15, `.gsd/ROADMAP.md`, `.gsd/STATE.md`).

---

## Must-Haves

### Truths
| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | Filesystem browser enumerates Windows drive roots (`C:\`, `D:\`, etc.) and Linux mount roots safely, reports disk usage via `psutil`, tests directory writability, rejects reserved temp paths (`/tmp`, `/tmp/tns`, `TEMP_DIR`), and creates new folders without path traversal | ✓ VERIFIED | Inspected `viseron/tns/helpers/filesystem_browser.py` (`list_root_locations`, `get_disk_metrics`, `is_directory_writable` using `.tns_write_probe_<uuid>`, `browse_directory`, `create_directory_safe`); `tests/helpers/test_recording_config.py` passed (`3` filesystem browser tests covering drive/OSError resilience, hidden/system filtering, reserved paths, and traversal rejection) |
| 2 | Recording config helper defines all 7 recording modes plus `custom` inference, reads/writes `storage.recorder.tiers` and `storage.snapshots.tiers` using `normalize_tier_path` and `StorageRoot` validation, and preserves `config.yaml` comments and `!secret` tags via `ruamel.yaml` | ✓ VERIFIED | Inspected `viseron/tns/helpers/recording_config.py` (`RECORDING_MODES`, `_infer_mode`, `_apply_storage_to_config`, `_resolve_secrets_for_validation`, `_load_yaml_rt`, `_atomic_dump_yaml`); `test_recording_config.py` passed (`7` parametrized mode tests, `!secret` & comment preservation test, engine cleanup test, and validation rollback tests) |
| 3 | Playback window settings and default new-camera recording profile persist cleanly in `.tns/recording_settings` via `tns.helpers.storage.Storage` without modifying `config.yaml` | ✓ VERIFIED | Inspected `viseron/tns/helpers/recording_config.py` (`RECORDING_SETTINGS_STORAGE_KEY = "recording_settings"`, `get_playback_settings`, `save_playback_settings`, `update_recording_settings`, `apply_recording_defaults_to_camera`) and `tns/helpers/storage.py`; `test_playback_settings_and_summary` and `test_apply_recording_defaults_to_camera_compatibility` passed |
| 4 | `GET/PUT /api/v1/recording/settings`, `GET /api/v1/recording/directories`, `POST /api/v1/recording/directories/create`, `PUT /api/v1/recording/cameras/<id>`, and `PUT /api/v1/recording/playback` enforce `Role.ADMIN`, while `GET /api/v1/recording/playback` allows `Role.ADMIN` and `Role.WRITE` | ✓ VERIFIED | Inspected `viseron/tns/components/webserver/api/v1/recording.py` (`RecordingAPIHandler.routes`), `api/v1/__init__.py` (`"recording"` in `API_V1_ENDPOINTS`), `api/handlers.py` (`requires_role`), and verified `get_handler('v1', 'recording/settings') == RecordingAPIHandler`; `test_recording_api.py::TestRecordingAPI::test_recording_endpoints_rbac` passed against real Tornado `TestAppBaseAuth` (`Role.READ` 403, `Role.WRITE` 200 on `GET /recording/playback` and 403 elsewhere, `Role.ADMIN` 200) |
| 5 | Saving storage path or tier retention writes `config.yaml` and returns `restart_required: true` via `reload_config`, while saving motion/YOLO/camera recorder/schedule settings hot-reloads with `restart_required: false` | ✓ VERIFIED | Inspected `recording.py` (`put_settings_endpoint`, `put_camera_recording_endpoint`), `tns/const.py` (`DEFAULT_COMPONENTS = {"webserver", "storage"}`), and `tns/reload.py` (`_check_default_component_changes`); `test_recording_api.py` passed (`test_put_settings_storage_restart_vs_mode_hot_reload_and_validation`, `test_put_camera_recording_override_hot_reloads`, `test_playback_settings_persist_without_reload`) |
| 6 | `POST /api/v1/cameras` and `POST /api/v1/nvr/bulk` sync recording triggers (`trigger_event_recording`, `continuous_recording`, `lookback`, `idle_timeout`, YOLO labels) from saved defaults or request flags while preserving backwards compatibility with existing camera/NVR tests | ✓ VERIFIED | Inspected `viseron/tns/components/webserver/api/v1/cameras.py` (`ADD_CAMERA_SCHEMA`, `_add_camera_to_config`) and `nvr.py` (`BULK_NVR_SCHEMA`, `_add_nvr_channels_to_config`) calling `apply_recording_defaults_to_camera`; `test_recording_api.py::test_post_cameras_and_nvr_bulk_sync_recording_defaults`, `test_cameras_add.py` (`3/3`), and `test_nvr_api.py` (`4/4`) all passed |
| 7 | Frontend API client (`recording.ts`) exposes typed interfaces and TanStack Query hooks for recording settings, directory browsing/creation, per-camera overrides, and playback preferences | ✓ VERIFIED | Inspected `viseron/frontend/src/lib/api/recording.ts` (`useRecordingSettings`, `useRecordingPlayback`, `useBrowseDirectories`, `useCreateDirectory`, `useUpdateRecordingSettings`, `useUpdateCameraRecording`, `useUpdatePlaybackSettings`); `tsc --pretty --noEmit` and ESLint exited `0` |
| 8 | `DirectoryPickerDialog` supports browsing Windows drive roots and Linux directories, clickable path breadcrumbs, disk usage/writability indicators, inline New Folder creation, and selecting a folder | ✓ VERIFIED | Inspected `viseron/frontend/src/components/recording/DirectoryPickerDialog.tsx`; `RecordingSettings.test.tsx` test 2 verified `D:\` drive browsing, `CCTV-2026` creation via `POST /api/v1/recording/directories/create`, writability check, and folder selection |
| 9 | `RecordingScheduleSection` provides a visual weekday/time window builder generating valid cron expressions (plus optional raw cron inspection) and timezone selector | ✓ VERIFIED | Inspected `viseron/frontend/src/components/recording/RecordingScheduleSection.tsx` (Event & Continuous windows, `HH:MM` inputs, `*/mon-fri/sat-sun` day presets, `Show Raw Cron` toggle, `useProfileAvailableTimezones` Autocomplete wired to `/api/v1/profile/available_timezones`) |
| 10 | MSW handlers include `/api/v1/recording/*` routes so all Vitest runs have complete mock coverage before Wave 3 UI wiring | ✓ VERIFIED | Inspected `viseron/frontend/tests/mocks/handlers.ts` (lines 1220–1694 covering all 7 `/recording/*` endpoints); full Vitest run (`45/45` files, `265/265` tests) passed cleanly |
| 11 | Admins can navigate to `Settings → Recording & Storage` (`/settings/recording`) via `App.tsx` route and Settings menu card | ✓ VERIFIED | Inspected `viseron/frontend/src/App.tsx` (`/settings/recording` nested under `<RequireRole userRole={["admin"]} />` -> `/settings`) and `viseron/frontend/src/pages/settings/index.tsx` (`Recording & Storage` item linking to `/settings/recording`) |
| 12 | `RecordingSettings.tsx` exposes all 7 recording mode presets, Storage Directory selection via `DirectoryPickerDialog`, Continuous/Events/Snapshots retention quotas (days + GB), Motion Detector & YOLO AI controls, Lookback/Idle Timeout/Event Clip timing, `RecordingScheduleSection`, Per-Camera Overrides, and Playback Window Configuration | ✓ VERIFIED | Inspected `viseron/frontend/src/pages/settings/RecordingSettings.tsx` (4 complete tabs with zero stubs/TODOs); `RecordingSettings.test.tsx` passed (`4/4` tests covering presets, directory picker, retention, per-camera overrides + reset, and playback defaults save) |
| 13 | Saving storage path/retention changes displays an actionable `Restart Required` banner with a one-click `Restart TNS Now` button (via `restartTns` WebSocket command), while non-storage changes hot-reload without restart | ✓ VERIFIED | Inspected `RecordingSettings.tsx` (`handleRestartNow` -> `restartTns`), `lib/commands.ts` (`export const restartTns = restartViseron`), `lib/messages.ts` (`type: "restart_tns"`), and backend `websocket_api/commands.py` (`@websocket_command({vol.Required("type"): "restart_tns"})`); `RecordingSettings.test.tsx` asserted `{ type: "restart_tns" }` dispatch |
| 14 | `Events.tsx` applies `playback.default_tab` when `?tab=` is not explicitly specified in the URL, and `PlayerCard` initializes `playbackRate` / `useReferencePlayerStore.playbackSpeed` from `playback.default_playback_speed` | ✓ VERIFIED | Inspected `viseron/frontend/src/pages/Events.tsx` (`explicitTabOnMount`, `default_playback_speed`, `lookback_adjust`, `group_cameras`) and `PlayerCard.tsx` (`playbackSpeed` sync + `loadedmetadata`/`play` listeners); `Events.test.tsx` (`5/5`), `PlaybackGuidance.test.tsx` (`4/4`), and `PlayerCard.test.tsx` (`7/7`) passed |
| 15 | `Events.tsx` and `Recordings.tsx` display a compact Active Recording Mode & Retention status banner (respecting `show_mode_banner` and RBAC: admin gets Configure link to `/settings/recording`, write role sees read-only summary) | ✓ VERIFIED | Inspected `RecordingModeBanner.tsx`, `Events.tsx`, and `Recordings.tsx` (`useRecordingSettings(isAdmin)` avoids calling admin-only endpoint for `write` users); verified by `Events.test.tsx`, `Recordings.test.tsx` (`5/5`), and `PlaybackGuidance.test.tsx` |
| 16 | `EventTable.tsx`, `TimelineTable.tsx`, and `Recordings.tsx` show smart, actionable empty-state guidance explaining when recording is Off, when continuous recording is disabled for Timeline, or when no motion/AI trigger has fired yet | ✓ VERIFIED | Inspected `EventTable.tsx` (retaining `"No Events found for {dateString}."`), `TimelineTable.tsx` (preserving timeline grid), and `Recordings.tsx` (preserving `NoCamerasConfigured`); `EmptyStateGuidance.test.tsx` (`2/2`), `Recordings.test.tsx` (`5/5`), and `PlaybackGuidance.test.tsx` passed |
| 17 | `AddCameraDialog` and `AddNvrDialog` fetch saved recording defaults via `useRecordingSettings(open)` when opened and initialize Motion Detector, YOLO AI, Motion Triggers Recording, and 24/7 Continuous Recording switches accordingly | ✓ VERIFIED | Inspected `viseron/frontend/src/components/camera/AddCameraDialog.tsx` and `AddNvrDialog.tsx` (`useRecordingSettings(open)` initializing `motionDetector`, `enableYolo`, `triggerMotionRecording`, and `continuousRecording` from top-level `RecordingSettingsResponse` fields with safe fallbacks) |
| 18 | Users adding a single camera or bulk NVR channels can explicitly toggle `"Record on Motion"` and `"24/7 Continuous Recording"` (with badge showing synced global defaults) and invalidate recording caches on success | ✓ VERIFIED | Inspected `AddCameraDialog.tsx`, `AddNvrDialog.tsx`, `lib/api/cameras.ts`, and `lib/api/nvr.ts` (`["recording", "settings"]` and `["recording", "playback"]` invalidation); `AddCamera.test.tsx` (`2/2`) and `AddNvrDialog.test.tsx` (`2/2`) passed |
| 19 | Frontend Vitest tests verify `RecordingSettings.tsx` (directory picker browse/create/select, 7 mode presets, retention quotas, per-camera override, playback settings save, restart-required banner) and `PlaybackGuidance` (`Events` default tab/speed, `Recordings` mode badge & empty-state guidance) | ✓ VERIFIED | Executed `vitest run` on all 8 Phase 5.6 test files (`31/31` tests passed, including `RecordingSettings.test.tsx` `4/4` and `PlaybackGuidance.test.tsx` `4/4`) |
| 20 | Frontend TypeScript, scoped ESLint/Prettier, full Vitest suite, and Vite production build (`viseron/frontend/dist/`) pass cleanly | ✓ VERIFIED | `tsc --pretty --noEmit` exited `0`; ESLint & Prettier (`--end-of-line auto`) on all 24 Phase 5.6 frontend files exited `0` (only 1 pre-existing out-of-scope error in untouched `EditCredentialsDialog.tsx:219`); full `vitest run` passed `45/45` files (`265/265` tests); `npm run build` exited `0` in `7.87s` producing fresh `dist/index.html` and `RecordingSettings-D6wtyS0N.js` |
| 21 | Backend `ruff` and Phase 5.6 / camera / NVR / reload `pytest` suites pass cleanly across `viseron/` | ✓ VERIFIED | `ruff check tns tests` exited `0` (`All checks passed!`); `ruff format --check` on all 8 Phase 5.6 Python files exited `0`; `pytest` passed `97/97` across `test_recording_config.py`, `test_recording_api.py`, `test_cameras_add.py`, `test_nvr_api.py`, `test_reload.py`, and `test_reload_nondisruptive.py` |
| 22 | `.gsd/POST_PHASE_5_CHANGES.md`, `.gsd/ROADMAP.md`, and `.gsd/STATE.md` accurately record Phase 5.6 completion and Phase 6 installer notes | ✓ VERIFIED | Inspected `.gsd/POST_PHASE_5_CHANGES.md` Item 15 (every commit hash verified against `git log`, full backend/frontend/test file paths, and Phase 6 installer notes), `.gsd/ROADMAP.md` (`✅ Complete`, `7/7`), and `.gsd/STATE.md` |

### Artifacts
| Path | Exists | Substantive | Wired |
|------|--------|-------------|-------|
| `viseron/tns/helpers/filesystem_browser.py` | ✓ | ✓ | ✓ |
| `viseron/tns/helpers/recording_config.py` | ✓ | ✓ | ✓ |
| `viseron/tns/components/webserver/api/v1/recording.py` | ✓ | ✓ | ✓ |
| `viseron/tns/components/webserver/api/v1/__init__.py` | ✓ | ✓ | ✓ |
| `viseron/tns/components/webserver/api/v1/cameras.py` | ✓ | ✓ | ✓ |
| `viseron/tns/components/webserver/api/v1/nvr.py` | ✓ | ✓ | ✓ |
| `viseron/tests/helpers/test_recording_config.py` | ✓ | ✓ | ✓ |
| `viseron/tests/components/webserver/api/v1/test_recording_api.py` | ✓ | ✓ | ✓ |
| `viseron/frontend/src/lib/api/recording.ts` | ✓ | ✓ | ✓ |
| `viseron/frontend/src/lib/api/cameras.ts` | ✓ | ✓ | ✓ |
| `viseron/frontend/src/lib/api/nvr.ts` | ✓ | ✓ | ✓ |
| `viseron/frontend/src/lib/commands.ts` | ✓ | ✓ | ✓ |
| `viseron/frontend/src/components/recording/DirectoryPickerDialog.tsx` | ✓ | ✓ | ✓ |
| `viseron/frontend/src/components/recording/RecordingScheduleSection.tsx` | ✓ | ✓ | ✓ |
| `viseron/frontend/src/components/recording/RecordingModeBanner.tsx` | ✓ | ✓ | ✓ |
| `viseron/frontend/src/pages/settings/RecordingSettings.tsx` | ✓ | ✓ | ✓ |
| `viseron/frontend/src/App.tsx` | ✓ | ✓ | ✓ |
| `viseron/frontend/src/pages/settings/index.tsx` | ✓ | ✓ | ✓ |
| `viseron/frontend/src/pages/Events.tsx` | ✓ | ✓ | ✓ |
| `viseron/frontend/src/components/events/PlayerCard.tsx` | ✓ | ✓ | ✓ |
| `viseron/frontend/src/components/events/events/EventTable.tsx` | ✓ | ✓ | ✓ |
| `viseron/frontend/src/components/events/timeline/TimelineTable.tsx` | ✓ | ✓ | ✓ |
| `viseron/frontend/src/pages/recordings/Recordings.tsx` | ✓ | ✓ | ✓ |
| `viseron/frontend/src/components/camera/AddCameraDialog.tsx` | ✓ | ✓ | ✓ |
| `viseron/frontend/src/components/camera/AddNvrDialog.tsx` | ✓ | ✓ | ✓ |
| `viseron/frontend/tests/mocks/handlers.ts` | ✓ | ✓ | ✓ |
| `viseron/frontend/tests/pages/RecordingSettings.test.tsx` | ✓ | ✓ | ✓ |
| `viseron/frontend/tests/pages/PlaybackGuidance.test.tsx` | ✓ | ✓ | ✓ |
| `viseron/frontend/tests/pages/Events.test.tsx` | ✓ | ✓ | ✓ |
| `viseron/frontend/tests/pages/recordings/Recordings.test.tsx` | ✓ | ✓ | ✓ |
| `viseron/frontend/tests/components/events/EmptyStateGuidance.test.tsx` | ✓ | ✓ | ✓ |
| `viseron/frontend/tests/components/events/PlayerCard.test.tsx` | ✓ | ✓ | ✓ |
| `viseron/frontend/dist/index.html` | ✓ | ✓ | ✓ |
| `.gsd/POST_PHASE_5_CHANGES.md` | ✓ | ✓ | ✓ |

### Key Links
| From | To | Via | Status |
|------|----|-----|--------|
| `APIRouter` (`api/__init__.py`) + `api/v1/__init__.py` | `RecordingAPIHandler` (`recording.py`) | `"recording"` in `API_V1_ENDPOINTS` + `get_handler("v1", "recording/settings")` | ✓ WIRED |
| `RecordingAPIHandler` (`recording.py`) | `filesystem_browser.py` & `recording_config.py` + `reload_config` | Executor calls + `BaseAPIHandler` `requires_role` (`ADMIN` vs `ADMIN`/`WRITE`) | ✓ WIRED |
| `cameras.py` & `nvr.py` | `recording_config.py` | `apply_recording_defaults_to_camera(...)` in `_add_camera_to_config` / `_add_nvr_channels_to_config` | ✓ WIRED |
| `RecordingSettings.tsx` | `/api/v1/recording/*` + `DirectoryPickerDialog` + `RecordingScheduleSection` + `restart_tns` WS | TanStack Query hooks (`lib/api/recording.ts`) + `restartTns(viseron.connection)` (`lib/commands.ts` -> `lib/messages.ts` -> `websocket_api/commands.py`) | ✓ WIRED |
| `App.tsx` & `pages/settings/index.tsx` | `RecordingSettings.tsx` (`/settings/recording`) | Lazy import under `<RequireRole userRole={["admin"]} />` + Settings menu item | ✓ WIRED |
| `Events.tsx`, `PlayerCard.tsx`, `EventTable.tsx`, `TimelineTable.tsx`, `Recordings.tsx` | `/api/v1/recording/playback` + `RecordingModeBanner.tsx` | `useRecordingPlayback(canReadPlayback)` + `useReferencePlayerStore` + `useFilterStore` | ✓ WIRED |
| `AddCameraDialog.tsx` & `AddNvrDialog.tsx` | `/api/v1/recording/settings` + `/cameras` / `/nvr/bulk` | `useRecordingSettings(open)` + cache invalidation of `["recording", "settings"]` / `["recording", "playback"]` | ✓ WIRED |
| `tns/components/webserver/frontend_handler.py` | `viseron/frontend/dist/index.html` + `assets/*.js` | `resolve_frontend_dir()` returning `C:\Users\ACER\Desktop\tns\viseron\frontend\dist` | ✓ WIRED |

---

## Verification Command Evidence

1. **Backend Ruff Lint & Format Check:**
   - `Set-Location "c:\Users\ACER\Desktop\tns\viseron"; c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe check tns tests; exit $LASTEXITCODE` → Exit `0` (`All checks passed!`)
   - `Set-Location "c:\Users\ACER\Desktop\tns\viseron"; c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe format --check ...` (all 8 Phase 5.6 Python files) → Exit `0` (`8 files already formatted`)

2. **Backend Phase 5.6, Camera, NVR & Reload Pytest Suite:**
   - `Set-Location "c:\Users\ACER\Desktop\tns\viseron"; c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe tests\helpers\test_recording_config.py tests\components\webserver\api\v1\test_recording_api.py tests\components\webserver\api\v1\test_cameras_add.py tests\components\webserver\api\v1\test_nvr_api.py tests\test_reload.py tests\test_reload_nondisruptive.py -v; exit $LASTEXITCODE` → Exit `0` (**`97 passed, 25 warnings in 8.94s`** — `test_recording_config.py`: 15/15; `test_recording_api.py`: 6/6; `test_cameras_add.py`: 3/3; `test_nvr_api.py`: 4/4; `test_reload.py` + `test_reload_nondisruptive.py`: 69/69)

3. **Backend Tornado Handler & Frontend Dir Resolution Smoke Check:**
   - `python.exe -c "from tns.components.webserver.frontend_handler import resolve_frontend_dir; from tns.components.webserver.api import get_handler; from tns.components.webserver.api.v1 import API_V1_ENDPOINTS; ..."` → Exit `0`:
     - `frontend_dir= C:\Users\ACER\Desktop\tns\viseron\frontend\dist`
     - `recording_handler= <class 'tns.components.webserver.api.v1.recording.RecordingAPIHandler'>`
     - `in_v1= True`

4. **Frontend TypeScript, ESLint & Prettier:**
   - `npm --prefix "c:\Users\ACER\Desktop\tns\viseron\frontend" run lint:types` (`tsc --pretty --noEmit`) → Exit `0`
   - `.\node_modules\.bin\eslint` on all 24 Phase 5.6 `src/` and `tests/` files → Exit `0` (0 errors, 0 warnings)
   - `.\node_modules\.bin\prettier --end-of-line auto --check` on all 24 Phase 5.6 `src/` and `tests/` files → Exit `0` (`All matched files use Prettier code style!`)

5. **Frontend Vitest Suites (Targeted Phase 5.6 + Full Suite):**
   - Targeted Phase 5.6 suites (`RecordingSettings.test.tsx`, `PlaybackGuidance.test.tsx`, `Events.test.tsx`, `Recordings.test.tsx`, `EmptyStateGuidance.test.tsx`, `PlayerCard.test.tsx`, `AddCamera.test.tsx`, `AddNvrDialog.test.tsx`): Exit `0` — **`Test Files 8 passed (8)`, `Tests 31 passed (31)` in `20.09s`**
   - Full frontend Vitest suite (`.\node_modules\.bin\vitest run`): Exit `0` — **`Test Files 45 passed (45)`, `Tests 265 passed (265)` in `72.11s`**

6. **Frontend Production Build & Dist Bundle Verification:**
   - `npm --prefix "c:\Users\ACER\Desktop\tns\viseron\frontend" run build` (`tsc && vite build`): Exit `0` — **`✓ built in 7.87s`** (emitted `dist/index.html` `2.76 kB` and `dist/assets/RecordingSettings-D6wtyS0N.js` `58.29 kB`)
   - `Test-Path "c:\Users\ACER\Desktop\tns\viseron\frontend\dist\index.html"` → `True`
   - `Select-String` on `viseron\frontend\dist\assets\*.js` confirmed compiled `/settings/recording` and `/recording/settings` strings inside `Events`, `main`, `recording`, `RecordingModeBanner`, `Recordings`, and `settings` chunks.

7. **Anti-Pattern / Stub Scan:**
   - `Select-String` across all 17 Phase 5.6 source files for `TODO|FIXME|XXX|HACK|NotImplemented|coming soon|stub|console\.log|=> \{\s*\}` → 0 matches.

---

## Anti-Patterns Found
None (`0` blockers, `0` warnings in Phase 5.6 deliverables).

---

## Pre-Existing Out-of-Scope Findings (Not Introduced by Phase 5.6)
- **Repo-wide `npm run lint:eslint`:** Exited `1` solely due to 1 pre-existing error in untouched `viseron/frontend/src/components/camera/EditCredentialsDialog.tsx:219` (`react/jsx-props-no-spreading`), originally added in Post-Phase 5 Item 8 (`89551b34`) prior to Phases 5.5/5.6. All 24 Phase 5.6 frontend files have 0 ESLint errors/warnings.
- **Repo-wide `npm run lint:prettier`:** Windows `core.autocrlf = true` causes LF/CRLF line-ending warnings when `--end-of-line auto` is omitted on Windows checkouts (`git ls-files --eol` shows `i/lf w/crlf`).
- **Pre-existing Windows backend tests:** Running broad storage (`tests/components/storage/ --ignore=tests/components/storage/test_migrations.py`: `299 passed, 4 failed`) and webserver v1 suites (`tests/components/webserver/api/v1/`: `252 passed, 6 failed`) surfaces only pre-existing upstream Windows `/` vs `\` separator and filename assertions (`test__init__.py::test_search_file_database`, `test_orphaned_cameras.py`, `test_download.py::test_download_unsafe_filename`, `test_events.py`, `test_hls.py`, `test_tune.py::test_get_all_camera_tune`). Every Phase 5.6, camera-add, NVR, and reload test passed (`97/97`).

---

## Human Verification Needed (Optional Live Runtime Smoke Checks)
While all automated backend, frontend, build, and RBAC checks pass empirically, operators may optionally verify against a running live TNS instance:
### 1. Live Storage Directory Picker, Mode Switch & Restart Flow
**Test:** Open `/settings/recording` as `Super Admin`, browse Windows drives (`C:\`, `D:\`) or Linux mounts in `DirectoryPickerDialog`, create a folder, save a new `recorder_path`, and click `Restart TNS Now`; then switch between `Motion Only`, `24/7 Continuous + AI (YOLO)`, and per-camera overrides.
**Expected:** `config.yaml` updates cleanly preserving comments/`!secret` tags, `Restart TNS Now` restarts the native TNS supervisor (`exit 100`), and non-storage changes hot-reload immediately without restarting.
**Why human:** Live Windows/Linux filesystem permissions, `ultralytics` YOLO model download, and real process supervision restart cycle.

### 2. End-to-End Playback Defaults & Smart Guidance with Live Cameras
**Test:** Set `Default Events Window Tab = 24h Timeline` and `Default Playback Speed = 2x` on `/settings/recording`, navigate to `/events` (without `?tab=`) and `/events?tab=events`, and verify `<video>` playback speed and active mode banner across `Admin` and `Write` accounts.
**Expected:** `/events` opens on `Timeline`, explicit `?tab=events` overrides the default, HLS video plays at `2x`, and `Write` users see read-only mode chips without admin links.
**Why human:** Live HLS/MSE browser `<video>` playback and cross-user session testing.

---

## Verdict
**PASSED (`22/22` must-haves verified).** Phase 5.6 ("Recording, Storage Directory & Playback Settings") is complete, substantive, wired end-to-end, empirically tested, freshly built in `viseron/frontend/dist/`, and documented in `.gsd/POST_PHASE_5_CHANGES.md` Item 15 for Phase 6 installers.
