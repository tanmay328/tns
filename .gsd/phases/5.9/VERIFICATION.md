---
phase: 5.9
verified: 2026-12-10T07:03:00Z
status: passed
score: 16/16 must-haves verified
is_re_verification: false
---

# Phase 5.9 Verification

## Phase Goal
Eliminate multi-channel CPU, RAM, DB connection, and RTSP connection explosions across Windows and Linux NVR setups (16–32+ channels) using **Option C (KVMS Pro On-Demand + View-First Smart Idle + Everything Off by Default)**:
1. **Backend Resource Layer (`5.9-1`):** Lazy SQLAlchemy `get_engine()` (`10/90`) & bounded `get_worker_engine()` (`2/5`) pools with `dispose_engines()`, in-process `FragmenterThreadPoolWorker` + lazy `_log_pipe_ffmpeg`, in-process `run_frame_reader_thread` (`RestartableThread` + `queue.Queue(maxsize=2)` leaving `AbstractMotionDetectorScanner` untouched), per-host max-3 RTSP `ffprobe` throttling (`acquire_host_slot()` + `<=3.0s` cap for `>8`ch `probe_nvr_channels()`), and shared password-digest-keyed `ONVIFClient` + cached WSDL proxies with clean `ThreadWatchDog` teardown.
2. **View-First Smart Idle, Cache & Everything Off (`5.9-2`):** Boot Everything-Off cameras/NVR channels in `view_first_idle=True, is_on=True, connected=True, live_stream_available=True` via `Stream(..., lazy_probe=True)` (`<1s` boot, zero eager `ffprobe`/FFmpeg/fragmenter overhead), keep `go2rtc` naturally pull-on-demand on `/live` with zero mode gates/`409`s, wake lazily via `ensure_probed()` under `acquire_host_slot(3)` on manual recording and return to idle on stop, keep active Recording/Motion/AI/Timelapse cameras running across restarts, expose zero-burst `GET /api/v1/camera/<id>/snapshot` + authenticated `POST /api/v1/camera/<id>/snapshot/cache` + `view_first_idle` health telemetry, and enforce `"Everything Off by Default"` (`"none"`, `False`, explicit `continuous_recording: False`) + bidirectional preset deactivation.
3. **Frontend Option C UI (`5.9-3`):** Add `view_first_idle?: boolean` without touching `Cameras.tsx`, `lib/api/onvif.ts`, or `Live.tsx`; disable `CameraCard` snapshot polling intervals when `view_first_idle` is true with `"Live View Ready"` cold placeholder and `"Live Only"` / `"Active"` badge; capture/upload `<=640px` `0.82` JPEGs from `LivePlayer`; show `"Starting recording..."` in `CustomControls`; add `Substream Path (Optional)` to `EditCredentialsDialog`; display `"Live Ready"` in `Health.tsx`; collapse Detection/Recording/Substream inside `"Advanced Recording & AI"` (Off by default, no `Enable Live View (go2rtc)` switch) in `AddCameraDialog` & `AddNvrDialog`; and sync `RecordingSettings.tsx` View-First tip + bidirectional `applyPresetToProfile()`.
4. **Regression Tests, Build & Dual-OS GSD Sync (`5.9-4`):** Full backend/frontend regression test suites, Ruff/Prettier/ESLint/`tsc --noEmit`/Vitest/Vite production build (`viseron/frontend/dist/` kept gitignored), and lockstep sync across `.gsd/POST_PHASE_5_CHANGES.md`, `.gsd/LINUX_GUIDE.md`, and `.gsd/WINDOWS_GUIDE.md`.

---

## Must-Haves

