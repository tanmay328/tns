---
phase: "5.10"
verified: 2026-12-15T05:06:00Z
status: passed
score: 18/18 must-haves verified
is_re_verification: false
---

# Phase 5.10 Verification

**Phase Goal:** Achieve KVMS Pro-grade smooth 16-32+ channel Live View + Motion + AI + 24/7 Recording across Windows and Ubuntu Linux while auditing and hardening the end-to-end recording pipeline across all 7 recording modes and all 4 recording formats, preserving all 25 native TNS components and Option C View-First Smart Idle (`Off` by default).

**Verified Commit:** `9ac4a3706f9e333c29ac2027381b5507a5b8a3f6` (`9ac4a37`)
**Host Environment:** Windows (`win32`), Python `3.12.1` (`c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe`), FFmpeg `9.0.1`, Node.js `v24.21.0` / npm `12.2.1`

---

## Must-Haves

### Truths (18/18 Verified Across Plans `5.10-1` .. `5.10-6`)

| Plan | Truth | Status | Evidence |
|---|---|---|---|
| `5.10-1` | Startup hardware decode probing runs at most once globally per process (`cuda -> d3d11va/vaapi -> cpu`, `<=2.5s`) and honors `TNS_HWACCEL_BACKEND` and explicit per-camera `hwaccel_args`. | ✓ VERIFIED | `hwaccel_probe.py` (`@functools.lru_cache(maxsize=1)` + `_PROBE_LOCK`, `_PROBE_TOTAL_TIMEOUT_SECONDS = 2.5`); empirical FFmpeg `9.0.1` run resolved `HwaccelResolution(backend='d3d11va', hwaccel_args=['-hwaccel', 'd3d11va'], auto_probed=True)` in `1.250s` (`misses=1`) and `0.000000s` on second call (`hits=1`); `test_hwaccel_and_nokey.py` passed. |
| `5.10-1` | Single-camera startup hwaccel failure (`2` failures before `3` steady frames) trips a process-wide circuit breaker (`trigger_global_hwaccel_fallback`) and switches all auto-hwaccel cameras immediately to `cpu_fallback`. | ✓ VERIFIED | `hwaccel_probe.py` (`_GLOBAL_HWACCEL_FALLBACK_EVENT`), `frame_reader.py` (`_read_frames_loop` checking `is_global_hwaccel_disabled()` and calling `trigger_global_hwaccel_fallback()`), and `test_hwaccel_and_nokey.py::test_single_camera_hwaccel_failure_trips_all_3_concurrent_cameras` passed. |
| `5.10-1` | `Stream.build_command()` prepends `-skip_frame nokey` (`output_fps <= 1.5`, H.264/HEVC, no attached segments), applies `scale=640:-2` (`>1280px` without `dlib`/`compreface`/`fastalpr`), hot-swaps away from `nokey` on `>max(2.8s, 2.0/target_fps)` gaps or `3.5s` first-frame timeout, and leaves `Stream.build_segment_command()` untouched. | ✓ VERIFIED | `stream.py` (`should_skip_non_keyframes`, `_should_apply_scale_cap`, `filter_args`, `build_segment_command`), `frame_reader.py` (`_NOKEY_*`), real-time FFmpeg `9.0.1` run with `CAMERA_INPUT_ARGS + -hwaccel d3d11va -re -skip_frame nokey ... -vf fps=1,scale=640:-2 -f rawvideo -pix_fmt nv12` returned `rc=0`, `345600` bytes (`1.0` `640x360` frame), `stderr=b''`; `test_hwaccel_and_nokey.py` passed. |
| `5.10-2` | `check_tier.py` loads `Files.duration`, associates files with recordings by interval overlap, protects shared compacted `YYYY-MM-DD_HH-00.mp4` files via `protected_file_ids`, evaluates age by footage end timestamp, and preserves active continuous schedule windows. | ✓ VERIFIED | `check_tier.py` (`FILES_DTYPE` with `duration`, `load_tier()`, `_get_file_end_timestamps()`, `get_recordings_to_move()`, `get_continuous_files_to_move()`, `_inactive_files_exist()`); `test_check_tier.py` + `test_check_tier_compacted.py` passed. |
| `5.10-2` | `Fragmenter.concatenate_fragments()` produces valid event clips across `.m4s`, standalone `.chunks/*.mp4`, and compacted hourly `.mp4` files with sub-clipping and `-f concat -safe 0` fallback (`copy`/`aac`). | ✓ VERIFIED | `fragmenter.py` (`concatenate_fragments`, `_prepare_concat_inputs`), `test_fragmenter.py`, and `test_compactor_and_concat_audit.py` (including `test_fragmenter_real_ffmpeg_subclips_hourly_and_chunks_mp4`) passed. |
| `5.10-2` | `prepare_continuous_download()` matches overlapping compacted hourly `.mp4` files, trims sub-ranges with `-ss`/`-t` across all 4 formats (`copy`, `mp4`, `h265`, `h265_plus`), keeps full-hour `copy` zero-CPU (`delete_after_send=False`), and deduplicates the `/download` route. | ✓ VERIFIED | `hourly_compactor.py` (`prepare_continuous_download`, `_transcode_single_file`, `_merge_and_encode_multiple`), `recordings.py` (single `/download` route at line 130); `test_compactor_and_concat_audit.py` + `test_hourly_compactor.py` passed. |
| `5.10-3` | `AbstractRecorder.start()` commits `Recordings` in a single session with zero `cv2.imwrite()` or frame decode inside `get_session()`, writes `<=640px` `q=82` atomic `.tmp` JPEGs via a 2-worker `ThreadPoolExecutor` (`latest_thumbnail.jpg` single-flight coalescing), and handles `shared_frame=None` via cached `latest_snapshot.jpg`. | ✓ VERIFIED | `recorder.py` (`THUMBNAIL_MAX_WIDTH = 640`, `THUMBNAIL_JPEG_QUALITY = 82`, `THUMBNAIL_EXECUTOR_MAX_WORKERS = 2`, `_write_jpeg_atomic`, `_enqueue_latest_thumbnail`, `AbstractRecorder.start()`); `test_async_recorder_thumbnails.py` + `test_recorder.py` passed. |
| `5.10-3` | Continuous recording without event clips (`continuous_recording=True, create_event_clip=False`) enforces a `20s` idle floor and `15s` reopen grace window (`extend_or_reopen_recording`), and logs stop countdowns at `DEBUG`. | ✓ VERIFIED | `nvr.py` (`CONTINUOUS_EVENT_IDLE_FLOOR_SECONDS = 20`, `CONTINUOUS_EVENT_REOPEN_WINDOW_SECONDS = 15`, `start_recorder`, `stop_recorder` `self._logger.debug`), `recorder.py` (`extend_or_reopen_recording`); `test_continuous_event_coalescing.py` + `test_nvr.py` passed. |
| `5.10-3` | `OperationStateSensor` and `ThumbnailImage` throttle non-recording WS state broadcasts to `<= 1 / 2s` per camera while emitting `recording` transitions immediately. | ✓ VERIFIED | `sensor.py` (`MIN_OPERATION_STATE_INTERVAL_SECONDS = 2.0`, `flush_if_due`), `entity/image.py` (`MIN_THUMBNAIL_STATE_INTERVAL_SECONDS = 2.0`); `test_continuous_event_coalescing.py`, `test_async_recorder_thumbnails.py`, and `test_image.py` passed. |
| `5.10-4` | Shared `HostPullPointSubscriber` per `(host, port, username, password_digest)` routes NVR channel motion events across channels and unsubscribes cleanly on `ONVIF.unload()`. | ✓ VERIFIED | `onvif/events.py` (`HostPullPointSubscriber`), `onvif/__init__.py` (`setup_domains`, `subscribe_motion_detector`, `unsubscribe_motion_detector`, `unload`), `registry.py` (`onvif` `domains=("motion_detector",)`), and `test_onvif_motion.py` passed. |
| `5.10-4` | Fresh installs stay `"off"` (`"none"`), while motion presets (`motion_only`, `continuous_motion`, `motion_ai_hybrid`) default ONVIF cameras to `"onvif"` (`fallback_to_mog2=True`, auto-falling back to in-process `mog2` if PullPoint fails) and non-ONVIF cameras to `"mog2"`. | ✓ VERIFIED | `onvif/motion_detector.py` (`ONVIFMotionDetector`, `mog2_fallback`), `recording_config.py` (`VALID_MOTION_ENGINES`, `_apply_mode_preset_to_profile`), and `test_onvif_motion.py` + `test_recording_config.py` + `test_recording_7modes_e2e.py` passed. |
| `5.10-4` | `NVR._run()` wakes immediately on external motion/manual-recording signals even when `_frame_queue` is empty, and pure external-motion cameras boot with `0` `frame_reader` decoders and acquire/release `frame_reader` on demand (`15s` cooldown). | ✓ VERIFIED | `nvr.py` (`_WakeableFrameQueue`, `_wake_event`, `_external_event_pending`, `_run`), `ffmpeg/camera.py` (`camera_requires_frame_reader`, `acquire_frame_reader`, `release_frame_reader`, `wake_for_event_recording`), and `test_onvif_motion.py` passed. |
| `5.10-5` | `viseron/requirements.txt` includes Windows `AMD64`/`ARM64` markers for `ultralytics`, `torch`, and `torchvision`. | ✓ VERIFIED | `viseron/requirements.txt:47-49` checked directly (`platform_machine == "x86_64" or platform_machine == "AMD64" or platform_machine == "aarch64" or platform_machine == "ARM64"`) and `test_runtime_tiering.py` passed. |
| `5.10-5` | `yolo` resolves `yolov8n.pt` from local offline directories (`TNS_MODELS_DIR -> <CONFIG_DIR>/models/yolo -> <app>/models/yolo`) before downloading and tiers `cuda:0 -> openvino -> bounded cpu` (`min(4, max(1, cpu_count // 2))`). | ✓ VERIFIED | `yolo/const.py`, `yolo/object_detector.py` (`resolve_yolo_model_path`, `resolve_yolo_runtime_tier`, `_configure_cpu_threads`, `get_yolo_accelerator_info`), and `test_runtime_tiering.py` + `test_object_detector.py` passed. |
| `5.10-5` | `/api/v1/system/health` exposes `hardware` and per-camera `decode_mode`/`motion_backend` telemetry; `Health.tsx` displays Video Decode, AI Runtime, Active Frame Decoders, and camera badges; `RecordingSettings.tsx` & Add dialogs expose `"onvif"` motion and CPU-only `>4`-camera nonstop-YOLO guardrail. | ✓ VERIFIED | `system.py` (`_collect_hardware_telemetry`, `_collect_camera_health`), `health.ts`, `recording.ts`, `Health.tsx`, `RecordingSettings.tsx` (`cpu-yolo-capacity-guardrail`), `AddCameraDialog.tsx`, `AddNvrDialog.tsx`, `test_system.py`, `test_cameras_add.py` (with isolated `TNS_CONFIG_DIR`), `test_nvr_api.py`, and Vitest suites passed. |
| `5.10-6` | All 7 recording modes, 4 recording formats, Option C idle/wake transitions, and clean mode-switch domain cleanup pass end-to-end verification. | ✓ VERIFIED | `test_recording_7modes_e2e.py` and the full 20-file backend regression suite passed (`300 passed in 267.41s`); `ruff check tns tests` reported `All checks passed!`. |
| `5.10-6` | Full frontend verification passes: ESLint (`src` + Phase 5.10 tests), `tsc --noEmit`, Prettier (`i/lf` blobs clean), Vitest, and Vite production build (`viseron/frontend/dist/`). | ✓ VERIFIED | `npm run lint:eslint` (`0`), `npx eslint tests/...` (`0`), `npx tsc --noEmit` (`0`), `npx prettier --end-of-line auto --check ...` (`0`; `git ls-files --eol` confirmed `i/lf` blobs), `npm run test -- --run` (`53 files / 332 passed`), and `npm run build` (`✓ built in 15.47s`). |
| `5.10-6` | Dual-OS GSD documentation (`WINDOWS_GUIDE.md`, `LINUX_GUIDE.md`, `LINUX_VERIFICATION.md`, `DEBUG.md`, `REQUIREMENTS.md`, `STATE.md`) is synchronized through Phase 5.10 (`REQ-19` Complete). | ✓ VERIFIED | All 6 files read and verified via Python assertion (`5.10` present, `REQ-19` marked `Complete`, `STATE.md` updated to `Completed Through: Phase 5.10`). |

