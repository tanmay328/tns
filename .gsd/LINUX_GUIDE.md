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

- **2026-12-26 (`Live view` / `Recordings` — full tiles in every layout, no recording without a picture):** Found on the real cameras. **Live:** a picture always fills its tile, whole and without bars, in Auto, HD and SD (`LIVE_PICTURE_FIT = "fill"` in `video-rtc.js`, also for MJPEG). Sub streams are 704x576 for a 16:9 picture, so keeping the shape of the stream (the rule of 23 December) showed bars and thin people. So that filling does not distort, tiles have about the shape of a camera picture: **8** is 1 large + 7 small, **32** is 1 large + 31, 128 is 13×10, 512 is 27×19 (`types/GridLayoutTypes.ts`); 3 + 1 is 1:3, 2 + 1 has its large tile on the left, no side margins (`CUSTOM_LAYOUT_SPECS`); Auto shares the whole area (`grid/utils.tsx`); small windows show 16:9 tiles and scroll. `videoFit.test.ts` checks every layout. **HD in 3 + 1:** all selected cameras were counted instead of the four shown, so HD was refused; the large tile of a layout now gets HD in Auto. **Recordings:** the recorder asks for a picture (`-map 0:v:0 -map 0:a:0?`), so FFmpeg stops when a camera comes back with only sound, and is started again; a piece without a picture counts as not saved, restarts that one recorder after three of them (pauses from 30 s to 10 min) and opens the alert "not recorded" with the camera's name; hours with such pieces are joined from the others, sound-only pieces are kept. **False "losing video":** a camera that leaves out frames in a fixed rhythm (20 of 25) is recognised (`_rhythm_rate`). Same code on Windows and Ubuntu, tried on Windows only. Details: `DEBUG.md`, RECORDING-WITHOUT-A-PICTURE and LIVE-TILES-WITH-BARS.

- **2026-12-26 (`Recordings` / `Storage` — Phase 5.24 part 3: downloads with proof):** **Include proof** (off by default) when downloading continuous recordings and in the timeline, and **Download with proof** on event recordings, give one ZIP: the video, `proof.json` and an explanation. The proof holds the camera, the period, who exported it and when, whether the picture was converted, known gaps and the SHA-256 of the video, and is signed (Ed25519). **How:** `helpers/export_proof.py` reads the video once, in parts, and does not compress it; the key is made once per installation and stays in the `.storage` folder as `export_proof` (**back it up**: with a new key, earlier downloads count as signed by another TNS). **Check a File** (`/check-file`) finds one of: unchanged and from this TNS, unchanged but signed by another TNS (compare the key codes), changed, no proof. Only the proof goes to the server; the page calculates the fingerprint itself (`lib/api/proof.ts` with the npm package `hash-wasm`, `lib/zip.ts`), so the video is not uploaded and size does not matter. It proves nothing about the time before the export, and says so. Setup note: run `npm install` in `viseron/frontend` before the next build; `cryptography` is used for this too. (`helpers/export_proof.py`, `api/v1/proof.py`, `api/v1/recordings.py`, `api/v1/download.py`, `websocket_api/commands.py`, `hourly_compactor.py`, `CheckFile.tsx`, `IncludeProof.tsx`)

- **2026-12-26 (`Recordings` / `Storage` — Phase 5.24 part 2: lock important video):** Super Admin and **Live View + Playback** users lock a recording (lock on the card, for a chosen time in the timeline, or on **Locked Recordings**), with a reason and an optional end date; only the Super Admin unlocks. New permission `playback.lock`, which can be switched per user. **How:** table `recording_locks` (migration `c8f2d7a3b591`) holds periods per camera; `components/storage/locks.py` is the only place that says what is locked, and **every new way of deleting must ask it**: age and size limits, low disk space, all delete buttons, the sweep over the folders, the cleanup jobs, removed cameras, and once more the storage worker right before it deletes. If the locks can't be read, nothing is deleted. Locked video does not count towards size limits, still moves to other tiers, and a joined hour that a lock touches stays whole, with its events, snapshots and detections. Deleting something locked answers 409 with who locked it and why; Delete All names the cameras of which something stays; the drive alerts say how much space locks use. Somebody who can use the computer itself can still delete the files, and the page says so. Also: the activity log names the period of refused deletions, and **Delete All Recordings** is only shown to those who may use it. (`storage/locks.py`, `check_tier.py`, `tier_handler.py`, `low_space.py`, `jobs.py`, `orphaned_cameras.py`, `domains/camera/recorder.py`, `api/v1/locks.py`, `LockButton.tsx`, `LockDialog.tsx`, `LockedRecordings.tsx`)

