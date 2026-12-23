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

- **2026-12-23 (`Live view` — the last-frame snapshot cache works again with login on):** Every live tile posts its settled frame to `POST /api/v1/camera/<id>/snapshot/cache` (`requires_permission: live.view`) so tiles and cards can show an instant poster. `uploadCachedSnapshot` (`components/player/liveplayer/LivePlayer.tsx`) used a bare `fetch` with no `Authorization` header. That only worked while login was off; since Phase 5.11 turned login on by default, every upload was refused (43 × `401 POST …/snapshot/cache` in the first 3 minutes after the 13:12 restart, 16 tiles), so the cache stopped updating and the log filled with failed-auth warnings. **Fix:** it now posts through `viseronAPI`, which adds the auth header and XSRF header and applies the 401 recovery; the unused `apiBaseUrl` parameter was dropped. The other two raw `fetch` callers (`CameraCard` snapshot, multipart MJPEG) use URLs that carry the camera access token, which those routes accept, so they are unaffected. Also on this machine: `logger.default_level` in the user's `config.yaml` changed from `debug` to `info` at the user's request (backup in the session scratchpad); log growth went from about 9 KB/s to about 15 B/s. Tests: `tests/components/player/LivePlayer.test.tsx` 15 passed (the upload and capture tests now assert the shared client is used); `tsc` and eslint clean; `dist/` rebuilt.

- **2026-12-23 (`Auth / UI` — no more random logouts or 'everything 401' after the 30-minute token refresh):** About 30 minutes after logging in, the browser could end up rejected on every API call (`Access token not valid` on every request in `tns.log`) and drop to the login page. It looked like a restart problem but wasn't: the same process that issued the token rejected it. **Cause (`tns.log`, 2026-12-23 12:01:55):** every refresh rotates the refresh token and revokes the old one. Three client paths could refresh at the same moment: `getToken` (a per-tab flag that stayed stuck `true` after one failed refresh, because the reset came after an `await` that threw), the websocket's own `authToken` call, and other tabs. Two rotations ran back to back (R1→R2→R3), so the stored `header.payload` and the httpOnly `signature_cookie` / refresh cookie could come from different rotations. The client only refreshes when its stored `expires_at` passes, and nothing handled a 401, so the tab kept sending a dead token for up to 30 minutes until the user re-logged in. A slow event loop (Windows under 16-camera load) widens the race window. **Fix (frontend only):** `lib/tokens.ts` `refreshTokens(rejectedToken?)` is the one refresh path. It is single-flight per tab and serialised across tabs with Web Locks (`tns-auth-token-refresh`, on secure origins; LAN http falls back to per tab). It re-checks the stored token after waiting, because another tab may already have refreshed; a refused refresh is accepted if another tab stored a newer token meanwhile; and it always resets, so one failure never blocks later refreshes. `AuthContext` gains a 401 response handler: a request whose token was rejected forces one refresh and is retried once (`_authRetried`). Login, token, logout, enabled, access-request and onboarding calls are exempt. If the refresh is refused, the server clears the cookies and the normal session-expired flow runs. `lib/websockets.ts` uses the same refresh: an `auth_failed` socket refreshes once, reconnects once (the retry socket gets no further retry), and tells a refused refresh (stop, `ERR_INVALID_AUTH`) from an unreachable server (keep retrying). Before, an unhandled refresh error inside the websocket's message handler could leave the connection promise pending forever. No server or API change; existing sessions keep working. Tests: `tests/lib/tokens.test.ts` (+7: shared refresh, recovery after failure, forced refresh, skip when already replaced, other-tab token, Web Locks), `tests/context/AuthContext.test.tsx` (+2: refresh and retry once, never loop), new `tests/lib/websocketsAuth.test.ts` (3); related suites green; `tsc` + eslint clean; `dist/` rebuilt. Linux: same client code; the race is rarer there only because the server answers faster.