---

### Artifacts (20/20 Verified Against `min_lines`, Existence, Substance & Wiring)

| Path | Lines (Required Min) | Exists | Substantive | Wired |
|---|---|---|---|---|
| `viseron/tns/components/ffmpeg/hwaccel_probe.py` | 275 (`>=110`) | ✓ | ✓ | ✓ |
| `viseron/tns/components/ffmpeg/frame_reader.py` | 416 (`>=190`) | ✓ | ✓ | ✓ |
| `viseron/tests/components/ffmpeg/test_hwaccel_and_nokey.py` | 716 (`>=180`) | ✓ | ✓ | ✓ |
| `viseron/tns/components/storage/check_tier.py` | 1064 (`>=950`) | ✓ | ✓ | ✓ |
| `viseron/tns/domains/camera/hourly_compactor.py` | 1021 (`>=890`) | ✓ | ✓ | ✓ |
| `viseron/tests/components/storage/test_check_tier_compacted.py` | 340 (`>=140`) | ✓ | ✓ | ✓ |
| `viseron/tests/domains/camera/test_compactor_and_concat_audit.py` | 540 (`>=140`) | ✓ | ✓ | ✓ |
| `viseron/tns/domains/camera/recorder.py` | 1470 (`>=1140`) | ✓ | ✓ | ✓ |
| `viseron/tns/components/nvr/nvr.py` | 1278 (`>=1010`) | ✓ | ✓ | ✓ |
| `viseron/tests/domains/camera/test_async_recorder_thumbnails.py` | 388 (`>=120`) | ✓ | ✓ | ✓ |
| `viseron/tests/components/nvr/test_continuous_event_coalescing.py` | 489 (`>=120`) | ✓ | ✓ | ✓ |
| `viseron/tns/components/onvif/events.py` | 843 (`>=180`) | ✓ | ✓ | ✓ |
| `viseron/tns/components/onvif/motion_detector.py` | 319 (`>=140`) | ✓ | ✓ | ✓ |
| `viseron/tests/components/onvif/test_onvif_motion.py` | 982 (`>=190`) | ✓ | ✓ | ✓ |
| `viseron/tns/components/yolo/object_detector.py` | 407 (`>=185`) | ✓ | ✓ | ✓ |
| `viseron/tns/components/webserver/api/v1/system.py` | 1229 (`>=1090`) | ✓ | ✓ | ✓ |
| `viseron/tests/components/yolo/test_runtime_tiering.py` | 287 (`>=130`) | ✓ | ✓ | ✓ |
| `viseron/tests/helpers/test_recording_7modes_e2e.py` | 702 (`>=200`) | ✓ | ✓ | ✓ |
| `.gsd/WINDOWS_GUIDE.md` | 248 (`>=240`) | ✓ | ✓ | ✓ |
| `.gsd/LINUX_GUIDE.md` | 413 (`>=395`) | ✓ | ✓ | ✓ |