- **2026-12-26 (`Users` / `Recordings` — Phase 5.24 part 1: the activity log says who did what):** **Settings → Activity Log** (Super Admin only) lists sign-ins, watched recordings, downloads, deletions and changes to cameras, users and settings, with user, address, time, camera names and result; refused and failed attempts too. Live view is not listed. **How:** `BaseAPIHandler.on_finish` adds an entry for every request that has a label in `components/webserver/audit_actions.py`; a route without a label or an explicit "not recorded" fails a test. `helpers/audit_log.py` saves in a thread of its own, so a slow or missing database never delays or breaks what somebody does; what can not be saved goes to `tns.log`. Watching is one entry per user and camera in 10 minutes. **Honest:** a user is only named after the sign-in was checked, because the `user` cookie can be set by anybody; the address is that of the connection, and what a proxy header claims is shown apart; passwords, tokens and request contents are never stored, for settings only the names of the changed fields. Entries can not be changed, and are removed by age only (90 days, 1 year, forever; default 1 year). New table `audit_log` (migration `a1c5e8d24b70`), `GET /audit`, `/audit/users`, `/audit/export`, `/audit/settings`. **Tests are kept away from the installed TNS:** they used its database, and one of them deleted all real recordings of the development PC on 24 December. `tests/isolation.py` now gives every test process a database and folders of its own, and refuses port 55432.