### Truths
| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | Importing `tns.components.storage.const` allocates zero DB pools eagerly; `get_engine()` uses `(pool_size=10, max_overflow=90)`, `get_worker_engine()` uses `(pool_size=2, max_overflow=5)`, `__getattr__('ENGINE')` resolves lazily, and `dispose_engines()` cleans up both pools. | ✓ VERIFIED | Inspected `viseron/tns/components/storage/const.py` (lines 56–108), `__init__.py` (lines 228–249, 311, 883–885), `check_tier.py` (line 79), and `jobs.py` (line 83). Empirically confirmed via Python import check (`ENGINE_OK 10 90 2 5` with `call_count == 0` on import) and `tests/components/storage/test_lazy_engine.py` (`PASSED`). |
| 2 | `Fragmenter` and FFmpeg `frame_reader` execute in lightweight in-process threads (`FragmenterThreadPoolWorker` + `ThreadPoolExecutor` + coalescing; `run_frame_reader_thread` + `RestartableThread` + `queue.Queue(maxsize=2)` + `threading.Event`) with zero child processes per camera, leaving `AbstractMotionDetectorScanner` untouched. | ✓ VERIFIED | Inspected `fragmenter.py` (lines 51–225), `fragmenter_process.py` (lines 30–35, 204–225), `frame_reader.py` (lines 56–156), and `ffmpeg/camera.py` (lines 465–699). Confirmed `git diff 76775b6..HEAD -- viseron/tns/domains/motion_detector/__init__.py` is empty. Passed `test_fragmenter.py`, `test_fragmenter_native.py`, `ffmpeg/test_camera.py`, and `test_frame_reader.py`. |
| 3 | Concurrent RTSP `ffprobe` probes per host are capped at 3 via `acquire_host_slot()`, ONVIF shares `ONVIFClient` + cached WSDL proxies per `(host, port, username, sha256(password))`, and `ONVIF.unload()` cleanly stops/joins `self._run_thread` (`tns.onvif`) from `ThreadWatchDog`. | ✓ VERIFIED | Inspected `rtsp_throttle.py` (lines 17–70), `stream.py` (lines 796–832), `nvr_presets.py` (lines 21–24, 237, 379–383), and `onvif/__init__.py` (lines 546–568, 594–761). Passed `test_nvr_stagger.py`, `onvif/test_init.py`, `test_stream_native.py`, and `test_nvr_api.py`. |
| 4 | Everything-off cameras and NVR channels boot in View-First Smart Idle (`view_first_idle=True, is_on=True, connected=True, live_stream_available=True`) with `Stream(..., lazy_probe=True)`, zero eager `ffprobe`/`ffmpeg.exe`/`Fragmenter` processes, lazy `Fragmenter._log_pipe_ffmpeg`, and `<=3.0s` cap for `>8`ch NVR probes. | ✓ VERIFIED | Inspected `domains/camera/__init__.py` (lines 148, 256–291, 411–425), `stream.py` (lines 144–255), `ffmpeg/camera.py` (lines 164–243, 467–476), `nvr.py` (lines 410–417), `fragmenter.py` (lines 245–278, 391), and `nvr_presets.py` (lines 379–383). Passed `test_view_first_idle.py` (`test_everything_off_camera_boots_in_view_first_idle_without_ffprobe`), `test_fragmenter.py` (`test_fragmenter_lazy_log_pipe_creation_and_stop_cleanup`), and `test_nvr_stagger.py`. |
| 5 | View-First idle cameras play via `go2rtc` pull-on-demand on `/live` with zero mode gates/`409`s, wake lazily via `ensure_probed()` under `acquire_host_slot(3)` on manual recording, and return to `view_first_idle=True` when manual recording stops. | ✓ VERIFIED | Inspected `domains/camera/__init__.py` (lines 378–430), `ffmpeg/camera.py` (lines 657–664), `nvr.py` (lines 520–566, 844–919), and `api/v1/camera.py` (lines 320–453; zero `409` or `rtsp_mode` checks). Passed `test_manual_recording_wakes_with_ensure_probed_and_returns_to_idle` and `TestCameraAPIHandlerManualRecording`. |
| 6 | Cameras with active Continuous Recording, Motion Detector, AI/Object/Face/License-Plate Detector, Scheduled Recording, `record_only`, or Timelapse bypass View-First idle and start FFmpeg/fragmenter automatically across restarts. | ✓ VERIFIED | Inspected `ffmpeg/camera.py` (`camera_requires_ffmpeg_pipeline()` lines 173–242) and `nvr.py` (lines 410–417). Passed `test_active_pipeline_features_require_ffmpeg_and_start_immediately`. |
| 7 | `GET /api/v1/camera/<id>/snapshot` triggers zero FFmpeg/`go2rtc` calls on `view_first_idle` cameras (serving `latest_snapshot.jpg` or `404` cold); `POST /api/v1/camera/<id>/snapshot/cache` enforces `[ADMIN, WRITE, READ]`, 2 MiB limit, `\xff\xd8` JPEG check, and atomic `os.replace()` write; `system.py` exposes `view_first_idle`. | ✓ VERIFIED | Inspected `api/v1/camera.py` (lines 41–42, 70–77, 188–304), `domains/camera/__init__.py` (lines 577–627), `storage/tier_handler.py` (line 927 `ignore_file(LATEST_SNAPSHOT_FILENAME)`), and `api/v1/system.py` (lines 633–655, 853). Passed `TestCameraAPIHandlerViewFirstSnapshotCache` and `test_get_system_health_exposes_view_first_idle_per_camera`. |
| 8 | Fresh single-camera adds (`cameras.py` + `substream_path` credentials), bulk NVR adds (`nvr.py`), and fresh recording defaults (`recording_config.py`) enforce Everything Off by Default (`"none"`, `False`, explicit `continuous_recording: False`), and `_apply_mode_preset_to_profile()` clears `motion_detector.engine = "none"` and `yolo.scan_on_motion_only = False` on non-motion presets. | ✓ VERIFIED | Inspected `api/v1/cameras.py` (lines 72–77, 194, 220–268, 404–440), `api/v1/nvr.py` (lines 109–114, 208–224, 307–324), and `helpers/recording_config.py` (lines 221–256, 866–889, 1531–1544). Passed `test_cameras_add.py`, `test_nvr_api.py`, `test_recording_api.py`, and `test_recording_config.py`. |
| 9 | Frontend `types.Camera` and `CameraHealth` add `view_first_idle?: boolean` with zero `onvif_standby`/streaming-mode fields, and `Cameras.tsx`, `lib/api/onvif.ts`, and `Live.tsx` remain completely untouched. | ✓ VERIFIED | Inspected `types.ts` (line 272) and `lib/api/health.ts` (line 63). Confirmed `git diff 76775b6..HEAD` is empty for `Cameras.tsx`, `lib/api/onvif.ts`, and `Live.tsx`, and repo-wide search for `rtsp_mode\|onvif_standby\|set_streaming_mode\|streaming-mode` returned 0 hits. |
| 10 | `CameraCard.tsx` skips snapshot `setInterval` polling when `camera.view_first_idle` is true, fetches cached `latest_snapshot.jpg` once when `still_image.available` is true, renders `"Live View Ready"` (`camera-view-first-placeholder`) when cold/404, displays `"Live Only"` vs `"Active"` badge, and preserves all card buttons. | ✓ VERIFIED | Inspected `CameraCard.tsx` (lines 100–366, 404–635) and `CameraCard.test.tsx` (lines 108–304). Passed in full Vitest run (`CameraCard.test.tsx` green). |
| 11 | `LivePlayer.tsx` exports `findLiveVideoElement`, `captureVideoFrameJpeg` (`<=640px`, `0.82` JPEG), and `uploadCachedSnapshot` (with `_xsrf` + `credentials: "include"`), uploading on ~600ms settle and `>=3s` unmount; `CustomControls.tsx` displays `"Starting recording..."` during manual wake; `EditCredentialsDialog.tsx` adds `Substream Path (Optional)`. | ✓ VERIFIED | Inspected `LivePlayer.tsx` (lines 19–123, 281–346), `CustomControls.tsx` (lines 334–345), `EditCredentialsDialog.tsx` (lines 47–74, 144–154), and `lib/api/cameras.ts` (lines 269, 279). Passed `LivePlayer.test.tsx` in Vitest. |
| 12 | `Health.tsx` displays `"Live Ready"` for View-First Idle channels; `AddCameraDialog.tsx` & `AddNvrDialog.tsx` remove `"Enable Live View (go2rtc)"` switch and collapse Motion/YOLO/Continuous/Substream under closed-by-default `"Advanced Recording & AI"` (Off by default); `RecordingSettings.tsx` displays `view-first-idle-tip` and bidirectionally clears `engine="none"` and `scan_on_motion_only=false`. | ✓ VERIFIED | Inspected `Health.tsx` (lines 193–229), `AddCameraDialog.tsx` (lines 199–206, 599–607, 1150–1249), `AddNvrDialog.tsx` (lines 176–183, 782–793, 1682–1795), and `RecordingSettings.tsx` (lines 324–375, 1619–1629). Passed `AddCamera.test.tsx`, `AddNvrDialog.test.tsx`, and `RecordingSettings.test.tsx`. |
| 13 | All Wave 1–4 backend test suites and Ruff checks pass cleanly with zero `rtsp_mode`/`409` assertions. | ✓ VERIFIED | `ruff check tns tests` (`All checks passed!`); 17-file Phase 5.9 suite (`213 passed in 38.63s`); 7-file NVR/ONVIF/reload/storage suite (`186 passed in 63.01s`); 7-file FFmpeg/webserver regression suite (`86 passed in 53.56s`); `test__init__.py` (`16 passed`, plus `1` pre-existing Windows POSIX-slash failure documented in `.gsd/LINUX_VERIFICATION.md`). |
| 14 | `AddCamera.test.tsx` validates Everything Off by Default (even on 404 settings) while preserving `enable-onvif-all-button` and `role: "read"` checks; Prettier, ESLint, `tsc --noEmit`, full Vitest, and Vite production build succeed with `viseron/frontend/dist/` kept gitignored. | ✓ VERIFIED | Inspected `AddCamera.test.tsx` (lines 108–157, 551–680). Passed targeted `prettier --check` (17 files), `npm run lint:eslint`, `npx eslint` (6 test files), `npx tsc --noEmit`, `npm run test -- --run` (`50/50` files, `307/307` tests), and `npm run build` (`✓ built in 9.41s`). Verified Phase 5.9 strings in `dist/assets/*.js` and empty `git ls-files viseron/frontend/dist`. |
| 15 | All three Dual-OS GSD documents (`.gsd/POST_PHASE_5_CHANGES.md`, `.gsd/LINUX_GUIDE.md`, `.gsd/WINDOWS_GUIDE.md`) document Phase 5.9 Option C accurately and in lockstep. | ✓ VERIFIED | Inspected `.gsd/POST_PHASE_5_CHANGES.md` (Item 37, lines 311–335), `.gsd/LINUX_GUIDE.md` (`synced_through: Phase 5.9`, Sections 3, 5, 7), and `.gsd/WINDOWS_GUIDE.md` (`synced_through: Phase 5.9`, Sections 3, 5, 6, 7). Passed Python sync check (`Dual-OS GSD sync verified cleanly`). |
| 16 | Zero negative/stub/branding regressions (`rtsp_mode`, `onvif_standby`, `TODO/FIXME/HACK`, unguarded `pathlib`, or non-MUI prop spreading) were introduced across Phase 5.9 files. | ✓ VERIFIED | Verified empirically via `Select-String` scans across all modified Python and TypeScript files plus `ruff check` and `eslint`. |

