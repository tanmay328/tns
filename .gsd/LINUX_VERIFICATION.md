---
created: 2026-12-05T10:10:00+05:30
updated: 2026-12-14T20:10:00+05:30
baseline_commit: e03da07
synced_through: Phase 5.10
baseline_windows_result: "47 failed, 2183 passed, 1196 warnings, 5 errors in 1086.70s (0:18:06)"
---

# Linux Verification Checklist (Deferred Windows Backend Test Audit)

> The Windows numbers here are from 14 December 2026 (commit `e03da07`) and only explain where the list comes from. Windows no longer has these failures; the current result is in the [Windows guide](WINDOWS_GUIDE.md). The Linux run itself is still owed.

During full Windows backend verification (`task-380` after Plan `5.6.7`, commit `e03da07`), running:

```powershell
Set-Location viseron
c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe tests --ignore=tests\components\storage\test_migrations.py --ignore=tests\components\hailo\test_hailo_process.py -q
```

produced:
- **`2183 passed`** (including all **`97/97`** Phase 5.6 & reload tests)
- **`47 failed`**, **`5 errors`**, and **`2` ignored collection files**

None of the `52` failing/erroring items were Phase 5.6 regressions, **but all of them must be executed and verified on Ubuntu Linux** when running/packaging the project on Linux (including before finalizing Phase 6 Ubuntu `.deb` / `install.sh` verification).

---

## Pre-Flight Requirements on Ubuntu Linux

1. **TNS may keep running during `pytest`:**
   - Every test process gets its own database and folders (`viseron/tests/isolation.py`) and refuses the real database on `55432`. Never work around that.
2. **Run from `viseron/` and pass `tests` explicitly:**
   - Do not run bare `pytest` if any runtime/server tree (such as `viseron/server/`) exists locally; always run `cd viseron && pytest tests ...`.
3. **Check optional Linux test dependencies in the venv:**
   - Install `pytest-alembic` if missing so `tests/components/storage/test_migrations.py` runs instead of being ignored.
   - Only ignore `tests/components/hailo/test_hailo_process.py` on non-Hailo hosts that lack `hailo_platform`.

---

## Commands to Run on Ubuntu Linux

### 1. Full Backend Suite & Ignored Collection Files

```bash
cd viseron
source ../.venv/bin/activate

# Lint check
ruff check tns tests

# Full suite (ignore hailo only if hailo_platform is unavailable on host)
pytest tests --ignore=tests/components/hailo/test_hailo_process.py -q

# Explicitly verify the two files ignored during Windows task-380
pytest tests/components/storage/test_migrations.py -v
pytest tests/components/hailo/test_hailo_process.py -v
```

### 2. Phase 5.6–5.10 & Post-Phase 5 Core Linux Native Checks

```bash
cd viseron
# Phase 5.10 KVMS performance, VA-API/CUDA global fallback, ONVIF PullMessages motion,
# compacted hourly retention/downloads, async thumbnails, YOLO tiering & 7-mode e2e matrix:
pytest \
  tests/components/ffmpeg/test_hwaccel_and_nokey.py \
  tests/components/storage/test_check_tier.py \
  tests/components/storage/test_check_tier_compacted.py \
  tests/domains/camera/test_compactor_and_concat_audit.py \
  tests/domains/camera/test_hourly_compactor.py \
  tests/domains/camera/test_async_recorder_thumbnails.py \
  tests/components/nvr/test_continuous_event_coalescing.py \
  tests/components/onvif/test_onvif_motion.py \
  tests/components/yolo/test_runtime_tiering.py \
  tests/helpers/test_recording_7modes_e2e.py \
  tests/components/webserver/api/v1/test_system.py \
  tests/domains/camera/test_view_first_idle.py \
  tests/components/webserver/api/v1/test_recording_api.py \
  tests/helpers/test_recording_config.py \
  tests/components/nvr/test_nvr.py \
  -v

# Live Ubuntu VA-API (/dev/dri/renderD128) & CPU global fallback check:
# Ensure user is in `video,render` groups and verify:
#   ffmpeg -hide_banner -hwaccel vaapi -hwaccel_output_format vaapi -vaapi_device /dev/dri/renderD128 -f lavfi -i color=c=black:s=64x64:d=0.1 -frames:v 1 -f null -
# Or force software fallback explicitly via TNS_HWACCEL_BACKEND=cpu

# Phase 5.6–5.9 & Post-Phase 5 Items 33–67 core Linux native checks:
pytest \
  tests/helpers/test_recording_config.py \
  tests/helpers/test_onvif_discovery.py \
  tests/helpers/test_nvr_stagger.py \
  tests/helpers/test_logs.py \
  tests/components/webserver/api/v1/test_recording_api.py \
  tests/components/webserver/api/v1/test_recordings_continuous_and_delete.py \
  tests/components/webserver/api/v1/test_remove_cameras.py \
  tests/components/webserver/api/v1/test_cameras_add.py \
  tests/components/webserver/api/v1/test_nvr_api.py \
  tests/components/webserver/api/v1/test_onvif_api.py \
  tests/components/webserver/api/v1/test_camera.py \
  tests/components/webserver/api/v1/test_components.py \
  tests/components/webserver/api/v1/test_system.py \
  tests/components/onvif/test_init.py \
  tests/components/storage/test_lazy_engine.py \
  tests/components/storage/test_tier_handler.py \
  tests/components/ffmpeg/test_camera.py \
  tests/components/ffmpeg/test_stream.py \
  tests/domains/camera/test_fragmenter.py \
  tests/domains/camera/test_hourly_compactor.py \
  tests/domains/camera/test_view_first_idle.py \
  tests/test_reload.py \
  tests/test_reload_nondisruptive.py \
  -v
```