- **2026-12-26 (`ONVIF` — the encoder screen uses each camera's saved ONVIF port and login):** Settings → Stream Encoder (bitrate, resolution, fps, keyframe interval) ignored the ONVIF port and login saved for a camera. TNS writes them under `onvif: cameras: <id>:` (port/login only, no host; the ONVIF component reads the same key). But `list_onvif_devices_from_config` and `resolve_device_credentials_from_config` (`tns/helpers/onvif_encoder.py`) read `onvif: camera:` (singular), and the resolver also matched entries by host, which saved entries don't have. So the encoder screen always fell back to the RTSP login and guessed the port. That breaks on a direct camera with a separate ONVIF user (e.g. Hikvision) or a non-default ONVIF port, which is exactly what bitrate changes on direct cameras need. The existing test passed only because its fixture used the same wrong key. **Fix:** one merged view per camera (`_configured_onvif_targets`): host from the camera, port/HTTPS/login from `onvif.cameras` (the old singular key still read), `!secret` resolved. A channel without its own ONVIF entry joins its host's device, so an NVR stays one device and the topology role is unchanged. The resolver gained `login="device"|"onvif"`. The default `device` keeps every existing caller's login as before (camera login first; vendor HTTP APIs need it: the native GOP fix and the direct-camera channel lookup). The three ONVIF encoder endpoints (`api/v1/onvif.py` `_resolve_encoder_connection_args`) now use `onvif`; the native endpoint passes `device`. Checked read-only on this machine's config: NVR device now port 80 (was auto-probe), role nvr; direct camera standalone. Tests: `test_onvif_encoder.py` (fixture fixed to the real format with a TEST-NET host, +3: separate ONVIF login/port per caller, fallbacks, NVR with partial ONVIF entries stays one device), `test_onvif_api.py` (+1: endpoints pick the ONVIF vs device login from a real temp config); with `test_camera_control`, `test_device_tree`, `test_direct_cameras` and `test_direct_api`: 103 passed. Linux: same code, no OS-specific paths.

- **2026-12-25 (`Alerts` / `Live` — Phase 5.22 Stage 2, part 2: alerts within seconds, always true, and the PC stays awake):** Found while the user tried Stage 2. **Faster:** an unplugged camera keeps its connection for about 30 s, only its byte counter stops. TNS now reads the counters of go2rtc every 2 s, one request for all cameras (3 ms; `helpers/video_arrival.py`, `StreamHealthMonitor.listen`), and calls a camera silent after 10 s. The online counter changed 14 s and the bell 18 s after unplugging, before that it took about 2 minutes. A camera whose connection ends instead is still noticed by its missing recording (45 s). **Always true:** the bell and the messages have a book each (`AlertMonitor._books`). The bell closes an alert 30 s after the video is back and adds cameras that fail within a minute to the same alert. Messages keep the chosen delay (new: *Right away*) and the rule of 10 quiet minutes for what comes and goes. Before, one such camera kept "5 cameras offline" open for 10 minutes although all were back. Pages listen to the new event `alert/changed`; `alert/opened` and `alert/closed` still mean a message. **Sleep:** a PC that went to sleep recorded nothing and said nothing. TNS now holds `systemd-inhibit --what=idle:sleep` while a camera is switched on (`helpers/power.py`); it ends with TNS, and without systemd nothing changes. It cannot prevent the sleep of a closed lid: set `HandleLidSwitch=ignore` in `/etc/systemd/logind.conf`. The sleep itself is found by comparing `CLOCK_BOOTTIME` and `CLOCK_MONOTONIC`. **The sleep part has only been tried on Windows; on Linux it has unit tests only.** When it slept anyway (30 s or more) while cameras were recording, an alert says from when to when; a sleep with short breaks is one alert, and it stays until an administrator presses *Got it* (`POST /alerts/<id>/dismiss`). Cameras are not blamed for that time. **A page could interrupt a recording:** the list of cameras was loaded once and never followed the status, and a Live tile that believed a camera was offline ordered a restart, which cost about 5 s of video each time. The list now follows `*/camera/status`, is loaded again every 15 s and when the page gets the focus, and a retry that nobody pressed (`?automatic=true`) leaves cameras alone that are running (`retry_camera_domains`). **Also:** a camera that sends nothing for 60 s no longer counts as proof of a slow network; before, one unplugged camera next to one that lost a little video made TNS blame the network and could switch cameras to their sub stream. When **SD** is chosen in Live, the label of a camera without a sub stream explains on hover why it stays on HD. **Playback stopped for good near a sleep:** when a recorder survived the sleep, the pause ended up inside one piece, as a frame that lasted 605 s; skipping into it stopped the player, and playing up to it would have shown a still picture for ten minutes. New pieces are shortened when they contain a pause of more than 10 s (`cut_out_pauses` in `mp4_fmp4.py`, called by `FragmenterWork._handle_m4s`), so the next piece starts after a normal gap. Joined hours that exist already are cut at the pause while they are played (`_shorten_pauses`); the files are not changed. **Detection and connection are two things:** a camera whose sub stream failed was shown as disconnected although its main stream was recorded, and it was started again every two minutes, which interrupted the recording. It stays online now while its video is saved (`Camera._is_recorded`), and the bell says "detection gets no pictures" after a minute (`AlertKind.DETECTION_FAILING`, `receives_pictures`). **Warnings always name the cameras:** "2 cameras (Gate and Yard) offline", in alerts, banners, dialogs and the tooltip of the online counter (`describe` in `alerts.py`, `lib/helpers/cameraNames.ts`). `POST /provision/find-moved` returns the names of `unidentified` cameras instead of their number.

- **2026-12-25 (`Alerts` — Phase 5.22 Stage 2: TNS tells you before recordings are lost):** A **bell** in the top bar shows what is wrong now and what was wrong before (`components/header/AlertsMenu.tsx`). **Kinds:** camera offline, video being lost, camera not recorded although video arrives, recording drive almost full, and full. An alert opens once and closes once; what fails together within 15 s is one alert ("4 cameras offline"), what comes and goes is only called solved after 10 quiet minutes, and open alerts survive a restart without being sent again (`helpers/alerts.py`, pure logic). `helpers/alert_monitor.py` looks every 5 s and starts after the cameras. **Offline** means that no video was saved for the chosen time (default 1 minute; the message arrives after about 1.5–2 minutes), not that a process stopped; cameras that TNS could not even set up count too, and cameras that are switched off, idle or being edited do not. **Sent** through Telegram, Discord, Gotify and MQTT (`<base topic>/alerts`, JSON) where they are set up **and** ticked, and never for cameras with paused notifications; webhooks can use the events `alert/opened` and `alert/closed`. Existing recording notifications are unchanged. **Drives:** every drive that a camera records to is checked every 30 s; "almost full" is less than 5 % free (between 2 and 50 GB, or your own number), or less than 6 hours left at the rate of the last half hour (`helpers/disk_space.py`). Default is **Only warn me**; **Delete the oldest continuous recordings** deletes only what is needed, never the last hour, never event clips, never video that an event without a clip is played from, and only files in TNS's database (`components/storage/low_space.py`). Drives are told apart by device and named by their mount point. **Settings → Recording & Storage**, card **Alerts**, with a test message. **API:** `GET /api/v1/alerts` (`live.view`; users see their own cameras, only admins see drives), `GET/PUT /alerts/settings`, `POST /alerts/test` (admin). New table `alerts` (migration `b7d4e1f60a92`); closed alerts are deleted after 90 days. **Also fixed:** a camera that only records counted as online whenever its FFmpeg ran, also while that waited for a camera that is gone; the counter in the top bar said "3 / 5 online" with all cables out. Checked with fake cameras: one and four unplugged, back again, restart meanwhile, and a full drive. Tests: `test_alerts.py`, `test_alert_monitor.py`, `test_disk_space.py`, `test_low_space.py`, `test_alert_channels.py`, `api/v1/test_alerts.py`, `AlertsMenu.test.tsx`, `AlertSettingsCard.test.tsx`. `frontend/dist` is rebuilt. **Restart TNS to load it.**

- **2026-12-25 (`Recordings` / `Web server` — Phase 5.21 Stage 1, part 5: found while the user tried it):** **Pauses:** Python stops all threads while it cleans up its memory, and a full clean-up looks at every object. With TNS loaded that took 0.16–0.27 s, and longer when the system had moved the memory out of RAM; it fits a pause of 1.5 s seen in the test. `helpers/memory.py` now leaves out what is in memory after the start and what survives a slow clean-up (0.27 s before, 0.016 s after), and looks at everything again after a camera was unloaded and every tenth time. The hang recorder always reported 0.0 s for clean-ups, because the waiting thread runs before Python reports the end; fixed. The list of file types is read before the web server starts (it is the registry on Windows, and small files here). **One player:** a joined hour opened in the browser's own player and an hour in several files in the TNS player, with different buttons. Both now use `HlsVodPlayer`, which got speed, picture in picture, and buttons and menus in fullscreen; a damaged file still goes on over HLS at the same place. **Cards:** pictures, chips and buttons of recording cards are at the same height and place (`ContinuousRecordingCard.tsx`, `RecordingCard.tsx`, `RecordingCardLatest.tsx`). **Downloads:** the message and the button show the percentage, first of the conversion (`helpers/ffmpeg_progress.py`, `GET /recordings/continuous/<id>/download/progress`, `playback.export`), then of the download. A conversion was ended after 10 minutes in total, so H.265+ of 21 minutes could never finish on the CPU; now it ends after 10 minutes **without progress**. Closing the page ends FFmpeg within seconds (before: it went on to the end). **Live:** camera labels have a dark background, and the tile count for the HD hint only counts visible cameras. Tests: `test_memory.py`, `test_ffmpeg_progress.py`, `test_joining.py`, `test_recordings_continuous_and_delete.py`, `HlsVodPlayer.test.tsx`, `ContinuousRecordingsAndDelete.test.tsx`. `frontend/dist` is rebuilt.

- **2026-12-24 (`Playback` — Phase 5.21 Stage 1, part 4: playback gets past damaged pictures):** A picture that was damaged on its way from the camera stopped a recording for good, because the browser gives up and hls.js does not react. The player now goes on with the next complete picture after about 0.3 s, at the same speed, and says "Skipped a damaged part of the recording." (`setupDamageRecovery` in `hlsplayer/utils.ts`). An hour that plays as a plain file continues in the HLS player at the same place (`ContinuousRecordingCard.tsx`, `HlsVodPlayer.tsx` `startAt`). In the timeline the damaged camera waits until the others have caught up, and then plays in step again (`SyncManager.tsx`; the playlist is used instead of hls.js's current level, which is unknown while a player waits). Playback at 5× and 10× no longer stands still after a gap. **Limit:** a piece of the running hour that was cut off by a crash or power cut makes the player skip up to about 25 s; joining leaves such pieces out. Tests: `hlsUtils.test.ts`, `HlsVodPlayer.test.tsx`, `HlsPlayer.test.tsx`, `SyncManager.test.tsx`, `ContinuousRecordingsAndDelete.test.tsx`. `frontend/dist` is rebuilt. **Reload the page with Ctrl+F5 on the start page.**

- **2026-12-24 (`Web server` / `Live` — Phase 5.21 Stage 1, part 3: far fewer pauses, and a recorder that names the culprit):** One thread relays all live video, so every pause of the web server freezes all pictures. **Found and fixed:** (1) every file was fingerprinted and opened on that thread, and a virus scanner makes the first opening slow; files are now read by threads of their own (`send_file`, `NonBlockingFileHandler` in `static_file_handler.py`; also downloads, thumbnails and web pages). (2) Certificates were loaded again for every question to the local go2rtc, about 1 s each while Health was open. Opening all pages: 7.4 s of pauses before, 0.5 s after; the slowest of 135 answers 2.0 s before, 0.12 s after. (3) On Windows, `os.listdir` and `os.utime` keep Python's lock while they wait for the drive, so all of TNS stood still with it. Shared code uses `list_names`, `set_file_time` and `move_file` (`helpers/platform.py`) or `os.scandir` / `os.walk` instead; **please keep it that way on Linux too.** (4) The step of precedence for Python threads (`prefer_python_threads`) is **Windows only**: Linux shares the processors more evenly, and only administrators may change that. **The recorder** (`helpers/hang_watchdog.py`, files in `<config>/hang_dumps`) also notes pauses from 1 s in `short-stalls.txt`, sees when all of TNS stands still, and then writes CPU time, free memory, memory clean-ups, the stacks from that moment and the thread that was busy. That last part matters because Python stops its own list after 100 threads, and TNS has more. The 14–16 s freezes of 2026-12-23 and 24 were not seen again; point 3 fits them, but that cannot be proven afterwards (`DEBUG.md`). Tests: `test_static_file_handler.py`, `test_download.py`, `test_system.py`, `test_hang_watchdog.py` (with `standstill.py`), `test_platform.py`. **Restart TNS to load it.**

- **2026-12-24 (`Recording` — Phase 5.21 Stage 1, part 2: joined hours, downloads and clips keep all video, and times are right):** Reproduced with real FFmpeg, video was lost or misplaced when the pieces of an hour were joined: a piece that was saved late replaced the finished hour; after a change of format only the first part was kept; pauses were squeezed out, so everything after them had the wrong time; one damaged piece cost all that followed; a restarted recorder began at zero again and its frames were hidden; a download across a finished hour showed frozen pictures (100 s became 625 s). Pieces are now joined by their own header and clock (`domains/camera/joining.py`), a part ends where the recorder restarted, the format changed or nothing came for more than 10 s, finished files are never joined again, and **pieces are deleted only when the joined file holds every frame**. Exports of older events and time spans no longer contain the whole hour. The last piece of a recorder could be saved without its header when the next recorder had just started, and was unreadable; it now keeps its own header, and pieces from before are recovered when their hour is joined. **Times:** recordings were labelled up to 3 s too early, on a slow network up to 48 s. The time now comes from when a piece was finished, is corrected when three pieces over 15 s agree, and a joined file takes the time that most of its pieces agree on (`fragmenter_process.py`, `hourly_compactor.py` `_seconds_late`, `mp4_fmp4.py`). Checked against a clock inside the picture: 0.2–0.5 s. Video that earlier versions lost while joining cannot be restored. **Python 3.11** could not load `fragmenter.py`; fixed. Tests: `test_joining.py`, `test_fragmenter.py`, `test_mp4_fmp4.py`, `test_recording_files.py`, `test_hourly_compactor.py`. **Linux:** `-hls_fmp4_init_filename` stays relative (`init.mp4`, `init_sd.mp4`); joining needs nothing newer than FFmpeg 4.4 (Ubuntu 22.04). **Restart TNS to load it.**

- **2026-12-24 (`Recording` / `Live` — Phase 5.21 Stage 1, part 1: TNS notices lost video, says why, and can record the sub stream meanwhile):** On a slow network a camera looked connected while half of its frames were missing, and nothing said so. **Measured:** TNS compares the frames it saves with the rate the camera sends at, and checks a suspicion with a 6 s look at the camera's own clock through go2rtc (`helpers/stream_health.py` is pure logic, `domains/camera/stream_health.py` feeds it every 5 s). Less than 80 % of the frames for 60 s counts as losing video, 90 % for 3 minutes as complete again; idle and disabled cameras are not judged. Which cameras are affected tells the likely cause: one camera, one recorder, the network of this PC, its processor, or saving. **Shown** as a banner on Live and Recordings, a badge on the tile, and figures with advice in Settings → Health; `GET /api/v1/system/recording_quality` (`live.view`, without addresses). **Loses less:** a stopped recorder starts again after about 1 s and then up to 30 s apart (before: up to 35 s), FFprobe asks go2rtc instead of opening one more connection to the camera, Live **Auto** shows the sub stream of cameras that lose video (with **HD** selected, the banner suggests Auto), a decoder problem no longer stops the healthy recorder, and the first 2–4 s after a recorder start are kept (not for converted recordings). **Optional, default is warn only:** Settings → Recording & Storage, card **When the Network Is Too Slow** (`GET`/`PUT /api/v1/recording/slow_network`, admin): *Record the sub stream until the network recovers*, with *Always full quality* per camera. TNS switches one camera at a time and only as many as needed; a camera returns after about 10 good minutes, and later if that fails (`helpers/sub_stream_fallback.py`). Cameras without a sub stream are never switched, and each switch costs up to about 3 s. Sub stream files end in `_sd` with their own `init_sd.mp4`, so two picture sizes are never joined: an hour can consist of several files, shown as one card. Downloads and clips that mix sizes are encoded, all others are still copied. **Checked** on an isolated copy with five fake cameras behind a speed limit: 15 Mbps needed and 8 available: switched one by one, complete again within 3 minutes, all back afterwards. Tests: `test_stream_health.py` (helpers and camera), `test_sub_stream_fallback.py`, `test_sub_stream_switching.py`, `test_subprocess_watchdog.py`, `VideoLossBanner.test.tsx`, `SlowNetworkCard.test.tsx`. **Owed on-site:** quiet on a good network, a warning on the weak one. **Restart TNS to load it.**

- *Earlier change-history entries have been moved to [`.gsd/CHANGELOG_ARCHIVE.md`](CHANGELOG_ARCHIVE.md) to keep this session-loaded guide lean. Append new entries at the top; the archive holds the full older history.*