- **2026-12-23 (`Live view / UI` — pages no longer stall for seconds: no blocking go2rtc call on the event loop):** On Windows, pages and the API took 1.5–12 s while the same build felt instant on Linux. A trivial endpoint (`/api/v1/auth/enabled`) answered in 8 ms most of the time but stalled 1.3–7.5 s; connecting took about 1 ms, so the delay was inside the server. py-spy on the Tornado thread showed `GET /api/v1/cameras` → `CamerasAPIHandler._attach_source_types` → `camera.as_dict()` → `live_stream_available` / `live_substream_available` → `Go2RTC.configured_cameras()` doing a synchronous `requests.get(go2rtc /api/streams)` **on the event loop, once or twice per camera per request**. That's up to 32 fresh HTTP connections per `/cameras` call with 16 cameras, and the UI calls it constantly. go2rtc itself answers in about 3 ms, but each call gives up and re-takes the GIL several times in a process with about 500 threads (8 active at a time: frame relay, fragmenters, ONVIF, YOLO), so every handoff waited behind CPU-bound threads and the waits added up to seconds. It was the largest TNS-attributable cost in a 20 s profile of the loop. **Fix (`components/go2rtc/__init__.py`):** `configured_cameras()` serves a shared cached stream list. Past `STREAMS_CACHE_TTL_SECONDS` (2 s), one background `tns_go2rtc_streams_refresh` thread refreshes it (single flight) and callers get the last list immediately. The list is loaded when go2rtc becomes ready (start/restart) and refreshed right after `sync_streams_live`, so a hot-added camera is live at once. A failed or malformed refresh keeps the previous list, so one bad call never makes every camera look offline; a dead go2rtc still returns `[]` without polling. **Measured on this box (16 cameras, live grid open):** `/api/v1/auth/enabled` median 8 ms / p90 22 ms / max 99 ms, `index.html` 7–10 ms (was 1.4–11.8 s). Tests: `test_native_go2rtc.py`, 4 new (32 reads → 1 HTTP call; stale list served while one background thread refreshes; failed refresh keeps the list; live sync refreshes for hot add) plus updated setup/restart call assertions; go2rtc suite 56 passed. Separate note: this machine's config has `logger: default_level: debug` (every component, including full ONVIF SOAP bodies, about 9 KB/s). Use `info` outside a debugging session. Linux: same code path; the per-call cost is lower there (fewer threads, cheaper GIL handoff), which is why it showed up mainly on Windows.