---

### Artifacts
| Path | Exists | Line Count | Substantive | Wired |
|------|--------|------------|-------------|-------|
| `viseron/tns/components/storage/const.py` | ✓ | 369 | ✓ | ✓ |
| `viseron/tns/components/storage/__init__.py` | ✓ | 978 | ✓ | ✓ |
| `viseron/tns/components/storage/check_tier.py` | ✓ | 941 | ✓ | ✓ |
| `viseron/tns/components/storage/jobs.py` | ✓ | 997 | ✓ | ✓ |
| `viseron/tns/domains/camera/fragmenter.py` | ✓ | 549 | ✓ | ✓ |
| `viseron/tns/domains/camera/fragmenter_process.py` | ✓ | 556 | ✓ | ✓ |
| `viseron/tns/components/ffmpeg/frame_reader.py` | ✓ | 174 | ✓ | ✓ |
| `viseron/tns/components/ffmpeg/camera.py` | ✓ | 745 | ✓ | ✓ |
| `viseron/tns/components/ffmpeg/stream.py` | ✓ | 869 | ✓ | ✓ |
| `viseron/tns/helpers/rtsp_throttle.py` | ✓ | 70 | ✓ | ✓ |
| `viseron/tns/helpers/nvr_presets.py` | ✓ | 427 | ✓ | ✓ |
| `viseron/tns/components/onvif/__init__.py` | ✓ | 988 | ✓ | ✓ |
| `viseron/tns/domains/camera/__init__.py` | ✓ | 962 | ✓ | ✓ |
| `viseron/tns/components/nvr/nvr.py` | ✓ | 1008 | ✓ | ✓ |
| `viseron/tns/components/webserver/api/v1/camera.py` | ✓ | 466 | ✓ | ✓ |
| `viseron/tns/components/webserver/api/v1/cameras.py` | ✓ | 859 | ✓ | ✓ |
| `viseron/tns/components/webserver/api/v1/nvr.py` | ✓ | 527 | ✓ | ✓ |
| `viseron/tns/components/webserver/api/v1/system.py` | ✓ | 1026 | ✓ | ✓ |
| `viseron/tns/helpers/recording_config.py` | ✓ | 2255 | ✓ | ✓ |
| `viseron/frontend/src/lib/types.ts` | ✓ | 709 | ✓ | ✓ |
| `viseron/frontend/src/lib/api/cameras.ts` | ✓ | 423 | ✓ | ✓ |
| `viseron/frontend/src/lib/api/health.ts` | ✓ | 106 | ✓ | ✓ |
| `viseron/frontend/src/components/camera/CameraCard.tsx` | ✓ | 674 | ✓ | ✓ |
| `viseron/frontend/src/components/camera/EditCredentialsDialog.tsx` | ✓ | 280 | ✓ | ✓ |
| `viseron/frontend/src/components/player/CustomControls.tsx` | ✓ | 529 | ✓ | ✓ |
| `viseron/frontend/src/components/player/liveplayer/LivePlayer.tsx` | ✓ | 556 | ✓ | ✓ |
| `viseron/frontend/src/components/camera/AddCameraDialog.tsx` | ✓ | 1292 | ✓ | ✓ |
| `viseron/frontend/src/components/camera/AddNvrDialog.tsx` | ✓ | 1814 | ✓ | ✓ |
| `viseron/frontend/src/pages/settings/Health.tsx` | ✓ | 697 | ✓ | ✓ |
| `viseron/frontend/src/pages/settings/RecordingSettings.tsx` | ✓ | 3044 | ✓ | ✓ |
| `viseron/tests/components/storage/test_lazy_engine.py` | ✓ | 88 | ✓ | ✓ |
| `viseron/tests/helpers/test_nvr_stagger.py` | ✓ | 133 | ✓ | ✓ |
| `viseron/tests/domains/camera/test_view_first_idle.py` | ✓ | 425 | ✓ | ✓ |
| `viseron/frontend/tests/pages/AddCamera.test.tsx` | ✓ | 754 | ✓ | ✓ |
| `.gsd/POST_PHASE_5_CHANGES.md` | ✓ | 335 | ✓ | ✓ |
| `.gsd/LINUX_GUIDE.md` | ✓ | 266 | ✓ | ✓ |
| `.gsd/WINDOWS_GUIDE.md` | ✓ | 199 | ✓ | ✓ |