### 3. Re-Verify All 52 Windows-Failing/Erroring Items by Category

```bash
cd viseron

# Group A (Linux multiprocessing / forkserver / /proc/self/fd / signal.pause / Orin)
pytest \
  tests/components/ffmpeg/test_orin_transport.py \
  tests/watchdog/test_process_watchdog.py \
  tests/helpers/test_child_process_worker.py \
  tests/helpers/test_child_process_context.py \
  tests/helpers/test_logs.py \
  tests/test_main.py \
  tests/components/darknet/test_native_process.py \
  tests/domains/camera/test_fragmenter.py \
  tests/test_cross_platform_native.py \
  -v

# Group B (NamedTemporaryFile unlink while open)
pytest tests/test_config.py -v

# Group C (POSIX '/' path & NTFS filename assumptions)
pytest \
  tests/domains/camera/test_camera.py \
  tests/components/storage/test_orphaned_cameras.py \
  tests/components/storage/test__init__.py \
  tests/components/webserver/websocket_api/test_commands.py \
  tests/components/gstreamer/test_gst_process.py \
  tests/components/webserver/api/v1/test_download.py \
  -v

# Group D (Isolated CRT / host env / timing / filter items — CHECK CAREFULLY)
pytest \
  tests/components/webserver/api/v1/test_events.py \
  tests/components/webserver/api/v1/test_hls.py \
  tests/components/webserver/api/v1/test_tune.py \
  tests/domains/object_detector/test_abstract_object_detector.py \
  tests/helpers/test_filter.py \
  -v
```

### 4. Frontend Checks on Linux Build Environment

```bash
cd viseron/frontend
npm run lint:eslint
npx tsc --noEmit
npm run test -- --run
npm run build
```

---

## Detailed Checklist of All 52 Windows Failures/Errors + 2 Ignored Files

### Group A — Linux-Only `forkserver` / `/proc/self/fd` / `sleep 60` / `signal.pause` / Orin (`19 failed, 5 errors` on Windows)
Expect all of these to **PASS on Linux** (note Orin tests still mock Jetson hardware APIs using `/proc/self/fd` and `forkserver`):

- [ ] `tests/components/ffmpeg/test_orin_transport.py` (`6` failed on Windows: missing `/proc/self/fd`, `RuntimeError: jetson_orin_r39 rawvideo FD transport is not supported on Windows`, `forkserver`)
- [ ] `tests/watchdog/test_process_watchdog.py` (`4` failed + `3` errors on Windows: `mp.get_context("forkserver")` `ValueError` and `Popen(['sleep', '60'])` `FileNotFoundError` / `_queue.Empty`)
- [ ] `tests/helpers/test_child_process_worker.py` (`1` failed + `2` errors on Windows: `'forkserver'` vs `'spawn'` / unpicklable `_thread.lock` in legacy worker)
- [ ] `tests/helpers/test_child_process_context.py` (`1` failed on Windows: expects `'forkserver'` context vs Windows `'spawn'`)
- [ ] `tests/helpers/test_logs.py` (`2` failed on Windows: `mp.get_context("forkserver")`)
- [ ] `tests/test_main.py` (`2` failed on Windows: patches `signal.pause`, which does not exist on Windows)
- [ ] `tests/components/darknet/test_native_process.py::test_work_is_picklable` (`1` failed on Windows: `AttributeError: 'object' object has no attribute 'duplicate_for_child'`)
- [ ] `tests/domains/camera/test_fragmenter.py::test_drain_waits_for_worker` *(updated in Phase 5.9 from `test_drain_waits_for_child_process` after converting Fragmenter to in-process `FragmenterThreadPoolWorker`)*
- [ ] `tests/test_cross_platform_native.py::test_force_exit_process_terminates_child_process` (`1` failed on Windows: `process.is_alive()` remained `True`)