- **2026-12-23 (`Users` — Phase 5.11: three login roles with per-user switches, secure first run, operator PTZ):** **Secure first run (A0):** login is now always on. `webserver.auth` defaults to `AuthConfig()` when the key is missing, so old configs get login too. Only an explicit `webserver: auth: false` turns it off (lab/kiosk); the server logs a WARNING and Settings → Health shows an alert while it is set. A fresh install (no users) opens **Create Super Admin**. `POST /onboarding` is accepted from the TNS computer itself, checked by the socket address (`peer_is_local`), never by `X-Forwarded-For`, because Tornado runs with `xheaders=True`. A remote browser must enter the one-time **setup code**: format `XXXX-XXXX`, created at start, logged as a WARNING, saved to `<STORAGE_PATH>/setup_code.txt` and deleted once onboarding completes. Passwords need at least 8 characters with letters and digits (`auth.password_problem`, mirrored in `frontend/src/lib/passwordRules.ts`). Offline recovery: `python -m tns reset-admin [--username U] [--name N]` (`components/webserver/reset_admin.py`). It refuses while TNS is running, asks for the password twice, resets the only admin or creates a recovery admin, and never runs over the network. The stale `DEFAULT_CONFIG` (darknet, camera_1/camera_2 placeholders) is now a short comment-only template. **Roles:** `admin` = Super Admin, `write` = Live View + Playback, `read` = Live View Only. A new `components/webserver/permissions.py` is the single source, mirrored in `frontend/src/lib/permissions.ts`. Permissions: `live.view`, `live.alerts`, `live.people_count`, `live.ptz`, `live.snapshot`, `playback.view`, `playback.export`. Live View Only defaults to view/alerts/people_count/ptz. `User.permission_overrides = {grant, revoke}` toggles only PTZ, Live snapshot and Export (export needs playback). Missing overrides mean role defaults, so there is no migration. `as_dict()` returns the effective `permissions`. **Enforcement:** routes take a new `requires_permission`, checked before `requires_role`. Delete All/recording/continuous, people-counter reset, manual record, open server folder, `cameras/devices` and compreface `update_subjects` are now **Super Admin only** (Live + Playback could previously delete evidence). Downloads need `playback.export`. Recordings, events, HLS and timelapse GETs need `playback.view`; the people counter needs `live.people_count`. Websocket `subscribe_timespans` needs `playback.view`; `export_recording`, `export_snapshot`, `export_timespan` and `render_timelapse` need `playback.export` (new `require_permission` decorator). `/files` and `/file/<cam>/<key>` need `playback.view`. The exception is a `tw_*` tripwire snapshot under 10 minutes old, which needs only `live.alerts`, for the live pop-up. The per-camera `?access_token=` is refused for permission-gated content, because every live viewer receives it. `test_every_route_has_an_explicit_guard` fails if a future endpoint has no guard. A role, toggle or camera-assignment change revokes that user's login sessions (PATs kept) and logs at INFO. An empty `assigned_cameras` list is now stored as `None` (all cameras); before, it meant "none" in some checks but "all" in the UI. **Operator PTZ:** new `api/v1/ptz.py` (`GET presets`, `POST move|stop|preset|home`, all `live.ptz` + camera assignment). It reuses the ONVIF PTZ service and returns 404 when the camera has no PTZ, 502 when the camera rejects a command. `OperatorPtzController.tsx` is a hold-to-move pad: a move of at most 10 s plus stop on release. **UI:** `usePermissions()` replaces about 15 hand-written `role === "admin" || "write"` checks. Non-admins land on `/live`; Recordings/Events/Timelapse are behind `RequirePermission(playback.view)`; Cameras/Entities/Settings are admin-only. Users, Add User and Approve Request get an **Extra permissions** section. Fixed during tests: `auth_create` passed keyword arguments to `run_in_executor`, which made every Users-page create return 500 (now `functools.partial`). **Verification:** webserver suite 644 passed (new `test_permissions.py`, 30 tests; `test_onboarding.py::TestFirstRunSetup`; `test_reset_admin.py`). Frontend: new permissions/usePermissions/ExtraPermissions/OperatorPtzController tests. Linux: same code path, no OS-specific behaviour; `reset-admin`'s running check uses the same `tns_is_running` port probe on both platforms.

