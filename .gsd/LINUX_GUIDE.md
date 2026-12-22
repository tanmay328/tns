---
platform: linux
supported_targets:
  - Ubuntu 22.04 LTS (Jammy)
  - Ubuntu 24.04 LTS (Noble)
  - Debian-based x86_64 & aarch64 workstations/servers
updated: 2026-12-14T20:10:00+05:30
synced_through: Phase 5.10
---

# TNS Surveillance — Linux Native Guide (GSD Reference)

> **Purpose:** Authoritative, living GSD reference for running, developing, testing, troubleshooting, and packaging **TNS Surveillance** natively on Linux (zero Docker, zero Nginx, zero s6-overlay).
>
> **Mandatory Sync Rule (`CLAUDE.md`):**
> - Read this guide (and `.gsd/LINUX_VERIFICATION.md`) when the task needs Linux setup/bootstrap, packaging, dependencies, OS-specific behavior, ports/paths, or debugging — not for every edit (the per-session essentials live in `CLAUDE.md`; always read `.gsd/STATE.md`).
> - Every future code, component, dependency, API, UI, or runtime change MUST update this file in the same commit as `.gsd/WINDOWS_GUIDE.md` (and `.gsd/DEBUG.md` for bug fixes).

---

## 1. Quick Bootstrap on a Fresh Linux Workstation

### 1.1 System Packages (Ubuntu / Debian)
Run as a **normal non-root Linux user** (PostgreSQL `initdb`/`pg_ctl` refuses to run as `root`):

```bash
sudo apt update
sudo apt install -y \
  git curl \
  python3.12 python3.12-venv python3.12-dev \
  build-essential cmake pkg-config libpq-dev libgl1 libglib2.0-0 \
  ffmpeg gpac \
  postgresql-16 \
  xdg-utils zenity
```
- **Ubuntu desktop/file utilities:** `xdg-utils` (`xdg-open`) powers **Open recordings folder in File Explorer** on camera cards; `zenity` (or `kdialog` / `python3-tk`) powers the native **Browse on Server / Desktop** folder picker dialog in **Settings → Recording & Storage**.
- **Python version:** Use **Python 3.11 or 3.12** (ML wheels like `torch`, `dlib`, `fast-alpr` target 3.10–3.12).
- **Node.js 20 LTS or 22 LTS** (required because `viseron/frontend/dist/` is gitignored and must be built on Linux):
  ```bash
  curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash -
  sudo apt install -y nodejs
  ```

### 1.2 Optional OS Packages (GStreamer & GPU Acceleration)
- **GStreamer (`gstreamer` component):**
  ```bash
  sudo apt install -y \
    gstreamer1.0-tools gstreamer1.0-plugins-base gstreamer1.0-plugins-good \
    gstreamer1.0-plugins-bad gstreamer1.0-plugins-ugly gstreamer1.0-libav \
    libgirepository1.0-dev libcairo2-dev gir1.2-gstreamer-1.0
  ```
- **Intel / AMD GPU (VA-API):**
  ```bash
  sudo apt install -y intel-media-va-driver-non-free vainfo   # or mesa-va-drivers for AMD
  sudo usermod -aG video,render "$USER"
  # Log out and back in so group membership takes effect
  ```
- **NVIDIA GPU (NVDEC / CUDA):** Install the NVIDIA driver + CUDA runtime (`nvidia-smi` and `ffmpeg -hwaccels` should list `cuda`). For GPU-accelerated `yolo`, install CUDA-enabled `torch`/`torchvision` matching your CUDA version.

### 1.3 Install Native Linux `go2rtc` Binary (Required for Live View)
`viseron/server/bin/go2rtc.exe` is Windows-only and gitignored. Install the Linux binary into an auto-discovered path (`~/.config/tns/bin/go2rtc`, `<app>/bin/go2rtc`, `native/bin/go2rtc`, `/usr/local/bin/go2rtc`, or set `TNS_GO2RTC_BIN`):

```bash
mkdir -p ~/.config/tns/bin
# Use go2rtc_linux_arm64 on aarch64 hosts
curl -L https://github.com/AlexxIT/go2rtc/releases/latest/download/go2rtc_linux_amd64 \
  -o ~/.config/tns/bin/go2rtc
chmod +x ~/.config/tns/bin/go2rtc
```

### 1.3b Bare-metal paths (no Docker) — important

Native Linux must use XDG dirs (`~/.config/tns`, `~/.local/share/tns`), **not** Docker mounts.

`/config` and `/segments` are used **only** when `is_container()` is true (host folders with those names no longer force Docker layout).

**Fresh Linux after `git pull origin win`:** do not copy Windows `config.yaml`. Re-add cameras in the UI and choose a Linux recording directory.

```bash
bash scripts/setup-linux.sh
npm run dev
```

Analytics (trespass / people counter / LPR) default **off** (Live View Only). Enable under **Settings → Recording & Storage → Analytics** (prefer **Per-Camera Overrides** for tripwire draw on clean HD `?hd=1` stills). On CPU/iGPU hosts, limit to a few cameras. Event clips:

- `<storage>/event_clips/trespass/<camera>/`
- `<storage>/event_clips/people_counter/<camera>/`
- `<storage>/event_clips/license_plate/<camera>/`

Recordings UI: **Trespassing** / **People Counter** / **License Plate** filters + **Clips | Snapshots**. Compute prefs live under **Settings → Recording & Storage → Compute & Accelerators** (recording store — not top-level YAML `compute:`). Run a single TNS instance (`EADDRINUSE` / safe mode if duplicated). Catch-up: `.gsd/phases/5.12/HANDOFF.md`.

### 1.4 Python Virtualenv & All Component Dependencies
From the unified repo root (`tns/`):

```bash
# Preferred one-shot bootstrap:
bash scripts/setup-linux.sh

# Or manually:
python3.12 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip wheel

# Core + AI/protocol dependencies
pip install -r viseron/requirements.txt

# Native extras (OpenCV, ONVIF zeep, CompreFace SDK):
pip install -r viseron/requirements_native.txt

# Optional test dependencies (enables test_migrations.py and full pytest suite):
pip install -r viseron/requirements_test.txt pytest-alembic
```

### 1.5 Build the React Frontend (`viseron/frontend/dist/`)
Tornado serves `viseron/frontend/dist/` directly on port `8888`. **`viseron/frontend/dist/` is gitignored**, so you **MUST rebuild it after every `git pull`** that updates frontend files (e.g., pulling Dec 9–10 Windows changes onto a Linux host last updated on Dec 8):

```bash
cd viseron/frontend
npm ci
npm run build
cd ../..
```

### 1.6 Syncing an Existing Linux Machine After Pulling (`2026-12-08` → Latest)
When pulling changes made after `77a9354` (`2026-12-08`) onto an existing Linux machine:
1. **Pull latest branch & sync Python dependencies:**
   ```bash
   git pull origin linux   # (or merge/pull win after pushing win -> origin)
   source .venv/bin/activate
   pip install -r viseron/requirements.txt
   pip install opencv-python opencv-contrib-python zeep compreface-sdk
   ```
   *(Verify `onvif-python==0.4.7`, `zeep`, and `psutil==7.2.2` are present in `.venv` for Phase 5.7–5.9 ONVIF discovery, OSD sync, and orphan cleanup.)*
2. **Rebuild `viseron/frontend/dist/`:** Run `cd viseron/frontend && npm ci && npm run build && cd ../..` (required for Option C View-First UI, ONVIF exclusive mode, unified compact cards, and WebSocket `domain/unregistered/*` state sync).
3. **Check existing `~/.config/tns/config.yaml`:**
   - Remove any unresolved `!secret ...` tags if you do not maintain a `secrets.yaml` (Component saves now reject unresolved `!secret` tags with HTTP `400`).
   - Existing cameras keep running in their saved recording/motion/AI mode; to switch existing NVR/IP cameras onto instant `<1s` **Option C View-First Smart Idle**, set **Settings → Recording & Storage → Off (Live View Only)** (`background_subtractor` / motion / continuous unload live without a restart).

### 1.7 Launch TNS Surveillance
Recommended from repository root (auto-detects `.venv/bin/python` via `scripts/dev.mjs`, prints `Local` & `Network` URLs, and forwards `SIGINT`/`SIGTERM` cleanly on Linux):
```bash
npm run dev
```
Or launch directly from `viseron/`:
```bash
cd viseron
../.venv/bin/python -m tns
```
Open `http://localhost:8888` (or `http://<linux-ip>:8888`) and hard-refresh the browser (`Ctrl+Shift+R`) after rebuilding `frontend/dist/`.

---

## 2. Linux Paths, Environment Variables & Ports

