---
platform: windows
supported_targets:
  - Windows 10 (64-bit)
  - Windows 11 (64-bit)
updated: 2026-12-14T20:10:00+05:30
synced_through: Phase 5.10
---

# TNS Surveillance — Windows Native Guide (GSD Reference)

> **Purpose:** Authoritative, living GSD reference for running, developing, testing, troubleshooting, and packaging **TNS Surveillance** natively on Windows 10/11 (zero Docker, zero Nginx, zero s6-overlay).
>
> **Mandatory Sync Rule (`CLAUDE.md`):**
> - Every agent/developer session starting on Windows MUST read this file alongside `.gsd/STATE.md`.
> - Every future code, component, dependency, API, UI, or runtime change MUST update this file in the same commit as `.gsd/LINUX_GUIDE.md` (and `.gsd/DEBUG.md` for bug fixes).

---

## 1. Quick Bootstrap on a Windows 10/11 Machine

### 1.1 Shell & Tooling Discipline (Windows PowerShell 5.1)
- **Never chain commands with `&&` or `||`** in Windows PowerShell 5.1 — run separate commands or use `;` with exit-code checks.
- **Python version:** Use **Python 3.11 or 3.12** inside `.venv` (avoid Python 3.13/3.15 globally because ML wheels in `viseron/requirements.txt` target 3.10–3.12).
- **Required host binaries:**
  1. **FFmpeg & FFprobe** (7.x / 8.x / 9.x+) on `PATH` (or set `TNS_FFMPEG_PATH` / `TNS_FFPROBE_PATH`). Verified on Windows FFmpeg `9.0.1` (`-vsync` removed in `6fa8b94a`).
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
Defaults are **Live View Only**. Enable **Settings → Recording & Storage → Analytics** (global and/or **Per-Camera Overrides**) only on a few entry cameras. Draw tripwires on the **per-camera** Analytics card (clean HD still via `?hd=1` — never YOLO boxes). On Intel Iris Xe / CPU hosts, keep YOLO `scan_on_motion_only` and avoid arming all 16 channels. Event clips land under:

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
| Offline YOLO model directory | `<CONFIG_DIR>\models\yolo`, `<repo/app>\models\yolo`, ultralytics cache | `TNS_MODELS_DIR` (checked first for `yolov8n.pt`) |
| External PostgreSQL DB (bypasses managed PG) | *(unset — uses managed PG on `55432`)* | `POSTGRES_DATABASE_URL` |
| Managed PostgreSQL port | `55432` (avoids host PG `5432` collision) | `TNS_PG_PORT` |
| Upstream `go2rtc` WS proxy URL | `ws://127.0.0.1:1984/api/ws` | `TNS_GO2RTC_WS_URL` |
| Disable built-in self-restart supervisor | *(unset — supervisor enabled)* | `TNS_NO_SUPERVISOR=1` (if externally supervised via NSSM/Windows Service) |

### 2.2 Ports & Windows Firewall
| Port | Bind / Scope | Service |
|---|---|---|
| `8888/tcp` | `0.0.0.0` (LAN) | Native Tornado Web UI, REST API (`/api/v1/*`), WebSocket API, and `/live` proxy |
| `1984/tcp` | `127.0.0.1` | Native `go2rtc.exe` HTTP/WS API (proxied via Tornado `/live`) |
| `8555/tcp` + `8555/udp` | Optional LAN | `go2rtc.exe` direct WebRTC ICE candidates (allow in Windows Defender Firewall for LAN clients) |
| `55432/tcp` | `127.0.0.1` | TNS managed PostgreSQL 16 (`tns` DB, dedicated port avoids host `5432`) |
| `3702/udp` | LAN multicast (`239.255.255.250`) | ONVIF WS-Discovery (`POST /api/v1/onvif/discover`) — allow Private-network UDP `3702` / Python discovery in Windows Defender Firewall |

---

## 3. Windows-Specific Native Architecture & Verified Invariants

All of the following were empirically hit and fixed on Windows — **never regress them**:
1. **Multiprocessing (`child_process_context.py`):** Uses `"spawn"` on `win32`; all worker payloads must remain picklable.
2. **Process-Tree Termination (`watchdog/process_watchdog.py`):** Uses cross-platform `psutil` process-tree cleanup instead of POSIX `os.killpg` / `SIGKILL`.
3. **Graceful Self-Restart & Ctrl+C Shutdown (`tns/__main__.py`, `tns/__init__.py`, `scripts/dev.mjs`, `websocket_api/commands.py`):**
   - `restart_tns` calls `signal.raise_signal(signal.SIGINT)` — **NEVER** `os.kill(os.getpid(), signal.SIGINT)` (which calls `TerminateProcess` on Windows, skipping graceful shutdown and exit code `100`).
   - `python -m tns` runs a built-in supervisor loop that relaunches the child on `RESTART_EXIT_CODE = 100` so UI **Restart TNS** works natively without Docker/s6.
   - `FFmpegPipe` isolates `ffmpeg.exe` via `CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP` on Windows so console `Ctrl+C` does not kill FFmpeg ahead of `TNS.shutdown()`; `NVR.stop()` & `AbstractCamera.stop_camera()` stop active recordings first, then FFmpeg/fragmenter (`TNS_SIGNAL_SHUTDOWN`), then `go2rtc` + thumbnails/fragmenter pool/timelapse (`TNS_SIGNAL_LAST_WRITE`), then ONVIF/Storage/`PostgresManager` (`TNS_SIGNAL_STOPPING`), and `scripts/dev.mjs` allows a `25s` grace window (`FORCE_KILL_GRACE_MS = 25000`, 2nd `Ctrl+C` still force-kills).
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
   - **Option C View-First Smart Idle (`<1s` 17-Channel Boot):** `_default_global_profile()`, `ADD_CAMERA_SCHEMA`, and `BULK_NVR_SCHEMA` default Everything Off (`"mode": "off"`, `"motion_detector": "none"`, `"enable_yolo": False`, explicit `continuous_recording: False`). Everything-off cameras/NVR channels construct `Stream(..., lazy_probe=True)` (zero eager `ffprobe.exe` / `ffmpeg.exe` / `Fragmenter` processes) and enter `view_first_idle=True, is_on=True, connected=True, live_stream_available=True`. `go2rtc.exe` streams `/live` pull-on-demand directly; manual recording wakes lazily via `ensure_probed()` under `acquire_host_slot(3)` and returns to idle on stop; active Recording/Motion/AI/Timelapse cameras start automatically across restarts.
   - **Zero-Burst Browser JPEG Cache (`api/v1/camera.py`):** `GET /api/v1/camera/<id>/snapshot` never spawns `ffmpeg.exe` or polls `go2rtc.exe` when `view_first_idle` is true (serving cached `latest_snapshot.jpg` or `404` cold), while `POST /api/v1/camera/<id>/snapshot/cache` stores `<=2 MiB` browser `<canvas>` JPEG previews atomically.