- **2026-12-23 (`Live view` — tripwire snapshot pop-up on the camera's own tile):** Each saved crossing now shows **the same evidence JPEG that Recordings lists** as a card on that camera's tile (grid, custom layouts, fullscreen, MJPEG player). Backend: `TripwireCrossingEventData` adds `snapshot_url` (built with `to_files_url("", path)` with no subpath; the browser adds `BASE_PATH`), `filename` and `seq`. `_write_snapshot` returns the first saved path, and the notice is still sent after the file is written with `store=False`. Crossings with no saved file carry `snapshot_url: null` and show no card. Frontend `TripwireSnapshotOverlay.tsx`: one subscription per mounted tile, released on unmount; newest on top; at most 3 cards plus a `+N` chip (click to dismiss all); queue capped at 20. Each card has its own 5 s timer that pauses while the mouse is over the stack, and a ✕. Clicking a card enlarges it inside the tile. Events arriving while the tab is hidden are dropped. It sits top-left, clear of the camera name (top-right) and the controls (bottom), and stops mouse events so zoom/pan isn't triggered. It needs `live.alerts` (all three roles). A per-camera **Tripwire snapshot pop-ups** switch in the player menu (`tripwirePopupMap`, default on) turns it off. Tests: `TripwireSnapshotOverlay.test.tsx` (9: auto-close, ✕, burst 5 → 3 + "+2" draining, hover pause, enlarge, other camera / no file ignored, hidden tab, switched off / no permission → no subscription, unmount cleanup) and the extended `test_tripwire_capture.py` notice tests.

- **2026-12-23 (`Live view` — grid presets no longer crop the picture):** `video-rtc.js` forced `object-fit: cover` on every live tile. That is fine when the tile has the camera's shape (2x2, 4x4, 8x8 on a 16:9 screen), but the 4x2 / 8x4 / 16x8 / 32x16 matrices (8/32/128/512) give tiles of about 0.9:1 for a 16:9 camera, so **about half of every picture was cut off**. The 8x6 matrix lost a quarter, and the custom layouts (`3plus1`, `lshape`, `square_center`, `2plus1`) lost even more. New `chooseObjectFit(box, media)`: fill (`cover`) only when that trims at most `MAX_COVER_CROP` (8%), otherwise `contain` with black bars. The decision is re-evaluated on `loadedmetadata`/`resize` and by a `ResizeObserver` on the element (disconnected in `_teardownObservers`). A `fit="contain|cover"` attribute forces either. The MJPEG fallback uses the same rule (`useAdaptiveObjectFit`). The dead `objectFit: cover` styles on the grid wrappers and the `Live.tsx` player style were removed, and the tile backgrounds behind the picture are black. Digital zoom is unaffected (it uses its own transform). Tests: `videoFit.test.ts` (each numeric tier stays within the crop limit, custom slots → contain, the attribute forces fit).

- **2026-12-23 (`Recordings` — downloads honour the chosen file type; instant path checks the file's real codec):** Every continuous-recording download came out as `.mp4`, whatever was picked. The menu's four options (Stream Copy / H.264 / H.265 / H.265+) are codecs, and `prepare_continuous_download` always muxed `-f mp4`, forced a `.mp4` filename and sent `Content-Type: video/mp4`. Separately, the zero-CPU "instant" path compared the request with the camera's *current* config (`stored_format`) and not with the file. After a recording-format change it could serve the original under the wrong label (e.g. HEVC bytes named `_h264.mp4`), and on a copy-mode H.264 camera it re-encoded H.264→H.264 for no gain. **Fix:** new `DOWNLOAD_CONTAINER_PRESETS` registry in `helpers/recording_config.py` (`mp4`/`mkv`/`ts`/`avi`: muxer, extension, MIME, extra args, `supports_hevc`; default `mp4`). `hourly_compactor.py` takes `container`, builds muxer args from the preset, strips the MP4-only `-tag:v hvc1` for other containers, and names/types the file from the preset (`ContinuousDownloadArtifact.content_type`). New `_probe_video_codec` (ffprobe, 5 s timeout): the stored file is served directly only for an MP4 request when it already is the requested codec (copy; h264 for H.264; hevc for H.265; hevc + config for H.265+, which probing can't tell apart). A failed probe falls back to transcoding. HEVC into AVI (re-encode or stream copy) raises `ValueError` → API **400** with the reason. API: optional `container` query arg (default `mp4`, so old clients are unchanged). **UI (`ContinuousRecordingCard.tsx`):** a "File type" toggle (MP4 / MKV / TS / AVI) above the codec list. AVI disables the HEVC options. The codec option is relabelled "H.264" so it no longer reads like a file type. Server error reasons are shown from blob error responses. Tests: compactor container/muxer/extension, hvc1 stripping, AVI rejection, probe-vs-config instant path, copy→mkv remux; API mkv/avi/400 cases; 7-modes e2e now mocks the probe; frontend toggle + AVI disable. `dist/` rebuilt.

- **2026-12-22 (`Tripwire` — no phantom crossing when a cut-off box becomes a full body):** Reviewing ch14 at 5 fps: single walkers are all correct (feet on the line, IN green / OUT red). A group of 3 walking out was counted 1 IN + 3 OUT. The IN snapshot boxed only a man's upper body at the doorway (legs hidden behind the person in front), far from the line. Replaying the recorded footage through YOLO + `TripwireTracker` at all five 5 fps sampling phases gave exactly 3 OUT, and showed the cause: an upper-body-only track (h≈0.22) on the far side, lost for a few frames, whose speed gate had grown to reach a full-body walker (h≈0.49) across the line. Only the 2.0 height-ratio check stopped the match, and live boxes differ slightly. The cut-off box's "feet" (really the waist) jumping to real feet looked like a crossing. Fix in `object_detector/tripwire.py`: a box suddenly taller than `1/OCCLUSION_HEIGHT_RATIO` × the track's usual height marks `feet_revealed`. The side is re-anchored on the full box without counting, and the height EMA snaps to the new height. Gradual growth from walking toward the camera is unaffected. Tests: `test_track_born_on_cut_off_box_does_not_count_when_legs_appear`, `test_lost_cut_off_track_jumping_to_full_body_does_not_count` (both fail without the fix), `test_person_walking_toward_camera_still_counts`; object_detector 133 passed. Also noted: running offline CPU YOLO replays on the TNS host itself caused 4–16 s infer / 11 s preproc spikes on live cameras; there were none before or after.

- **2026-12-22 (`Live view` — HD decoder budget, watchdog keeps recovering unfocused windows, quiet startup decoder noise):** On-site with **Stream: HD** in a 16-grid, 8 tiles played and 8 sat on Loading regardless of codec (H.265 and H.264 alike), and the playing ones froze after a few seconds. Switching tabs released and re-acquired the browser's hardware video decoders, which is why each switch briefly played smoothly. **HD decoder budget (`streamUtils.ts` `HD_GRID_MAX_TILES = 4` / `exceedsHdDecoderBudget`, replacing `HIGH_DENSITY_FORCE_SUB_TILES = 64`):** explicit HD (global or per camera) is honoured on up to 4 tiles; larger grids show SD with an info toast, and a fullscreen or digitally zoomed tile still gets the main stream (iVMS/SmartPSS "decoding resources insufficient → sub stream" behaviour). The heavy-load warning toast is gone. **Watchdog (`video-rtc.js`):** stall/feed recovery stood down whenever the window lacked focus (`document.hasFocus()`), so tiles that froze while the operator worked in another app, or with TNS on a second monitor or video wall, were never recovered; only `document.hidden` stands it down now. **FFmpeg log noise (`components/ffmpeg/pipe.py` `startup_decode_level_func`):** `[h264|hevc @ …]` decoder messages in the first `STARTUP_DECODE_GRACE_SECONDS` (15 s) after a pipeline starts are DEBUG (decoder joining mid-picture before the first keyframe; on-site ch13 logged 22 such ERROR lines at startup only); later decoder errors stay ERROR. Tests: `videoRtcLifecycle.test.ts` +2, `LiveGrid.test.tsx` HD-in-16-grid expectations, `test_pipe.py` +1. `dist/` rebuilt.

- **2026-12-22 (`Tripwire` — no double count when someone walks in front of a crosser):** Checked live at 5 fps: snapshots now show the crosser's feet on the line, IN green / OUT red. Replaying the recorded ch14 footage through YOLO + `TripwireTracker` matched the live crossings 1:1 except one extra IN, the same woman counted twice 0.7 s apart. Her feet hovered at the jitter-band edge just as a man walked in front of her: covering her legs cut her box short from the bottom, so the bottom-centre "feet" jumped back across the line and then down again. **Fix (`tripwire.py`):** each track keeps an EMA of its box height (`_HEIGHT_EMA_ALPHA` 0.3). A box shorter than `OCCLUSION_HEIGHT_RATIO` (0.8) × that height marks the feet as hidden, and the side state holds (no anchor move), so the real crossing still counts once the feet reappear. The EMA adapts in about 2 frames, so lasting changes are followed. Also, `TRACK_RECROSS_COOLDOWN_SEC` (1.0): one track never counts twice within 1 s. Separately observed: at the old 1 fps the scale-aware match gate (2.5 body heights/s × dt + 0.5) is ~3 body heights, so tracks swapped between nearby people and produced opposite-direction pairs; at 5 fps the gate is ~1 body height. Tests: `test_feet_hidden_by_passer_by_does_not_double_count` and `test_one_track_never_counts_twice_within_cooldown` (both verified to fail without the fix); object_detector suite 130 passed.

- **2026-12-22 (`NVR` — raising a scanner's fps now takes effect on hot reload):** ch14 YOLO was saved at 5 fps, but after the camera reload the NVR logged `FPS for object_detector is too high, highest possible FPS is 1.0` and analysis decode stayed at 1 fps. Cause: `FrameIntervalCalculator` capped each scanner's fps at `camera.output_fps`. That value is itself derived from the scanners (`calculate_output_fps` = max scanner fps), so on a hot reload it still held the previous setting and pinned any increase to the old value; only a full restart (where `output_fps` starts at the stream fps) worked. **Fix:** new `AbstractCamera.source_fps` (default = `output_fps`; ffmpeg/gstreamer return the decoded source `stream.fps`, falling back to `output_fps` when unknown). `NVR._scanner_fps_ceiling()` validates it and caps scanners at it. Lowering fps and the source-fps cap behave as before. Tests: `TestNVRScannerFpsCeiling` (raise after reload, cap at source, unknown-source fallback); nvr/ffmpeg/gstreamer/camera suites 414 passed.

- **2026-12-22 (`Recordings` — Delete All no longer freezes the server; purges run without stopping cameras; hang-dump watchdog):** **Incident:** a Delete All at 17:43 froze the whole TNS process at 17:45 (UI showed every camera offline, no logging, Tornado unresponsive, recording stopped). A py-spy dump showed one FFmpeg log-pipe thread stuck in `FileHandler.flush` on `tns.log` while holding the logging lock (7 threads queued on it) and two fragmenter threads inside `psutil.Process.open_files()`. Cause: the purge deleted each camera's live `index.m3u8`, so `_get_mp4_files_to_fragment` fell back to `psutil.Process.open_files()` on every FFmpeg process; on Windows that call can hang in `NtQueryObject` while holding the kernel lock of a file object FFmpeg inherited from TNS (`tns.log`), so the next log write blocked forever and every thread that logs froze. **Fix 1 (`domains/camera/fragmenter_process.py`):** `psutil` removed from the fragmenter. Finished segments come from `index.m3u8` as before; without a playlist, `_finished_by_quiet_period` treats every file but the newest as closed, and the newest once it has been quiet for `SEGMENT_QUIET_SECONDS` (30 s). **Fix 2 (`api/v1/recordings.py`, `domains/camera/recorder.py`) — production VMS semantics:** a purge no longer pauses/restarts camera pipelines (it used to stop and stagger-restart every camera). Only in-progress event clips are closed and new ones held (`nvr.begin/end_recording_purge`); continuous writers, live view and analysis keep running. Rows are deleted first; the folder sweep (`wipe_camera_media_directories(before=cutoff, include_live_writer_dirs=False)`) skips the live writer folder (`init.mp4`, `index.m3u8`, open segment) and keeps files written after the purge cutoff. The UI purge notice now fires after the sweep. `pause/resume_recording_writers` stay on the camera classes but are no longer called by purges. **Fix 3 (`helpers/hang_watchdog.py`, webserver):** `HangWatchdog` pings the Tornado asyncio loop; if it does not answer for `TNS_HANG_WATCHDOG_SEC` (default 15 s, 0 disables) it writes a `faulthandler` all-thread dump to `<config>/hang_dumps/hang-*.txt` (newest 5 kept) before logging, once per stall. Tests: `test_purge_no_pause.py` (7, incl. 0/1/N cameras), `test_hang_watchdog.py` (10), `test_fragmenter_native.py` psutil tests replaced with quiet-period tests. **Follow-up (locked files):** on Windows any reader that opened a file without `FILE_SHARE_DELETE` (playback, thumbnail/clip FFmpeg) blocks deletion; such files were left as orphans with their rows gone (seen on-site: one ch14 chunk, WinError 32). `_safe_remove_file` now queues them (`retry_pending_file_removals`, cap `MAX_PENDING_REMOVALS`), and a purge schedules retries off the loop at `PENDING_REMOVAL_RETRY_DELAYS` (10 s/60 s/300 s); the purge result reports `pending_locked_files` when any are waiting. Tests +2. No new dependency; `py-spy` was installed only into the dev venv for the diagnosis.

- *Earlier change-history entries have been moved to [`.gsd/CHANGELOG_ARCHIVE.md`](CHANGELOG_ARCHIVE.md) to keep this session-loaded guide lean. Append new entries at the top; the archive holds the full older history.*