*(All other Phase 5.10 `files_modified` including `stream.py` (1171 lines), `camera.py` (1197 lines), `fragmenter.py` (867 lines), `recordings.py` (687 lines), `entity/image.py` (133 lines), `nvr/sensor.py` (103 lines), `onvif/__init__.py` (1186 lines), `recording_config.py` (2286 lines), `requirements.txt` (49 lines), and all modified React/test files also exist and are substantive and wired.)*

---

## Empirical Checks Run

### Backend Lint & Tests
1. `Set-Location viseron; c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe check tns tests`
   - **Result:** Exit `0` (`All checks passed!`)
2. Primary Phase 5.10 + regression backend suite (`20` files):
   `tests/components/ffmpeg/test_hwaccel_and_nokey.py`, `test_camera.py`, `test_stream_native.py`, `tests/components/storage/test_check_tier.py`, `test_check_tier_compacted.py`, `tests/domains/camera/test_compactor_and_concat_audit.py`, `test_hourly_compactor.py`, `test_fragmenter.py`, `test_async_recorder_thumbnails.py`, `test_recorder.py`, `tests/components/nvr/test_continuous_event_coalescing.py`, `test_nvr.py`, `tests/components/onvif/test_onvif_motion.py`, `test_init.py`, `tests/helpers/test_recording_config.py`, `tests/components/yolo/test_runtime_tiering.py`, `tests/helpers/test_recording_7modes_e2e.py`, `tests/components/webserver/api/v1/test_system.py`, `tests/domains/camera/test_view_first_idle.py`, `tests/components/webserver/api/v1/test_recording_api.py`
   - **Result:** Exit `0` (`300 passed, 140 warnings in 267.41s`)