---

### Key Links
| From | To | Via | Status |
|------|----|-----|--------|
| `storage/__init__.py`, `check_tier.py`, `jobs.py` | `storage/const.py` | `get_engine()`, `get_worker_engine()`, `dispose_engines()` | ✓ WIRED |
| `ffmpeg/camera.py` | `ffmpeg/frame_reader.py` & `watchdog/thread_watchdog.py` | `RestartableThread` running `run_frame_reader_thread` over `queue.Queue(maxsize=2)` | ✓ WIRED |
| `ffmpeg/stream.py` & `nvr_presets.py` | `helpers/rtsp_throttle.py` | `acquire_host_slot(host, max_concurrent=3)` wrapping `ffprobe` | ✓ WIRED |
| `onvif/__init__.py` | `watchdog/thread_watchdog.py` | `onvif._run_thread = RestartableThread(..., name="tns.onvif", register=True)` stopped & joined in `unload()` | ✓ WIRED |
| `nvr/nvr.py` | `domains/camera/__init__.py` & `ffmpeg/camera.py` | `enter_view_first_idle()` on boot when `camera_requires_ffmpeg_pipeline()` is `False`; `wake_from_view_first_idle()` -> `ensure_probed()` on manual start and `_return_to_view_first_idle()` on stop | ✓ WIRED |
| `webserver/api/v1/camera.py` | `domains/camera/__init__.py` | `get_cached_snapshot_path()` & `cache_latest_snapshot()` inside `get_snapshot` / `post_snapshot_cache` | ✓ WIRED |
| `webserver/api/v1/cameras.py` & `nvr.py` | `helpers/recording_config.py` | `"none"` / `False` defaults and explicit `continuous_recording: False` persisted alongside `apply_recording_defaults_to_camera` | ✓ WIRED |
| `CameraCard.tsx` | `lib/types.ts` & `/api/v1/camera/<id>/snapshot` | `camera.view_first_idle` disables `setInterval` and renders `camera-view-first-placeholder` (`"Live View Ready"`) when cold/404 | ✓ WIRED |
| `LivePlayer.tsx` | `POST /api/v1/camera/<id>/snapshot/cache` | `findLiveVideoElement` -> `captureVideoFrameJpeg` -> `uploadCachedSnapshot` on ~600ms settle and `>=3s` unmount | ✓ WIRED |
| `AddCameraDialog.tsx` & `AddNvrDialog.tsx` | `/api/v1/cameras` & `/api/v1/nvr/bulk` | Collapsed `"Advanced Recording & AI"` accordion submitting `"none"` / `false` defaults regardless of saved settings | ✓ WIRED |
| `RecordingSettings.tsx` | `helpers/recording_config.py` | Bidirectional `applyPresetToProfile()` clearing `motion_detector.engine = "none"` and `yolo.scan_on_motion_only = false` on non-motion presets | ✓ WIRED |
| `viseron/frontend/dist/` | `webserver/frontend_handler.py` | Production Vite build containing Phase 5.9 bundles (`CameraCard-DfzGMUlM.js`, `Cameras-DC7S1Ko-.js`, `Live-CCKRHEPT.js`, `useVideoControls-CAkAvTTf.js`, `Health-C-kHONhb.js`), gitignored (`git ls-files` empty) | ✓ WIRED |