### Group B — Windows `NamedTemporaryFile` File-Locking (`9 failed` on Windows)
Expect all of these to **PASS on Linux**:

- [ ] `tests/test_config.py` (`2` in `TestLoadSecrets`, `7` in `TestLoadConfig`: `Path(temp_file.name).unlink()` inside `with tempfile.NamedTemporaryFile(..., delete=False)` raises `PermissionError: [WinError 32]` on Windows)

### Group C — POSIX `/` Path Separators & Filename Assumptions (`12 failed` on Windows)
Expect all of these to **PASS on Linux**:

- [ ] `tests/domains/camera/test_camera.py` (`4` failed on Windows: mixed `\` vs `/snapshots/face_recognition/test_camera/...`)
- [ ] `tests/components/storage/test_orphaned_cameras.py` (`3` failed on Windows: mixed `/tier1\segments\camera_3` vs `/`)
- [ ] `tests/components/storage/test__init__.py::TestStorage::test_search_file_database` (`1` failed on Windows: mixed path separators in lookup returned `None`)
- [ ] `tests/components/webserver/websocket_api/test_commands.py` (`2` failed on Windows: `test_export_timespan_filename` and `TestRenderTimelapse::test_render_done` assert `.endswith('/cam_a-....mp4')`)
- [ ] `tests/components/gstreamer/test_gst_process.py::test_segment_location_uses_temp_folder_and_extension` (`1` failed on Windows: `.startswith('/tmp/segments/')` vs `'/tmp/segments\\...'`)
- [ ] `tests/components/webserver/api/v1/test_download.py::test_download_unsafe_filename` (`1` failed on Windows: `OSError: [Errno 22]` creating filename containing `"`, `\r`, `\n`, `:` on NTFS)

### Group D — Isolated Environment / CRT / Logic Items to Verify & Triage on Linux (`7 failed` + `2 ignored` on Windows)

- [ ] `tests/components/webserver/api/v1/test_events.py` (`test_get_events`, `test_get_events_image_classification`): On Windows CRT, `time_to=100000000000` passed to `datetime.datetime.fromtimestamp(100000000000)` at `viseron/tns/components/webserver/api/v1/events.py:105` raises `OSError: [Errno 22] Invalid argument` (HTTP 500). **Check on Linux** (64-bit glibc handles year ~5138) and consider clamping `time_to` in `events.py:105` for Windows parity.
- [ ] `tests/components/webserver/api/v1/test_hls.py` (`test_get_recording_hls_ongoing`, `test_get_recording_hls_ongoing_delta_update`): On Windows, live PostgreSQL on `localhost:55432` returned `11` `#EXTINF` entries instead of `4`. **Check on Linux** with `localhost:55432` stopped/clean.
- [ ] `tests/components/webserver/api/v1/test_tune.py::TestTuneAPIHandler::test_get_all_camera_tune`: On Windows, test MQTT broker initialization failed DNS lookup (`socket.gaierror: [Errno 11001] getaddrinfo failed`), omitting `'available_labels'`. **Check on Linux**; if still flaky or environment-dependent, mock/isolate MQTT in test setup.
- [ ] `tests/domains/object_detector/test_abstract_object_detector.py::test_object_detection_loop_runs_detect_and_respects_kill_flag`: Raised `ZeroDivisionError: float division by zero` at `viseron/tns/domains/object_detector/__init__.py:574` (`1 / (time.time() - frame_time)` when clock delta was `0.0`). **Check on Linux** and add zero-delta guard (`max(..., 1e-6)`) in `object_detector/__init__.py:574`.
- [ ] `tests/helpers/test_filter.py::test_should_store`: Failed with `assert False is True` on `should_store(obj)`. **Check specifically on Linux** — if it still fails on Linux, treat as a real logic regression/test bug and fix it.
- [ ] `tests/components/storage/test_migrations.py`: Ignored on Windows (`ModuleNotFoundError: No module named 'pytest_alembic'`). Install `pytest-alembic` on Linux and confirm pass.
- [ ] `tests/components/hailo/test_hailo_process.py`: Ignored on Windows (requires Linux `hailo_platform`). Run on Hailo-capable Linux or confirm skip/mock behavior.

---

## Optional Cross-Platform Hardening Follow-Ups (Discovered in `task-380`, Out of Phase 5.6 Scope)

When doing Windows/Linux parity polish before or during Phase 6:
1. Guard `datetime.datetime.fromtimestamp(...)` overflow in `viseron/tns/components/webserver/api/v1/events.py:105` when `time_to` is very large (e.g., `100000000000`).
2. Guard zero elapsed frame interval in `viseron/tns/domains/object_detector/__init__.py:574` (`1 / (time.time() - frame_time)`) so `ZeroDivisionError` cannot happen on fast synthetic/timer frames.