3. Additional related backend suites (`10` files):
   `test_cameras_add.py`, `test_nvr_api.py`, `test_recordings_continuous_and_delete.py`, `test_components.py`, `test_frame_reader.py`, `test_pipe.py`, `test_stream.py`, `test_image.py`, `test_object_detector.py`, `test_ai_optional_imports.py`
   - **Initial run (default host `%LOCALAPPDATA%\TNS`):** `130 passed, 2 failed` in pre-existing standalone helper tests `test_add_camera_to_config_writes_ffmpeg_nvr_motion_yolo_go2rtc` and `test_post_cameras_everything_off_defaults_and_credentials_substream` (`vis=None` reads host `%LOCALAPPDATA%\TNS\config\.tns\recording_settings` which had `continuous_recording=True` / `trigger_event_recording=True` on this dev machine).
   - **Isolated run (`$env:TNS_CONFIG_DIR = "$env:TEMP\tns_verify_cfg_isolated"` on `test_cameras_add.py`):** Exit `0` (`8 passed in 22.07s`, giving `132/132` across the 10 files).
4. Live FFmpeg `9.0.1` empirical verification:
   - `resolve_effective_hwaccel('ffmpeg', None)` -> `HwaccelResolution(backend='d3d11va', hwaccel_args=['-hwaccel', 'd3d11va'], auto_probed=True)` in `1.250s` (`CacheInfo(hits=0, misses=1)` -> `hits=1` on repeat call in `0.000000s`).
   - Real-time (`-re`) `CAMERA_INPUT_ARGS + -hwaccel d3d11va -skip_frame nokey ... -vf fps=1,scale=640:-2 -f rawvideo -pix_fmt nv12` -> `rc=0`, `345600` bytes (`1.0` `640x360` NV12 frame), `stderr=b''`.
   - Note: Feeding instant buffered `pipe:0` alongside `-use_wallclock_as_timestamps 1` + `-vf fps=1` outputs `0` frames because all packets arrive within `<5ms` wallclock time (normal for non-realtime pipe synthetic feeds; real-time `-re` and live RTSP streams advance wallclock timestamps as expected).