---

## Empirical Command Outputs

### 1. Backend Ruff Lint
- **Command:** `Set-Location c:\Users\ACER\Desktop\tns\viseron; c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe check tns tests`
- **Result:** Exit `0` — `All checks passed!` (with non-blocking `DOC` preview notice).

### 2. Backend Direct Lazy Engine Check
- **Command:** `Set-Location c:\Users\ACER\Desktop\tns\viseron; c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "from unittest.mock import patch; import sqlalchemy; orig = sqlalchemy.create_engine; p = patch('sqlalchemy.create_engine', wraps=orig); m = p.start(); import tns.components.storage.const as c; assert m.call_count == 0; e1 = c.get_engine(); e2 = c.get_worker_engine(); p.stop(); print('ENGINE_OK', e1.pool.size(), e1.pool._max_overflow, e2.pool.size(), e2.pool._max_overflow); c.dispose_engines()"`
- **Result:** Exit `0` — `ENGINE_OK 10 90 2 5`.

### 3. Backend Pytest — Phase 5.9 Suite (17 files)
- **Command:** `Set-Location c:\Users\ACER\Desktop\tns\viseron; c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe tests/components/storage/test_lazy_engine.py tests/domains/camera/test_fragmenter.py tests/domains/camera/test_fragmenter_native.py tests/components/ffmpeg/test_camera.py tests/components/ffmpeg/test_frame_reader.py tests/components/ffmpeg/test_stream_native.py tests/helpers/test_nvr_stagger.py tests/components/onvif/test_init.py tests/domains/camera/test_view_first_idle.py tests/components/webserver/api/v1/test_camera.py tests/components/webserver/api/v1/test_cameras_add.py tests/components/webserver/api/v1/test_cameras_credentials.py tests/components/webserver/api/v1/test_cameras.py tests/components/webserver/api/v1/test_nvr_api.py tests/components/webserver/api/v1/test_recording_api.py tests/components/webserver/api/v1/test_system.py tests/helpers/test_recording_config.py -q`
- **Result:** Exit `0` — `213 passed, 214 warnings in 38.63s` (note: Plan `5.9-4` referenced `test_system_health.py`, whose actual path is `tests/components/webserver/api/v1/test_system.py`).

