---
updated: 2026-12-09T07:15:00Z
base_commit_viseron: 89eb9ad8
repo_layout: unified single repo (tanmay328/tns)
---

# Post-Phase 5 Live Testing & UI/Backend Changes

This document tracks all changes made in `viseron/` **after Phase 5 (`89eb9ad8`)** during live Windows native testing and user-requested UI/UX refinements. **Phase 6 (Windows & Ubuntu Linux Installers)** must read this file alongside Phase 1â€“5 summaries before planning/building the installers.

---

## 1. Native Windows Runtime & Streaming Fixes

1. **`298a7f35` â€” Dedicated Managed PostgreSQL Port (`55432`)**
   - **Files:** `viseron/tns/components/storage/const.py`, `viseron/tns/components/webserver/api/v1/system.py`
   - **Why:** Host machines often already run a PostgreSQL service on `5432`, causing `fe_sendauth: no password supplied` / `KeyError: 'storage'` collisions.
   - **Change:** Set `DEFAULT_PG_PORT = 55432` for managed PostgreSQL (while keeping external `POSTGRES_DATABASE_URL` fallback at `5432`).
   - **Installer Note (Phase 6):** Configure the bundled/managed PostgreSQL instance on port `55432` (not `5432`).

2. **`4b23aaac` â€” Escape Windows Paths in Tornado `/files` Routes & Tier Rollback**
   - **Files:** `viseron/tns/components/storage/tier_handler.py`, `viseron/tns/components/webserver/tiered_file_handler.py`, `viseron/tns/components/storage/__init__.py`
   - **Why:** Unescaped Windows paths like `C:\Users\...` caused `re.error: incomplete escape \U` when registering Tornado `/files` regex routes, crashing `event_clips` setup.
   - **Change:** Added `_normalize_file_handler_pattern()` to escape Windows paths properly, normalized redirect paths in `tiered_file_handler.py`, and added rollback in `Storage.create_tier_handlers`.

3. **`6fa8b94a` â€” FFmpeg 8/9+ Compatibility (`-vsync 0` Removal)**
   - **Files:** `viseron/tns/const.py`, `viseron/tns/components/ffmpeg/const.py`
   - **Why:** Newer FFmpeg builds (8/9+, e.g. FFmpeg 9.0.1 on Windows) fail with `Unrecognized option 'vsync'`.
   - **Change:** Removed deprecated `-vsync 0` from `CAMERA_INPUT_ARGS`.

4. **`4729bab4` â€” HLS `init.mp4` Path, `/files` URL Normalization & Stale `go2rtc` Cleanup**
   - **Files:** `viseron/tns/components/ffmpeg/stream.py`, `viseron/tns/helpers/platform.py`, `viseron/tns/components/webserver/api/v1/events.py`, `viseron/tns/components/webserver/api/v1/hls.py`, `viseron/tns/components/ffmpeg/recorder.py`, `viseron/tns/components/webserver/tiered_file_handler.py`, `viseron/tns/components/storage/fragmenter_process.py`, `viseron/tns/components/go2rtc/__init__.py`
   - **Why:**
     - FFmpeg wrote `init.mp4` into the working directory instead of `temp_segments_folder`, causing 404s (`Could not find init.mp4`) in Events playback.
     - Windows backslashes produced broken `/filesC:\...` URLs for thumbnails and clips.
     - Crashed/restarted runs left stale `go2rtc.exe` processes holding port `1984`.
   - **Change:** Added `-hls_fmp4_init_filename <temp_segments_folder>/init.mp4`, introduced shared `to_files_url()`, guarded `FileNotFoundError` in `fragmenter_process.py`, and added `_terminate_stale_go2rtc_processes()` on `go2rtc` startup.
   - **Installer Note (Phase 6):** Bundle `go2rtc` binary (`go2rtc.exe` on Windows, `go2rtc` on Linux) in `<app>/bin` or `<CONFIG_DIR>/bin`.

5. **`08a6f1b3` â€” Fix ~55s Windows Event Fragmentation Stall**
   - **Files:** `viseron/tns/components/storage/fragmenter_process.py`
   - **Why:** `psutil.Process.open_files()` on Windows stalled ~55 seconds inspecting FFmpeg pipe handles, delaying event clips and thumbnails.
   - **Change:** Added an `index.m3u8` fast path in `_get_mp4_files_to_fragment()` to identify completed `.m4s` segments directly without calling `open_files()`.

---

## 2. UI / Camera Management & Settings Refinements

6. **`9df87944` â€” Restore Default Cameras Page Layout**
   - **Files:** `viseron/frontend/src/pages/Cameras.tsx`
   - **Why:** User requested the home Cameras page (`/#/`) keep the clean default Viseron card layout without the `4/8/16/32/48/64` grid selector bar.
   - **Change:** Removed the grid layout bar from `Cameras.tsx` (kept `SurveillanceGridMatrix` `4/8/16/32/48/64` on `/#/live`).

7. **`0f1eecad` â€” Top-Right "+ Add Camera" Modal & `POST /api/v1/cameras`**
   - **Files:** `viseron/frontend/src/pages/Cameras.tsx`, `viseron/frontend/src/components/camera/AddCameraDialog.tsx`, `viseron/frontend/src/lib/api/cameras.ts`, `viseron/tns/components/webserver/api/v1/cameras.py`, `viseron/tests/components/webserver/api/v1/test_cameras_add.py`, `viseron/frontend/tests/components/camera/AddCamera.test.tsx`
   - **Change:**
     - Added an admin-only **+ Add Camera** button in the top-right of `/#/` opening `AddCameraDialog` (Camera Name, Camera ID, Host/IP, Port, Format RTSP/RTMP/MJPEG, Stream Path with NVR channel hint, Username, Password, Substream Path, Motion Detector, Live View `go2rtc` toggle, AI Detection `yolo` toggle).
     - Added `POST /api/v1/cameras` (`_add_camera_to_config` using `ruamel.yaml` to preserve comments/`!secret`, percent-encoding credentials in `go2rtc` URLs, updating `ffmpeg.camera`, `nvr`, motion detector, `yolo`, and `go2rtc`).

8. **`89551b34` â€” "Edit Credentials" Button/Dialog & `GET/PUT /api/v1/cameras/<id>/credentials`**
   - **Files:** `viseron/frontend/src/components/camera/EditCredentialsDialog.tsx`, `viseron/frontend/src/components/camera/CameraCard.tsx`, `viseron/frontend/src/components/camera/FailedCameraCard.tsx`, `viseron/frontend/src/lib/api/cameras.ts`, `viseron/tns/components/webserver/api/v1/cameras.py`, `viseron/tests/components/webserver/api/v1/test_cameras_credentials.py`
   - **Change:**
     - Added an admin-only **Edit Credentials** key icon button to both `CameraCard` and `FailedCameraCard` (so misconfigured/401 cameras can be fixed directly from the UI without editing YAML manually).
     - Added `GET /api/v1/cameras/<id>/credentials` (never exposes stored password; returns `has_password`) and `PUT /api/v1/cameras/<id>/credentials` (updates `config.yaml`, hot-replaces only that `go2rtc` stream via `PUT /api/streams` without restarting `go2rtc`, and reloads config).

9. **`5303feec` â€” Remove "Latest Lines" Filter from System Logs**
   - **Files:** `viseron/frontend/src/pages/settings/Logs.tsx`
   - **Change:** Removed the `Latest Lines` dropdown (`LINE_OPTIONS` / `lines` state) from the Logs toolbar; requests use the backend default (`DEFAULT_LINES = 500` in `logger.py`).

---

## 3. Known Open Items / Notes for Upcoming Edits & Phase 6

- **Non-disruptive Camera Hot-Add (RESOLVED in item 14 below):** `nvr` config diffing is now per-identifier and `go2rtc` hot-syncs streams via HTTP REST API without restarting.
- **Default AI Detector (`[DECISION-007]`):** Native configs/installers should default to `yolo` (`yolov8n.pt`) rather than `darknet` unless `.weights`/`.cfg` are explicitly supplied.
- **Frontend Build:** `viseron/frontend/dist/` is served directly by Tornado `:8888` (no Nginx). Every frontend change requires running `npm run build` in `viseron/frontend` before packaging in Phase 6.

10. **`afbce3f0` - Single source of truth for go2rtc streams** (viseron: tns/helpers/go2rtc_streams.py, tns/config.py) - Live view spun forever for tns_3 because the password was fixed in ffmpeg.camera but go2rtc.streams still held the old typo. load_config() now regenerates plain rtsp/rtmp/http go2rtc streams from ffmpeg.camera (host/port/path/username/password) and adds streams for cameras lacking one; ffmpeg:/exec: custom sources are left untouched. Applies to startup, config-editor saves, Add Camera and Edit Credentials. Installer note: generated default configs only need ffmpeg.camera entries plus an empty go2rtc: section.