### Frontend Lint, Typecheck, Formatting, Tests & Build
1. `Set-Location viseron/frontend; npm run lint:eslint` -> Exit `0`
2. `Set-Location viseron/frontend; npx eslint tests/mocks/handlers.ts tests/pages/RecordingSettings.test.tsx tests/pages/Health.test.tsx tests/pages/AddCamera.test.tsx tests/pages/AddNvrDialog.test.tsx` -> Exit `0`
3. `Set-Location viseron/frontend; npx tsc --noEmit` -> Exit `0`
4. `Set-Location viseron/frontend; npx prettier --check ...` -> Exit `1` on CRLF worktree checkout (`core.autocrlf=true`), whereas `git ls-files --eol` confirmed all `13` committed files are `i/lf` in git index and `npx prettier --end-of-line auto --check ...` exited `0` (`All matched files use Prettier code style!`).
5. `Set-Location viseron/frontend; npm run test -- --run` -> Exit `0` (`Test Files 53 passed (53)`, `Tests 332 passed (332)`)
6. `Set-Location viseron/frontend; npm run build` -> Exit `0` (`✓ built in 15.47s`, `9724 modules transformed`)

### Stub, Anti-Pattern & Branding Scan
- Scanned all 28 Phase 5.10 source files for `TODO|FIXME|XXX|HACK|PLACEHOLDER|coming soon`: zero stubs/placeholders found (only legitimate HTML input `placeholder=` attributes).
- Scanned `git diff -U0 c84e6d5..9ac4a37 -- viseron/tns viseron/frontend/src` for `Viseron`/`viseron`: zero user-facing branding regressions.