### 4. Backend Pytest — NVR, ONVIF, Reload & Storage Worker Regression Suite (7 files)
- **Command:** `Set-Location c:\Users\ACER\Desktop\tns\viseron; c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe tests/components/nvr/test_nvr.py tests/components/webserver/api/v1/test_onvif_api.py tests/helpers/test_onvif_discovery.py tests/test_reload.py tests/test_reload_nondisruptive.py tests/components/storage/test_check_tier.py tests/components/storage/test_jobs.py -q`
- **Result:** Exit `0` — `186 passed, 58 warnings in 63.01s`.

### 5. Backend Pytest — FFmpeg Stream & Webserver Regression Suite (7 files)
- **Command:** `Set-Location c:\Users\ACER\Desktop\tns\viseron; c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe tests/components/ffmpeg/test_stream.py tests/components/ffmpeg/test_pipe.py tests/components/webserver/api/v1/test_cameras_retry.py tests/components/webserver/api/v1/test_remove_cameras.py tests/components/webserver/api/v1/test_auth_roles_and_requests.py tests/components/webserver/api/v1/test_recordings_continuous_and_delete.py tests/components/webserver/test_stream_handler.py -q`
- **Result:** Exit `0` — `86 passed, 30 warnings in 53.56s`.

### 6. Backend Pytest — Storage `__init__.py` (Windows POSIX-Path Baseline Check)
- **Command:** `Set-Location c:\Users\ACER\Desktop\tns\viseron; c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe tests/components/storage/test__init__.py -q`
- **Result:** Exit `1` — `1 failed, 16 passed, 3 warnings in 19.60s`.
  - Sole failure: `TestStorage::test_search_file_database` (`\\` vs `/` path separator mismatch in `event_clips/test_camera/...`, pre-existing Windows-only failure tracked in `.gsd/LINUX_VERIFICATION.md` Group C; zero Phase 5.9 regressions).