11. **`16b70fc1` - Native self-restart supervisor** (viseron: tns/__main__.py, websocket_api/commands.py) - UI Restart exits with RESTART_EXIT_CODE=100 and relied on Docker/s6 to relaunch, so native 'python -m tns' just died and the UI said 'restarting' forever. On Windows os.kill(pid, SIGINT) also hard-killed the process (TerminateProcess, exit code 2). Now restart_tns uses signal.raise_signal and __main__ runs TNS as a child, relaunching on exit 100 (set TNS_NO_SUPERVISOR=1 to disable when an external supervisor like systemd/NSSM handles restarts). Installer note: services may run 'python -m tns' directly; no extra restart policy is required, but systemd units should still use Restart=on-failure.

12. **Unified Single Git Repository (`[DECISION-008]`)**
   - **Files:** `.gitignore`, `.gemini/rules/viseron-native.md`, `.gsd/STATE.md`, `.gsd/DECISIONS.md`, `.gsd/POST_PHASE_5_CHANGES.md`, `viseron/` (all 1,273 tracked source/test/frontend files folded directly into root `tanmay328/tns`)
   - **Why:** `.gsd/` and `viseron/` were previously split across two separate repos (`tanmay328/tns` and `tanmay328/viseron`).
   - **Change:** Removed stale gitlink and nested `viseron/.git` (231 MB upstream history) so `viseron/` and `.gsd/` live together in one single Git repository (`tanmay328/tns`), keeping `viseron/.gitignore` intact and ignoring `viseron_old/` and `init.mp4` in root `.gitignore`.
   - **Installer Note (Phase 6):** A single `git clone https://github.com/tanmay328/tns.git` now contains both `.gsd/` and the full `viseron/` codebase cleanly.

13. **Consolidated Single Root `.gitignore` & Workspace Cleanup**
   - **Files:** `.gitignore`, removed `viseron/.gitignore`, `viseron/config/.gitignore`, `viseron/docs/.gitignore` (and deleted local untracked `viseron_old/`, `viseron/.gsd/`, `viseron/.agent/`, `viseron/.agents/`, `viseron/.gemini/`, `viseron/GSD/`)
   - **Why:** Upstream Viseron used a 140-line `*` + `!` whitelist `.gitignore` inside `viseron/` alongside separate `.gitignore` files in root, `config/`, and `docs/`, and stale untracked GSD/reference folders caused IDE Source Control clutter.
   - **Change:** Replaced all nested `.gitignore` files with a single standard blacklist `.gitignore` at the workspace root specifying only ignored build/cache/runtime/local paths.
   - **Installer Note (Phase 6):** New top-level folders (such as `installers/` or new modules inside `viseron/`) are now tracked automatically without needing whitelist entries.

14. **Multi-Vendor NVR / DVR Bulk Import, Channel Probing & Non-Disruptive Hot-Add (Phase 5.5)**
   - **Plans:** `.gsd/phases/5.5/5.5-1-PLAN.md`, `5.5-2-PLAN.md`, `5.5-3-PLAN.md`
   - **Backend Files:** `viseron/tns/config.py`, `viseron/tns/reload.py`, `viseron/tns/components/go2rtc/__init__.py`, `viseron/tns/components/webserver/api/v1/cameras.py`, `viseron/tns/helpers/nvr_presets.py`, `viseron/tns/components/webserver/api/v1/nvr.py`, `viseron/tns/components/webserver/api/v1/__init__.py`, `viseron/tests/test_reload_nondisruptive.py`, `viseron/tests/components/webserver/api/v1/test_nvr_api.py`
   - **Frontend Files:** `viseron/frontend/src/lib/api/nvr.ts`, `viseron/frontend/src/components/camera/AddNvrDialog.tsx`, `viseron/frontend/src/pages/Cameras.tsx`, `viseron/frontend/tests/pages/AddNvrDialog.test.tsx`
   - **Changes:**
     - **Non-disruptive hot-add:** Scoped `ComponentChange`/`DomainChange` for flat `nvr:` config to per-camera identifiers (`config.py`), added `Go2RTC.sync_streams_live()` (`PUT`/`DELETE /api/streams` without process restart) wired into `reload.py`, and removed `go2rtc.restart()` from `POST /api/v1/cameras`. Adding a camera or bulk NVR channels no longer disconnects existing cameras.
     - **14+ NVR/DVR Brand Presets & Concurrent Probe:** Added `GET /api/v1/nvr/presets` (Hikvision/HiLook/Prama/Ezviz, Dahua/Lorex/Amcrest, CP Plus Video Live, CP Plus/Godrej/Secureye/Trueview Dahua OEM, Uniview/Honeywell, TVT/Matrix/Provision-ISR, Reolink, Tiandy, Hanwha/Wisenet, Xiongmai/NETIP/Generic DVR, TP-Link VIGI, Axis, Bosch DIVAR, Custom `{ch}`/`{ch:02d}`), `POST /api/v1/nvr/probe` (concurrent `ffprobe` online/401/offline detection with credential masking), and `POST /api/v1/nvr/bulk` (atomic YAML write with optional substream + single hot-reload).
     - **UI:** Added admin-only **Add NVR / DVR** button & `AddNvrDialog` next to **Add Camera** on `/#/` with brand dropdown, 4/8/16/32-ch quick selectors, live Channel Probe status badges, per-channel checkboxes/names, substream detection toggle, and go2rtc/YOLO switches.
   - **Installer Note (Phase 6):** Ensure `ffprobe` is on `PATH` (bundled alongside `ffmpeg`) so `/api/v1/nvr/probe` works out of the box on Windows & Ubuntu.
   - **DVR / NVR Reference:** See `.gsd/NVR_DVR_TROUBLESHOOTING.md` for native Viseron `nvr` architecture notes, all 14 vendor URL presets, and DVR troubleshooting (lockouts, RTSP port enablement, older Xiongmai path-auth quirk, substream bandwidth tuning, H.265/G.711 audio).