### 2.1 Default Paths (`viseron/tns/helpers/platform.py`)
| Purpose | Linux Default | Env Var Override |
|---|---|---|
| Config, logs (`tns.log`, `go2rtc.log`, `postgres.log`), `.tns/` store, PGDATA | `~/.config/tns/` (`$XDG_CONFIG_HOME/tns`) | `TNS_CONFIG_DIR` |
| Recordings, segments, snapshots, thumbnails | `~/.local/share/tns/` (`$XDG_DATA_HOME/tns`) | `TNS_DATA_DIR` (or `storage:` tiers in `config.yaml`) |
| Temp HLS segments (`init.mp4`, `.m4s`, `index.m3u8`) | `/tmp/tns/` | `TNS_TEMP_DIR` |
| Managed PostgreSQL data cluster | `<CONFIG_DIR>/postgresql` | `TNS_PGDATA_DIR` |
| Managed PostgreSQL binaries | Auto-discovered under `/usr/lib/postgresql/<ver>/bin` (prefers PG 16) | `TNS_PG_BIN` |
| `go2rtc` executable | `<venv>/bin`, `tns/bin`, `native/bin`, `<CONFIG_DIR>/bin`, `PATH` | `TNS_GO2RTC_BIN` |
| `ffmpeg` / `ffprobe` / `MP4Box` | Auto-discovered in `bin/` dirs or `PATH` | `TNS_FFMPEG_PATH`, `TNS_FFPROBE_PATH` |
| FFmpeg hardware decode backend | Auto-probed once (`cuda` → `vaapi` `/dev/dri/renderD128` → `cpu`), global CPU fallback | `TNS_HWACCEL_BACKEND` (`auto`, `cuda`, `vaapi`, `cpu`) |
| Offline YOLO model directory | `<CONFIG_DIR>/models/yolo`, `<repo/app>/models/yolo`, ultralytics cache | `TNS_MODELS_DIR` (checked first for `yolov8n.pt`) |
| External PostgreSQL DB (bypasses managed PG) | *(unset — uses managed PG on `55432`)* | `POSTGRES_DATABASE_URL` |
| Managed PostgreSQL port | `55432` (avoids host PG `5432` collision) | `TNS_PG_PORT` |
| Upstream `go2rtc` WS proxy URL | `ws://127.0.0.1:1984/api/ws` | `TNS_GO2RTC_WS_URL` |
| Disable built-in self-restart supervisor | *(unset — supervisor enabled)* | `TNS_NO_SUPERVISOR=1` (use with `systemd`) |

> **Linux Path Gotchas:**
> 1. **Bare-metal paths:** `/config` and `/segments` apply only inside containers (`is_container()`). Native installs use XDG dirs (override with `TNS_CONFIG_DIR` / `TNS_DATA_DIR` if needed).
> 2. **Never copy Windows `C:\...` storage paths** into Linux `config.yaml`. Use POSIX paths (e.g. `/mnt/surveillance/tns/` or `~/.local/share/tns/`).
> 3. **Custom storage mounts:** Ensure the Linux user running TNS (e.g., your user or future `tns` service user) has `rwx` ownership/permissions on any external drive/mount selected in **Settings → Recording & Storage** (`filesystem_browser.py` probes writability before saving).

### 2.2 Ports & Firewall (`ufw`)
| Port | Bind / Scope | Service |
|---|---|---|
| `8888/tcp` | `0.0.0.0` (LAN) | Native Tornado Web UI, REST API (`/api/v1/*`), WebSocket API, and `/live` proxy |
| `1984/tcp` | `127.0.0.1` | Native `go2rtc` HTTP/WS API (proxied via Tornado `/live`) |
| `8555/tcp` + `8555/udp` | Optional LAN | `go2rtc` direct WebRTC ICE candidates (if needed across LAN subnets) |
| `55432/tcp` | `127.0.0.1` | TNS managed PostgreSQL 16 (`tns` DB, dedicated port avoids host `5432`) |
| `3702/udp` | LAN multicast (`239.255.255.250`) | ONVIF WS-Discovery (`POST /api/v1/onvif/discover`) LAN camera/NVR scan |

```bash
sudo ufw allow 8888/tcp
# Optional for direct LAN WebRTC:
sudo ufw allow 8555/tcp
sudo ufw allow 8555/udp
# Ensure LAN subnet allows ONVIF WS-Discovery UDP 3702 multicast/replies (host networking, no NAT isolation)
```

---

## 3. Linux Native Runtime & Process Architecture

- **Multiprocessing (`viseron/tns/helpers/child_process_context.py`):** Uses `"forkserver"` on Linux (POSIX) for fast worker spawning while keeping payloads picklable.
- **Process termination (`viseron/tns/watchdog/process_watchdog.py`):** Uses POSIX process groups (`os.setsid`, `os.getpgid`, `os.killpg`) cleanly on Linux.
- **Signals & Hot Reload (`viseron/tns/__main__.py`, `viseron/tns/__init__.py`):**
  - `SIGTERM` / `SIGINT` trigger graceful staged shutdown: `TNS_SIGNAL_SHUTDOWN` (stop `NVR` loop -> finalize active recordings first -> stop camera FFmpeg/fragmenter -> stop detectors & webserver), `TNS_SIGNAL_LAST_WRITE` (stop `go2rtc`, drain/stop thumbnail & fragmenter pools, timelapse executors, `EventWriter`, `move_on_shutdown`), `TNS_SIGNAL_STOPPING` (stop ONVIF, observers, `Storage`, `PostgresManager`), then `DataStream.stop()`/`join()`.
  - `SIGHUP` triggers background `reload_config()` on Linux.
  - UI **Restart** sets `RESTART_EXIT_CODE = 100` and calls `signal.raise_signal(signal.SIGINT)`. By default `python -m tns` runs a lightweight parent supervisor that relaunches on exit code `100` (and exits normally on Ctrl+C or crashes). Under `systemd` (Phase 6), either run `python -m tns` directly or set `TNS_NO_SUPERVISOR=1` with `Restart=on-failure` / `RestartForceExitStatus=100`.
- **Non-Disruptive Hot-Add (`config.py`, `reload.py`, `go2rtc/__init__.py`):**
  - `nvr:` config diffs at per-camera identifier level (adding cameras/NVR channels does not unload existing cameras).
  - `go2rtc.streams` changes hot-sync via `PUT`/`DELETE http://127.0.0.1:1984/api/streams` + `go2rtc.yaml` rewrite without restarting `go2rtc`.
  - `go2rtc` streams are auto-derived from `ffmpeg.camera` inside `load_config()` (`tns/helpers/go2rtc_streams.py`), preventing stale credentials.
  - Stale `go2rtc` processes holding TNS's config file are terminated automatically on startup.
- **FFmpeg & Fragmenter (`ffmpeg/stream.py`, `storage/fragmenter_process.py`, `storage/tier_handler.py`):**
  - No deprecated `-vsync` flag (compatible with Ubuntu 22.04 FFmpeg 4.4, Ubuntu 24.04 FFmpeg 6.1, and FFmpeg 7–9+).
  - Relative `-hls_fmp4_init_filename init.mp4` on Linux/POSIX (FFmpeg prepends `dirname(index.m3u8)` on POSIX; full `<temp_segments_folder>/init.mp4` is kept on Windows).
  - `FFprobe.stream_information()` requests both `avg_frame_rate` and `r_frame_rate`, falling back to `r_frame_rate` when NVR channels report `avg_frame_rate="0/1"` (`stream.py`).
  - `index.m3u8` fast path in `fragmenter_process.py` avoids slow `psutil.Process.open_files()` scans, and `TierHandler._is_temp_staging_file()` ignores transient `*.tmp` / `*.tmp.<pid>.<tid>` files (`latest_snapshot.jpg.tmp.*`) with `FileNotFoundError` protection in `_on_created()`.
- **Pre-Logging Zombie Cleanup, Safe Log Rollover & Launcher (`tns/__main__.py`, `helpers/__init__.py`, `helpers/logs.py`, `helpers/platform.py`, `scripts/dev.mjs`):**
  - `kill_zombie_processes()` runs before `enable_logging()`; `SafeRotatingFileHandler` catches `PermissionError` during rollover without crashing startup.
  - `attach_windows_job_object()` is a safe no-op returning `False` on Linux.
  - `npm run dev` (`scripts/dev.mjs`) spawns `.venv/bin/python -m tns` inside `viseron/` and forwards `SIGINT`/`SIGTERM` cleanly to the Python child on POSIX.
- **Reliable Reload, Unload & Non-PTZ ONVIF (`reload.py`, `tns/components/__init__.py`, `onvif/ptz.py`, `ViseronContext.tsx`):**
  - `_reload_config()` and `retry_camera_domains()` publish `vis.set_config(new_config)` before `_apply_setup_plan()` and strip removed components from cascaded `plan.domain_components`, preventing stale config reads (`view_first_idle`) and `Got None` `Setup Errors` when removing cameras/recording engines.
  - `unload_component()` emits `EVENT_COMPONENT_SETUP_STATUS` (`status="unloaded"`), paired with `domain/unregistered/*` + monotonic `statusSeqRef` in `ViseronContext.tsx`, so removing all cameras clears `"Waiting for cameras to register"` immediately.
  - Fixed/non-PTZ ONVIF channels raise `PTZNotSupportedError` cleanly at `DEBUG` rather than logging attribute errors on `PTZConfiguration=None`.
- **Multi-Channel NVR Scalability, Option C View-First Smart Idle & Everything Off by Default (Phase 5.9):**
  - **Lazy DB Pools (`storage/const.py`, `check_tier.py`, `jobs.py`):** Importing `storage.const` allocates zero pools eagerly; main runtime calls `get_engine()` (`pool_size=10, max_overflow=90`), background/cleanup workers call `get_worker_engine()` (`pool_size=2, max_overflow=5`), and `dispose_engines()` cleans up on shutdown.
  - **In-Process Workers & Throttling (`fragmenter.py`, `frame_reader.py`, `rtsp_throttle.py`, `onvif/__init__.py`):** `FragmenterThreadPoolWorker` runs in a shared `ThreadPoolExecutor` with single-flight coalescing and lazy `_log_pipe_ffmpeg` (0 `LogPipe` threads when idle); `run_frame_reader_thread` uses `RestartableThread` + `queue.Queue(maxsize=2)` (`AbstractMotionDetectorScanner` untouched); `acquire_host_slot()` caps concurrent RTSP `ffprobe` probes to 3 per host (with `<=3.0s` cap for `>8` channel `probe_nvr_channels()` probes); `ONVIF` shares `ONVIFClient` + cached WSDL proxies per `(host, port, username, sha256(password))` and cleanly stops/unregisters `tns.onvif` in `unload()`.
  - **View-First Smart Idle & Zero-Burst Cache (`domains/camera/__init__.py`, `ffmpeg/stream.py`, `nvr.py`, `api/v1/camera.py`, `recording_config.py`):** Fresh cameras/NVR channels and `_default_global_profile()` default everything off (`"mode": "off"`, `"engine": "none"`, explicit `continuous_recording: False`), booting in `view_first_idle=True, is_on=True, connected=True, live_stream_available=True` via `Stream(..., lazy_probe=True)` with zero eager `ffprobe`/FFmpeg/fragmenter overhead (`<1s` 17-channel boot). `go2rtc` plays `/live` pull-on-demand directly, manual recording wakes lazily via `ensure_probed()` under `acquire_host_slot(3)` and sleeps back to idle on stop, active Recording/Motion/AI/Timelapse cameras start immediately across restarts, `GET /api/v1/camera/<id>/snapshot` serves cached `latest_snapshot.jpg` (`404` cold) with zero FFmpeg polling, and `POST /api/v1/camera/<id>/snapshot/cache` persists `<=2 MiB` browser JPEG frames atomically.