### 7. Frontend Prettier Check
- **Command:** `Set-Location c:\Users\ACER\Desktop\tns\viseron\frontend; npx prettier --check tests/pages/AddCamera.test.tsx tests/mocks/handlers.ts tests/components/camera/CameraCard.test.tsx tests/components/player/LivePlayer.test.tsx tests/pages/AddNvrDialog.test.tsx tests/pages/RecordingSettings.test.tsx src/lib/types.ts src/lib/api/cameras.ts src/lib/api/health.ts src/components/camera/CameraCard.tsx src/components/camera/EditCredentialsDialog.tsx src/components/player/CustomControls.tsx src/components/player/liveplayer/LivePlayer.tsx src/components/camera/AddCameraDialog.tsx src/components/camera/AddNvrDialog.tsx src/pages/settings/Health.tsx src/pages/settings/RecordingSettings.tsx`
- **Result:** Exit `0` — `All matched files use Prettier code style!`

### 8. Frontend ESLint & TypeScript (`npm run lint:eslint`, test ESLint, `npx tsc --noEmit`, `npm run lint`)
- **`npm run lint:eslint` (`eslint "src/**/**.{js,jsx,ts,tsx,json}"`):** Exit `0` (0 errors, 0 warnings).
- **`npx eslint tests/pages/AddCamera.test.tsx tests/mocks/handlers.ts tests/components/camera/CameraCard.test.tsx tests/components/player/LivePlayer.test.tsx tests/pages/AddNvrDialog.test.tsx tests/pages/RecordingSettings.test.tsx`:** Exit `0` (0 errors, 0 warnings).
- **`npx tsc --noEmit`:** Exit `0` (0 errors).
- **`npm run lint` (`npm run lint:prettier && npm run lint:eslint && npm run lint:types`):** Exit `1` at `lint:prettier` solely due to pre-existing Windows git CRLF line endings across `262` untouched upstream files (`Code style issues found in 262 files`); verified `0` Phase 5.9 files appear in those 262 Prettier warnings.

### 9. Frontend Full Vitest Suite
- **Command:** `Set-Location c:\Users\ACER\Desktop\tns\viseron\frontend; npm run test -- --run`
- **Result:** Exit `0` — `Test Files 50 passed (50)`, `Tests 307 passed (307)` in `82.45s`.

