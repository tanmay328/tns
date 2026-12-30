---
platform: windows
supported_targets:
  - Windows 10 (64-bit)
  - Windows 11 (64-bit)
---

# TNS Surveillance — Windows Native Guide (GSD Reference)

> **Purpose:** Authoritative, living GSD reference for running, developing, testing, troubleshooting, and packaging **TNS Surveillance** natively on Windows 10/11 (zero Docker, zero Nginx, zero s6-overlay).
>
> Read this guide for setup, packaging, dependencies, paths, ports and OS-specific behaviour. Change it only when one of these changes. Everything that changed is in [`CHANGELOG.md`](CHANGELOG.md); rules are in [`CLAUDE.md`](../CLAUDE.md); how TNS works is in [`ARCHITECTURE.md`](ARCHITECTURE.md).

---

## 1. Quick Bootstrap on a Windows 10/11 Machine

### 1.1 Shell & Tooling Discipline (Windows PowerShell 5.1)
- **Never chain commands with `&&` or `||`** in Windows PowerShell 5.1 — run separate commands or use `;` with exit-code checks.
- **Python version:** Use **Python 3.11 or 3.12** inside `.venv` (avoid Python 3.13/3.15 globally because ML wheels in `viseron/requirements.txt` target 3.10–3.12).
- **Required host binaries:**
  1. **FFmpeg & FFprobe** (7.x / 8.x / 9.x+) on `PATH` (or set `TNS_FFMPEG_PATH` / `TNS_FFPROBE_PATH`). Verified on Windows FFmpeg `9.0.1` (`-vsync` removed in `6fa8b94a`). The one for the installer has no GPL parts: `python scripts\fetch_ffmpeg.py` puts it into `tns\bin`, where TNS looks first. Converting needs a graphics chip, the encoder of Windows (missing on Windows N) or OpenH264.
  2. **PostgreSQL 16** (installed under `C:\Program Files\PostgreSQL\16\bin` or bundled via `TNS_PG_BIN`). TNS auto-discovers it and launches its own managed cluster on dedicated port **`55432`** so it never collides with an existing Windows PostgreSQL service on `5432`.
  3. **`go2rtc.exe`** placed in `%LOCALAPPDATA%\TNS\config\bin\go2rtc.exe` (or `<venv>\Scripts\`, `tns\bin\`, `native\bin\`, `PATH`, or `TNS_GO2RTC_BIN`).
  4. **Node.js 20 LTS / 22 LTS / 24** for building `viseron\frontend\dist\` (`dist/` is gitignored).

### 1.2 Python Virtualenv & Dependencies
From the repository root (`<repo-root>`):

```powershell
# Preferred one-shot bootstrap:
powershell -ExecutionPolicy Bypass -File .\scripts\setup-windows.ps1

# Or manually:
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip wheel
.\.venv\Scripts\pip.exe install -r viseron\requirements.txt
.\.venv\Scripts\pip.exe install -r viseron\requirements_native.txt
.\.venv\Scripts\pip.exe install -r viseron\requirements_test.txt
```
> **Windows wheel notes:** `dlib` may require Visual Studio C++ Build Tools + `cmake` unless a prebuilt wheel is installed; `PyGObject` (`gstreamer`) is optional on Windows; `hailo` is Linux-only.

### 1.3 Build the React Frontend (`viseron\frontend\dist\`)
Tornado serves `viseron\frontend\dist\` directly on port `8888`. Rebuild after every frontend edit or `git pull`:

```powershell
Set-Location .\viseron\frontend
npm ci
npm run build
```

### 1.3b Build TNS Player (optional, for TNS Video exports)
TNS Player plays `.tnsv` exports. It has its own Python environment `.venv-player` (Qt for Python, `viseron\requirements-player.txt`), so the server environment stays without Qt. From the repository root:

```powershell
npm run player:build
```

The result is `viseron\tns\bin\player\TNS Player.exe` (about 140 MB), where TNS finds it for "Include TNS Player". Another folder: set `TNS_PLAYER_DIR`, or copy it to `%LOCALAPPDATA%\TNS\config\player`. It plays H.265 without the HEVC extension from the Microsoft Store. Check a build: `& ".\viseron\tns\bin\player\TNS Player.exe" --self-test=result.json clip.tnsv`.

### 1.4 Launch TNS Surveillance
```powershell
# From <repo-root>:
npm run dev
# Or:
Set-Location .\viseron
..\.venv\Scripts\python.exe -m tns
```
Open `http://localhost:8888`. First run creates empty config under `%LOCALAPPDATA%\TNS\config` — add cameras and choose a storage path in the UI (do not copy another machine’s `config.yaml`).

### 1.5 Analytics (trespass / people counter / LPR) — keep off on CPU/iGPU
Defaults are **Live View Only**. Enable **Settings → Recording & Storage → Analytics** (global and/or **Per-Camera Overrides**) only on a few entry cameras. Draw tripwires on the **per-camera** Analytics card (clean HD still via `?hd=1` — never YOLO boxes). On Intel Iris Xe / CPU hosts, keep the AI on `scan_on_motion_only` and avoid arming all 16 channels. Event clips land under:

- `<storage>\event_clips\trespass\<camera>\`
- `<storage>\event_clips\people_counter\<camera>\`
- `<storage>\event_clips\license_plate\<camera>\`

Recordings UI: **Trespassing** / **People Counter** / **License Plate** filters plus **Clips | Snapshots** toggle.

### 1.6 Compute & Accelerators
**Settings → Recording & Storage → Compute & Accelerators** stores prefs in the recording settings store (not top-level `config.yaml`). Apply recommended / per-component devices there; restart once after applying if components need reload. Run only **one** `npm run dev` — a second instance causes `WinError 10048` and safe mode.

---

## 2. Windows Paths, Environment Variables & Ports

### 2.1 Default Paths (`viseron/tns/helpers/platform.py`)
| Purpose | Windows Default | Env Var Override |
|---|---|---|
| Config, logs (`tns.log`, `go2rtc.log`, `postgres.log`), `.tns/` store, PGDATA | `%LOCALAPPDATA%\TNS\config\` | `TNS_CONFIG_DIR` |
| Recordings, segments, snapshots, thumbnails | `%LOCALAPPDATA%\TNS\data\` | `TNS_DATA_DIR` (or `storage:` tiers in `config.yaml`) |
| Temp HLS segments (`init.mp4`, `.m4s`, `index.m3u8`) | `%TEMP%\tns\` | `TNS_TEMP_DIR` |
| Managed PostgreSQL data cluster | `<CONFIG_DIR>\postgresql` | `TNS_PGDATA_DIR` |
| Managed PostgreSQL binaries | Auto-discovered under `%ProgramFiles%\PostgreSQL\<ver>\bin` (prefers PG 16) | `TNS_PG_BIN` |
| `go2rtc.exe` executable | `<venv>\Scripts`, `tns\bin`, `native\bin`, `<CONFIG_DIR>\bin`, `PATH` | `TNS_GO2RTC_BIN` |
| `ffmpeg.exe` / `ffprobe.exe` | Auto-discovered in `bin\` dirs or `PATH` | `TNS_FFMPEG_PATH`, `TNS_FFPROBE_PATH` |
| FFmpeg hardware decode backend | Auto-probed once (`cuda` → `d3d11va` → `cpu`), global CPU fallback on failure | `TNS_HWACCEL_BACKEND` (`auto`, `cuda`, `d3d11va`, `cpu`) |
| Free AI models (`scripts\fetch_ai_models.py`, part of the setup, 280 MB) | `<CONFIG_DIR>\models\detr`, `<repo/app>\models\detr` | `TNS_MODELS_DIR` (checked first) |
| Offline YOLO model directory (only with `requirements_yolo.txt`) | `<CONFIG_DIR>\models\yolo`, `<repo/app>\models\yolo`, ultralytics cache | `TNS_MODELS_DIR` (checked first for `yolov8n.pt`) |
| External PostgreSQL DB (bypasses managed PG) | *(unset — uses managed PG on `55432`)* | `POSTGRES_DATABASE_URL` |
| Managed PostgreSQL port | `55432` (avoids host PG `5432` collision) | `TNS_PG_PORT` |
| Upstream `go2rtc` WS proxy URL | `ws://127.0.0.1:1984/api/ws` | `TNS_GO2RTC_WS_URL` |
| Disable built-in self-restart supervisor | *(unset — supervisor enabled)* | `TNS_NO_SUPERVISOR=1` (if externally supervised via NSSM/Windows Service) |

### 2.2 Ports & Windows Firewall
| Port | Bind / Scope | Service |
|---|---|---|
| `8888/tcp` | `0.0.0.0` (LAN) | Native Tornado Web UI, REST API (`/api/v1/*`), WebSocket API, and `/live` proxy |
| `1984/tcp` | **this PC only** (`127.0.0.1`) | Native `go2rtc.exe` HTTP/WS API. Browsers use Tornado `/live`, never this port |
| `8554/tcp` | **this PC only** (`127.0.0.1`) | `go2rtc.exe` RTSP restream, read by FFmpeg on this PC |
| `8555/tcp` + `8555/udp` | Optional LAN | `go2rtc.exe` direct WebRTC ICE candidates (allow in Windows Defender Firewall for LAN clients) |
| `55432/tcp` | `127.0.0.1` | TNS managed PostgreSQL 16 (`tns` DB, dedicated port avoids host `5432`) |
| `3702/udp` | LAN multicast (`239.255.255.250`) | ONVIF WS-Discovery (`POST /api/v1/onvif/discover`) — allow Private-network UDP `3702` / Python discovery in Windows Defender Firewall |

> **go2rtc has no login of its own**, so TNS lets it answer on `1984` and `8554` on this PC only. To let another program on another computer read video on purpose, set `rtsp: listen: ":8554"` under `go2rtc:` in `config.yaml` and limit it in the firewall; everybody who reaches that port sees every camera, and TNS writes a warning to `tns.log`.

---

## 3. Windows-Specific Native Architecture & Verified Invariants

All of the following were empirically hit and fixed on Windows — **never regress them**:
1. **Multiprocessing (`child_process_context.py`):** Uses `"spawn"` on `win32`; all worker payloads must remain picklable.
2. **Process-Tree Termination (`watchdog/process_watchdog.py`):** Uses cross-platform `psutil` process-tree cleanup instead of POSIX `os.killpg` / `SIGKILL`.
3. **Graceful Self-Restart & Ctrl+C Shutdown (`tns/__main__.py`, `tns/__init__.py`, `scripts/dev.mjs`, `websocket_api/commands.py`):**
   - `restart_tns` calls `signal.raise_signal(signal.SIGINT)` — **NEVER** `os.kill(os.getpid(), signal.SIGINT)` (which calls `TerminateProcess` on Windows, skipping graceful shutdown and exit code `100`).
   - `python -m tns` runs a built-in supervisor loop that relaunches the child on `RESTART_EXIT_CODE = 100` so UI **Restart TNS** works natively without Docker/s6.
   - `FFmpegPipe` isolates `ffmpeg.exe` via `CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP` on Windows so console `Ctrl+C` does not kill FFmpeg ahead of `TNS.shutdown()`; `NVR.stop()` & `AbstractCamera.stop_camera()` stop active recordings first, then FFmpeg/fragmenter (`TNS_SIGNAL_SHUTDOWN`), then `go2rtc` + thumbnails/fragmenter pool/timelapse (`TNS_SIGNAL_LAST_WRITE`), then ONVIF/Storage (`TNS_SIGNAL_STOPPING`), and the database last (`Storage.close_database`, up to 2 minutes). `scripts/dev.mjs` allows 3 minutes (`FORCE_KILL_GRACE_MS`); a 2nd `Ctrl+C` still force-kills and can cut off the database.
4. **Windows Path Escaping in Tornado Routes (`storage/tier_handler.py`, `webserver/tiered_file_handler.py`, `helpers/platform.py`):**
   - `_normalize_file_handler_pattern()` converts `\` → `/` and `re.escape()`s prefixes so `C:\Users\...` never throws `re.error: incomplete escape \U`.
   - Always serialize `/files` API URLs using `to_files_url(subpath, path)` → `/files/C:/...` (never `/filesC:\...`).
   - Roll back partial `_camera_tier_handlers` entries if tier setup fails (`storage/__init__.py`).
   - `normalize_tier_path()` preserves drive-letter roots and trailing separators; `filesystem_browser.py` enumerates Windows drives (`C:\`, `D:\`, `E:\`, ...), skips `$Recycle.Bin` / `System Volume Information`, blocks invalid characters (`<>:"/\|?*`) and reserved device names (`CON`, `PRN`, `AUX`, `NUL`, `COM1-9`, `LPT1-9`).
5. **FFmpeg 8/9+ & HLS Fragmenter Fixes:**
   - Removed deprecated `-vsync 0` from `CAMERA_INPUT_ARGS` (`6fa8b94a`, verified on FFmpeg `9.0.1`).
   - Explicit `-hls_fmp4_init_filename <temp_segments_folder>/init.mp4` (`4729bab4`) so FFmpeg does not dump `init.mp4` in the working directory.
   - `index.m3u8` fast path in `fragmenter_process.py` (`08a6f1b3`) avoids a ~55s Windows stall caused by `psutil.Process.open_files()` on FFmpeg named pipes.
6. **Non-Disruptive Hot-Add & `go2rtc.exe` Management:**
   - `_terminate_stale_go2rtc_processes()` kills orphaned `go2rtc.exe` instances holding TNS's config before startup.
   - `Go2RTC.sync_streams_live()` + per-identifier `nvr:` config diffing add/update cameras and bulk NVR channels without disconnecting existing cameras.
   - `sync_go2rtc_streams()` in `load_config()` derives `go2rtc.streams` directly from `ffmpeg.camera` with percent-encoded credentials (`@` → `%40`).
7. **Multi-Channel NVR Scalability, Option C View-First Smart Idle & Everything Off by Default (Phase 5.9):**
   - **Lazy SQLAlchemy Pools (`storage/const.py`, `check_tier.py`, `jobs.py`):** Importing `const.py` allocates zero DB pools; main runtime uses `get_engine()` (`pool_size=10, max_overflow=90`), background/cleanup workers use `get_worker_engine()` (`pool_size=2, max_overflow=5`), and `dispose_engines()` cleans up on reload/shutdown.
   - **In-Process Threads Instead of Per-Camera Windows Spawn Processes (`fragmenter.py`, `frame_reader.py`, `rtsp_throttle.py`, `onvif/__init__.py`):** `FragmenterThreadPoolWorker` replaces `FragmenterSubProcessWorker` via a shared `ThreadPoolExecutor` + single-flight coalescing + lazy `_log_pipe_ffmpeg` (0 `LogPipe` handles/threads when idle); `run_frame_reader_thread` runs inside `RestartableThread` over `queue.Queue(maxsize=2)` (`AbstractMotionDetectorScanner` untouched); `acquire_host_slot()` caps concurrent RTSP `ffprobe` probes to 3 per host (and `<=3.0s` per channel for `>8`ch NVR probes); `ONVIF` caches shared `ONVIFClient` + WSDL proxies keyed by `(host, port, username, sha256(password))` and cleanly stops/unregisters `tns.onvif` in `unload()`.
   - **Option C View-First Smart Idle (`<1s` 17-Channel Boot):** `_default_global_profile()`, `ADD_CAMERA_SCHEMA`, and `BULK_NVR_SCHEMA` default Everything Off (the dialogs switch 24/7 recording on, DECISION-022) (`"mode": "off"`, `"motion_detector": "none"`, `"enable_yolo": False`, explicit `continuous_recording: False`). Everything-off cameras/NVR channels construct `Stream(..., lazy_probe=True)` (zero eager `ffprobe.exe` / `ffmpeg.exe` / `Fragmenter` processes) and enter `view_first_idle=True, is_on=True, connected=True, live_stream_available=True`. `go2rtc.exe` streams `/live` pull-on-demand directly; manual recording wakes lazily via `ensure_probed()` under `acquire_host_slot(3)` and returns to idle on stop; active Recording/Motion/AI/Timelapse cameras start automatically across restarts.
   - **Zero-Burst Browser JPEG Cache (`api/v1/camera.py`):** `GET /api/v1/camera/<id>/snapshot` never spawns `ffmpeg.exe` or polls `go2rtc.exe` when `view_first_idle` is true (serving cached `latest_snapshot.jpg` or `404` cold), while `POST /api/v1/camera/<id>/snapshot/cache` stores `<=2 MiB` browser `<canvas>` JPEG previews atomically.
8. **KVMS-Grade Multi-Channel Performance, ONVIF Edge Motion & End-to-End Recording Pipeline (Phase 5.10):**
   - **Global Hardware Decode Probe, Fallback per Camera (`ffmpeg/hwaccel_probe.py`, `ffmpeg/frame_reader.py`):** Runs a single cached `<=2.5s` startup probe (`cuda` → `d3d11va` → `cpu`, or explicit `TNS_HWACCEL_BACKEND` / per-camera `hwaccel_args`). A camera whose decoder fails to start twice is tried on the processor; if that works and the hardware fails once more, only this camera stays there (`cpu_fallback`, alert "decoded by the processor").
   - **`-skip_frame nokey`, Long-GOP Guard & `scale=640:-2` Cap (`ffmpeg/stream.py`, `ffmpeg/frame_reader.py`):** Substream analysis pipes (`output_fps <= 1.5`, H.264/HEVC, no attached segments, `skip_non_keyframes: "auto"`) inject `-skip_frame nokey` before `-i` and dynamically hot-swap to full-frame decode if keyframe intervals exceed `2.8s` (`3.5s` first-frame timeout). High-res (`>1280px`) analysis streams scale to `scale=640:-2` unless `dlib`/`fastalpr` high-res post-processors are attached; `Stream.build_segment_command()` never includes `-hwaccel`, `-skip_frame nokey`, or `scale=640:-2` (`-c:v copy` untouched).
   - **Shared Per-Host ONVIF Edge Motion (`PullMessages`) & Demand-Gated `frame_reader` (`onvif/events.py`, `onvif/motion_detector.py`, `nvr/nvr.py`, `ffmpeg/camera.py`, `recording_config.py`):** One `HostPullPointSubscriber` (`CreatePullPointSubscription` / `PullMessages` / `Renew`) per `(host, port, username, password_digest)` routes multi-channel NVR motion events cleanly across channels, falls back automatically to in-process `cv2.createBackgroundSubtractorMOG2` (`mog2_fallback`, `fallback_to_mog2=True`) for cameras that send no events, until their next one, wakes `NVR._run()` in `<100ms` via `_WakeableFrameQueue` even with an empty `_frame_queue`, and demand-gates `frame_reader` via `acquire_frame_reader()` / `release_frame_reader(cooldown_sec=15)` (`0` idle decoders for `onvif` + `yolo(scan_on_motion_only=True)`). Motion presets default ONVIF cameras to `"onvif"` and manual RTSP cameras to `"mog2"`; `motion_ai_hybrid` sets `scan_on_motion_only: true`.
   - **Async Off-Transaction Thumbnails & Continuous Event Coalescing (`domains/camera/recorder.py`, `nvr/nvr.py`, `nvr/sensor.py`, `entity/image.py`):** JPEG thumbnails (at most `THUMBNAIL_MAX_WIDTH` = 1920 pixels wide, quality `82`, atomic `.tmp` + `os.replace`, single-flight `latest_thumbnail.jpg`, `shared_frame=None` cached/go2rtc fallback) execute in a bounded 2-worker `ThreadPoolExecutor` outside DB sessions; continuous mode (`continuous_recording=True, create_event_clip=False`) enforces a `20s` idle floor + `15s` reopen grace window; stop countdowns log at `DEBUG`; `OperationStateSensor` and `ThumbnailImage` throttle non-critical WS events (`<= 1 / 2s`).
   - **Compacted Hourly Retention, Concat Fallback & Sub-Range Downloads (`storage/check_tier.py`, `domains/camera/fragmenter.py`, `domains/camera/hourly_compactor.py`, `api/v1/recordings.py`):** `check_tier.py` preserves interval overlap `[orig_ctime, orig_ctime + duration]` and `protected_file_ids` across compacted `YYYY-MM-DD_HH-00.mp4` files; `Fragmenter.concatenate_fragments()` sub-clips hourly `.mp4`s and falls back from `-f hls` to `-f concat -safe 0` (`-c:a copy`/`aac`); `prepare_continuous_download()` performs exact `-ss`/`-t` sub-hour trimming across all 4 formats (`copy`, `mp4`, `h265`, `h265_plus`) with full-hour fast path and deduplicated `/download` route.
   - **3-Tier Offline YOLO Runtime & Health Telemetry (`yolo/object_detector.py`, `viseron/requirements.txt`, `api/v1/system.py`):** `requirements.txt` includes `AMD64`/`ARM64` markers for `torch`, `torchvision`, and `ultralytics`; `resolve_yolo_model_path()` resolves offline `TNS_MODELS_DIR` / `<CONFIG_DIR>\models\yolo\yolov8n.pt` before downloading; `resolve_yolo_runtime_tier()` selects `cuda:0` → `OpenVINO` → bounded-thread `CPU` (`min(4, max(1, cpu_count // 2))`); `/api/v1/system/health` exposes `hardware` (`hwaccel_backend`, `decode_fault` per camera, `ai_accelerator`, `active_frame_readers`) and per-camera `decode_mode` / `motion_backend`.

---

## 4. All 25 Components Matrix on Windows (`viseron/tns/components/registry.py`)

| Category | Component | Windows Support & Notes |
|---|---|---|
| **Core / System** | `data_stream`, `nvr`, `webserver`, `logger`, `storage` | Full native support. Managed PostgreSQL 16 on port `55432` (or `POSTGRES_DATABASE_URL`). |
| **Camera** | `ffmpeg` | Full native support (`ffmpeg.exe` + `ffprobe.exe`). Supports NVIDIA `cuda`/NVDEC and Intel/AMD `d3d11va`. |
| **Camera** | `gstreamer` | Optional on Windows (requires GStreamer Windows MSI + `PyGObject`/`gi` bindings); prefer `ffmpeg` on Windows. |
| **Protocol / Live** | `go2rtc` | Full native support via `go2rtc.exe` in `<CONFIG_DIR>\bin\go2rtc.exe` (or `PATH` / `TNS_GO2RTC_BIN`). |
| **Protocol** | `onvif`, `mqtt` | Full native support (`onvif-python` + `zeep`; `paho-mqtt` + external/local MQTT broker). |
| **Motion** | `background_subtractor`, `mog2` | Full native support (`opencv-python` + `opencv-contrib-python`). |
| **Local AI (Default)** | `detr` | Four free models. OpenVINO on Intel graphics and any processor, DirectML on NVIDIA and AMD (untested). `[DECISION-025]` |
| **Local AI (Locked)** | `yolo` | Licence needed; libraries only with `requirements_yolo.txt`. Tiered `CUDA -> OpenVINO -> bounded CPU` runtime; checks `TNS_MODELS_DIR` / `<CONFIG_DIR>\models\yolo\yolov8n.pt` before auto-download (`[DECISION-007]`). |
| **Local AI** | `fastalpr` | Full native support (`fast-alpr[onnx]`, in-process ONNX). |
| **Local AI** | `dlib` | Supported on Windows if `dlib` wheel (or Visual Studio C++ Build Tools + CMake) + `face-recognition` are installed. |
| **Local AI (Legacy)** | `darknet` | Supported only if manual `.weights` & `.cfg` are provided (prefer `detr`). |
| **Hardware AI** | `edgetpu` | Requires Coral USB Windows runtime driver + compatible `tflite-runtime` / `pycoral` wheel. |
| **Hardware AI** | `hailo` | **Unsupported on Windows** (`platforms=("linux",)` in `registry.py`; guarded cleanly so imports never crash). |
| **External AI Server** | `codeprojectai`, `deepstack`, `compreface` | Supported when pointing at a running server (`:32168`, `:5000`, `:8000`). Do not enable if server is not running. |
| **Notifications** | `discord`, `webhook`, `gotify`, `telegram` | Full native support (`python-telegram-bot` for `telegram`; running Gotify server for `gotify`). |

---

## 5. Features

Not listed here. What was built and when: [`CHANGELOG.md`](CHANGELOG.md) and [`ROADMAP.md`](ROADMAP.md).

---

## 6. Windows Testing & Verification Commands

```powershell
# Backend lint + Phase 5.9 / 5.10 core Windows suite (from <repo-root>)
Set-Location .\viseron
..\.venv\Scripts\ruff.exe check tns tests
..\.venv\Scripts\pytest.exe tests/components/ffmpeg/test_hwaccel_and_nokey.py tests/components/storage/test_check_tier.py tests/components/storage/test_check_tier_compacted.py tests/domains/camera/test_compactor_and_concat_audit.py tests/domains/camera/test_hourly_compactor.py tests/domains/camera/test_async_recorder_thumbnails.py tests/components/nvr/test_continuous_event_coalescing.py tests/components/onvif/test_onvif_motion.py tests/components/yolo/test_runtime_tiering.py tests/helpers/test_recording_7modes_e2e.py tests/components/webserver/api/v1/test_system.py tests/domains/camera/test_view_first_idle.py tests/components/webserver/api/v1/test_recording_api.py tests/helpers/test_recording_config.py tests/components/nvr/test_nvr.py -q
..\.venv\Scripts\pytest.exe tests/components/storage/test_lazy_engine.py tests/domains/camera/test_fragmenter.py tests/components/ffmpeg/test_camera.py tests/components/ffmpeg/test_stream_native.py tests/helpers/test_nvr_stagger.py tests/components/onvif/test_init.py tests/components/webserver/api/v1/test_camera.py tests/components/webserver/api/v1/test_cameras_add.py tests/components/webserver/api/v1/test_cameras_credentials.py tests/components/webserver/api/v1/test_nvr_api.py tests/test_reload.py tests/test_reload_nondisruptive.py tests/test_main_supervisor.py -q

# Full backend suite on Windows (tests use their own database and folders, see tests/isolation.py):
..\.venv\Scripts\pytest.exe tests --ignore=tests\components\storage\test_migrations.py --ignore=tests\components\hailo\test_hailo_process.py -q
```
> **Expected result:** everything passes, apart from tests that skip themselves because they need Linux or missing hardware. Any failure is a real finding. Last recorded full run (2026-12-26): 3525 passed, 13 skipped, 6 failed; five compared exact old answers and one measures time under load. All six were corrected or repeated and pass; there was no second full run.

```powershell
# Frontend lint + typecheck + full Vitest suite + production build (from <repo-root>)
Set-Location .\viseron\frontend
npm run lint:eslint
npx tsc --noEmit
npm run test -- --run
npm run build
```