15. **Recording, Storage Directory & Playback Settings (Phase 5.6)**
   - **Plans:** `.gsd/phases/5.6/5.6-1-PLAN.md` through `5.6-7-PLAN.md`
   - **Commits:** `c2186dc`, `32e7301`, `2244515`, `2544319`, `0e72b0a`, `2d08d53`, `59a2a16`, `525ad31`, `4c2f3e6`, `c9e3061`, `17de1c3`, `1448194`, `631db58`, `622b402`, `6b98b00`, `b3651b2`, `0840c9a`, `a94cbc7`, `056c82d` (plus Phase 5.6 doc sync commit)
   - **Backend Files:** `viseron/tns/helpers/filesystem_browser.py`, `viseron/tns/helpers/recording_config.py`, `viseron/tns/components/webserver/api/v1/recording.py`, `viseron/tns/components/webserver/api/v1/__init__.py`, `viseron/tns/components/webserver/api/v1/cameras.py`, `viseron/tns/components/webserver/api/v1/nvr.py`, `viseron/tests/helpers/test_recording_config.py`, `viseron/tests/components/webserver/api/v1/test_recording_api.py`
   - **Frontend Files:** `viseron/frontend/src/lib/api/recording.ts`, `viseron/frontend/src/lib/api/cameras.ts`, `viseron/frontend/src/lib/api/nvr.ts`, `viseron/frontend/src/lib/commands.ts`, `viseron/frontend/src/components/recording/DirectoryPickerDialog.tsx`, `viseron/frontend/src/components/recording/RecordingScheduleSection.tsx`, `viseron/frontend/src/components/recording/RecordingModeBanner.tsx`, `viseron/frontend/src/pages/settings/RecordingSettings.tsx`, `viseron/frontend/src/pages/settings/index.tsx`, `viseron/frontend/src/App.tsx`, `viseron/frontend/src/pages/Events.tsx`, `viseron/frontend/src/components/events/PlayerCard.tsx`, `viseron/frontend/src/components/events/events/EventTable.tsx`, `viseron/frontend/src/components/events/timeline/TimelineTable.tsx`, `viseron/frontend/src/pages/recordings/Recordings.tsx`, `viseron/frontend/src/components/camera/AddCameraDialog.tsx`, `viseron/frontend/src/components/camera/AddNvrDialog.tsx`, `viseron/frontend/tests/mocks/handlers.ts`, `viseron/frontend/tests/components/events/EmptyStateGuidance.test.tsx`, `viseron/frontend/tests/components/events/PlayerCard.test.tsx`, `viseron/frontend/tests/pages/Events.test.tsx`, `viseron/frontend/tests/pages/recordings/Recordings.test.tsx`, `viseron/frontend/tests/pages/RecordingSettings.test.tsx`, `viseron/frontend/tests/pages/PlaybackGuidance.test.tsx` (and rebuilt `viseron/frontend/dist/`)
   - **Why & Changes:**
     - **Server-Side Storage Directory Picker:** Added `filesystem_browser.py` (`GET /api/v1/recording/directories`, `POST /api/v1/recording/directories/create`) and `DirectoryPickerDialog.tsx` supporting Windows drive roots (`C:\`, `D:\`, etc.) and Linux mount locations, quick-access locations, safe folder creation, disk capacity/free GB bars, writability probing, and reserved-path guards, writing `storage.recorder.tiers` / `storage.snapshots.tiers` into `config.yaml` (preserving comments and `!secret`).
     - **7 Recording Modes, Retention, Schedule & Overrides:** Added `recording_config.py` and `RecordingAPIHandler` (`GET/PUT /api/v1/recording/settings`, `PUT /api/v1/recording/cameras/<id>`) powering **Settings -> Recording & Storage** (`/settings/recording` in `RecordingSettings.tsx`). Supports 7 presets (`off`, `motion_only`, `continuous_only`, `continuous_motion`, `ai_yolo`, `continuous_ai`, `motion_ai_hybrid`) plus `custom`, Motion Detector (`background_subtractor` / `mog2` / `none`, `trigger_event_recording`, sensitivity, keepalive), YOLO AI (`yolov8n.pt` / custom model, device, per-label triggers/confidence/snapshots), Recorder Timing (lookback, idle timeout, max recording time, event clip MP4, thumbnail), Continuous/Events/Snapshots retention quotas (`max_age` days/hours + `max_size` GB), optional Recording Schedule (`RecordingScheduleSection.tsx`), per-camera overrides with zero-restart hot reload, and an actionable **Restart Required** + **Restart TNS Now** (`restart_tns` WS command) banner when storage tiers change.
     - **Playback Window Preferences & Smart Guidance:** Added `.tns/recording_settings` (`RECORDING_SETTINGS_STORAGE_KEY`) JSON store exposed via `GET/PUT /api/v1/recording/playback` (readable by `Role.ADMIN` and `Role.WRITE`). `Events.tsx` and `PlayerCard.tsx` apply `default_tab` (`events` / `timeline` while respecting `?tab=`), `default_playback_speed` (`0.5`–`10`x), `lookback_adjust`, and `group_cameras`; `RecordingModeBanner.tsx`, `EventTable.tsx`, `TimelineTable.tsx`, and `Recordings.tsx` surface active mode/retention chips and context-aware empty-state / disabled-recording guidance.
     - **Camera & NVR Default Sync:** Updated `POST /api/v1/cameras`, `POST /api/v1/nvr/bulk`, `AddCameraDialog.tsx`, and `AddNvrDialog.tsx` so newly onboarded single cameras and bulk NVR/DVR channels inherit saved recording/motion/YOLO/schedule defaults and allow inline overrides.
   - **Installer Notes (Phase 6):**
     - Create and verify read/write permissions for the default native data directory (`%LOCALAPPDATA%\TNS\data` on Windows / `$XDG_DATA_HOME/tns` or `TNS_DATA_DIR` such as `/var/lib/tns` on Ubuntu Linux) and ensure the service user (`SYSTEM` / Windows service account, `tns` user on Ubuntu) can access custom storage drives or mount paths selected in the Directory Picker.
     - Keep `config.yaml` (`storage:` tiers) and `STORAGE_PATH` (`<CONFIG_DIR>/.tns/recording_settings`) writable and preserved across upgrades.
     - Provision `ultralytics` (`yolo`) and handle `yolov8n.pt` model cache/download permissions alongside `ffmpeg`, `ffprobe`, `go2rtc`, and managed PostgreSQL (`55432`) so YOLO AI recording modes work out of the box.
     - Rebuild `viseron/frontend/dist/` (`npm run build`) before packaging so Tornado `:8888` serves `/settings/recording` and updated playback views.

16. **Linux Verification Checklist for Deferred Windows Backend Tests (`task-380`, commit `e03da07`)**
   - **Checklist File:** `.gsd/LINUX_VERIFICATION.md`
   - **Baseline Windows Result (`task-380`):** `2,183` passed (all `97/97` Phase 5.6 + reload tests passed; zero Phase 5.6 regressions), `47 failed`, `5 errors`, `1,196 warnings`, plus `2` ignored collection files (`tests/components/storage/test_migrations.py` missing `pytest_alembic`; `tests/components/hailo/test_hailo_process.py` missing Linux `hailo_platform`).
   - **Action Required When Running on Ubuntu Linux / Phase 6:**
     - Execute every step in `.gsd/LINUX_VERIFICATION.md` before signing off Linux validation or Ubuntu `.deb` / `install.sh` packaging.
     - Pre-flight: ensure no live PostgreSQL service is listening on `localhost:55432` during `pytest`, run `pytest tests` from `viseron/`, and install `pytest-alembic` so `test_migrations.py` executes.
     - Confirm all Windows-specific groups pass on Linux: `forkserver` / `/proc/self/fd` / `sleep 60` / `signal.pause` / Orin (`19 failed, 5 errors` on Windows), `tests/test_config.py` `NamedTemporaryFile` tests (`9 failed` on Windows), and POSIX `/` path / NTFS filename tests (`12 failed` on Windows).
     - Explicitly verify & triage the `7` isolated items in Group D of `.gsd/LINUX_VERIFICATION.md` (`test_events.py` via `events.py:105` Windows CRT overflow, `test_hls.py` collided with live `localhost:55432` DB, `test_tune.py` `socket.gaierror`, `test_abstract_object_detector.py` `object_detector/__init__.py:574` zero elapsed delta `ZeroDivisionError`, and `test_filter.py::test_should_store` returning `False`).


17. **Separate Canonical Linux & Windows GSD Guides + Mandatory Dual-OS Sync Rule**
   - **Files:** `.gsd/LINUX_GUIDE.md`, `.gsd/WINDOWS_GUIDE.md`, `.gemini/rules/viseron-native.md`, `.gsd/STATE.md`, `.gsd/POST_PHASE_5_CHANGES.md`
   - **Why:** When pulling the repo onto a Linux workstation (or switching between Windows and Linux), future agent sessions and developers need an authoritative, always-up-to-date OS guide declaring exact packages, binaries, paths, env vars, ports, all 25 components, all features (Phases 1–5.6), hardware acceleration, gotchas, and verification commands for each OS separately.
   - **Change:** Created `.gsd/LINUX_GUIDE.md` and `.gsd/WINDOWS_GUIDE.md` and updated `.gemini/rules/viseron-native.md` and `.gsd/STATE.md` so (a) sessions read the matching OS guide on startup and (b) every future code/config/feature/dependency change must update `.gsd/POST_PHASE_5_CHANGES.md`, `.gsd/LINUX_GUIDE.md`, and `.gsd/WINDOWS_GUIDE.md` together in the same commit.
   - **Installer Note (Phase 6):** `/plan 6` must read both `.gsd/LINUX_GUIDE.md` and `.gsd/WINDOWS_GUIDE.md` (alongside `.gsd/POST_PHASE_5_CHANGES.md` and `.gsd/LINUX_VERIFICATION.md`) as the source of truth for Ubuntu `.deb`/`install.sh` and Windows `TNS-Surveillance-Setup.exe` dependencies, paths, ports, and component matrices.

17. **Pin React 19 into a single 
eact-vendor Vite/Rolldown chunk (ite.config.ts)**
   - **Files:** `viseron/frontend/vite.config.ts`
   - **Why:** Vite 8's Rolldown bundler split React 19 internals across 3 chunks (DefaultPropsProvider, client, src), leaving ReactSharedInternals.H === null in production builds and causing a blank white screen (TypeError: Cannot read properties of null (reading 'useState')).
   - **Change:** Added `resolve.dedupe: ["react", "react-dom"]` and `build.rollupOptions.output.manualChunks` pinning 
eact, 
eact-dom, and scheduler into a single 
eact-vendor chunk.
   - **Verified:** Only 1 React chunk (
eact-vendor-*.js) emitted; Playwright headless Edge verified http://localhost:8888/ renders ROOT_HTML_LEN 40613 with 0 page errors.
   - **Installer Note (Phase 6):** Always run 
pm run build with this vite.config.ts before packaging viseron/frontend/dist/.

18. **Root `npm run dev` launcher (`package.json`, `scripts/dev.mjs`)**
   - **Files:** `package.json`, `scripts/dev.mjs`
   - **Why:** Let developers start TNS Surveillance from workspace root with `npm run dev` instead of typing the full `cd viseron; python -m tns` command.
   - **Change:** Added root `package.json` (`dev`, `dev:ui`, `build`, `test:ui`) and cross-platform `scripts/dev.mjs` that auto-probes `TNS_PYTHON`, `.venv`, and `PATH` for a working Python with TNS dependencies and launches `python -m tns` inside `viseron/`.

19. **Non-blocking optional NVR dependencies, Camera Retry / Retry All buttons & Green/Yellow Header status badge**
   - **Backend Files:** `viseron/tns/domains/__init__.py`, `viseron/tns/reload.py`, `viseron/tns/components/webserver/api/v1/cameras.py`, `viseron/tests/domains/test__init__.py`, `viseron/tests/components/webserver/api/v1/test_cameras_retry.py`
   - **Frontend Files:** `viseron/frontend/src/lib/api/cameras.ts`, `viseron/frontend/src/components/camera/CameraCard.tsx`, `viseron/frontend/src/components/camera/FailedCameraCard.tsx`, `viseron/frontend/src/pages/Cameras.tsx`, `viseron/frontend/src/components/header/Header.tsx`, `viseron/frontend/tests/pages/Health.test.tsx`, `viseron/frontend/tests/pages/RetryCameras.test.tsx`
   - **Why:** (1) A failed optional domain (e.g. `deepstack`/`codeprojectai`) blocked `nvr` setup for `camera_1` (`NVR for camera camera_1 not found`), leaving the camera stuck offline on startup. (2) Users needed 1-click individual & bulk camera reconnection without restarting healthy cameras. (3) Header status pill should never be red — green when >=1 camera is online, yellow when 0 cameras are online.
   - **Change:** Split `required_futures` vs `optional_futures` in `_wait_for_dependencies` so failed optional domains log a warning instead of failing `nvr`; added `retry_camera_domains` + admin-only `POST /api/v1/cameras/retry` and `POST /api/v1/cameras/<id>/retry`; added per-card **Retry Connection** buttons, top-right **Retry All** button, and updated `Header.tsx` status badge to green (online > 0) / yellow (0 online).

20. **Fix Browse folder button clipping in Recording Settings (`RecordingSettings.tsx`)**
   - **Files:** `viseron/frontend/src/pages/settings/RecordingSettings.tsx`
   - **Why:** `TextField fullWidth` in the flex row squeezed the adjacent `Browse Server Folders...` and `Browse...` buttons, clipping the folder icon against the left border.
   - **Change:** Added `flexShrink: 0`, `px: 2`, and `minWidth: 'fit-content'` to both folder browse buttons and rebuilt `frontend/dist/`.

21. **Fresh-Install `CONFIG_DIR` Creation & Safe-Mode `logger` Default**
   - **Files:** `viseron/tns/helpers/logs.py`, `viseron/tns/config.py`, `viseron/tns/components/logger/__init__.py`, `viseron/tests/helpers/test_logs.py`, `viseron/tests/test_config.py`, `viseron/tests/components/logger/test_init.py`
   - **Why:** On a fresh host where `CONFIG_DIR` (`~/.config/tns` on Linux, `%LOCALAPPDATA%\TNS\config` on Windows) did not exist before startup, `_setup_logging()` failed with `FileNotFoundError` on `tns.log`, `load_config()` failed to write `config.yaml` and fell back to safe mode, and `LoggerRoot` raised `logger: Field required` inside `activate_safe_mode()`.
   - **Change:** `_setup_logging()` creates `os.path.dirname(TNS_LOG_PATH)` before initializing `RotatingFileHandler`; `load_config()` creates `os.path.dirname(CONFIG_PATH)` before `create_default_config(CONFIG_PATH)` (keeping `create_default_config` failure semantics intact); `LoggerRoot.logger` uses `default_factory=LoggerConfig` with `NoneToDict` so safe mode initializes `logger` cleanly.
   - **Installer Note (Phase 6):** Fresh installs no longer crash on missing `CONFIG_DIR` before `storage` creates `postgresql/`. On Ubuntu `26.10`+, `postgresql` (`18`) replaces `postgresql-16` and `libglib2.0-0t64` replaces `libglib2.0-0` (and `uv` can provision Python `3.12` where `apt` lacks `python3.12`).

22. **Fix Unclickable Add Camera / Add NVR Buttons & Clean Fresh-Startup Empty State**
   - **Files:** `viseron/frontend/src/components/camera/NoCamerasConfigured.tsx`, `viseron/frontend/src/pages/Cameras.tsx`, `viseron/frontend/tests/pages/AddCamera.test.tsx` (and rebuilt `viseron/frontend/dist/`)
   - **Why:** `NoCamerasConfigured` used `position: "absolute"`, `top: "-20%"`, `bottom: 0`, `width: "100%"` after the top-right action bar in `Cameras.tsx`, overlaying and blocking pointer clicks on **Add NVR / DVR** and **+ Add Camera** on fresh startup. It also showed legacy Viseron documentation/Discord links and `Open Configuration Editor` / `View Documentation` buttons.
   - **Change:** Replaced absolute positioning in `NoCamerasConfigured.tsx` with normal-flow centering (`minHeight: "65vh"`), added `position: "relative", zIndex: 1` to the `Cameras.tsx` empty-state action bar, removed the `Open Configuration Editor`, `View Documentation`, and `Stuck? Ask for help on Discord.` elements, and updated the prompt text to `Start with adding cameras or nvr/dvr`.
   - **Installer Note (Phase 6):** Always rebuild `viseron/frontend/dist/` (`npm run build`) before packaging.

23. **Fix Linux FFmpeg HLS `-hls_fmp4_init_filename` Double-Path `ENOENT` (`stream.py`)**
   - **Files:** `viseron/tns/components/ffmpeg/stream.py`, `viseron/tests/components/ffmpeg/test_stream_native.py`
   - **Why:** On Linux/POSIX, FFmpeg's HLS muxer prepends `dirname(index.m3u8)` to `-hls_fmp4_init_filename`, so passing the absolute path `/tmp/tns/segments/<cam>/init.mp4` caused `Failed to open segment '/tmp/tns/segments/<cam>/init.mp4': No such file or directory` (`EXIT=254`), leaving cameras permanently `Disconnected` / `Offline` on Linux.
   - **Change:** Pass `os.path.join(self._camera.temp_segments_folder, "init.mp4")` on Windows (where FFmpeg's `/` check misses `\` paths) and relative `"init.mp4"` on POSIX (which FFmpeg resolves into `<temp_segments_folder>/init.mp4`).
   - **Verified:** Empirically tested with Ubuntu 26.10 FFmpeg `8.1.2` (`EXIT=0`, `init.mp4`, `.m4s`, `index.m3u8` written inside `/tmp/hls_test`); updated `test_segment_args_strftime_pattern_by_platform`.

24. **Events / Timeline Grid Layout Selector (`PlayerCard.tsx`)**
   - **Files:** `viseron/frontend/src/components/events/PlayerCard.tsx`, `viseron/frontend/tests/components/events/PlayerCard.test.tsx` (and rebuilt `viseron/frontend/dist/`)
   - **Why:** Multi-camera Timeline playback in `/#/events?tab=timeline` previously stacked cameras via `PlayerGrid` without matrix/custom grid controls, leaving large empty sidebars on desktop.
   - **Change:** Added the `Grid Layout` preset bar (`Auto`, `4`, `8`, `16`, `32`, `48`, `64`) and `Layouts` dialog (`GridLayoutSelectorDialog`) to `PlayerCard.tsx` when `requestedTimestamp > 0`, rendering `SurveillanceGridMatrix` for numeric layouts, `CustomGridLayout` for custom layouts (`3+1`, `L-Shape`, `Square + Center`, `2+1`), and `PlayerGrid` for `Auto`, backed by `useGridLayoutStore`.
   - **Installer Note (Phase 6):** Rebuild `viseron/frontend/dist/` (`npm run build`) before packaging.

25. **Show Cameras vs Show NVR/DVR Toggle, Sidebar Cleanup, Native OS Folder Picker & Recording Format Selector**
   - **Backend Files:** `viseron/tns/helpers/camera_sources.py`, `viseron/tns/components/webserver/api/v1/cameras.py`, `viseron/tns/components/webserver/api/v1/nvr.py`, `viseron/tns/helpers/filesystem_browser.py`, `viseron/tns/helpers/recording_config.py`, `viseron/tns/components/webserver/api/v1/recording.py`, `viseron/tests/helpers/test_camera_sources.py`, `viseron/tests/helpers/test_recording_config.py`, `viseron/tests/components/webserver/api/v1/test_recording_api.py`
   - **Frontend Files:** `viseron/frontend/src/lib/types.ts`, `viseron/frontend/src/stores/SourceFilterStore.ts`, `viseron/frontend/src/components/camera/SourceFilterToggle.tsx`, `viseron/frontend/src/components/camera/useCameraStore.tsx`, `viseron/frontend/src/components/camera/CameraPickerGrid.tsx`, `viseron/frontend/src/components/events/PlayerCard.tsx`, `viseron/frontend/src/pages/Cameras.tsx`, `viseron/frontend/src/pages/recordings/Recordings.tsx`, `viseron/frontend/src/pages/Events.tsx`, `viseron/frontend/src/pages/Live.tsx`, `viseron/frontend/src/components/header/Drawer.tsx`, `viseron/frontend/src/lib/api/recording.ts`, `viseron/frontend/src/components/recording/DirectoryPickerDialog.tsx`, `viseron/frontend/src/pages/settings/RecordingSettings.tsx`, `viseron/frontend/tests/mocks/handlers.ts`, `viseron/frontend/tests/pages/RecordingSettings.test.tsx`, `viseron/frontend/tests/pages/UsersRoles.test.tsx`, `viseron/frontend/tests/pages/SourceFilterToggle.test.tsx` (and rebuilt `viseron/frontend/dist/`)
   - **Why & Changes:**
     - **Camera vs NVR/DVR Toggle:** Added `<CONFIG_DIR>/.tns/camera_sources` store (`source_type`: `"camera"` | `"nvr"`) attached to `GET /api/v1/cameras` and `GET /api/v1/cameras/failed` (recorded on camera/NVR add, with fallback heuristic for legacy NVR channels) and `<SourceFilterToggle />` (`Show Cameras` / `Show NVR / DVR`) across `/`, `/#/recordings`, `/#/events`, and `/#/live` so every tab filters strictly by the active switch.
     - **Sidebar Cleanup:** Removed the redundant `Timeline` entry from `Drawer.tsx` (Timeline remains accessible inside Events).
     - **Recording Storage Directory UX & Native OS Browse:** Placed `Active Mode` and storage path chips side-by-side in `RecordingSettings.tsx`; fixed browse button vertical alignment (`alignItems: "flex-start"`, `height: 40`); removed the `Also store AI/motion snapshots & thumbnails` toggle, `Snapshots Directory` row, and `Storage Subfolders Preview` box (snapshots auto-sync with recorder folder); added cross-platform `POST /api/v1/recording/directories/browse-native` (`zenity`/`kdialog`/`tkinter` on Linux, `tkinter`/PowerShell `FolderBrowserDialog` on Windows) wired to a native **Browse** button in `RecordingSettings.tsx` and `DirectoryPickerDialog.tsx`.
     - **Recording Format Selector:** Added `recording_format` (`copy`, `mp4` [`libx264`], `h265` [`libx265` + `hvc1`], `h265_plus` [high-compression `libx265` long-GOP + `hvc1`]) in `recording_config.py`, `GET/PUT /api/v1/recording/settings`, camera/NVR defaults, and the `Recording Storage Directory` card.
   - **Installer Note (Phase 6):** On Linux desktop workstations, `zenity` or `kdialog` (or `python3-tk`) enables the native OS folder picker (headless servers fall back cleanly to the built-in server folder browser); ensure `ffmpeg` includes `libx264` and `libx265` for transcoding formats, and rebuild `viseron/frontend/dist/`.

26. **24/7 Continuous Recordings Display on `/#/recordings` & Specific / Bulk / Delete All Controls**
   - **Backend Files:** `viseron/tns/domains/camera/recorder.py`, `viseron/tns/components/webserver/api/v1/recordings.py`, `viseron/tests/components/webserver/api/v1/test_recordings_continuous_and_delete.py`
   - **Frontend Files:** `viseron/frontend/src/lib/types.ts`, `viseron/frontend/src/lib/api/recordings.ts`, `viseron/frontend/src/components/player/hlsplayer/HlsVodPlayer.tsx`, `viseron/frontend/src/components/player/utils.tsx`, `viseron/frontend/src/components/buttons/MutationIconButton.tsx`, `viseron/frontend/src/components/recording/utils.ts`, `viseron/frontend/src/components/recording/ContinuousRecordingCard.tsx`, `viseron/frontend/src/components/recording/RecordingCardLatest.tsx`, `viseron/frontend/src/components/recording/RecordingCardDaily.tsx`, `viseron/frontend/src/components/recording/RecordingHeader.tsx`, `viseron/frontend/src/components/recording/RecordingHeaderDaily.tsx`, `viseron/frontend/src/pages/recordings/Recordings.tsx`, `viseron/frontend/src/pages/recordings/CameraRecordings.tsx`, `viseron/frontend/src/pages/recordings/CameraRecordingsDaily.tsx`, `viseron/frontend/tests/mocks/handlers.ts`, `viseron/frontend/tests/pages/recordings/ContinuousRecordingsAndDelete.test.tsx` (and rebuilt `viseron/frontend/dist/`)
   - **Why & Changes:**
     - **24/7 Continuous Recordings on `/#/recordings`:** Previously `/api/v1/recordings` only queried event-triggered rows in `Recordings`, leaving cameras in `24/7 Continuous Only` mode showing `0 Days / No recordings found`. Added `GET /api/v1/recordings/continuous`, `GET /api/v1/recordings/continuous/<cam>[/<date>]` grouping `Files` (`category='recorder'`, `subcategory='segments'`, excluding `init.mp4`) by local date and hourly HLS blocks playable via `/api/v1/hls/<cam>/index.m3u8?start_timestamp=...&end_timestamp=...`.
     - **Specific & Delete All Controls:** Added `DELETE /api/v1/recordings/continuous/<cam>[/<date>]` (supports `start_timestamp` & `end_timestamp` to delete a specific hourly block while preserving `init.mp4`), `DELETE /api/v1/recordings` (Delete All across all or filtered cameras, respecting `assigned_cameras` for `WRITE` role), and `include_continuous=true` on per-camera / per-day delete endpoints. Wired `ContinuousRecordingCard` (Play HLS dialog, Timeline link, per-block Delete), per-day/per-camera Delete, and top-level **Delete All Recordings** with confirmation dialogs across `Recordings.tsx`, `CameraRecordings.tsx`, and `CameraRecordingsDaily.tsx`.
   - **Installer Note (Phase 6):** Rebuild `viseron/frontend/dist/` before packaging.

27. **Standalone Playable `.mp4` Segments, Open in File Explorer, Direct Recordings List, Events Auto-Grid & Timeline Camera Selector**
   - **Backend Files:** `viseron/tns/domains/camera/fragmenter_process.py`, `viseron/tns/components/storage/tier_handler.py`, `viseron/tns/components/storage/check_tier.py`, `viseron/tns/helpers/filesystem_browser.py`, `viseron/tns/components/webserver/api/v1/recording.py`, `viseron/tests/domains/camera/test_fragmenter.py`, `viseron/tests/components/storage/test_tier_handler.py`, `viseron/tests/components/storage/test_check_tier.py`, `viseron/tests/components/webserver/api/v1/test_recordings_continuous_and_delete.py`, `viseron/tests/helpers/test_recording_config.py`, `viseron/tests/components/webserver/api/v1/test_recording_api.py`
   - **Frontend Files:** `viseron/frontend/src/lib/api/recording.ts`, `viseron/frontend/src/components/recording/RecordingCardLatest.tsx`, `viseron/frontend/src/components/recording/RecordingHeader.tsx`, `viseron/frontend/src/components/camera/CameraCard.tsx`, `viseron/frontend/src/components/camera/FailedCameraCard.tsx`, `viseron/frontend/src/pages/recordings/CameraRecordings.tsx`, `viseron/frontend/src/components/events/PlayerCard.tsx`, `viseron/frontend/src/components/camera/useCameraStore.tsx`, `viseron/frontend/src/components/events/timeline/TimelineCameraSelect.tsx`, `viseron/frontend/src/components/events/Layouts.tsx`, `viseron/frontend/src/pages/settings/RecordingSettings.tsx`, `viseron/frontend/tests/mocks/handlers.ts`, `viseron/frontend/tests/components/events/PlayerCard.test.tsx`, `viseron/frontend/tests/pages/recordings/ContinuousRecordingsAndDelete.test.tsx`, `viseron/frontend/tests/components/camera/CameraCard.test.tsx`, `viseron/frontend/tests/components/events/TimelineCameraSelect.test.tsx`, `viseron/frontend/tests/components/events/Layouts.test.tsx` (and rebuilt `viseron/frontend/dist/`)
   - **Why & Changes:**
     - **Standalone Playable `.mp4` Segments:** `fragmenter_process.py` now prepends `init.mp4` to each completed segment and atomically writes `<stem>.mp4` into `segments_folder` (removing temp `.m4s`, zero `.m4s` stored in recordings storage) so every stored segment is directly playable in VLC/Windows/Linux media players in the user's selected `recording_format`, while keeping HLS Timeline & clip concatenation intact. Added `FileMovedEvent` handling and `.*.tmp` filtering in `tier_handler.py` and `.mp4`/`.m4s` segment matching in `check_tier.py`.
     - **Open in File Explorer (`POST /api/v1/recording/directories/open-native`):** Opens the camera's recordings folder in Windows Explorer (`os.startfile`/`explorer`), Linux (`xdg-open`/desktop file managers with headless detection), or macOS (`open`) from every camera card (`CameraCard`, `FailedCameraCard`, `RecordingCardLatest`, `RecordingHeader`).
     - **Direct Recordings View:** Clicking any camera card on `/#/recordings` now opens all continuous hourly blocks and event recordings across all dates directly in `CameraRecordings.tsx`, bypassing the intermediate date-card page.
     - **Events Auto-Adjusted Grid & Timeline Camera Selector:** Removed the Grid Layout toolbar & empty slot boxes from Events/Timeline `PlayerCard.tsx` (replaced with an auto-sized grid matching active camera count with zero empty slots; Live View keeps its Grid Layout selector) and added `TimelineCameraSelect` (`All Cameras` + individual cameras) at the top of the Timeline sidebar.
   - **Installer Note (Phase 6):** Ensure `xdg-open` (standard `xdg-utils`) is available on Linux desktop installs for Open in File Explorer, and rebuild `viseron/frontend/dist/`.

28. **Hourly Single-File `.mp4` Compactor, Strict Codec-Only `recording_format`, & Recording Type Filter in Recordings Tab**
   - **Backend Files:** `viseron/tns/domains/camera/hourly_compactor.py`, `viseron/tns/components/storage/__init__.py`, `viseron/tns/helpers/recording_config.py`, `viseron/tns/domains/camera/recorder.py`, `viseron/tns/components/webserver/api/v1/recordings.py`, `viseron/tests/domains/camera/test_hourly_compactor.py`, `viseron/tests/helpers/test_recording_config.py`, `viseron/tests/components/webserver/api/v1/test_recording_api.py`, `viseron/tests/components/webserver/api/v1/test_recordings_continuous_and_delete.py`
   - **Frontend Files:** `viseron/frontend/src/lib/types.ts`, `viseron/frontend/src/stores/RecordingTypeFilterStore.ts`, `viseron/frontend/src/components/recording/RecordingTypeFilter.tsx`, `viseron/frontend/src/pages/recordings/Recordings.tsx`, `viseron/frontend/src/components/recording/RecordingCardLatest.tsx`, `viseron/frontend/src/pages/recordings/CameraRecordings.tsx`, `viseron/frontend/src/pages/recordings/CameraRecordingsDaily.tsx`, `viseron/frontend/src/components/recording/ContinuousRecordingCard.tsx`, `viseron/frontend/src/pages/settings/RecordingSettings.tsx`, `viseron/frontend/tests/pages/recordings/ContinuousRecordingsAndDelete.test.tsx` (and rebuilt `viseron/frontend/dist/`)
   - **Why & Changes:**
     - **Hourly Single-File `.mp4` Compactor:** Added `hourly_compactor.py` scheduled every 5 minutes (plus 20s startup sweep) in `Storage.initialize()` to merge every completed hour's 5-second rolling segments into ONE directly playable `YYYY-MM-DD_HH-00.mp4` via zero-CPU `ffmpeg -c:v copy -c:a copy -movflags +faststart` (preserving exact selected codec: `H.265+` / `H.265` / `MP4 H.264` / `Copy`), atomically updating PostgreSQL `Files` rows with advisory lock + `ON CONFLICT DO UPDATE` and removing the old 5-second files while keeping `init.mp4` and the current live hour intact.
     - **Strict Codec-Only `recording_format`:** Removed the `create_event_clip: True` side-effect from `recording_format` selection so choosing `mp4`/`h265`/`h265_plus` strictly controls codec + encoding parameters without spawning unwanted extra clips when event recording is off.
     - **Recording Mode / Type Filter & Direct 1h MP4 Playback:** Added `RecordingTypeFilter` (`All`, `24/7 Continuous`, `Motion Events`, `AI Object Detection`, `Motion + AI`) with live counts across `Recordings.tsx`, `CameraRecordings.tsx`, and `CameraRecordingsDaily.tsx`; exposed `consolidated`, `video_url`, and `recording_format` on continuous blocks; updated `ContinuousRecordingCard.tsx` with format/`1h MP4`/`Live Hour` badges and direct `<video>` playback + `Download MP4` for compacted hours.
   - **Installer Note (Phase 6):** Rebuild `viseron/frontend/dist/` before packaging; ensure `ffmpeg` is bundled with `libx264` + `libx265`.

29. **Clean `/#/recordings` Overview Cards, Remove `24/7:` Retention/Size Labels & Scope Recording Type Filter to Camera Detail Pages**
   - **Files:** `viseron/frontend/src/components/recording/RecordingCardLatest.tsx`, `viseron/frontend/src/components/recording/RecordingModeBanner.tsx`, `viseron/frontend/src/pages/recordings/Recordings.tsx`, `viseron/frontend/tests/pages/recordings/ContinuousRecordingsAndDelete.test.tsx`, `viseron/frontend/tests/pages/recordings/Recordings.test.tsx`, `viseron/frontend/tests/pages/Events.test.tsx` (and rebuilt `viseron/frontend/dist/`)
   - **Why & Changes:**
     - Replaced the inline HLS video player (blue Play overlay) in `RecordingCardLatest.tsx` with a clickable static thumbnail preview so clicking any camera card on `/#/recordings` opens `/recordings/<camera>` directly.
     - Removed the `24/7: <retention>` chip from `RecordingModeBanner.tsx` and the `24/7: <size>` subtitle / overlay labels from `RecordingCardLatest.tsx`.
     - Removed `RecordingTypeFilter` from the top-level `/#/recordings` page so it only appears inside the specific camera recordings views (`CameraRecordings.tsx` & `CameraRecordingsDaily.tsx`).
   - **Installer Note (Phase 6):** Rebuild `viseron/frontend/dist/` before packaging.

30. **Disable Playback for In-Progress Live Recording Hour & Multi-Format Download Selector (`Stream Copy`, `MP4 H.264`, `H.265`, `H.265+`)**
   - **Backend Files:** `viseron/tns/domains/camera/recorder.py`, `viseron/tns/domains/camera/hourly_compactor.py`, `viseron/tns/components/webserver/api/v1/recordings.py`, `viseron/tests/components/webserver/api/v1/test_recordings_continuous_and_delete.py`
   - **Frontend Files:** `viseron/frontend/src/lib/types.ts`, `viseron/frontend/src/lib/api/recordings.ts`, `viseron/frontend/src/components/recording/ContinuousRecordingCard.tsx`, `viseron/frontend/tests/pages/recordings/ContinuousRecordingsAndDelete.test.tsx` (and rebuilt `viseron/frontend/dist/`)
   - **Why & Changes:**
     - **Non-Playable In-Progress Live Hour:** Added `in_progress` boolean to continuous recording blocks in `get_continuous_recordings()` (`True` for unconsolidated segments in the current local hour or written within the last 120s; `False` for compacted/older blocks). In `ContinuousRecordingCard.tsx`, in-progress blocks show a non-clickable thumbnail with a `"Recording in progress"` overlay badge and a disabled `"Recording..."` button (while keeping `Timeline` and `Delete` active) so actively recording hours cannot be played until complete.
     - **Multi-Format Continuous Recording Download (`GET /api/v1/recordings/continuous/<cam>/download`):** Added `prepare_continuous_download()` and Tornado streaming download endpoint accepting `start_timestamp`, `end_timestamp`, and `format` (`copy`, `mp4`, `h265`, `h265_plus`) with RBAC (`Role.ADMIN` / `Role.WRITE` + `assigned_cameras`). Streams the existing `.mp4` directly with zero CPU overhead when `format` is `copy` or matches the camera's stored `recording_format`, and transcodes on-the-fly via FFmpeg using `RECORDING_FORMAT_PRESETS` (with automatic temp file cleanup) when a different format is selected. Replaced the hardcoded `"Download MP4"` link in the `ContinuousRecordingCard` player dialog with a `"Download"` dropdown menu offering all 4 recording formats (`Stream Copy (Original)`, `MP4 (H.264)`, `H.265 (HEVC)`, `H.265+ (High Compression)`) and highlighting the camera's recorded format.
   - **Installer Note (Phase 6):** Rebuild `viseron/frontend/dist/` before packaging; ensure bundled `ffmpeg` includes `libx264` and `libx265` for on-demand format transcoding.

31. **Remove Camera / NVR-DVR Channel (bottom-right trash button) & NVR Credential Fix**
   - **Files:** `viseron/tns/components/webserver/api/v1/cameras.py`, `viseron/tns/helpers/camera_sources.py`, `viseron/tests/components/webserver/api/v1/test_remove_cameras.py`, `viseron/frontend/src/lib/api/cameras.ts`, `viseron/frontend/src/components/camera/RemoveCameraButton.tsx`, `CameraCard.tsx`, `FailedCameraCard.tsx` (and rebuilt `viseron/frontend/dist/`)
   - **Why & Changes:** Added admin-only `DELETE /api/v1/cameras/remove?identifiers=a,b` that prunes identifiers from `ffmpeg.camera`, `nvr`, detector `cameras`, and `go2rtc.streams` in `config.yaml`, clears the source registry and hot-reloads. UI: trash button at the bottom-right of every camera / failed camera card with confirm dialog (NVR cards offer "Remove all N NVR / DVR channels"). Recordings stay on disk.
   - **NVR 401 finding:** channels 2–16 of NVR `192.168.11.75` were saved with `admin@123` (typo) while Ch1 had `admin@1234`; config corrected to `admin@1234` (URLs percent-encoded). The device itself still returned `401` at RTSP `OPTIONS` for `admin1`, so credentials or account lock must be checked on the NVR.
   - **Installer Note (Phase 6):** Rebuild `viseron/frontend/dist/` before packaging.

32. **Phase 5.7 — ONVIF Discovery, Stream-Through-ONVIF & Global ONVIF Enablement**
   - **Plans:** `.gsd/phases/5.7/5.7-1-PLAN.md` through `5.7-4-PLAN.md`
   - **Commits:** `ada13c7`, `8a5c052`, `504fba0`, `b21d227`, `c101373`, `e5ee090`, `1d88d65`, `f98f87e`, `7a28103`, `d779e00`
   - **Backend Files:** `viseron/tns/components/onvif/__init__.py`, `viseron/tns/helpers/onvif_discovery.py`, `viseron/tns/components/webserver/api/v1/onvif.py`, `viseron/tns/components/webserver/api/v1/__init__.py`, `viseron/tns/components/webserver/api/v1/cameras.py`, `viseron/tns/components/webserver/api/v1/nvr.py`, `viseron/tests/helpers/test_onvif_discovery.py`, `viseron/tests/components/onvif/test_init.py`, `viseron/tests/components/webserver/api/v1/test_onvif_api.py`, `viseron/tests/components/webserver/api/v1/test_cameras_add.py`, `viseron/tests/components/webserver/api/v1/test_nvr_api.py`
   - **Frontend Files:** `viseron/frontend/src/lib/api/onvif.ts`, `viseron/frontend/src/lib/api/cameras.ts`, `viseron/frontend/src/lib/api/nvr.ts`, `viseron/frontend/src/components/camera/AddCameraDialog.tsx`, `viseron/frontend/src/components/camera/AddNvrDialog.tsx`, `viseron/frontend/src/components/camera/EditCredentialsDialog.tsx`, `viseron/frontend/src/pages/Cameras.tsx`, `viseron/frontend/tests/mocks/handlers.ts`, `viseron/frontend/tests/pages/AddCamera.test.tsx`, `viseron/frontend/tests/pages/AddNvrDialog.test.tsx` (and rebuilt `viseron/frontend/dist/`)
   - **Why & Changes:**
     - **Hardened ONVIF Component Lifecycle (`onvif/__init__.py`):** Supports hot-reload camera attachment (`EVENT_DOMAIN_REGISTERED` + existing cameras), unload cleanup, optional port/credential defaults, and per-camera exception isolation so one unreachable ONVIF device never blocks setup of other cameras.
     - **ONVIF LAN Discovery, Auto-Port & Profile Extraction (`tns/helpers/onvif_discovery.py`):** Added `ONVIFDiscovery` WS-Discovery over UDP `3702`, `[80, 8000, 8080, 8899]` auto-port resolution (`DEFAULT_ONVIF_PORTS`), `CacheMode.MEM` Media `GetProfiles`/`GetStreamUri` RTSP probing with HTTP Digest fallback and Media2 fallback, multi-channel NVR `video_source_token` grouping, and `!secret`-safe `ruamel.yaml` config upserts (`enable_onvif_for_existing_cameras`).
     - **ONVIF REST API & Default-ON Onboarding (`onvif.py`, `cameras.py`, `nvr.py`):** Added admin-only `OnvifAPIHandler` endpoints (`POST /api/v1/onvif/discover`, `POST /api/v1/onvif/profiles`, `POST /api/v1/onvif/enable-all`) and defaulted `enable_onvif: true` & `onvif_port: "auto"` in `POST /api/v1/cameras` and `POST /api/v1/nvr/bulk` (supporting per-channel `path` and `substream_path` overrides).
     - **Frontend ONVIF Workflows & 1-Click Enablement (`onvif.ts`, `AddCameraDialog.tsx`, `AddNvrDialog.tsx`, `Cameras.tsx`):** Added **"Scan LAN (ONVIF)"** device chips, **"ONVIF Port"** (`Auto [80, 8000, 8080, 8899]` vs `Manual`), **"Fetch ONVIF Profiles"** ("Stream through ONVIF" main/substream RTSP auto-fill for single cameras and multi-channel NVRs), default-ON **"Enable ONVIF (PTZ / Imaging / Device)"** switch, and an Admin toolbar 1-click **"Enable ONVIF"** button on `Cameras.tsx` invoking `/api/v1/onvif/enable-all`.
   - **Installer Notes (Phase 6):**
     - No new pip packages required (`onvif-python` + `zeep` are already listed in `viseron/requirements.txt` / Python `.venv`).
     - **Windows & Ubuntu Firewall / LAN Networking:** WS-Discovery sends multicast probes to `239.255.255.250:3702` (`UDP 3702`) and receives unicast UDP responses back on an ephemeral port. On Windows, ensure Windows Defender Firewall allows Private-network access (or allow outbound/unicast-reply UDP `3702` discovery for `python.exe` / TNS service). On Ubuntu Linux, ensure UFW / host LAN routing does not block WS-Discovery UDP `3702` multicast/responses across the camera subnet (do not isolate behind NAT-only bridges).
     - Rebuild `viseron/frontend/dist/` (`npm run build`) before packaging.

33. **Prevent Safe Mode from Unresolved `!secret` Tags in Components API/Templates & Deterministic Safe-Mode Startup Order**
   - **Backend Files:** `viseron/tns/components/webserver/api/v1/components.py`, `viseron/tns/components/registry.py`, `viseron/tns/components/__init__.py`, `viseron/tests/components/webserver/api/v1/test_components.py`
   - **Why & Changes:**
     - **Unresolved `!secret` Safe-Mode Crash:** Enabling components from `/components` (such as `onvif`) persisted starter `yaml_template` entries containing `!secret ...` tags (`!secret onvif_user` / `!secret onvif_pass`) because `_resolve_for_validation()` fell back to plain strings when `secrets.yaml` was missing. On the next reload/restart, `load_config()` raised `ValueError` and dropped TNS into Safe Mode (`No cameras configured`). Added `_find_unresolved_secrets()` in `components.py` so `PUT /api/v1/components/<name>` and `POST /api/v1/components/<name>/config` reject missing `secrets.yaml` / undefined secret keys with HTTP `400` before modifying `config.yaml`, and replaced `!secret` placeholders in all 6 starter `yaml_template` defaults in `registry.py` (`compreface`, `discord`, `gotify`, `mqtt`, `onvif`, `telegram`) with safe literal placeholders.
     - **Safe-Mode `KeyError: 'storage'` Race:** Ordered `DEFAULT_COMPONENTS` in `activate_safe_mode()` (`tns/components/__init__.py`) so `storage` always initializes before `webserver`, eliminating `KeyError: 'storage'` in `TNSRequestHandler.initialize()` when browser WebSockets reconnect during safe-mode boot.
   - **Installer Note (Phase 6):** No new dependencies or frontend rebuild required (backend-only fix).

34. **Phase 5.8 — ONVIF UX Polish, Channel Ordering/Names Sync, Exclusive ONVIF Mode & Accurate Channel Probing**
    - **Plans:** `.gsd/phases/5.8/5.8-1-PLAN.md` through `5.8-3-PLAN.md`
    - **Commits:** `3a240cf`, `265535d`, `d9aad07`, `92eb648`, `67fb114`, `31ba65c`, `890c8eb`
    - **Backend Files:** `viseron/tns/helpers/onvif_discovery.py`, `viseron/tns/helpers/nvr_presets.py`, `viseron/tns/components/webserver/api/v1/nvr.py`, `viseron/tests/helpers/test_onvif_discovery.py`, `viseron/tests/components/webserver/api/v1/test_onvif_api.py`, `viseron/tests/components/webserver/api/v1/test_nvr_api.py`
    - **Frontend Files:** `viseron/frontend/src/lib/api/onvif.ts`, `viseron/frontend/src/lib/api/nvr.ts`, `viseron/frontend/src/components/camera/AddNvrDialog.tsx`, `viseron/frontend/src/components/camera/AddCameraDialog.tsx`, `viseron/frontend/tests/mocks/handlers.ts`, `viseron/frontend/tests/pages/AddNvrDialog.test.tsx`, `viseron/frontend/tests/pages/AddCamera.test.tsx` (and rebuilt `viseron/frontend/dist/`)
    - **Why & Changes:**
      - **ONVIF Discovery Sorting, Null-Source Exclusion, Natural Channel Ordering, Main/Sub Ranking & `GetOSDs` Names (`onvif_discovery.py`):**
        - Sorted `discover_onvif_devices()` results numerically by IPv4 address (`_discovery_sort_key()`), then IPv6, then hostnames, ordered by port.
        - Excluded bogus/unlinked profiles (`video_source_token=None`, e.g., CP-VNR-3216 profile `0` `/unicast/c0/s0/live` causing a phantom 17th channel) whenever real `video_source_token` profiles exist.
        - Grouped profiles by `video_source_token` before ranking and extracted natural numeric channel ordering (`_extract_channel_number()`: `VideoSourceConfig_Channel{N}`, RTSP path patterns, `SourceToken`) so multi-channel NVRs return channels in `[1, 2, ..., 16]` order rather than resolution-scrambled or lexicographical `1, 10, 11, 2...` order.
        - Ranked stream role hints (`_stream_role_score()`: `MainStream`/`_main`/`s0`/`subtype=0` > Neutral > `SubStream`/`_sub`/`s1`) ahead of raw pixel resolution so `MainStream (0x0)` outranks `SubStream1 (352x288)` instead of inverting main and substream paths.
        - Extracted per-channel OSD labels via Media `GetOSDs(ConfigurationToken=...)` once per unique `VideoSourceConfiguration.token` (skipping `DateAndTime`/timestamp OSDs, degrading gracefully on `Fault`/`ONVIFOperationException`) into `channel_name`, and parsed `rtsp_port` (`extract_rtsp_port()`) on profiles, channels, and `recommended_rtsp_port`.
      - **Explicit `channel_paths` Probing & Template-Optional NVR API (`nvr_presets.py`, `nvr.py`):**
        - Added `channel_paths` support and optional `path_template` to `probe_nvr_channels()` and `POST /api/v1/nvr/probe` (validating that every requested channel has either `channel_paths[ch]` or a `path_template`, returning HTTP `400` otherwise) so ONVIF-mode NVR probing tests exact ONVIF RTSP paths instead of failing with HTTP `401` on mismatched Hikvision/Dahua templates.
        - Made `path_template` optional in `POST /api/v1/nvr/bulk` when every channel specifies an explicit `path` (plus optional per-channel `port` and `substream_path`).
      - **Exclusive `ONVIF` vs `Manual RTSP` Mode, Searchable `Autocomplete` & Full UI Sync (`onvif.ts`, `nvr.ts`, `AddNvrDialog.tsx`, `AddCameraDialog.tsx`):**
        - Added an exclusive `ONVIF` (default) vs `Manual RTSP` `ToggleButtonGroup` in both `AddCameraDialog` and `AddNvrDialog`, hiding `Format`, manual `Stream Path`/`Substream Path`, `Brand Preset`, `Port`, and `Main/Substream Path Template` in `ONVIF` mode until the user switches to `Manual RTSP`.
        - Replaced discovered device chips with searchable MUI `Autocomplete` selectors (`Discovered ONVIF Devices`) and added searchable `ONVIF Main Profile` / `ONVIF Substream Profile` `Autocomplete` dropdowns in `AddCameraDialog`.
        - Fixed device/profile switching so changing devices updates Name (`nameAutoFilled`), ID/ID Prefix, Host, and ONVIF Port while resetting stale profiles/probes/search state, and switching `ONVIF Main Profile` updates `path`, `port` (`rtsp_port`), and `Stream URL` preview immediately.
        - Populated editable channel names from `GetOSDs` `channel_name`, added a `Search Channels` filter bar (matching channel number, OSD name, RTSP path, or probe status), aligned `Fetch ONVIF Profiles` and `Probe Online Channels` buttons cleanly on one line (`flexShrink: 0`, `whiteSpace: "nowrap"`), and wired `Probe Online Channels` + submit in ONVIF mode to explicit `channel_paths` without a manual RTSP template fallback.
    - **Installer Note (Phase 6):** Rebuild `viseron/frontend/dist/` (`npm run build`) before packaging; no new Python or npm dependencies were introduced.

35. **Fix Windows `WinError 32` `tns.log` Rollover Crash & Prevent Orphaned Child Processes on `Ctrl+C`/Exit**
    - **Backend / Launcher Files:** `viseron/tns/helpers/logs.py`, `viseron/tns/helpers/platform.py`, `viseron/tns/helpers/__init__.py`, `viseron/tns/__main__.py`, `scripts/dev.mjs`, `viseron/tests/helpers/test_logs.py`
    - **Why & Changes:**
      - **Orphaned Workers Holding `tns.log`:** Pressing `Ctrl+C` in `npm run dev` (`scripts/dev.mjs`) on Windows called Node's `child.kill("SIGINT")`, which invokes `TerminateProcess` and hard-kills only the main `python.exe` without running `tns.shutdown()`, leaving `multiprocessing.spawn` workers, `ffmpeg.exe`, and `go2rtc.exe` running as orphans holding open handles to `tns.log`. On the next start, `enable_logging()` -> `RotatingFileHandler.doRollover()` crashed with `PermissionError: [WinError 32]`.
      - **Resilient Log Rollover (`logs.py`):** Added `SafeRotatingFileHandler(RotatingFileHandler)` catching `PermissionError` in `doRollover()` so a locked `tns.log` logs a warning to `stderr` and continues appending rather than crashing TNS startup or mid-run rotation.
      - **Windows Job Object Tree Ownership (`platform.py`, `__main__.py`):** Added `attach_windows_job_object()` (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | JOB_OBJECT_LIMIT_BREAKAWAY_OK`, no-op on Linux/macOS) in `main()` so any crash or hard kill on Windows causes the kernel to terminate all spawned Python workers, `ffmpeg.exe`, and `go2rtc.exe` automatically.
      - **Pre-Logging Orphan Cleanup (`helpers/__init__.py`, `__main__.py`):** Moved `kill_zombie_processes()` before `enable_logging()`, extended it on Windows to detect dead-parent `--multiprocessing-fork` workers (matching `cwd`, killing recursive children) and dead-parent `ffmpeg.exe` targeting `TEMP_DIR`, and waited up to `2s` (`psutil.wait_procs`) so Windows releases `tns.log` handles before rollover.
      - **Graceful Windows `Ctrl+C` in `scripts/dev.mjs`:** On Windows, let the first `Ctrl+C` propagate natively to `python -m tns` for clean `tns.shutdown()`, and run `taskkill /PID <pid> /T /F` on a second `Ctrl+C` or `SIGTERM`.
    - **Installer Note (Phase 6):** No new dependencies or frontend rebuild required. Windows service/launcher wrappers in Phase 6 automatically inherit `attach_windows_job_object()` and `SafeRotatingFileHandler` protection.

36. **Bottom-Right "Remove All Cameras" Button per Source Section & Empty-Section Config Pruning**
    - **Frontend Files:** `viseron/frontend/src/pages/Cameras.tsx`, `viseron/frontend/tests/pages/RemoveAllCameras.test.tsx` (and rebuilt `viseron/frontend/dist/`)
    - **Backend Files:** `viseron/tns/components/webserver/api/v1/cameras.py`, `viseron/tests/components/webserver/api/v1/test_cameras_add.py`
    - **Why & Changes:**
      - Added an admin-only bottom-right **Remove All Cameras (N)** / **Remove All NVR / DVR Cameras (N)** button with confirmation dialog in both sections of `SourceFilterToggle` (`Show Cameras` and `Show NVR / DVR`) on `Cameras.tsx`. Removing all in one section only deletes the cameras/failed cameras belonging to that active section via `DELETE /api/v1/cameras/remove?identifiers=...`.
      - Hardened `remove_cameras_from_config()` (`cameras.py`) to prune now-empty camera sections (`ffmpeg`, `nvr`, `onvif`, motion/object detector domains, and empty `go2rtc.streams`) when all cameras are removed so `config.yaml` stays schema-valid on reload without entering safe mode or setup errors.
    - **Installer Note (Phase 6):** Rebuild `viseron/frontend/dist/` (`npm run build`) before packaging; no new dependencies introduced.