---

## Anti-Patterns / Info Findings
- ℹ️ **Host `STORAGE_PATH` coupling in two pre-existing tests (`test_cameras_add.py`):** `test_add_camera_to_config_writes_ffmpeg_nvr_motion_yolo_go2rtc` and `test_post_cameras_everything_off_defaults_and_credentials_substream` call `_add_camera_to_config(..., vis=None)` without patching `tns.helpers.storage.STORAGE_PATH`; they pass (`8/8`) when `TNS_CONFIG_DIR` is isolated.
- ℹ️ **Windows `core.autocrlf=true` EOL check with Prettier:** Raw `npx prettier --check` reports line-ending diffs on Windows worktrees checked out with CRLF (`w/crlf`), while committed git blobs (`i/lf`) pass Prettier cleanly (`--end-of-line auto`).
- ℹ️ **Unrelated pre-existing editorial duplication in `.gsd/LINUX_GUIDE.md:367-370`:** `Post-Phase 5 Item 62` and `Item 61` entries appear twice consecutively (pre-Phase 5.10).
- ℹ️ **Harmless async fixture teardown warning (`test_continuous_event_coalescing.py`):** Background `concatenate_fragments` thread raised `PytestUnhandledThreadExceptionWarning` after `postgresql` session fixture stopped during `task-41` (`300 passed`).

---

## Human Verification Recommended (Pre-Phase 6 Milestone Gates)
1. **Live Multi-Channel Hardware Soak (Windows & Ubuntu):** Start TNS with a live multi-channel ONVIF NVR (`>=16` channels), verify `/settings/health` displays `Video Decode`, `AI Runtime`, `Active Frame Decoders`, and `Motion: ONVIF` (or `MOG2 Fallback`), verify `Motion + AI Hybrid` wakes `frame_reader` on motion and sleeps after `15s` cooldown, and inspect compacted hourly `.mp4` timeline playback + sub-hour downloads across all 4 formats.
2. **Ubuntu Linux Verification Gate (`.gsd/LINUX_VERIFICATION.md`):** Pull onto Ubuntu Linux, rebuild `viseron/frontend/dist/`, verify `/dev/dri/renderD128` VA-API probing + global CPU fallback, and execute the full Linux pytest suite (including Linux-only `forkserver`/`SIGHUP`/`inotify` and `test_migrations.py` checks).

---

## Verdict
**PASSED** — All `18/18` must-have truths, `20/20` tracked artifacts, key links, backend Ruff/Pytest suites (`300/300` + `132/132` isolated), real FFmpeg `9.0.1` decode/probe checks, frontend ESLint/TypeScript/Prettier(`i/lf`)/Vitest(`332/332`)/Vite build, and Dual-OS GSD documentation sync checks pass empirically.