8. **KVMS-Grade Multi-Channel Performance, ONVIF Edge Motion & End-to-End Recording Pipeline (Phase 5.10):**
   - **Global Hardware Decode Probe & All-Camera CPU Circuit Breaker (`ffmpeg/hwaccel_probe.py`, `ffmpeg/frame_reader.py`):** Runs a single cached `<=2.5s` startup probe (`cuda` → `d3d11va` → `cpu`, or explicit `TNS_HWACCEL_BACKEND` / per-camera `hwaccel_args`). If *any single camera* hits 2 startup hwaccel failures before 3 steady frames, `trigger_global_hwaccel_fallback()` trips a process-wide circuit breaker so *all* active auto-hwaccel cameras immediately hot-swap to software CPU decode (`cpu_fallback`, zero backoff).
   - **`-skip_frame nokey`, Long-GOP Guard & `scale=640:-2` Cap (`ffmpeg/stream.py`, `ffmpeg/frame_reader.py`):** Substream analysis pipes (`output_fps <= 1.5`, H.264/HEVC, no attached segments, `skip_non_keyframes: "auto"`) inject `-skip_frame nokey` before `-i` and dynamically hot-swap to full-frame decode if keyframe intervals exceed `2.8s` (`3.5s` first-frame timeout). High-res (`>1280px`) analysis streams scale to `scale=640:-2` unless `dlib`/`fastalpr` high-res post-processors are attached; `Stream.build_segment_command()` never includes `-hwaccel`, `-skip_frame nokey`, or `scale=640:-2` (`-c:v copy` untouched).
   - **Shared Per-Host ONVIF Edge Motion (`PullMessages`) & Demand-Gated `frame_reader` (`onvif/events.py`, `onvif/motion_detector.py`, `nvr/nvr.py`, `ffmpeg/camera.py`, `recording_config.py`):** One `HostPullPointSubscriber` (`CreatePullPointSubscription` / `PullMessages` / `Renew`) per `(host, port, username, password_digest)` routes multi-channel NVR motion events cleanly across channels, falls back automatically to in-process `cv2.createBackgroundSubtractorMOG2` (`mog2_fallback`, `fallback_to_mog2=True`) on PullPoint/SOAP rejection, wakes `NVR._run()` in `<100ms` via `_WakeableFrameQueue` even with an empty `_frame_queue`, and demand-gates `frame_reader` via `acquire_frame_reader()` / `release_frame_reader(cooldown_sec=15)` (`0` idle decoders for `onvif` + `yolo(scan_on_motion_only=True)`). Motion presets default ONVIF cameras to `"onvif"` and manual RTSP cameras to `"mog2"`; `motion_ai_hybrid` sets `scan_on_motion_only: true`.
   - **Async Off-Transaction Thumbnails & Continuous Event Coalescing (`domains/camera/recorder.py`, `nvr/nvr.py`, `nvr/sensor.py`, `entity/image.py`):** JPEG thumbnails (`<=640px`, quality `82`, atomic `.tmp` + `os.replace`, single-flight `latest_thumbnail.jpg`, `shared_frame=None` cached/go2rtc fallback) execute in a bounded 2-worker `ThreadPoolExecutor` outside DB sessions; continuous mode (`continuous_recording=True, create_event_clip=False`) enforces a `20s` idle floor + `15s` reopen grace window; stop countdowns log at `DEBUG`; `OperationStateSensor` and `ThumbnailImage` throttle non-critical WS events (`<= 1 / 2s`).
   - **Compacted Hourly Retention, Concat Fallback & Sub-Range Downloads (`storage/check_tier.py`, `domains/camera/fragmenter.py`, `domains/camera/hourly_compactor.py`, `api/v1/recordings.py`):** `check_tier.py` preserves interval overlap `[orig_ctime, orig_ctime + duration]` and `protected_file_ids` across compacted `YYYY-MM-DD_HH-00.mp4` files; `Fragmenter.concatenate_fragments()` sub-clips hourly `.mp4`s and falls back from `-f hls` to `-f concat -safe 0` (`-c:a copy`/`aac`); `prepare_continuous_download()` performs exact `-ss`/`-t` sub-hour trimming across all 4 formats (`copy`, `mp4`, `h265`, `h265_plus`) with full-hour fast path and deduplicated `/download` route.
   - **3-Tier Offline YOLO Runtime & Health Telemetry (`yolo/object_detector.py`, `viseron/requirements.txt`, `api/v1/system.py`):** `requirements.txt` includes `AMD64`/`ARM64` markers for `torch`, `torchvision`, and `ultralytics`; `resolve_yolo_model_path()` resolves offline `TNS_MODELS_DIR` / `<CONFIG_DIR>\models\yolo\yolov8n.pt` before downloading; `resolve_yolo_runtime_tier()` selects `cuda:0` → `OpenVINO` → bounded-thread `CPU` (`min(4, max(1, cpu_count // 2))`); `/api/v1/system/health` exposes `hardware` (`hwaccel_backend`, `global_hwaccel_fallback`, `ai_accelerator`, `active_frame_readers`) and per-camera `decode_mode` / `motion_backend`.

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
| **Local AI (Default)** | `yolo` | Full native support (`ultralytics` + `torch` with Windows `AMD64`/`ARM64` markers). Tiered `CUDA -> OpenVINO -> bounded CPU` runtime; checks `TNS_MODELS_DIR` / `<CONFIG_DIR>\models\yolo\yolov8n.pt` before auto-download (`[DECISION-007]`). |
| **Local AI** | `fastalpr` | Full native support (`fast-alpr[onnx]`, in-process ONNX). |
| **Local AI** | `dlib` | Supported on Windows if `dlib` wheel (or Visual Studio C++ Build Tools + CMake) + `face-recognition` are installed. |
| **Local AI (Legacy)** | `darknet` | Supported only if manual `.weights` & `.cfg` are provided (prefer `yolo`). |
| **Hardware AI** | `edgetpu` | Requires Coral USB Windows runtime driver + compatible `tflite-runtime` / `pycoral` wheel. |
| **Hardware AI** | `hailo` | **Unsupported on Windows** (`platforms=("linux",)` in `registry.py`; guarded cleanly so imports never crash). |
| **External AI Server** | `codeprojectai`, `deepstack`, `compreface` | Supported when pointing at a running server (`:32168`, `:5000`, `:8000`). Do not enable if server is not running. |
| **Notifications** | `discord`, `webhook`, `gotify`, `telegram` | Full native support (`python-telegram-bot` for `telegram`; running Gotify server for `gotify`). |