- **KVMS-Grade Multi-Channel Performance, ONVIF Edge Motion & End-to-End Recording Audit (Phase 5.10):**
  - **Global Hardware Decode Probe & All-Camera CPU Circuit Breaker (`ffmpeg/hwaccel_probe.py`, `ffmpeg/frame_reader.py`):** Probes once at startup (`cuda` → `vaapi` if `/dev/dri/renderD128` exists and is R/W accessible → `cpu`, or honors `TNS_HWACCEL_BACKEND` / per-camera `hwaccel_args`). If any single camera hits 2 startup hwaccel failures before 3 steady frames, `trigger_global_hwaccel_fallback()` immediately swaps *all* active auto-hwaccel cameras to software CPU decode (`cpu_fallback`).
  - **`-skip_frame nokey`, Long-GOP Guard & `scale=640:-2` Cap (`ffmpeg/stream.py`, `ffmpeg/frame_reader.py`):** Eligible substream detection pipes (`output_fps <= 1.5`, H.264/HEVC, no attached segments, `skip_non_keyframes: "auto"`) inject `-skip_frame nokey` before `-i` and dynamically drop it if keyframe gaps exceed `2.8s`; high-res (`>1280px`) analysis pipes cap to `scale=640:-2` unless `dlib`/`fastalpr` high-res post-processors are configured; `Stream.build_segment_command()` stays `-c:v copy` with zero `-hwaccel`, `-skip_frame nokey`, or `scale=640:-2`.
  - **Shared Per-Host ONVIF Edge Motion (`PullMessages`) & Demand-Gated `frame_reader` (`onvif/events.py`, `onvif/motion_detector.py`, `nvr/nvr.py`, `ffmpeg/camera.py`, `recording_config.py`):** One `HostPullPointSubscriber` per `(host, port, username, password_digest)` routes NVR channel motion events across channels, auto-falls back to local `cv2.createBackgroundSubtractorMOG2` (`mog2_fallback`, `fallback_to_mog2=True`) on PullPoint/SOAP rejection, wakes `NVR._run()` in `<100ms` via `_WakeableFrameQueue` even with an empty `_frame_queue`, and demand-gates `frame_reader` via `acquire_frame_reader()` / `release_frame_reader(cooldown_sec=15)` (`0` idle decoders when `onvif` + `yolo(scan_on_motion_only=True)`). Motion presets default ONVIF cameras to `"onvif"` and manual RTSP cameras to `"mog2"`; `motion_ai_hybrid` sets `scan_on_motion_only: true`.
  - **Async Off-Transaction Thumbnails & Continuous Event Coalescing (`domains/camera/recorder.py`, `nvr/nvr.py`, `nvr/sensor.py`, `entity/image.py`):** Runs `<=640px` quality-`82` atomic `.tmp` + `os.replace` thumbnail generation in a 2-worker `ThreadPoolExecutor` outside DB sessions (`shared_frame=None` cached/go2rtc fallback); coalesces continuous-mode events (`20s` idle floor, `15s` reopen window), logs countdowns at `DEBUG`, and throttles `OperationStateSensor`/`ThumbnailImage` WS updates (`<= 1 / 2s`).
  - **Compacted Hourly Retention, Concat Fallback & Sub-Range Downloads (`storage/check_tier.py`, `domains/camera/fragmenter.py`, `domains/camera/hourly_compactor.py`, `api/v1/recordings.py`):** `check_tier.py` preserves interval overlap `[orig_ctime, orig_ctime + duration]` and `protected_file_ids` on compacted hourly `.mp4`s; `Fragmenter.concatenate_fragments()` sub-clips hourly `.mp4`s and falls back from `-f hls` to `-f concat -safe 0`; `prepare_continuous_download()` trims sub-hour ranges across all 4 formats (`copy`, `mp4`, `h265`, `h265_plus`) with full-hour fast path and deduplicated `/download` route.
  - **3-Tier Offline YOLO Runtime & Health Telemetry (`yolo/object_detector.py`, `api/v1/system.py`):** `resolve_yolo_model_path()` resolves offline `TNS_MODELS_DIR` / `<CONFIG_DIR>/models/yolo/yolov8n.pt` before downloading, `resolve_yolo_runtime_tier()` selects `cuda:0` → `OpenVINO` → bounded `CPU`, and `/api/v1/system/health` exposes `hardware` (`hwaccel_backend`, `global_hwaccel_fallback`, `ai_accelerator`, `active_frame_readers`) and per-camera `decode_mode` / `motion_backend`.

---

## 4. All 25 Components Matrix on Linux (`viseron/tns/components/registry.py`)

| Category | Component | Linux Requirements & Notes |
|---|---|---|
| **Core / System** | `data_stream`, `nvr`, `webserver`, `logger`, `storage` | Built-in. `storage` requires `postgresql-16` (or `POSTGRES_DATABASE_URL`). Tornado serves UI + `/live` on `:8888`. |
| **Camera** | `ffmpeg` | Requires `ffmpeg` & `ffprobe` (`apt install ffmpeg`). Supports `cuda`/NVDEC, `vaapi` (Intel/AMD), `v4l2m2m` (RPi). |
| **Camera** | `gstreamer` | Requires `PyGObject` (`gi`) + `gstreamer1.0-*` apt packages + `ffprobe`. Full Linux parity. |
| **Protocol / Live** | `go2rtc` | Requires Linux `go2rtc` binary (`~/.config/tns/bin/go2rtc` or `PATH`). Auto-managed subprocess on `:1984`. |
| **Protocol** | `onvif` | Requires `onvif-python` + `zeep` in venv. |
| **Protocol / Motion** | `mqtt` | Requires `paho-mqtt` + running MQTT broker (e.g. `sudo apt install mosquitto` on `:1883`). |
| **Motion** | `background_subtractor`, `mog2` | Requires `opencv-python` + `opencv-contrib-python`. Runs locally on CPU. |
| **Local AI (Default)** | `yolo` | Requires `ultralytics`, `torch`, `torchvision` (`x86_64`/`aarch64`). Tiered `CUDA -> OpenVINO -> bounded CPU` runtime; resolves `TNS_MODELS_DIR` / `~/.config/tns/models/yolo/yolov8n.pt` before auto-download (`[DECISION-007]`). |
| **Local AI** | `fastalpr` | Requires `fast-alpr[onnx]` (`x86_64`/`aarch64`). In-process ONNX license plate recognition, no external server. |
| **Local AI** | `dlib` | Requires `dlib`, `face-recognition`, `pillow`, `scikit-learn` (`cmake` + `build-essential` needed during `pip install`). |
| **Local AI (Legacy)** | `darknet` | Requires `opencv-python` + manual `.weights` & `.cfg` files (do not enable without weights or it blocks `nvr`). |
| **Hardware AI** | `edgetpu` | Requires physical Google Coral USB/M.2 + `libedgetpu1-std`, `tflite-runtime`, `pycoral` + udev permissions. |
| **Hardware AI** | `hailo` | **Linux-only.** Requires physical Hailo-8 M.2/PCIe card + HailoRT driver + `hailortcli` + `hailo_platform` wheel. |
| **External AI Server** | `codeprojectai` | Requires `codeproject-ai-api` + running CodeProject.AI server (default `:32168`). Only enable if server is running. |
| **External AI Server** | `deepstack` | Requires `deepstack-python` + running DeepStack server (default `:5000`). Only enable if server is running. |
| **External AI Server** | `compreface` | Requires `compreface-sdk` + running CompreFace server (default `:8000`). Only enable if server is running. |
| **Notifications** | `discord`, `webhook`, `gotify` | Built-in (`requests`). `gotify` requires a running Gotify server (`:8080`). |
| **Notifications** | `telegram` | Requires `python-telegram-bot` + Telegram bot token & chat IDs. |

---

## 5. Implemented TNS Surveillance Features (Through Phase 5.10)