### 10. Frontend Vite Production Build & Git Ignore Check
- **Command:** `Set-Location c:\Users\ACER\Desktop\tns\viseron\frontend; npm run build`
- **Result:** Exit `0` — `tsc && vite build`, `✓ 9721 modules transformed.`, `✓ built in 9.41s`.
- **Bundle Check:** Verified Phase 5.9 strings inside built chunks:
  - `viseron/frontend/dist/assets/CameraCard-DfzGMUlM.js` → `Live View Ready`
  - `viseron/frontend/dist/assets/Live-CCKRHEPT.js` → `snapshot/cache`
  - `viseron/frontend/dist/assets/Cameras-DC7S1Ko-.js` → `Advanced Recording`
  - `viseron/frontend/dist/assets/useVideoControls-CAkAvTTf.js` → `Starting recording`
  - `viseron/frontend/dist/assets/Health-C-kHONhb.js` → `Live Ready`
- **Git Check:** `git ls-files viseron/frontend/dist` returned empty (exit `0`) and `git status --short` shows zero `dist/` files staged or tracked.

### 11. Dual-OS GSD Sync Check
- **Command:** `Set-Location c:\Users\ACER\Desktop\tns; c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "files = ['.gsd/POST_PHASE_5_CHANGES.md', '.gsd/LINUX_GUIDE.md', '.gsd/WINDOWS_GUIDE.md']; keys = ['5.9', 'get_engine', 'get_worker_engine', 'FragmenterThreadPoolWorker', 'run_frame_reader_thread', 'acquire_host_slot', 'view_first_idle', 'lazy_probe', 'ensure_probed', 'snapshot/cache', '_default_global_profile']; missing = [(f, k) for f in files for k in keys if k not in open(f, encoding='utf-8').read()]; assert not missing, f'Missing entries: {missing}'; print('Dual-OS GSD sync verified cleanly')"`
- **Result:** Exit `0` — `Dual-OS GSD sync verified cleanly`.

---

## Anti-Patterns & Working-Tree Observations
- **Anti-Patterns:** None found. Zero `rtsp_mode`/`onvif_standby`/`set_streaming_mode`/`streaming-mode` artifacts, zero `TODO`/`FIXME`/`HACK` stubs, zero unguarded `pathlib` imports in Phase 5.9 `tns/` code, and zero disallowed JSX prop spreading.
- **Working-Tree Note (Non-Blocking Metadata):** `git status --short` shows 4 unstaged `.gsd/` governance files modified earlier during Phase 5.9 (`M .gsd/ROADMAP.md`, `M .gsd/STATE.md`, `M .gsd/phases/5.9/5.9-2-PLAN.md`, `M .gsd/phases/5.9/5.9-4-PLAN.md`). The coordinator should update/commit `ROADMAP.md` and `STATE.md` when closing Phase 5.9.

---

## Human Verification Recommended (Live NVR Hardware & Browser Smoke Check)
All automated tests, contracts, builds, and Dual-OS documentation checks passed. On a live Windows or Ubuntu host connected to a multi-channel NVR (e.g., 16+ channels):
1. **Cold `<1s` Boot & View-First Idle:** Add an NVR with Everything Off (default), restart TNS, confirm `<1s` startup with zero `ffmpeg.exe` / `ffprobe` processes, `"Live Only"` / `"Live View Ready"` cards on `/#/`, and `"Live Ready"` status in **Settings → Health**.
2. **Pull-on-Demand `/live` & Cached Snapshot:** Open `/#/live` for an idle channel, confirm instant stream playback via `go2rtc`, navigate back to `/#/`, and verify the card displays the browser-captured thumbnail without triggering `ffmpeg.exe`.
3. **Manual Recording Wake/Sleep:** Click Record on `/#/live` (`"Starting recording..."`), verify recording starts (`Active`), stop recording, and confirm FFmpeg stops and the camera returns to `"Live Only"`.

---

## Verdict
**PASS (`16/16` must-haves verified).** Phase 5.9 (Plans `5.9-1` through `5.9-4`) is empirically verified across the codebase, backend `ruff` + `pytest` suites, frontend Prettier + ESLint + `tsc` + Vitest + Vite production build (`viseron/frontend/dist/` gitignored), and synchronized Dual-OS GSD documentation (`.gsd/POST_PHASE_5_CHANGES.md`, `.gsd/LINUX_GUIDE.md`, `.gsd/WINDOWS_GUIDE.md`).