---

## 5. Implemented TNS Surveillance Features (Through Phase 5.10)

1. **Branding & Components Explorer (Phase 4):** `"TNS Surveillance"` branding + `/components` UI for all 24 user-facing components.
2. **Surveillance UX Suite (Phase 5):** `4/8/16/32/48/64` Live Grid Matrix (`/live`), 3-tier RBAC (`Super Admin` / `Live View + Playback` / `Live View Only`) + Access Requests, Enhanced Logs (Latest Lines filter removed), System & Camera Health (`/settings/health`) + Header offline badge.
3. **Camera & Multi-Vendor NVR / DVR Onboarding (Post-Phase 5 + Phase 5.5):**
   - **+ Add Camera**, **Edit Credentials** (on healthy & failed cards), **+ Add NVR / DVR** (14+ vendor presets, concurrent `ffprobe` channel probe, atomic bulk import, non-disruptive hot-add). See `.gsd/NVR_DVR_TROUBLESHOOTING.md`.
4. **Recording, Storage Directory & Playback Settings (Phase 5.6):**
   - **Settings → Recording & Storage** (`/settings/recording`): Windows drive/folder picker (`C:\`, `D:\`, etc., create folder, disk free/used GB bars, writability check), 7 recording modes + `custom`, Motion/YOLO/Lookback/Retention/Schedule/Per-camera overrides, **Restart TNS Now** banner on storage tier changes, Playback preferences store (`%LOCALAPPDATA%\TNS\config\.tns\recording_settings`), smart empty-state & disabled-recording guidance on `Events` and `Recordings`, and default trigger sync into `+ Add Camera` / `+ Add NVR / DVR`.
5. **ONVIF Discovery, Stream-Through-ONVIF, Exclusive Mode & OSD Sync (Phase 5.7 – Phase 5.8):**
   - **API (`/api/v1/onvif/*` & `/api/v1/nvr/*`):** `POST /api/v1/onvif/discover` (IP-sorted WS-Discovery LAN scan over UDP `3702`), `POST /api/v1/onvif/profiles` (auto-port probing `[80, 8000, 8080, 8899]`, `CacheMode.MEM` Media `GetProfiles`/`GetStreamUri` RTSP extraction, exclusion of `video_source_token=None` profiles, grouping before natural numeric channel ordering, `Main`/`Sub` hint ranking overriding `0x0` resolutions, `GetOSDs` `channel_name` extraction with fault fallback, `rtsp_port` parsing, and HTTP Digest fallback), `POST /api/v1/onvif/enable-all`, and template-optional `POST /api/v1/nvr/probe` / `POST /api/v1/nvr/bulk` supporting explicit per-channel ONVIF `channel_paths` and per-channel `port` overrides.
   - **Onboarding & Cameras Toolbar:** Both **+ Add Camera** (`AddCameraDialog`) and **+ Add NVR / DVR** (`AddNvrDialog`) default to an exclusive **ONVIF** mode (`ONVIF` vs `Manual RTSP` toggle), feature searchable `Autocomplete` device/profile selectors with full field sync & stale-state reset on device/profile switch, populate NVR channel names from `GetOSDs`, provide a **Search Channels** filter bar with single-line side-by-side toolbar actions, and probe exact ONVIF `channel_paths`. The Cameras admin toolbar includes a 1-click **Enable ONVIF** button invoking `/api/v1/onvif/enable-all`.
6. **Multi-Channel NVR Scalability & Option C View-First Smart Idle (Phase 5.9):**
   - **Zero-Interval View-First Cards & Browser Preview Cache:** `CameraCard` skips snapshot `setInterval` polling when `camera.view_first_idle` is true, renders a `"Live View Ready"` cold placeholder (`Live Only` vs `Active` chip), and displays cached JPEGs captured from `LivePlayer` `<video>` elements via `POST /api/v1/camera/<id>/snapshot/cache` (`<=640px`, `0.82` JPEG); `CustomControls` shows `"Starting recording..."` while waking an idle camera.
   - **Minimal Everything-Off Onboarding & Live Ready Telemetry:** `AddCameraDialog` and `AddNvrDialog` omit the redundant `go2rtc` switch (always on behind the scenes) and collapse Motion/YOLO/Continuous/Substream controls inside `"Advanced Recording & AI"` (default Off/`"none"`), `EditCredentialsDialog` supports `Substream Path (Optional)`, `Health.tsx` displays `"Live Ready"` for idle channels, and `RecordingSettings` includes a View-First Idle tip + bidirectional preset deactivation (`engine="none"`, `scan_on_motion_only=false`).
7. **KVMS-Grade Performance, ONVIF Edge Motion & Hardware Telemetry UI (Phase 5.10):**
   - **ONVIF Edge Motion Selector & CPU AI Guardrails (`RecordingSettings.tsx`, `AddCameraDialog.tsx`, `AddNvrDialog.tsx`):** Exposes `"onvif"` (`ONVIF Camera / NVR Hardware Events`), `"mog2"`, and `"background_subtractor"` motion engines across Recording Settings and collapsed Advanced onboarding options (keeping Everything Off by default), and displays a warning banner in `RecordingSettings` if `>4` cameras run nonstop un-gated YOLO without NVIDIA CUDA (offering 1-click **Use Motion + AI Hybrid** with `scan_on_motion_only: true`).
   - **System Health Hardware & Decoder Chips (`Health.tsx`):** Displays compact **Video Decode** (`HW: D3D11VA` / `HW: CUDA` / `CPU Fallback`), **AI Runtime** (`CUDA GPU` / `Intel OpenVINO` / `CPU (Bounded)`), and **Active Frame Decoders** chips plus per-camera `Decode` (`HW:*` / `CPU Fallback` / `Recording Only` / `Idle`) and `Motion` (`ONVIF` / `MOG2 Fallback` / `MOG2`) badges.

---

## 6. Windows Testing & Verification Commands

```powershell
# Backend lint + Phase 5.9 / 5.10 core Windows suite (from <repo-root>)
Set-Location .\viseron
..\.venv\Scripts\ruff.exe check tns tests
..\.venv\Scripts\pytest.exe tests/components/ffmpeg/test_hwaccel_and_nokey.py tests/components/storage/test_check_tier.py tests/components/storage/test_check_tier_compacted.py tests/domains/camera/test_compactor_and_concat_audit.py tests/domains/camera/test_hourly_compactor.py tests/domains/camera/test_async_recorder_thumbnails.py tests/components/nvr/test_continuous_event_coalescing.py tests/components/onvif/test_onvif_motion.py tests/components/yolo/test_runtime_tiering.py tests/helpers/test_recording_7modes_e2e.py tests/components/webserver/api/v1/test_system.py tests/domains/camera/test_view_first_idle.py tests/components/webserver/api/v1/test_recording_api.py tests/helpers/test_recording_config.py tests/components/nvr/test_nvr.py -q
..\.venv\Scripts\pytest.exe tests/components/storage/test_lazy_engine.py tests/domains/camera/test_fragmenter.py tests/components/ffmpeg/test_camera.py tests/components/ffmpeg/test_stream_native.py tests/helpers/test_nvr_stagger.py tests/components/onvif/test_init.py tests/components/webserver/api/v1/test_camera.py tests/components/webserver/api/v1/test_cameras_add.py tests/components/webserver/api/v1/test_cameras_credentials.py tests/components/webserver/api/v1/test_nvr_api.py tests/test_reload.py tests/test_reload_nondisruptive.py tests/test_main_supervisor.py -q

# Full backend suite on Windows (stop any live TNS/PostgreSQL on 55432 first):
..\.venv\Scripts\pytest.exe tests --ignore=tests\components\storage\test_migrations.py --ignore=tests\components\hailo\test_hailo_process.py -q
```
> **Known Windows-deferred test exclusions:** `47 failed, 5 errors` on Windows come from upstream Linux-only `forkserver`/`SIGHUP`/Orin tests, Windows `NamedTemporaryFile` lock semantics, POSIX `/` path tests, and 7 isolated host items — all tracked in `.gsd/LINUX_VERIFICATION.md` for Ubuntu verification.

```powershell
# Frontend lint + typecheck + full Vitest suite + production build (from <repo-root>)
Set-Location .\viseron\frontend
npm run lint:eslint
npx tsc --noEmit
npm run test -- --run
npm run build
```

---

## 7. Windows Change History (Keep Updated After Every Change)

- **2026-12-22 (`Post-Phase 5 Item 97` — Automate change-history rotation (keep newest 12)):** Made the Item-96 archiving permanent and deterministic instead of a remembered manual trim. Added `scripts/rotate-changelog.mjs` + `npm run changelog:rotate`: it keeps only the newest **12** change-history Items in this §7 and `LINUX_GUIDE.md` §8, pushing older ones into `.gsd/CHANGELOG_ARCHIVE.md` (preserving guide→archive newest-first continuity, leaving the DEBUG/archive pointer lines pinned at the bottom). Idempotent — a no-op at ≤12 entries. New `CLAUDE.md` rule: add entries at the top, then run the script; never hand-trim. No runtime/code change. Cross-platform Node (matches `scripts/dev.mjs`).

- **2026-12-21 (`Post-Phase 5 Item 96` — Archive old change-history + prune stale `TODO.md`):** Docs maintenance to cut per-session token load (only `CLAUDE.md` auto-loads; `STATE.md` + both OS guides load at session start). Moved the older change-history tail of this §7 and `LINUX_GUIDE.md` §8 (everything below the recent ~12 Items, from the `Phase 5.15 — Planned` entry down) into new **`.gsd/CHANGELOG_ARCHIVE.md`** (full history preserved, read-only; new entries still append at the top here). This guide dropped 368→253 lines, Linux 527→420. Also deleted stale `.gsd/TODO.md` (its live items — Phase 5.11 RBAC, Linux gate, Phase 6 prep — are already in `STATE.md` "Next Steps"; it still referenced the removed 5.12 wrap). No runtime/code change. See `.gsd/DECISIONS.md` `[DECISION-017]`.

- **2026-12-21 (`Post-Phase 5 Item 95` — Collapse duplicated rule files into a single canonical `CLAUDE.md`):** Docs/rules reorg only, no runtime/code change (see `.gsd/DECISIONS.md` `[DECISION-017]`). The Commercial VMS / Zero-Hardcoding & Component-Isolation mandate was duplicated across 5 files; consolidated into **`CLAUDE.md`** (now self-contained: full mandate + pre-completion self-check + native cross-platform invariants) with `.gsd/ARCHITECTURE.md` as the architecture reference. **Deleted** `AGENTS.md`, `PROJECT_RULES.md`, `.agents/rules/viseron-native.md`, `.github/copilot-instructions.md`, `.cursor/rules/`. **Kept** the Gemini entry files (`GEMINI.md`, `.gemini/`) as thin pointers repointed to `CLAUDE.md`; the GSD toolkit (`GSD-STYLE.md`, `.agents/skills/`, `.agent/workflows/`, `.agents/agents/`) left intact with only dead rule-links repointed to `CLAUDE.md`. This guide's **Mandatory Sync Rule** header now cites `CLAUDE.md` instead of the deleted `.agents/rules/viseron-native.md`. Residual: GSD framework `install`/`update` templates still carry a `PROJECT_RULES.md` copy step (could re-create it on a future `/update`).

- **2026-12-21 (`Post-Phase 5 Item 94` — Startup-stall thread-dump watchdog):** Added diagnostic instrumentation to catch the intermittent **startup deadlock** (process alive, port 8888 listening but never responding; the worker sat idle-blocked mid-`setup_domains()` and never set `initialized_event`). `tns/__init__.py` now arms `_arm_startup_stall_watchdog(vis)` at the top of `setup_tns()`: a daemon thread waits on `initialized_event`, and if init has not completed after `TNS_STARTUP_STALL_DUMP_SEC` (default 90s) it logs **every live thread's stack** via `_dump_all_thread_stacks()` (`sys._current_frames()` + `traceback.format_stack`), re-dumping up to `TNS_STARTUP_STALL_MAX_DUMPS` (default 3) times at `TNS_STARTUP_STALL_REDUMP_SEC` (default 60s). It fires from its own thread, so it captures the stacks even while the MainThread is wedged — turning "idle-blocked, unknown" into an exact deadlock trace in `tns.log`. No-op on normal startup (init ~24s ≪ 90s here) and once shutdown begins; thresholds are env-tunable (no hardcoded values). Suspected locus from static review (to be confirmed by the next dump): `ffmpeg/camera.py` `pause_recording_writers` / `resume_recording_writers` both hold `_frame_reader_lock` while stopping/starting pipeline threads, and a purge-executor pause racing the startup resume could contend. Activates on next restart (not retrofitted into a running process). Verified: `py_compile` clean; `_dump_all_thread_stacks('selftest')` logged the MainThread stack without error.

- **2026-12-21 (`Post-Phase 5 Item 93` — Double-launch guard in `scripts/dev.mjs`):** `npm run dev` now probes `127.0.0.1:<TNS_PORT|8888>` (a short TCP connect via `node:net`) **before** spawning `python -m tns`, and refuses with a clear message + exit 1 if something already answers. Rationale: a second `npm run dev` started on top of a running instance makes the two fight over the internal `multiprocessing` manager socket, which crash-loops with `OSError [WinError 10048]` in `storage_subprocess` / `queue_manager` (watchdog logs "Thread … is dead, restarting" forever); the Tornado server still returns HTTP 200 so the page "loads" but storage/cameras are dead underneath — looks exactly like "won't open." The guard does **not** run on the in-process supervisor restart path (`_supervise()` in `tns/__main__.py` relaunches `python -m tns` directly, not via `dev.mjs`), so UI-triggered restarts (exit 100) are unaffected. Escape hatch: `npm run dev -- --force`. Verified: with an instance live on 8888, `node scripts/dev.mjs` exits 1 without spawning; the running instance stayed HTTP 200 / 16 cameras / 1 `dev.mjs`.

- **2026-12-21 (`Post-Phase 5 Item 92` — Scale live-grid layouts to 1024 tiles/page with high-density SD guard):** Extended the numeric surveillance-matrix layouts beyond the previous 64 (8×8) cap with doubling tiers **128 (16×8), 256 (16×16), 512 (32×16), 1024 (32×32)**, so operators can view far more cameras per page (total camera count was already unbounded via the matrix's existing pagination). All tiers are now driven from a **single source of truth**, the `NUMERIC_GRID_TIERS` table in `viseron/frontend/src/types/GridLayoutTypes.ts` (`{count, cols, rows, minHeight}`); the union type `NumericGridLayoutType`, `NUMERIC_GRID_LAYOUTS`, `NUMERIC_GRID_LAYOUT_TYPES`, `GRID_LAYOUT_NAMES`, `MATRIX_LAYOUT_SPECS` (`SurveillanceGridMatrix.tsx`) and the selector descriptions (`GridLayoutSelectorDialog.tsx`) are all **derived** from it — adding a future tier (2048…) means appending one row, no per-tier hardcoding anywhere (Rule 1). Grids above 64 tiles (`DENSE_SCROLL_SLOT_COUNT`) scroll vertically with a per-tile `minHeight` floor so tiles stay legible instead of collapsing. **Performance guard:** 128+ simultaneous HD decoders are physically impossible on any browser (this box already stalls at 16 — see §gotchas), so `streamUtils.ts` adds `HIGH_DENSITY_FORCE_SUB_TILES = 64` + `isHighDensityGrid()`, and `LivePlayer.tsx` now forces `activeTier = "sub"` (SD substream) above that ceiling **even when the operator explicitly selected HD** — a single fullscreen/digital-zoom tile is still exempt and shows HD. `Live.tsx` surfaces an info toast ("tiles shown in SD for performance") instead of the heavy-load warning at high density, and the AUTO/HD quality tooltips were de-staled. Frontend `dist/` rebuilt. Tests: `LiveGrid.test.tsx` slot-render coverage now derives from `NUMERIC_GRID_LAYOUTS` (auto-covers all 10 tiers incl. 1024); 31 grid+player tests pass.

- **2026-12-21 (`Post-Phase 5 Item 91` — Seamless live view: stop false reconnects on window switch + let long-GOP cameras show their first frame):** Two watchdog fixes in `liveplayer/video-rtc.js` (the `_startWatchdog` loop), both aimed at making live view behave like a commercial VMS wall. (1) **Window-switch reconnects** — the stall/feed watchdog previously only paused on `document.hidden` (tab switch). On an Alt-Tab / window switch the tab stays "visible" but the OS throttles the backgrounded window's video decode, freezing `currentTime`, so after `LIVE_STALL_RECOVERY_MS` (4s) every tile fired `_recoverStream("stalled")` → "Reconnecting" ("the cameras start coming" on every switch). The guard is now `pageActive = !document.hidden && document.hasFocus()`; while inactive the watchdog keeps the stream connected but skips recovery and refreshes `_lastVideoProgressTS`/`_lastMediaTS`, and on the first active tick after returning it snaps to the live edge via `_mseJumpToLive()`. (2) **Long-GOP cameras never appearing / endless buffering** — the no-frame branch tore a stream down at `LIVE_FEED_TIMEOUT_MS` (8s) when `readyState < 2`, but NVR substreams here have a 9–20s keyframe interval, so a fresh tile was recycled before its first keyframe arrived, looping on "Loading" forever. New const `LIVE_FIRST_FRAME_TIMEOUT_MS = 25000`: while packets are still flowing but no frame has decoded, wait the first-frame budget before recovering (the 8s feed-timeout still catches a genuinely dead feed — WS open, no packets). This is a recovery-timing change only; it does not auto-bump camera fps/GOP (that remains the future Camera Control Plane). `video-rtc.d.ts` exports the new const; `dist/` rebuilt; LivePlayer tests 15/15.

- **2026-12-21 (`Post-Phase 5 Item 90` — Fullscreen live view is always HD):** In `liveplayer/LivePlayer.tsx` the stream-tier selection now checks `isFullscreen || zoomUpgraded` **first** and forces `activeTier = "main"` (HD) before the quality-mode branches. Previously explicit **SD** (`streamQualityMode === "sub"`) kept a fullscreen/zoomed tile on the substream; now a single large view always gets full-resolution main, regardless of the AUTO/HD/SD toolbar selection (the grid itself is unchanged — SD grids still use substreams). Frontend `dist/` rebuilt. Diagnostic for the "one camera always looks HD" report: all 16 cameras are configured symmetrically in `config.yaml` (`ffmpeg.camera.<id>` main `/unicast/cN/s0/live` + substream `/unicast/cN/s1/live`) and go2rtc has a `<id>__sub` stream for every channel at runtime, so `live_substream_available` is true for all and SD uses the substream for all. A channel that still looks sharp in SD (e.g. `cp_vnr_3216_ch14` = `tns_1_014_TNS_1`) has its **NVR-side substream (`s1`) encoded at a higher resolution** than the other channels — equalize it in the NVR/camera encoder settings (or via TNS Tuning → Stream Encoder / ONVIF), not in TNS code.

- **2026-12-21 (`Post-Phase 5 Item 89` — Live grid tiles fill the rectangle):** Changed the live-view media elements from `object-fit: contain` (which letterboxed each tile, leaving empty bars) to `object-fit: cover` so every camera fills its grid rectangle while preserving the native aspect ratio (no distortion — matches CP Plus / Hikvision grids). Set on the actual media nodes (`this.video.style.objectFit = "cover"` in `viseron/frontend/src/components/player/liveplayer/video-rtc.js`; the `<img>` in `mjpegplayer/MjpegPlayer.tsx`), since a host style of `object-fit` does not reach the inner `<video>`; also updated the wrapper/host styles for consistency (`pages/Live.tsx` ×2, `components/player/grid/SurveillanceGridMatrix.tsx`, `components/player/grid/CustomGridLayout.tsx`). Applies in HD / SD / AUTO alike. Frontend `dist/` rebuilt. Note on the SD request: explicit **SD** already forces the go2rtc substream on every camera that *has* one (`streamQualityMode === "sub"` → `activeTier = "sub"` in `liveplayer/LivePlayer.tsx`); a camera still showing HD under SD has no dedicated substream configured (`live_substream_available === false`, i.e. no `<id>__sub` go2rtc stream) — that is a per-camera substream-config gap, not a frontend bug, and is not auto-transcoded on this CPU-only host.

- **2026-12-21 (`Post-Phase 5 Item 88` — One Clear Trespass Snapshot Per Real Crossing: phantom/duplicate suppression + highlight-crosser rendering + direction-correct moment):** Fixed the Trespassing → "Trespassed Events Only" grid showing near-duplicate snapshots, crowd shots where nobody is at the line, and IN/OUT looking identical. Four coordinated changes:
  1. **Detection — kill phantom crossings (`viseron/tns/domains/object_detector/tripwire.py`):** `TripwireTracker` now precomputes `_line_len` and applies a **perpendicular-margin gate** — a feet-side sign flip only counts when `|perp(prev_side)|` and `|perp(side)|` are both ≥ `CROSS_MARGIN` (0.02 normalized), so a seated person whose bbox jitters a few pixels across the line no longer registers a crossing. Added **spatial-temporal de-dup** via `_register_crossing(feet, now, direction)` + `_recent_crossings`: a crossing within `CROSS_DEDUP_RADIUS` (0.08) of a prior one inside `CROSS_DEDUP_WINDOW_SEC` (2.0 s) is suppressed regardless of `track_id`/direction, collapsing track-id-churn repeats and real+inferred doubles into one event. Both the continuous and `_infer_missed_crossings` branches route through the gate + de-dup, so `tripwire_events` and the **People counter total** become accurate too (expected to drop from the inflated value).
  2. **Direction-correct exact-moment frame:** `_pick_exact_crossing(..., direction)` now prefers the buffered/current scan where the crosser is on the crossing's **destination side** (`in` → negative side, `out` → positive side) and nearest the line, so an IN snapshot visibly shows the person stepped onto the IN side (and OUT onto the OUT side) instead of the ambiguous on-the-line frame. It also returns the crosser's bbox from the chosen frame. `PendingCrossingCapture` gained `line` + `crosser_bbox`.
  3. **Highlight rendering (`viseron/tns/helpers/__init__.py` + `domains/camera/recorder.py`):** new `draw_tripwire_line`, `draw_faded_objects`, `draw_crossing_highlight` helpers. `_maybe_write_analytics_snapshots` accepts `tripwire_line` + `crosser_bbox`; when present it draws the tripwire line, fades the other people, and highlights only the crosser with a bold IN/OUT box — removing the IN/OUT visual mix. Absent them it falls back to the previous all-boxes render (no regression for non-tripwire snapshots). Filename `_in`/`_out` suffix + strict frontend direction filter unchanged.
  4. **NVR plumbing (`viseron/tns/components/nvr/nvr.py`):** mirrors the existing `_analytics_trigger_direction` pattern — stages `_analytics_trigger_line` / `_analytics_trigger_crosser_bbox` onto the camera before `start_recorder` (consumed+cleared by `recorder.start()` via `_consume_tripwire_snapshot_overlay`), and threads `tripwire_line`/`crosser_bbox` through `_call_analytics_promoter` → `promote_active_recording_analytics` → `_refresh_active_recording_visuals` (with `TypeError` back-compat fallbacks). No frontend `src` change; no `dist/` rebuild. Updated/added tripwire tests (`test_exact_crossing_frame_picked_on_destination_side`, `test_consecutive_crossings_queue_distinct_shared_frames`, new `test_jitter_within_margin_emits_no_crossing`, `test_dedup_collapses_rapid_recrossings_at_same_spot`) — 19 tripwire unit tests pass. No hardcoded IDs/IPs/paths — pure geometry thresholds, per-camera, opt-in (no tripwire → unchanged behavior).

- **2026-12-21 (`Post-Phase 5 Item 87` — Snappy Reset-Counter, Strict IN/OUT Filter, Revert Latent FPS Bump):** Three follow-up fixes after live testing of Item 86:
  1. **Non-blocking "Reset people counter":** `reset_people_counter_api` (`viseron/tns/components/webserver/api/v1/recordings.py`) now zeroes the in-memory `in_count` / `out_count` **synchronously** on the handler thread, submits the `tripwire_events` DB purge to the dedicated `_PURGE_EXECUTOR` as fire-and-forget, and immediately responds `{ in_count: 0, out_count: 0, total: 0, deleted_events: 0 }`. The UI chip updates instantly even when YOLO contention has starved the default Tornado executor. Background purge failures are logged but never block the handler. Updated `test_reset_people_counter_api_resets_only_target_camera_and_resumes` to wait on `_PURGE_EXECUTOR` and assert `deleted_events: 0` (count unknown at response time) — all 46 affected tests pass.
  2. **Strict IN / OUT trespass filter (no `_both.jpg` bleed-through):** `matchesDirectionFilter` (`viseron/frontend/src/stores/RecordingTypeFilterStore.ts`) no longer returns `true` for `direction === "both"` when the user selected a specific direction. Legacy snapshots saved as `*_both.jpg` (pre-Item 86 — frames where two people crossed in opposite directions simultaneously) were visually showing OUT people in the IN filter and vice-versa; they now only appear under BOTH. New snapshots are always emitted per-crossing with a pure `_in.jpg` / `_out.jpg` direction (Item 86), so the strict filter matches expectations going forward. Frontend `dist/` rebuilt.
  3. **Revert automatic YOLO FPS bump on tripwire enable:** On this user's CPU-only install, YOLO infer was already taking 11–25 s per frame at `fps: 1.0` under 16-channel load; the Item 86 auto-bump from 1→5 fps on tripwire enable would have pushed the backend into a death spiral (frame-queue pile-up, `go2rtc` HTTP timeouts, 200 s object-detector stalls). Removed `MIN_YOLO_FPS_FOR_TRIPWIRE` and the bump logic in `viseron/tns/helpers/recording_config.py`; `yolo.cameras.<id>.fps` is now always the user's explicitly saved value. Item 86's ring-buffer exact-moment capture, tracker loosening (`PEOPLE_COUNTER_TRACK_MAX_MISSED=15`, `PEOPLE_COUNTER_FEET_MATCH_DISTANCE=0.85`), and `_infer_missed_crossings()` recovery remain in place and already catch sparse-FPS crossings on CPU hosts without the dangerous FPS bump.
  4. **Non-blocking "Delete All" recordings:** `delete_all_recordings` (`viseron/tns/components/webserver/api/v1/recordings.py`) is now **fire-and-forget**. The HTTP handler builds the purge coroutine, schedules it as `asyncio.create_task(...)` on the event loop tracked in a module-level `_PENDING_BACKGROUND_PURGES: set[asyncio.Task]`, and responds immediately with `{ accepted: true, camera_identifiers, include_continuous }`. The actual pause→delete→resume cycle (serial 16-camera pause, GBs of file deletion, staggered 0.2 s/camera resume — inherent 25–60 s on a loaded install) now runs in the background while the UI stays responsive. Exposed `wait_pending_background_purges()` so tests can drain the task set on `self.io_loop.run_sync(...)`. Frontend `useDeleteAllRecordings` (`viseron/frontend/src/lib/api/recordings.ts`) updated: toast now reads "Delete All started — the list will update as recordings are purged" and re-invalidates recording caches at 2 s / 8 s / 20 s / 45 s so the list reflects the background progress. Updated three tests: added missing `deleted_tripwire_events: 0` to the two direct-function assertions in `test_delete_all_recordings_and_recorder_base_include_continuous` (pre-existing drift from Item 86's recorder return shape); `test_delete_all_and_include_continuous_flag` and `test_delete_all_respects_assigned_cameras_for_write_user` now assert `{ accepted: true, camera_identifiers: [...] }` and call `wait_pending_background_purges` before on-disk / DB checks (57 purge + tripwire tests pass).

- **2026-12-21 (`Post-Phase 5 Item 86` — Clean Snapshots + Reliable People-Counter + Exact-Moment Tripwire Capture):** Three coordinated fixes to analytics snapshots and tripwire counting:
  1. **Clean saved snapshots (no `Filter: confidence` overlay):** Added `show_filter: bool = True` parameter to `draw_object`, `draw_objects`, `put_object_label_relative`, and `_get_object_text` (`viseron/tns/helpers/__init__.py`). All user-visible snapshot writers now pass `show_filter=False`: analytics snapshot JPEGs in `_maybe_write_analytics_snapshots._write()` (`domains/camera/recorder.py`), thumbnail / `latest_thumbnail.jpg` frames in `_prepare_thumbnail_frame()` (`domains/camera/recorder.py`), and `?hd=1` user snapshots in `build_annotated_snapshot_frame()` (`domains/camera/__init__.py`). Live MJPEG debug streams are unchanged and still show the tuning overlay.
  2. **People counter independent of motion + gaps:** `TripwireTracker` (`viseron/tns/domains/object_detector/tripwire.py`) now auto-applies `apply_people_counter_mode()` on construction when `people_counter_enabled=True`, raising `max_missed` 5→15 and `feet_match_distance` 0.65→0.85 so sparse YOLO FPS still associates tracks across the line. Added `_infer_missed_crossings()`: ghost tracks on side A paired with brand-new tracks on side B within 1.75s (feet distance ≤0.9) recover crossings YOLO completely missed while the person was on the line. `recording_config.py` now bumps per-camera YOLO `fps` to ≥`MIN_YOLO_FPS_FOR_TRIPWIRE` (5.0) whenever any tripwire analytic (`trespass` / `people_counter`) is enabled on that camera, so brisk walkers are caught on both sides. `scan_on_motion_only=False` is already forced when tripwire is active (Item 82).
  3. **Exact-moment IN / OUT snapshots per crossing:** `TripwireTracker` keeps a bounded `_frame_buffer: deque[_FrameBufferEntry]` of the last `DEFAULT_FRAME_BUFFER_SIZE=16` YOLO scans (SharedFrame reference + per-track `(bbox, feet_cx, feet_cy, signed_side)`). On each crossing, `_pick_exact_crossing()` selects whichever buffered frame has the smallest `|signed_side|` for that track (feet nearest the tripwire line) and uses it as the `PendingCrossingCapture.shared_frame`, so the saved JPEG shows the person *on* the line. The tracker now emits one `PendingCrossingCapture` **per crossing** (not per frame), guaranteeing simultaneous opposite crossings each get their own `_in.jpg` / `_out.jpg` exact-moment snapshot instead of being merged as `_both.jpg`. Tests `test_consecutive_crossings_queue_distinct_shared_frames` and `test_reverse_line_flips_direction_and_captures_both_directions` updated to the per-crossing semantics; added `test_exact_crossing_frame_picked_from_buffer`, `test_inferred_crossing_recovers_when_yolo_misses_on_line`, and `test_people_counter_mode_loosens_tracker_defaults` (17 tripwire tests pass, 49 related analytics/recording-config tests pass).
  4. **Isolation & portability:** All changes are per-camera inside the detector instance; no new global state, no hardcoded identifiers, no cross-component contracts touched. Fresh installs keep the current Everything-Off defaults (no tripwire → no ring buffer, no FPS bump, no behavioral change for cameras without tripwire).

> For the full cross-OS Symptom → Root Cause → Fix diagnostic index of every Windows & Linux issue resolved through Item 44, see **`.gsd/DEBUG.md`** and **`.gsd/LINUX_GUIDE.md` Section 7**.

- *Earlier change-history entries have been moved to [`.gsd/CHANGELOG_ARCHIVE.md`](CHANGELOG_ARCHIVE.md) to keep this session-loaded guide lean. Append new entries at the top; the archive holds the full older history.*