All features work identically on Linux & Windows once the frontend is built (`viseron/frontend/dist/`):
1. **Branding & Components Explorer (Phase 4):** Full `"TNS Surveillance"` branding, `/components` page (`GET/POST/PUT/DELETE /api/v1/components`) inspecting all 24 user-facing components, live status, missing-dependency diagnostics, and schema editors.
2. **Surveillance UX Suite (Phase 5):**
   - `/#/live`: `4 / 8 / 16 / 32 / 48 / 64` `SurveillanceGridMatrix` over native `/live` → `go2rtc` proxy.
   - `/#/`: Unified TNS compact dark camera cards everywhere (both healthy/`Live Only` cards and `Failed Setup`/`Retrying Setup` cards, across both `Show Cameras` and `Show NVR / DVR` regardless of channel count — Viseron's legacy `CardContent` title headers, full-width uptime banners, and `CardActionButton` text buttons have been permanently deleted), with `Show Cameras` / `Show NVR / DVR` toggle, per-card **Retry** & **Retry All**, green/yellow Header online badge, per-card **Remove** & bottom-right **Remove All**, single-mount **Add Camera** / **Add NVR** dialogs (`await mutateAsync` close), and **Open Folder** (`xdg-open` on Linux).
   - 3-tier RBAC (`Super Admin` / `Live View + Playback` / `Live View Only`), Login Access Requests & Approval UI (`/settings/users`).
   - Enhanced System Logs (`/settings/logs`, Live Refresh, All/Camera Only, Camera/Level/Category filters, Latest Lines filter removed).
   - System & Camera Health Monitoring (`/settings/health`, `/api/v1/system/health`, `/api/v1/health`, numeric Header offline counter).
3. **Camera & Multi-Vendor NVR / DVR Onboarding (Post-Phase 5 + Phase 5.5):**
   - **+ Add Camera** (`POST /api/v1/cameras`) and **Edit Credentials** (`GET/PUT /api/v1/cameras/<id>/credentials` on both healthy and failed camera cards).
   - **+ Add NVR / DVR** (`GET /api/v1/nvr/presets`, `POST /api/v1/nvr/probe`, `POST /api/v1/nvr/bulk`) with 14+ company presets (CP Plus, Hikvision, Dahua, Uniview, TVT/Matrix, Reolink, Tiandy, Hanwha, Xiongmai, TP-Link VIGI, Axis, Bosch, Custom `{ch}`/`{ch:02d}`), concurrent `ffprobe` channel probing, and non-disruptive hot-add. See `.gsd/NVR_DVR_TROUBLESHOOTING.md`.
4. **Recording, Storage Directory & Playback Settings (Phase 5.6):**
   - **Settings → Recording & Storage** (`/settings/recording`, `/api/v1/recording/*`):
     - Server-side Linux directory picker (`GET /api/v1/recording/directories`, `POST /api/v1/recording/directories/create`) browsing `/`, `$HOME`, `/mnt`, `/media`, etc., with disk GB bars, writability probing, and reserved-path guards.
     - 7 recording mode presets (`off`, `motion_only`, `continuous_only`, `continuous_motion`, `ai_yolo`, `continuous_ai`, `motion_ai_hybrid`) + `custom`, Motion Detector settings (`trigger_event_recording`), YOLO AI model/device/labels/confidence, Recorder timing (lookback, idle timeout, max time, MP4 clips, thumbnails), Continuous/Events/Snapshots retention quotas (`max_age` + `max_size`), Recording Schedule (`events` / `continuous`), and per-camera hot-reload overrides.
     - Storage tier changes display a **Restart Required** banner with **Restart TNS Now** (`restart_tns` WS command).
   - Playback preferences store (`<CONFIG_DIR>/.tns/recording_settings`, `/api/v1/recording/playback`) configuring `Events.tsx`, `PlayerCard.tsx`, and `Recordings.tsx` defaults (`default_tab`, `default_playback_speed`, active mode/retention strip, smart empty-state guidance).
   - Default recording triggers/modes automatically sync into **+ Add Camera** and **+ Add NVR / DVR**.
5. **ONVIF Discovery, Stream-Through-ONVIF, Exclusive Mode & OSD Sync (Phase 5.7 – Phase 5.8):**
   - **API (`/api/v1/onvif/*` & `/api/v1/nvr/*`):** `POST /api/v1/onvif/discover` (IP-sorted WS-Discovery LAN scan over UDP `3702`), `POST /api/v1/onvif/profiles` (auto-port probing `[80, 8000, 8080, 8899]`, `CacheMode.MEM` Media `GetProfiles`/`GetStreamUri` RTSP extraction, exclusion of `video_source_token=None` profiles, grouping before natural numeric channel ordering, `Main`/`Sub` hint ranking overriding `0x0` resolutions, `GetOSDs` `channel_name` extraction with fault fallback, `rtsp_port` parsing, and HTTP Digest fallback), `POST /api/v1/onvif/enable-all`, and template-optional `POST /api/v1/nvr/probe` / `POST /api/v1/nvr/bulk` supporting explicit per-channel ONVIF `channel_paths` and per-channel `port` overrides.
   - **Onboarding & Cameras Toolbar:** Both **+ Add Camera** (`AddCameraDialog`) and **+ Add NVR / DVR** (`AddNvrDialog`) default to an exclusive **ONVIF** mode (`ONVIF` vs `Manual RTSP` toggle), feature searchable `Autocomplete` device/profile selectors with full field sync & stale-state reset on device/profile switch, populate NVR channel names from `GetOSDs`, provide a **Search Channels** filter bar with single-line side-by-side toolbar actions, and probe exact ONVIF `channel_paths`. The Cameras admin toolbar includes a 1-click **Enable ONVIF** button invoking `/api/v1/onvif/enable-all`.
6. **Hourly MP4 Compactor, 4-Format Download & Recording Type Filters (Items 28–31):**
   - Automatic background hourly `.mp4` compaction (`YYYY-MM-DD_HH-00.mp4` via `-c copy`), direct continuous + event filtering (`All`, `24/7 Continuous`, `Motion Events`, `AI Object Detection`, `Motion + AI`), in-progress Live Hour guard, and 4-format continuous downloads (`copy`, `mp4`, `h265`, `h265_plus`).
7. **Multi-Channel NVR Scalability & Option C View-First Smart Idle (Phase 5.9 + Items 38–43):**
   - **Zero-Interval View-First Cards & Browser Preview Cache:** `CameraCard` skips snapshot `setInterval` polling when `camera.view_first_idle` is true, renders a `"Live View Ready"` cold placeholder (`Live Only` vs `Active` chip), and displays cached JPEGs captured from `LivePlayer` `<video>` elements via `POST /api/v1/camera/<id>/snapshot/cache` (`<=640px`, `0.82` JPEG); `CustomControls` shows `"Starting recording..."` while waking an idle camera.
   - **Minimal Everything-Off Onboarding & Live Ready Telemetry:** `AddCameraDialog` and `AddNvrDialog` omit the redundant `go2rtc` switch (always on behind the scenes) and collapse Motion/YOLO/Continuous/Substream controls inside `"Advanced Recording & AI"` (default Off/`"none"`), `EditCredentialsDialog` supports `Substream Path (Optional)`, `Health.tsx` displays `"Live Ready"` for idle channels, and `RecordingSettings` includes a View-First Idle tip + bidirectional preset deactivation (`engine="none"`, `scan_on_motion_only=false`).
   - **ONVIF & FFprobe Hardening (Items 40–41):** `_fetch_osd_names()` extracts real NVR OSD names even when NVRs echo `osd.token` into `VideoSourceConfigurationToken`, `_select_main_and_substream()` skips unconfigured `0x0 / 0fps / 0kbps` `SubStream2` slots in favor of active `SubStream1` profiles, and `FFprobe.stream_information()` falls back to `r_frame_rate` when `avg_frame_rate="0/1"`.
8. **KVMS-Grade Multi-Channel Performance, ONVIF Edge Motion & Hardware Telemetry UI (Phase 5.10):**
   - **ONVIF Motion Engine & CPU AI Guardrails (`RecordingSettings.tsx`, `AddCameraDialog.tsx`, `AddNvrDialog.tsx`):** Supports `"onvif"` (`ONVIF Camera / NVR Hardware Events`), `"mog2"`, and `"background_subtractor"` motion engines across Recording Settings and collapsed Advanced onboarding (keeping Everything Off by default), and warns in `RecordingSettings` when `>4` cameras run nonstop un-gated YOLO on CPU/iGPU hosts (with 1-click **Use Motion + AI Hybrid** setting `scan_on_motion_only: true`).
   - **Health Hardware Telemetry (`Health.tsx`):** Shows **Video Decode** (`HW: VAAPI` / `HW: CUDA` / `CPU Fallback`), **AI Runtime** (`CUDA GPU` / `Intel OpenVINO` / `CPU (Bounded)`), and **Active Frame Decoders** summary chips alongside per-camera `Decode` and `Motion` badges.

---

## 6. Linux Testing & Verification Protocol

Before signing off any Linux workstation run or Phase 6 `.deb` / `install.sh` build, follow **`.gsd/LINUX_VERIFICATION.md`**:

```bash
# 1. Stop any running TNS / PostgreSQL on localhost:55432 first
# 2. Backend lint + full test suite
cd viseron
source ../.venv/bin/activate
ruff check tns tests
pytest tests --ignore=tests/components/hailo/test_hailo_process.py -q
pytest tests/components/storage/test_migrations.py -v

# 3. Frontend lint + typecheck + tests + production build
cd frontend
npm run lint:eslint
npx tsc --noEmit
npm run test -- --run
npm run build
```

---

## 7. Debugging Playbook — Every Issue Solved on Windows & How It Works on Linux

Use this playbook when troubleshooting on Linux: every issue below was hit and solved during Windows/Linux stabilization (`Post-Phase 5 Items 1–43`), with the exact fix already in the codebase and what to check on Ubuntu.

### 7.1 Startup, Process Tree, Signals & Logs

| Symptom / Error | Root Cause (What Happened) | How It Was Solved (In Code) | How It Works & What to Check on Linux |
|---|---|---|---|
| Crash on start: `FileNotFoundError` on `tns.log` / `config.yaml`, or `LoggerRoot: Field required` in safe mode | Fresh host lacked `CONFIG_DIR`; `activate_safe_mode()` also hit missing `logger` key. | `_setup_logging()` (`logs.py`) & `load_config()` (`config.py`) auto-create `CONFIG_DIR`; `LoggerRoot.logger` defaults via `LoggerConfig` (`logger/__init__.py`). | `~/.config/tns/` is created automatically on first run; if using custom `TNS_CONFIG_DIR`, verify write permissions for your user. |
| `PermissionError: [WinError 32]` rotating `tns.log` + orphaned `ffmpeg`/workers after `Ctrl+C` | `scripts/dev.mjs` called `child.kill("SIGINT")` (`TerminateProcess` on Windows), leaving children holding `tns.log`, and `kill_zombie_processes()` ran after `enable_logging()`. | `SafeRotatingFileHandler` (`logs.py`) catches `PermissionError`; `kill_zombie_processes()` moved before `enable_logging()` (`__main__.py`); Windows uses `attach_windows_job_object()` (`platform.py`) + 1st/2nd `Ctrl+C` handling in `scripts/dev.mjs`. | Linux renames open unlinked files safely via POSIX inodes, and `scripts/dev.mjs` forwards `SIGINT`/`SIGTERM` directly (`attach_windows_job_object()` is a safe no-op). `kill_zombie_processes()` cleans stale `tns_*`/`ffmpeg_*` processes before log rollover. |
| Clicking **Restart TNS** left UI stuck on `"restarting"` | `os.kill(pid, SIGINT)` hard-killed Windows and native `python -m tns` lacked Docker/s6 to respawn exit code `100`. | `restart_tns` (`commands.py`) uses `signal.raise_signal(signal.SIGINT)` and `tns/__main__.py` wraps `main()` in `_supervise()` relaunching on `RESTART_EXIT_CODE = 100`. | Works identically on Linux (`npm run dev` or `python -m tns`). Under `systemd` (Phase 6), set `TNS_NO_SUPERVISOR=1` with `Restart=on-failure`. |

### 7.2 PostgreSQL, Storage & Recordings

| Symptom / Error | Root Cause (What Happened) | How It Was Solved (In Code) | How It Works & What to Check on Linux |
|---|---|---|---|
| `fe_sendauth: no password supplied` / `KeyError: 'storage'` | Host PostgreSQL already occupied port `5432`, colliding with TNS's managed PostgreSQL cluster. | Dedicated managed cluster port **`55432`** (`DEFAULT_PG_PORT` in `storage/const.py`); external `POSTGRES_DATABASE_URL` still defaults to `5432`. | Stop host PostgreSQL on `55432` before `pytest`. Never run managed `initdb`/`pg_ctl` as `root`. |
| Connection/RAM exhaustion with 16–32+ NVR channels (`max_connections=100`) | `storage.const` eagerly created a `10/90` SQLAlchemy engine on import, multiplying pools across worker subprocesses. | Double-checked lazy `get_engine()` (`10/90`), bounded `get_worker_engine()` (`2/5` for `check_tier.py`/`jobs.py`), and `dispose_engines()` (`const.py`). | Keeps idle + active PG connections well under default `100` on Linux too. |
| `TierHandler` thread crashes & `Observer` leaks (`FileNotFoundError: latest_snapshot.jpg.tmp.<pid>.<tid>`) | Browser snapshot upload creates `.tmp.<pid>.<tid>` files and renames atomically via `os.replace()`; watchdog `_on_created()` crashed on missing transient files. | `_is_temp_staging_file()` ignores `*.tmp` and `*.tmp.<pid>.<tid>`; `_on_created()` catches `FileNotFoundError` (`tier_handler.py`). | Same watchdog protection applies on Linux `inotify` `Observer`s. |
| `[Errno 24] inotify instance limit reached` + `32 setup errors` on 16+ NVR/multi-camera setup | Each camera allocated `8` separate `watchdog` `Observer()`s (`152` Linux `inotify` instances for `19` cameras), exceeding Linux's default `fs.inotify.max_user_instances = 128` and leaking partial handlers on failure. | `TierObserverManager` (`tier_handler.py`, `storage/__init__.py`) shares `1` `Observer` per parent subcategory dir (`os.path.dirname(self._path)`, `<=8` total `inotify` fds for 64+ cameras), falls back to `PollingObserverVFS` on `EMFILE`/`ENOSPC`, and rolls back partial handlers via `stop_tier_handlers()`. | Works out of the box on stock Ubuntu `128` limit; optionally increase `sudo sysctl -w fs.inotify.max_user_instances=1024` for multi-tier headroom. |
| Regex/path crash (`incomplete escape \U`, `/filesC:\...`) or ~55s event clip delay | Unescaped Windows `\` paths in Tornado `/files` routes and `psutil.Process.open_files()` stalls on Windows FFmpeg pipes. | `to_files_url()` + `_normalize_file_handler_pattern()` (`platform.py`, `tier_handler.py`, `tiered_file_handler.py`); `index.m3u8` fast path in `fragmenter_process.py`. | Clean on POSIX `/` paths as well; `index.m3u8` fast path avoids unnecessary `psutil` FD scans on Linux too. |
| Recordings unreadable outside Viseron (`0 Days`, raw `.m4s`, unwanted event clips, live hour playback errors) | Recordings page ignored continuous segments; raw `.m4s` needed `init.mp4`; `recording_format` forced `create_event_clip`; active hour failed `<video>` playback. | Prepend `init.mp4` -> standalone `.mp4` (`fragmenter_process.py`), `hourly_compactor.py` 1h `.mp4` merges, strict codec-only `recording_format`, `in_progress` Live Hour lock, and 4-format continuous download. | Verify `ffmpeg` has `libx264`/`libx265` on Linux (`apt install ffmpeg`) and `xdg-utils` + `zenity` for Open Folder / OS Browse. |

### 7.3 FFmpeg, Streaming & `go2rtc`

| Symptom / Error | Root Cause (What Happened) | How It Was Solved (In Code) | How It Works & What to Check on Linux |
|---|---|---|---|
| `Unrecognized option 'vsync'` on FFmpeg 8/9+ | Upstream `-vsync 0` flag was removed in modern FFmpeg releases. | Removed `-vsync` from `CAMERA_INPUT_ARGS` (`const.py`, `ffmpeg/const.py`). | Compatible across Ubuntu 22.04 (FFmpeg 4.4), 24.04 (FFmpeg 6.1), and 26.10 (FFmpeg 8.1+). |
| `Failed to open segment '/tmp/tns/segments/<cam>/init.mp4': ENOENT` (Linux `EXIT=254`) | On POSIX, FFmpeg HLS muxer prepends `dirname(index.m3u8)` to `-hls_fmp4_init_filename`, doubling `/tmp/tns/segments/<cam>/`. | `ffmpeg/stream.py` passes relative `"init.mp4"` on POSIX (`not is_windows()`) and full `<temp_segments_folder>/init.mp4` on Windows. | Tested directly on Linux FFmpeg 8.1.2 (`EXIT=0`). If a Linux camera ever fails HLS init creation, verify `/tmp/tns/segments/<cam>/` permissions. |
| `StreamInformationError: ... FPS: 0` on NVR channels | Cameras (seen on `CP-VNR-3216` ch13) reported `avg_frame_rate="0/1"` while setting real rate in `r_frame_rate="25/1"`. | Added `r_frame_rate` to FFprobe `-show_entries` and `_parse_frame_rate()` fallback when `avg_frame_rate <= 0` (`ffmpeg/stream.py`). | Works identically on Linux `ffprobe`. |
| Live View spins forever or stale `go2rtc` squats on port `1984` | Edited camera credentials were stale in `go2rtc.streams`, `@` in passwords broke RTSP URLs, or stale `go2rtc` stayed bound to `:1984`. | `sync_go2rtc_streams()` (`go2rtc_streams.py`) regenerates `go2rtc.streams` from `ffmpeg.camera` with percent-encoded credentials; `Go2RTC` hot-syncs streams via `:1984` API and kills stale processes holding its config. | Make sure native Linux `go2rtc` (`~/.config/tns/bin/go2rtc`, `chmod +x`) is installed (`Section 1.3`). Check `~/.config/tns/go2rtc.log` if Live View stalls. |

### 7.4 Multi-Channel NVR, ONVIF Discovery & Phase 5.9 Scalability

| Symptom / Error | Root Cause (What Happened) | How It Was Solved (In Code) | How It Works & What to Check on Linux |
|---|---|---|---|
| 17-channel NVR boot froze CPU/RAM (148 MB/worker x 34+) and hammered NVR with simultaneous RTSP `ffprobe`s | Per-camera `Fragmenter` & `frame_reader` child processes + eager `ffprobe`s + eager `background_subtractor` + snapshot `setInterval` burst overloaded both host and NVR. | **Phase 5.9 Option C:** In-process `FragmenterThreadPoolWorker` & `run_frame_reader_thread`, `acquire_host_slot(max=3)` (`rtsp_throttle.py`), Everything Off by Default (`view_first_idle=True`, `Stream(..., lazy_probe=True)`, `<1s` boot), browser `<canvas>` cache (`POST /snapshot/cache`), and shared `ONVIFClient` + WSDL cache. | Same Python threads and `acquire_host_slot(3)` run on Linux (`"forkserver"` still handles separate ML detector workers like `yolo`/`dlib`). On existing Dec 8 configs, switch **Recording Mode → Off (Live View Only)** to enter `view_first_idle`. |
| Phantom ch17 (`/unicast/c0/s0/live`), wrong channel order, inverted `SubStream` vs `MainStream`, or `0x0` `SubStream2` timeout | NVRs exposed a `video_source_token=None` profile, `SubStream1` (`352x288`) outranked `MainStream` (`0x0`), or disabled `SubStream2` (`0x0/0fps`) beat `SubStream1`. | `onvif_discovery.py`: exclude `video_source_token=None`, group by VSC token + natural numeric channel sort, `_stream_role_score()` (`Main` > `Sub`), and `_profile_is_configured()` skipping `0x0/0fps/0kbps` slots. | Ensure UDP `3702` (`239.255.255.250`) multicast & ephemeral unicast replies are allowed on Linux LAN (`Section 2.2`). |
| NVR OSD channel names missing (`channel_name: None`) | NVRs (e.g. `CP-VNR-3216`) echoed `osd.token` (`00101`) into `VideoSourceConfigurationToken` (`00100`). | `_fetch_osd_names()` & `_extract_osd_text()` accept non-foreign OSDs from scoped `GetOSDs(ConfigurationToken=...)` calls (`onvif_discovery.py`). | Same `zeep`/`onvif-python` logic on Linux (`pip install zeep` + `viseron/requirements.txt`). |
| `[ERROR] ... 'NoneType' object has no attribute 'token'` ONVIF spam | Fixed non-PTZ cameras/NVR channels returned `PTZConfiguration=None`. | `PTZNotSupportedError` (`onvif/ptz.py`, `onvif/__init__.py`) skips PTZ setup cleanly at `DEBUG`. | Works silently on Linux fixed/non-PTZ NVR channels. |
| **Scan LAN (ONVIF)** returns only 1 device (or misses cameras/NVRs on another routed subnet/VLAN like `192.168.11.75`) | Multicast WS-Discovery (`239.255.255.250:3702`) missed `dn:NetworkVideoTransmitter`/secondary NICs, cannot cross L3 routers into other `/24` VLANs, and dual-IP NVRs respond with only their primary XAddr IP. | `_discover_ws_devices()` (`onvif_discovery.py`) sends multi-probe multicast across active UP NICs plus cross-subnet unicast UDP `3702` + bounded HTTP `GetSystemDateAndTime` fallback (`[80, 8000, 8080, 8899]`) over local, configured-camera, ARP, hinted, and optional `Target Subnet / IP` inputs (`AddNvrDialog`, `AddCameraDialog`). | Verified live on Linux LAN (`22` ONVIF devices across `192.168.10.0/24` + `192.168.11.0/24`, including `192.168.11.75`). Rebuild `viseron/frontend/dist/` after pulling. |
| Failed optional detector (e.g. `deepstack`/`darknet`) blocked `nvr` startup | `_wait_for_dependencies()` treated optional detector failures as fatal to `nvr`. | Split `required_futures` vs `optional_futures` (`domains/__init__.py`); prefer `yolo` over `darknet` (`[DECISION-007]`). | Do not enable `darknet` without `.weights`/`.cfg`, or `deepstack`/`compreface` without running servers. |

### 7.6 Phase 5.10 Multi-Channel Performance, ONVIF Motion & Recording Audit

| Symptom / Error | Root Cause (What Happened) | How It Was Solved (In Code) | How It Works & What to Check on Linux |
|---|---|---|---|
| Hardware decode fails on unsupported codec / VAAPI surface exhaustion or stalls on long-GOP `-skip_frame nokey` | Per-camera `hwaccel` failed silently or looped; long-GOP (`>2.8s`) IP cameras starved `nokey` readers of frames. | Single global probe + `trigger_global_hwaccel_fallback()` (`hwaccel_probe.py`, `frame_reader.py`) hot-swaps all cameras to `cpu_fallback`; `frame_reader.py` drops `-skip_frame nokey` if first-frame >3.5s or median gap >2.8s. | Verify `render` group membership on Linux (`/dev/dri/renderD128`); force CPU anytime via `TNS_HWACCEL_BACKEND=cpu`. |
| Compacted hourly `.mp4` deleted prematurely or sub-hour download returned entire hour | `check_tier.py` checked only `orig_ctime` instead of `[orig_ctime, orig_ctime + duration]`; `prepare_continuous_download()` skipped `-ss`/`-t` trimming on single hourly rows. | Interval overlap + `protected_file_ids` in `check_tier.py`; `-ss`/`-t` boundary trimming + `-f concat` fallback in `hourly_compactor.py` and `fragmenter.py`; deduplicated `/download` route in `recordings.py`. | Works identically on Linux FFmpeg across all 4 formats (`copy`, `mp4`, `h265`, `h265_plus`). |
| `Motion + AI Hybrid` kept `scan_on_motion_only=False` or ONVIF motion decoded 16 streams 24/7 | `_apply_mode_preset_to_profile()` inherited `scan_on_motion_only=False` from `off`/`continuous_only`; pixel-motion decoders ran continuously on NVR channels. | Shared per-host `HostPullPointSubscriber` (`onvif/events.py`, `mog2` auto-fallback), demand-gated `frame_reader` leases (`camera.py`, `nvr.py`), and explicit `scan_on_motion_only=True` for `motion_ai_hybrid` (`recording_config.py`). | Allow ONVIF TCP/HTTP callbacks from camera/NVR LAN hosts; check `/settings/health` for `Motion: ONVIF` vs `MOG2 Fallback`. |

### 7.5 Reload, Removal, Safe Mode & Frontend UI

| Symptom / Error | Root Cause (What Happened) | How It Was Solved (In Code) | How It Works & What to Check on Linux |
|---|---|---|---|
| Safe Mode on startup (`!secret` error) + `KeyError: 'storage'` | Component templates wrote `!secret ...` without `secrets.yaml`, and Safe Mode initialized `webserver` before `storage`. | Reject unresolved `!secret` with HTTP `400` (`components.py`), removed `!secret` from starter templates (`registry.py`), ordered `storage` before `webserver` in `activate_safe_mode()`. | Check `~/.config/tns/config.yaml` for unresolved `!secret` tags if migrating an old Dec 8 config without `secrets.yaml`. |
| `Setup Errors (2)`: `required key not provided @ data['background_subtractor']. Got None`, `@ data['nvr']. Got None` | Reload ran `vis.set_config(new_config)` after setup, and `_handle_removed_components()` left cascaded removed components inside `plan.domain_components`. | Publish `vis.set_config(new_config)` before `_apply_setup_plan()` and prune `diff.get_removed_components()` from `plan.components` & `plan.domain_components` (`reload.py`). | Instant live switch to `Off (Live View Only)` and clean bulk camera removal on Linux without setup errors. |
| Stuck on `"Waiting for cameras to register"` after removing all cameras | `unload_component()` did not emit `EVENT_COMPONENT_SETUP_STATUS` and `ViseronContext.tsx` ignored `domain/unregistered/*`. | `unload_component()` (`tns/components/__init__.py`) emits `status="unloaded"`, and `ViseronContext.tsx` subscribes to `domain/unregistered/*` guarded by `statusSeqRef`. | Requires rebuilt `viseron/frontend/dist/` on Linux! |
| Blank white UI screen (`ReactSharedInternals.H === null`) | Vite 8 Rolldown split React 19 internals across chunks. | Pinned `react`, `react-dom`, `scheduler` into single `react-vendor` chunk + `resolve.dedupe` (`vite.config.ts`). | Automatically fixed once you run `npm ci && npm run build` inside `viseron/frontend/`. |
| Add Camera / Add NVR clicks blocked on empty state, or dialog reopens blank after adding channels | `NoCamerasConfigured` absolute overlay covered top-right buttons; empty-to-populated transition unmounted the dialog before per-call `onSuccess` ran. | Normal-flow `NoCamerasConfigured`, single dialog mount outside branches in `Cameras.tsx`, and `await mutateAsync(...)` in `AddCameraDialog`/`AddNvrDialog`. | Works identically on Linux once `viseron/frontend/dist/` is rebuilt. |
| Legacy Viseron cards (`RECORDINGS` / `EDIT CONFIG` buttons, big centered titles) appearing for failed or low-count cameras | `FailedCameraCard.tsx` still used Viseron's legacy layout (`CardActionButtonLink` + `<CardContent>`) and `CameraCard`/`CameraUptime` defaulted `compact=false`. | Deleted legacy `compact=false` branches & `CardActionButton.tsx`; unified `FailedCameraCard.tsx`, `CameraCard.tsx`, and `CameraUptime.tsx` on the TNS compact dark UI for all camera counts and NVR/Camera modes. | Rebuild `viseron/frontend/dist/` and hard-refresh (`Ctrl+Shift+R`) after pulling. |

---

## 8. Linux Change History (Keep Updated After Every Change)

- **2026-12-22 (`Tripwire rewrite` — exact-moment IN/OUT snapshots decoupled from clips, real tracker, OpenVINO best-device YOLO):** On-site the trespass grid showed boxes on people deep in the office, OUT boxes on people who walked IN, snapshot times that didn't match the OSD, and missed crossings. **Root causes (not all fps):** the crossing test used the *infinite* line, which runs through the desks once extended; association was ungated (greedy leftovers, 0.85-frame fallback, plus "ghost" inferred crossings), so IDs jumped between people; the snapshot came from a 16-frame ring buffer searched by that unstable ID; the UI showed file mtime (write time) and not the crossing time; snapshots and event rows were written only inside `recorder.start()`/promote, so with recording off or a start already pending they were lost or overwritten; the OD and NVR threads raced on a shared list extend/clear; and ch14 ran YOLO at 1 fps on CPU. **Tracker (`domains/object_detector/tripwire.py`, rewritten):** constant-velocity tracks on the feet point; tentative→confirmed after 2 hits; lost-track TTL 1.5 s; Hungarian assignment (`scipy`) with a scale-aware gate (body heights/s); ByteTrack-style two-stage matching (low-confidence detections only extend tracks). A crossing needs a hysteresis side flip **and** the movement segment physically intersecting the line. New per-camera `tripwire.line_mode` (`segment` default = drawn line only; `extended` = edge-to-edge, clipped to the frame) via shared `effective_line()`. New `tripwire.jitter_sensitivity` 1–100 (default 50; band = `max(0.005,(0.12−0.10·s/100)·bbox_h)`). N simultaneous crossers each produce their own IN/OUT event. `crossed_at` is interpolated between capture times. The ring buffer, ghost inference, global dedup and people-counter loosening were removed. **Evidence independent of recording (new `tripwire_capture.py`):** for every crossing the OD thread writes `tw_<epoch_ms>_<seq>_<in|out>.jpg` (mtime = crossed_at) from the crosser's own frame into each kind folder (resolved through the event-type registry), drawn as line + dashed extension, IN green / OUT red bold crosser, thin co-crossers in their own colour, others faded (BGR colours). It also inserts the `tripwire_events` row (`recording_id` NULL), both on the bounded thumbnail executor and isolated per crossing. Recording requests go through a `SimpleQueue`. The NVR (`_handle_tripwire_requests`) only starts/extends clips and merges into a pending start instead of overwriting it. The recorder no longer writes tripwire stills; `link_tripwire_events()` sets `recording_id` on rows inside the clip window at start/promote/stop. API `_list_snapshots` reads the crossing time from `tw_` names; old filenames still work. **UI:** Analytics card gains "Detect on: Drawn line only / Extended across frame" (animated dashed SVG extension), a "Jitter sensitivity" slider, and a hint when detection fps < 3; health shows the AI device name. **Accelerators (new `helpers/accelerators.py`):** cached, fault-isolated probe ranking CUDA > OpenVINO dGPU > iGPU > NPU > torch CPU > OpenVINO CPU (OpenVINO CPU benchmarked slower than torch here). `resolve_yolo_runtime_tier` auto-picks the best device, exports `<stem>_openvino_model/` once under `<CONFIG_DIR>/models/yolo` (failure → next tier), and maps GPU.N→`xpu:N` (it used to always pass `cpu`). An explicit device is still honoured. `openvino==2026.5.1` added to requirements (x86_64/AMD64 marker; absent = clean CPU fallback). Measured on this i5-13500H (1080p, yolov8n): OpenVINO Iris Xe **18.8 ms**/frame vs torch CPU 86.1 ms vs OpenVINO CPU 110.3 ms. **Tests:** rewritten `test_tripwire.py` (29) + new `test_tripwire_capture.py` (11), `test_accelerators.py`, yolo tiering, NVR/recorder/API/recording_config/detection_source updates, frontend `tripwireGeometry.test.ts` + AnalyticsConfigCard tuning tests. Existing `_in/_out` snapshots from the old logic stay on disk (old naming); clear them with the existing snapshot delete / people-counter reset.

- **2026-12-22 (`Live view` — WebRTC errors no longer fail healthy substream tiles):** On-site the grid showed every tile on the HD mainstream. Cause: `video-stream.ts` turned **every** go2rtc `error` message into a tile error (`localError`), including a rejected or failed WebRTC attempt that `video-rtc.js` had already handled by falling back to MSE. `LivePlayer.tsx` reads a substream tile error as "substream failed" and switches that tile to the mainstream, so each WebRTC hiccup permanently moved a grid tile to HD (more NVR load, more decode). Fix: `video-stream.ts` no longer handles `error` messages; `video-rtc.js` alone decides which errors are fatal and now treats any WebRTC error as non-fatal while MSE carries the stream (including MSE started by a WebRTC-first fallback). Real stream errors still fail the tile once. Tests: `videoRtcLifecycle.test.ts` +3 (`VideoStream error routing`); player suite 55/55; tsc + eslint clean; `dist/` rebuilt. Frontend-only; no backend or component change.

- **2026-12-22 (`Recordings` — HD thumbnails for every recording type, permanently):** Same change set as WINDOWS_GUIDE §7, platform-neutral. Event thumbnails start as the aligned SD detection frame and are re-rendered from the HD event clip at the detection frame's exact wall-clock time (`capture_time - first fragment orig_ctime`) with the same relative-coordinate boxes; `THUMBNAIL_MAX_WIDTH=1920`. 24/7 cards use the new `GET /api/v1/recordings/continuous/<cam>/thumbnail?timestamp=` (first recorded frame of the block, cached under `<TEMP_DIR>/continuous_thumbnails`, `TEMP_DIR` = `TNS_TEMP_DIR` or `/tmp/tns` via `get_default_temp_dir()`). `-strict -1` added to MJPEG pipe encodes (FFmpeg 8/9 on Ubuntu also rejects limited-range YUV without it). No new packages. Tests: `tests/domains/camera/test_hd_thumbnails.py`.

- **2026-12-22 (`Live view` follow-up — skip-only live edge, WebRTC disconnect grace, go2rtc rebinds on host IP change):** Same change set as WINDOWS_GUIDE §7. Frontend (platform-neutral): MSE live never changes playback speed — skip to 0.5 s behind the newest frame once more than 1.0 s behind (`MSE_LIVE_JUMP_GAP_SEC` / `MSE_LIVE_EDGE_TARGET_SEC`, explicit skips `MSE_LIVE_FORCE_JUMP_GAP_SEC`), reattach uses the cushioned skip instead of the raw buffer end; playing WebRTC tiles get a 3 s `disconnected` grace (`WEBRTC_DISCONNECT_GRACE_MS`). Backend: go2rtc component watches host IPv4 addresses (`psutil`, already a dependency) and restarts go2rtc after a persistent change so WebRTC binds the current IPs (NetworkManager/DHCP renewals on Ubuntu hit the same go2rtc startup-only enumeration); skips when all adapters are down, on blips, during shutdown, or with an explicit `webrtc.listen` host; `TNS_GO2RTC_NETWORK_WATCH_SEC` (default 15, `0` off). Tests: `test_network_watch.py` (18), `videoRtcLifecycle.test.ts` +4, `LivePlayer.test.tsx`. `dist/` rebuilt. No new packages, no `ufw` change.

- **2026-12-22 (`Live view` — WebRTC-first live grid at every tile count, MSE as in-socket fallback):** Same change set as WINDOWS_GUIDE §7 (frontend only, platform-neutral). `resolveLiveStreamMode` returns `"webrtc,mse,hls"` for every grid size; `video-rtc.js` negotiates WebRTC alone first (`shouldStartWebrtcFirst`) and starts MSE on the same signalling socket on offer rejection, ICE failure, no transport within `WEBRTC_FIRST_TIMEOUT_MS` (8 s), or no first frame within `WEBRTC_FIRST_FRAME_TIMEOUT_MS` (12 s) once connected, staying on MSE for `WEBRTC_FALLBACK_STICKY_MS` (5 min) after a fallback; WebRTC dead-feed detection via `getStats()` `framesDecoded`; grid tiles request video only (`resolveLiveStreamMedia`). With WebRTC, media goes go2rtc `:8555` → browser without passing through the Tornado process; auth/signalling unchanged. **Ubuntu:** remote LAN viewers need `:8555` TCP+UDP open (`sudo ufw allow 8555`), else they fall back to MSE automatically; same-host viewing needs no rule. Tests: `videoRtcLifecycle.test.ts` +11, `LivePlayer.test.tsx` updated. `dist/` rebuilt.

- **2026-12-22 (`Test hygiene` — Windows backend suite green; 5 cross-platform product fixes):** Same change set as WINDOWS_GUIDE §7. On Linux the newly `skipif(win32)`-marked tests (SIGHUP wiring, forkserver/setsid watchdog, Jetson Orin FD transport, legacy `ChildProcessWorker`) still run unchanged; child-process start-method asserts expect `forkserver` here via `CHILD_PROCESS_START_METHOD`. Product fixes are platform-neutral and behaviour-identical on Linux for valid inputs: `tns.helpers.utc_from_timestamp()` (used by `api/v1/events.py` and `storage/queries.py`), `SnapshotTierHandler._follow_move` no-ops for analytics stills instead of `KeyError` on a tier move, `Storage.search_file` compares `normpath`ed paths (no-op on POSIX), components API keeps YAML comments when no compute pref is injected, and `Filter.should_store` stores the first object via a `None` sentinel. Stale test expectations updated to intended behaviour (storage analytics snapshot domains, `show_filter=False`, tier-check worker by file path, reload skip of removed components, go2rtc dead-process short-circuit, ≤2 fps software analysis). `tests/test_config.py` now closes temp files before unlinking; `test_setup_core_default` uses a free `TNS_PORT`. `test_hailo_process.py` skips via `importorskip("hailo_platform")` when the optional Hailo SDK is absent. `pytest-alembic==0.13.1` requires the pinned `pytest==9.1.1` (pytest 9.2 breaks collection of the whole suite). Migrations `31851b6eb50c` and `7b1f82f2ec39` now use frozen `sa.table(...)` definitions instead of live ORM models (upgrading pre-`31851b6eb50c` databases no longer fails); New migration `5e3769490133` (single Alembic HEAD) widens `files.size` to BIGINT for databases created before the model change (≥2 GiB rows no longer fail); `TripwireEvents.label` model gets `server_default="person"` to match its migration. `test_migrations.py` 6/6 pass; applied automatically on next start.

- **2026-12-22 (`Step 1 follow-up` — On-site NVR probe: Uniview LAPI adapter, brand-hint fix, corrected GOP diagnosis, test isolation):** Same change set as WINDOWS_GUIDE §7 (platform-neutral). New `tns/helpers/camera_control/uniview.py` (Uniview LAPI: DeviceInfo probe, recorder channel list or standalone channel 0, StreamType-1 substream read, PUT of the read body with only substream GOP/fps/bitrate changed, LAPI `StatusCode` check + registry read-back verify). `resolve_adapter()` no longer trusts a brand hint without probing (OEM brands such as CP Plus ship Dahua- and Uniview-based recorders). Site NVR measured at 2–3.3 s substream GOP with an immediate first keyframe, so no GOP write was made. Tests: global autouse `isolate_storage_path` in `viseron/tests/conftest.py` (no test touches the real `.tns` store), `test_onvif_api.py` isolates `CONFIG_PATH`, `RecordingSettings.test.tsx` updated for the preset select; Uniview + brand-hint cases in `test_camera_control.py`. `ClipsSnapshotsToggle.test.tsx` expected legacy `both` crossings under the IN/OUT filters; the code is deliberately strict (see CLAUDE.md), so the test now expects them only under BOTH. Full runs after this change: frontend 373/373; backend 2549 passed / 57 failed / 2 errors, of which 54 + 2 also fail on the committed code (Windows-incompatible tests: `forkserver` context, `/proc/self/fd`, POSIX `signal`, `\` vs `/` path assertions, WinError 32 file locks, and a few stale expectations) and 3 were load flakiness that pass on rerun — none caused by this change. `test_hailo_process.py` (needs the optional `hailo_platform` SDK) and `test_migrations.py` (needs dev-only `pytest_alembic`) cannot be collected on this box. No new packages; LAPI is plain HTTP on the device port (outbound only, no `ufw` change).

- **2026-12-22 (`Step 1` + `Step 1b` — NVR → channels device tree, one-shot device credentials, detection-source selector):** Same change set as WINDOWS_GUIDE §7 (platform-neutral; no OS-specific code paths). **Device tree:** `build_device_tree()` / `collect_camera_hosts()` in `tns/helpers/camera_sources.py` group cameras into devices by reusing `source_type` + normalized host (NVR channels on one host → one device; others standalone; failed channels kept; host-less NVR channels kept as their own device) with per-device counts and `online`/`degraded`/`offline` status. New `GET /api/v1/cameras/devices` and admin `PUT /api/v1/cameras/devices/credentials` (one `config.yaml` write for every channel on the host, stale ids reported as `missing`, per-stream go2rtc hot-replace, single config reload); device routes registered ahead of `/cameras/<id>/credentials`. `cameras.py` credential update split into `_apply_camera_credentials` + wrappers (single-camera behavior unchanged). Cameras page NVR section → `NvrDeviceTree` panels with health chip, **Credentials / IP** and **Remove** per NVR, "Other channels" fallback. **Detection source:** `DETECTION_SOURCES = camera_first | camera_only | tns` (default `camera_first`) derived from / translated onto the existing `motion_detector.engine` + `fallback_to_mog2` keys (never stored separately, so global / per-camera / mode-preset writes cannot conflict); read path adds `detection_source`, `detection_source_available`, `effective_detection_source`; payload `motion_detector.detection_source` rejected when motion is off or when it contradicts explicit engine/fallback. Recording Settings Motion Detector card gets a **Detection Source** select; engine dropdown relabeled "Motion Engine (advanced)". Tests: `test_device_tree.py` (6), `test_camera_devices_api.py` (4), 3 new `test_cameras_credentials.py`, `test_detection_source.py` (9), `NvrDeviceTree.test.tsx` (6), `detectionSource.test.ts` (3), updated `RecordingSettings.test.tsx`. `dist/` rebuilt. No new packages; no `ufw` change (all LAN-local, existing ports).

- **2026-12-22 (`Step L` — Live-view production parity: skip-to-live, prompt stream release, motion-gated default, topology detect, native-API short GOP):** Same change set as WINDOWS_GUIDE §7 (platform-neutral; no OS-specific code paths). **Track 1.1 (`liveplayer/video-rtc.js`):** watchdog `stalled` branch snaps to the live edge + `play()` first while media is still arriving, escalating to `_recoverStream("stalled")` only if still stuck next tick (`_stallJumpTriedTS` one-shot guard, reset on progress); dead feeds keep the `feed-timeout`/`connect-timeout`/`no-frame` paths. `MSE_LIVE_JUMP_GAP_SEC` 4.0→1.5, `_mseJumpToLive` gate → `MSE_LIVE_JUMP_SNAP_SEC` (1.0). **Track 1.2:** `DISCONNECT_TIMEOUT` 30s → `LIVE_DETACH_GRACE_MS` (2s) so removed tiles release their go2rtc consumer / NVR substream pull promptly; DOM moves survive (back-to-back disconnect/connect); PiP guard unchanged. **Track 1.3:** base-profile `yolo.scan_on_motion_only` default → True (only the `custom`-mode fallback; named presets unchanged; self-heals to False with no motion detector; saved configs untouched). `DataStream.subscribe_data(..., budget=ResourceBudget)` completes the 5.15 plumbing for callback subscribers. **Track 2.4:** `tns/helpers/camera_control/topology.py` (`classify_device_role`/`detect_topology`); `GET /api/v1/onvif/devices` adds `role: nvr|standalone`. **Track 2.5:** `tns/helpers/camera_control/` registry with `DahuaControlAdapter` (`configManager.cgi`) + `HikvisionControlAdapter` (ISAPI `<ch>02`) over an injectable `requests`+Digest transport on the device HTTP port (default 80); `apply_short_gop_native()` = brand-hint/probe selection, GOP-only by default, skip already-short, refuse unknown fps, read-back verify, per-channel isolation, menu guide when unsupported, channels from the device's own `list_channels()`. New admin `POST /api/v1/onvif/encoders/optimize-substreams-native` reusing stored credentials; `OnvifEncoderDialog` one-button ONVIF→native automatic fallback; picker shows `· NVR/DVR`. Auto-apply on add / reconcile on reconnect deliberately left operator-triggered pending on-site validation. Tests: `test_camera_control.py` (23 synthetic), 4 new `test_onvif_api.py` cases, `videoRtcLifecycle.test.ts` (6), updated `LivePlayer.test.tsx` / `OnvifEncoderDialog.test.tsx` / `test_recording_config.py` / `test_recording_api.py`. `dist/` rebuilt. `requests` is already a backend dependency on Linux (no new package). Native APIs are plain HTTP to the LAN device — no `ufw` change needed on the TNS host (outbound only).

- **2026-12-22 (`Phase 5.15` — Camera lifecycle state machine, event-type registry, backpressure/concurrency contract — EXECUTED):** Landed the full stability backbone (5 plans / 4 waves), all synthetic-verified with **zero real cameras**. **Wave 1:** new `viseron/tns/lifecycle_contract.py` (component-agnostic `CameraAttachment` protocol, ordered phase constants `10→60`, `AttachmentHealth` with telemetry counters, `ResourceBudget`, `ComponentAttachmentRegistry`) and `viseron/tns/helpers/resource_pool.py` (refcounted `SharedResourcePool` with atomic `swap()` rollback). New extensible **event-type registry** (`viseron/tns/domains/events/`) replacing the closed `triggertypes` enum: Alembic migration `a1b2c3d4e5f6` (off `f3b8d5c2a1e4`) widens `recordings.trigger_type`/`initial_trigger_type` to `VARCHAR(64)` via `LOWER(col::text)` (PG) / `batch_alter_table` (SQLite), plus a `FlexibleTriggerType` TypeDecorator (built-in enums compare equal; custom slugs round-trip with no migration). New `GET /api/v1/events/types`. **Wave 2:** `viseron/tns/domains/camera/lifecycle.py` — `CameraLifecycleController` + `CameraLifecycleManager` (per-camera locked state machine, ordered attach / reverse detach, optional-attachment isolation → `RUNNING_DEGRADED`, required rollback → `FAILED`, idle/wake `reset_state`, dynamic 0/1/N hot add/remove), wired non-destructively into `TNS.__init__/shutdown`, `AbstractCamera`, `NVR.stop`, camera-remove endpoint; read-only `camera_lifecycle` map on `GET /api/v1/system/health` (degrades to `{}`). **Wave 3:** recorder clip-dir + analytics-snapshot `kind` validation now registry-driven (built-ins unchanged; custom types resolve `event_clips/<subdir>/<cam>`); frontend `RecordingTypeFilter` appends registered types via `useEventTypes()`; `dist/` rebuilt. **Wave 4:** budget-driven bounded drop-aware `SerialDelivery` (`drop_oldest`/`drop_newest`/`block` + stale-frame drop + counters); subscribers carry an optional `ResourceBudget`; controller folds backpressure telemetry into health; webserver gains named request-class executor pools (`hls_live`/`media_api`/`config_api`, CPU-derived sizes + env overrides) with a `pool=` selector on `run_in_executor` and a shared `run_background()` helper. 33 new synthetic/unit tests green; existing suites unaffected. Deferred to on-site: real-camera live-view-freeze-under-16ch confirmation. No hardcoded camera/vendor/IP/count/component names. On Linux the managed PostgreSQL (`:55432`) and `forkserver` multiprocessing are unchanged; migration applies identically via Alembic.

- **2026-12-22 (`Post-Phase 5 Item 98` — OS guides are read on-demand, not every session):** Cut per-session token load by demoting the full OS-guide read from "every session" to "only when the task needs setup/bootstrap, packaging, dependencies, OS-specific behavior, ports/paths, or debugging." Updated the session-start rules in `CLAUDE.md` and `GEMINI.md` and the **Mandatory Sync Rule** headers in this §8 and `WINDOWS_GUIDE.md` §7. `STATE.md` is still always read; per-session essentials live in `CLAUDE.md`. Guides unchanged as reference (no content removed); agents still append a change-history entry on every change (`npm run changelog:rotate`). No runtime/code change.

- **2026-12-22 (`Post-Phase 5 Item 97` — Automate change-history rotation (keep newest 12)):** Made the Item-96 archiving permanent and deterministic instead of a remembered manual trim. Added `scripts/rotate-changelog.mjs` + `npm run changelog:rotate`: keeps only the newest **12** change-history Items in this §8 and `WINDOWS_GUIDE.md` §7, pushing older ones into `.gsd/CHANGELOG_ARCHIVE.md` (newest-first continuity preserved; DEBUG/archive pointer lines stay pinned). Idempotent — a no-op at ≤12. New `CLAUDE.md` rule: add entries at the top, then run the script; never hand-trim. No runtime/code change. Cross-platform Node.

- *Earlier change-history entries have been moved to [`.gsd/CHANGELOG_ARCHIVE.md`](CHANGELOG_ARCHIVE.md) to keep this session-loaded guide lean. Append new entries at the top; the archive holds the full older history.*
