---
platform: linux
supported_targets:
  - Ubuntu 22.04 LTS (Jammy)
  - Ubuntu 24.04 LTS (Noble)
  - Debian-based x86_64 & aarch64 workstations/servers
updated: 2026-12-11T12:15:00+05:30
synced_through: Post-Phase 5 Item 46
---

# TNS Surveillance — Linux Native Guide (GSD Reference)

> **Purpose:** Authoritative, living GSD reference for running, developing, testing, troubleshooting, and packaging **TNS Surveillance** natively on Linux (zero Docker, zero Nginx, zero s6-overlay).
>
> **Mandatory Sync Rule (`.gemini/rules/viseron-native.md`):**
> - Every agent/developer session starting on Linux MUST read this file alongside `.gsd/STATE.md`, `.gsd/POST_PHASE_5_CHANGES.md`, and `.gsd/LINUX_VERIFICATION.md`.
> - Every future code, component, dependency, API, UI, or runtime change MUST update this file in the same commit as `.gsd/POST_PHASE_5_CHANGES.md` and `.gsd/WINDOWS_GUIDE.md`.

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

### 1.4 Python Virtualenv & All Component Dependencies
From the unified repo root (`tns/`):

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip wheel

# Core + AI/protocol dependencies
pip install -r viseron/requirements.txt

# Required extras NOT listed in upstream requirements.txt (OpenCV, ONVIF zeep fallback, CompreFace SDK):
pip install opencv-python opencv-contrib-python zeep compreface-sdk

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
| External PostgreSQL DB (bypasses managed PG) | *(unset — uses managed PG on `55432`)* | `POSTGRES_DATABASE_URL` |
| Managed PostgreSQL port | `55432` (avoids host PG `5432` collision) | `TNS_PG_PORT` |
| Upstream `go2rtc` WS proxy URL | `ws://127.0.0.1:1984/api/ws` | `TNS_GO2RTC_WS_URL` |
| Disable built-in self-restart supervisor | *(unset — supervisor enabled)* | `TNS_NO_SUPERVISOR=1` (use with `systemd`) |

> **Linux Path Gotchas:**
> 1. **Avoid `/config` and `/segments` on `/`:** `platform.py` treats existing `/config` or `/segments` directories on POSIX as container-mode paths. Keep them absent or set `TNS_CONFIG_DIR` and `TNS_DATA_DIR` explicitly.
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
- **Signals & Hot Reload (`viseron/tns/__main__.py`):**
  - `SIGTERM` / `SIGINT` trigger graceful shutdown.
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
| **Local AI (Default)** | `yolo` | Requires `ultralytics`, `torch`, `torchvision` (`x86_64`/`aarch64`). Auto-downloads `yolov8n.pt` (CPU or NVIDIA CUDA). Recommended default AI detector (`[DECISION-007]`). |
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

## 5. Implemented TNS Surveillance Features (Through Phase 5.9)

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

- **2026-12-11 (`Post-Phase 5 Item 48` — Eliminate `[Errno 24] inotify instance limit reached` on 16+ Camera/NVR Setups):** Added `TierObserverManager` + `_CategoryDispatchHandler` (`tier_handler.py`, `storage/__init__.py`) sharing one `watchdog` `Observer` per parent subcategory directory (`os.path.dirname(self._path)`, `<=8` total Linux `inotify` instances across 19–64+ cameras instead of `8 × N_cameras`), added `EMFILE`/`ENOSPC`/`ENOMEM` automatic fallback to `PollingObserverVFS`, idempotent signal/thread cleanup in `_stop_observer()`, and partial-failure rollback in `Storage.create_tier_handlers()` / `stop_tier_handlers()`.
- **2026-12-11 (`Post-Phase 5 Item 47` — Cross-Subnet Unicast WS-Discovery, HTTP `/onvif/device_service` Fallback & Target Subnet UI):** Added unicast UDP `3702` + bounded TCP/HTTP `GetSystemDateAndTime` ONVIF fallback (`parse_discovery_subnets`, `_collect_auto_subnet_cidrs`, `collect_configured_camera_hosts`, `_probe_http_onvif_fallback`) in `onvif_discovery.py` and `subnets`/`hint_hosts` support in `OnvifAPIHandler.discover()` (`api/v1/onvif.py`), plus **Target Subnet / IP (optional)** inputs and automatic host-IP hint forwarding in `AddNvrDialog.tsx` and `AddCameraDialog.tsx` (`viseron/frontend/dist/` rebuilt; verified live discovering `22` devices across `192.168.10.0/24` and `192.168.11.0/24`, including dual-IP `CP-VNR-3216` at `.75`).
- **2026-12-11 (`Post-Phase 5 Item 46` — Fix ONVIF LAN Scan Discovering Only 1 Device):** Replaced `ONVIFDiscovery`'s single `tds:Device` / single-NIC probe with `_discover_ws_devices()` (`viseron/tns/helpers/onvif_discovery.py`) probing `dn:NetworkVideoTransmitter`, `tds:Device`, and untyped `<tns:Probe/>` across all active non-loopback IPv4 interfaces (`psutil.net_if_addrs` + `selectors`), filtering out non-ONVIF WSD printers/PCs (`wprt:`, `wscn:`, `pub:Computer`, `wsdp:Device`), prioritizing responder IPv4 XAddrs ahead of `169.254.x.x`/`fe80::`, and ignoring `"(none)"` hostnames (verified live on Linux LAN: `4` ONVIF devices vs `1` printer before).

- **2026-12-10 (`Post-Phase 5 Item 45` — Fix ONVIF Event Loop Reload Crash, Stub-PTZ 500/400 Spam & Aborted Live Proxy Warnings):** Moved `ONVIF.initialize()` before `loop.run_until_complete()` (plus worker-thread fallback if already inside a running loop) in `onvif/__init__.py` and reset `camera.ptz_support = None` in `unload()` / error paths; rejected zero-capability stub `PTZ000` nodes in `PTZ.initialize()` (`ptz.py`) and returned `[]` on `PTZNotSupported` in `get_presets()`; added `retry: false` on `useGetPtzNodes`, gated `useGetPtzPresets` on `supportsPresets`, and hid dead PTZ FABs in `OnvifPtzController.tsx`; downgraded aborted WS handshakes (`self._closed` / `ConnectionAbortedError`) to `DEBUG` in `live_proxy_handler.py` (`viseron/frontend/dist/` rebuilt).
- **2026-12-10 (`Post-Phase 5 Item 44` — Linux GSD Consolidation & Windows-to-Linux Debugging Playbook):** Audited all sessions and commits from `origin/linux` (`77a9354`, 2026-12-08) through `b90270b` (2026-12-10); added full pull-sync workflow, `xdg-utils`/`zenity` apt deps, Section 7 Windows-solved debugging playbook (`LINUX_GUIDE.md`), expanded master debug log (`DEBUG.md`), and Phase 5.7–5.9 + Items 33–43 test suites (`LINUX_VERIFICATION.md`).

- **2026-12-10 (`Post-Phase 5 Item 43` — Unify Camera Cards on TNS Compact Dark UI):** Removed Viseron's legacy `compact = false` fallbacks (`CardContent` header, full-width uptime banner, and `CardActionButton.tsx` `RECORDINGS`/`EDIT CONFIG` text buttons) from `CameraCard.tsx`, `CameraUptime.tsx`, and `FailedCameraCard.tsx`; unified `FailedCameraCard` onto the 16:9 dark overlay + icon-only bottom toolbar matching healthy/idle camera cards across both `Show Cameras` and `Show NVR / DVR` regardless of channel count (`viseron/frontend/dist/` rebuilt).
- **2026-12-10 (`Post-Phase 5 Item 42` — Prevent Cascading Reload Re-Setup of Removed Components):** Updated `_handle_removed_components()`, `_reload_config()`, and `_apply_setup_plan()` (`reload.py`) to strip all `diff.get_removed_components()` from `plan.components` / `plan.domain_components` and filter `domains_only=True` targets to components present in `new_config`, fixing `required key not provided @ data['background_subtractor']. Got None` and `@ data['nvr']. Got None` `Setup Errors` after removing all cameras.
- **2026-12-10 (`Post-Phase 5 Item 41` — Fix Add Dialog Reopen on Empty-to-Populated Transition, FFprobe `FPS: 0` fallback, and Unconfigured `0x0` ONVIF Substream Selection):** Rendered `<AddCameraDialog>` and `<AddNvrDialog>` once outside `Cameras.tsx` empty/loading/grid branches and switched submission to `await mutateAsync(...)` so dialogs never stay open/reappear after adding channels from an empty state; added `r_frame_rate` fallback in `FFprobe.stream_information()` (`stream.py`) when RTSP streams report `avg_frame_rate="0/1"`; updated `_select_main_and_substream()` (`onvif_discovery.py`) to prefer active configured substreams (`width*height > 0` or `bitrate/fps > 0`) over disabled `0x0 / 0fps / 0kbps` `SubStream2` profiles (`viseron/frontend/dist/` rebuilt).
- **2026-12-10 (`Post-Phase 5 Item 40` — Fix ONVIF `GetOSDs` Channel Name Sync for Echoed OSD Tokens):** Updated `_fetch_osd_names()` and `_extract_osd_text()` (`onvif_discovery.py`) to fall back to non-foreign OSD references returned by scoped `GetOSDs(ConfigurationToken=...)` calls so NVR firmwares (verified live on `CPPLUS CP-VNR-3216`) that set `VideoSourceConfigurationToken` to `osd.token` (`00101` vs `00100`) still populate real channel names (`TRANING ENTRY`, `WASH ROOM ENTRY`, etc.) without accepting foreign-channel OSDs.
- **2026-12-10 (`Post-Phase 5 Item 39` — Fix `"Waiting for cameras to register"` After Removing All Cameras):** Updated `unload_component()` (`tns/components/__init__.py`) to emit `EVENT_COMPONENT_SETUP_STATUS` (`status="unloaded"`) after clearing loaded/failed components, and updated `ViseronContext.tsx` to also subscribe to `domain/unregistered/*` with a monotonic sequence guard (`statusSeqRef`) so removing all cameras immediately clears stale `setupStatus` and shows the empty add-camera state without needing a browser refresh (`viseron/frontend/dist/` rebuilt).
- **2026-12-10 (`Post-Phase 5 Item 38` — Fix Reload Config Ordering for Option C, `TierHandler` `.tmp.<pid>.<tid>` Crash Loop, and Non-PTZ ONVIF Error Spam):** Updated `_reload_config()` and `retry_camera_domains()` (`reload.py`) to publish `vis.set_config(new_config)` before `_apply_setup_plan()` so switching to `Off (Live View Only)` transitions cameras to `view_first_idle` immediately rather than reading stale `background_subtractor` config; updated `_is_temp_staging_file()` & `_on_created()` (`tier_handler.py`) to ignore `*.tmp` / `*.tmp.<pid>.<tid>` staging files and catch `FileNotFoundError`; added `PTZNotSupportedError` (`onvif/ptz.py`, `onvif/__init__.py`) so non-PTZ NVR channels skip PTZ at `DEBUG` instead of logging `'NoneType' ... 'token'` errors.
- **2026-12-10 (`Phase 5.9` — Multi-Channel NVR Scalability, Option C View-First Smart Idle & Everything Off by Default):** Implemented lazy `get_engine()` (`10/90`) & bounded `get_worker_engine()` (`2/5`) DB pools (`const.py`), in-process `FragmenterThreadPoolWorker` + lazy `_log_pipe_ffmpeg` (`fragmenter.py`), in-process `run_frame_reader_thread` (`frame_reader.py`), max-3 per-host `acquire_host_slot()` RTSP throttle (`rtsp_throttle.py`, `stream.py`, `nvr_presets.py` with `<=3.0s` cap for `>8`ch probes), shared password-digest-keyed `ONVIFClient` + WSDL cache + clean `ThreadWatchDog` teardown (`onvif/__init__.py`); added Option C `view_first_idle` lifecycle & `Stream(..., lazy_probe=True)` / `ensure_probed()` (`domains/camera/__init__.py`, `ffmpeg/camera.py`, `nvr.py`, `system.py`), zero-burst `GET /snapshot` + `POST /api/v1/camera/<id>/snapshot/cache` (`api/v1/camera.py`), and Everything Off by Default across `cameras.py` (`substream_path`), `nvr.py`, `_default_global_profile()` & `_apply_mode_preset_to_profile()` (`recording_config.py`); updated `CameraCard`, `LivePlayer`, `CustomControls`, `EditCredentialsDialog`, `Health`, `AddCameraDialog`, `AddNvrDialog`, and `RecordingSettings` + full backend/frontend test coverage (`viseron/frontend/dist/` rebuilt).
- **2026-12-09 (`Post-Phase 5 Item 36` — Per-Section Bottom-Right "Remove All Cameras" & Empty-Section Config Pruning):** Added admin-only bottom-right **Remove All Cameras (N)** / **Remove All NVR / DVR Cameras (N)** button with confirm dialog in both `Show Cameras` and `Show NVR / DVR` sections on `Cameras.tsx`, and hardened `remove_cameras_from_config()` (`cameras.py`) to prune empty `ffmpeg`/`nvr`/`onvif`/detector/`go2rtc.streams` sections when all cameras are removed (`viseron/frontend/dist/` rebuilt).
- **2026-12-09 (`Post-Phase 5 Item 35` — Safe Log Rollover, Pre-Logging Orphan Cleanup & Windows Job Object / `dev.mjs` Graceful Shutdown):** Added `SafeRotatingFileHandler` (`logs.py`) to tolerate `PermissionError` on rollover, moved `kill_zombie_processes()` before `enable_logging()` (`__main__.py`) with `psutil.wait_procs` handle release (and Windows-only Job Object / orphan process matching + graceful `scripts/dev.mjs` `Ctrl+C`; POSIX behavior preserved cleanly with no-op Windows guards).
- **2026-12-09 (`Phase 5.8` — ONVIF UX Polish, Channel Ordering/OSD Names, Exclusive Mode & Explicit Probing):** Sorted `discover_onvif_devices()` numerically by IP/port (`onvif_discovery.py`); filtered out `video_source_token=None` bogus profiles, grouped by `video_source_token` before natural numeric channel ordering, ranked `Main`/`Sub` hints ahead of `0x0` pixel size, and extracted `GetOSDs` `channel_name` + `rtsp_port`; added explicit `channel_paths` probing and optional `path_template` in `nvr_presets.py` & `nvr.py`; updated `AddNvrDialog` and `AddCameraDialog` with exclusive `ONVIF` vs `Manual RTSP` mode, searchable `Autocomplete` selectors, full device/profile sync, OSD channel names, `Search Channels`, and aligned action toolbars (`viseron/frontend/dist/` rebuilt).
- **2026-12-08 (`Post-Phase 5 Item 33` — Prevent Unresolved `!secret` Safe Mode & Order Safe-Mode Startup):** Added `_find_unresolved_secrets()` validation in `ComponentsAPIHandler.update_component()` (`components.py`) rejecting unresolved `!secret` tags with HTTP `400` before modifying `config.yaml`, replaced `!secret` placeholders in 6 component starter `yaml_template` defaults (`registry.py`: `compreface`, `discord`, `gotify`, `mqtt`, `onvif`, `telegram`) with safe literal placeholders, and ordered `storage` before `webserver` in `activate_safe_mode()` (`tns/components/__init__.py`) to prevent `KeyError: 'storage'` on reconnect.
- **2026-12-08 (`Phase 5.7` — ONVIF Discovery, Stream-Through-ONVIF & Global Enablement):** Added `tns/helpers/onvif_discovery.py` (UDP `3702` WS-Discovery, auto-port `[80, 8000, 8080, 8899]` probing, `CacheMode.MEM` RTSP profile extraction + Digest fallback, NVR multi-channel grouping, `!secret`-safe config upsert), hardened `onvif/__init__.py` hot-reload attachment/error isolation, added `/api/v1/onvif/discover`, `/api/v1/onvif/profiles`, `/api/v1/onvif/enable-all` (`onvif.py`), defaulted `enable_onvif: true` & `onvif_port: "auto"` in `cameras.py` and `nvr.py` (with per-channel RTSP overrides), and updated `AddCameraDialog`, `AddNvrDialog`, and `Cameras` 1-click `"Enable ONVIF"` toolbar button (`viseron/frontend/dist/` rebuilt).

- **2026-12-05 (`Phase 1`–`Phase 5.6` + Post-Phase 5 items 1–17):** Initial canonical Linux guide consolidated covering native Tornado `:8888`, `go2rtc` `:1984`, managed PostgreSQL `55432`, all 25 components, Phase 5 UX port, Phase 5.5 multi-vendor NVR/DVR bulk import & non-disruptive hot-add, Phase 5.6 Recording/Storage Directory/Playback Settings, and `.gsd/LINUX_VERIFICATION.md` gate.
- **2026-12-08 (`Post-Phase 5 Item 31`):** Added `DELETE /api/v1/cameras/remove?identifiers=...` + bottom-right trash button with confirm dialog on camera / failed-camera cards (NVR cards can remove all channels); corrected mismatched NVR channel passwords in config (`viseron/frontend/dist/` rebuilt).
- **2026-12-08 (`Post-Phase 5 Item 30`):** Disabled playback on the actively recording in-progress Live Hour (`in_progress` flag in `get_continuous_recordings()` + non-clickable `"Recording in progress"` overlay & disabled `"Recording..."` button in `ContinuousRecordingCard.tsx`); added `GET /api/v1/recordings/continuous/<cam>/download?start_timestamp=...&end_timestamp=...&format=<copy|mp4|h265|h265_plus>` (zero-CPU direct stream when matching recorded format, FFmpeg transcode using `RECORDING_FORMAT_PRESETS` otherwise) and replaced `"Download MP4"` with a 4-format `"Download"` dropdown menu in the player dialog (`viseron/frontend/dist/` rebuilt).
- **2026-12-08 (`Post-Phase 5 Item 29`):** Removed inline video player from `/#/recordings` overview cards so clicking any card opens `/recordings/<camera>` directly; removed `24/7: <retention>` chip from `RecordingModeBanner` and `24/7: <size>` labels from `RecordingCardLatest`; scoped `RecordingTypeFilter` to specific camera recordings pages only (`viseron/frontend/dist/` rebuilt).
- **2026-12-08 (`Post-Phase 5 Item 28`):** Added automatic hourly single-file `.mp4` compactor (`hourly_compactor.py` + `Storage` 5-min/startup scheduler merging completed hours into `YYYY-MM-DD_HH-00.mp4` via zero-CPU `-c copy` and deleting tiny 5s chunks); removed `create_event_clip` side-effect from `recording_format`; added `RecordingTypeFilter` (`All`, `24/7 Continuous`, `Motion Events`, `AI Object Detection`, `Motion + AI`) and direct 1-hour `<video>` playback + format badges (`H.265+`/`H.265`/`MP4`/`1h MP4`) across Recordings pages (`viseron/frontend/dist/` rebuilt).
- **2026-12-07 (`Post-Phase 5 Item 27`):** Switched stored segments from `.m4s` to standalone directly playable `.mp4` files (`fragmenter_process.py` + `tier_handler.py` atomic rename indexing + `check_tier.py`); added `POST /api/v1/recording/directories/open-native` (`xdg-open`) + **Open in File Explorer** button on every camera card; bypassed intermediate date-card page on `/#/recordings`; replaced Events/Timeline grid toolbar & empty slots with an auto-adjusted camera grid and added `All Cameras` / per-camera `TimelineCameraSelect` in the Timeline sidebar (`viseron/frontend/dist/` rebuilt).
- **2026-12-07 (`Post-Phase 5 Item 26`):** Surfaced playable 24/7 continuous recordings (hourly HLS blocks) alongside event recordings on `/#/recordings`, `/#/recordings/<cam>`, and `/#/recordings/<cam>/<date>`, and added specific-recording, per-day, per-camera, and **Delete All Recordings** APIs + UI with confirmation dialogs (`viseron/frontend/dist/` rebuilt).
- **2026-12-07 (`Post-Phase 5 Item 25`):** Added `Show Cameras` / `Show NVR / DVR` toggle (`camera_sources` store + `<SourceFilterToggle />`) across `/`, `/#/recordings`, `/#/events`, `/#/live`; removed `Timeline` from sidebar; aligned `RecordingSettings` header chips side-by-side and browse buttons flush with input; removed snapshots/subfolders preview from Recording Storage card; added native Linux OS folder picker (`POST /api/v1/recording/directories/browse-native` via `zenity`/`kdialog`/`tkinter`) and `Recording Format` selector (`mp4`, `h265`, `h265_plus`, `copy`) (`viseron/frontend/dist/` rebuilt).
- **2026-12-07 (`Post-Phase 5 Item 24`):** Added `Grid Layout` preset bar (`Auto`, `4`, `8`, `16`, `32`, `48`, `64` + `Layouts` dialog) and `SurveillanceGridMatrix` / `CustomGridLayout` support to Events/Timeline `PlayerCard.tsx` (`viseron/frontend/dist/` rebuilt).
- **2026-12-07 (`Post-Phase 5 Item 23`):** Fixed Linux FFmpeg HLS `-hls_fmp4_init_filename` double-path `ENOENT` by passing relative `"init.mp4"` on POSIX while keeping full `<temp_segments_folder>/init.mp4` on Windows (`viseron/tns/components/ffmpeg/stream.py`).
- **2026-12-07 (`Post-Phase 5 Items 18–22`):** Merged `origin/win` (`npm run dev` root launcher via `package.json` + `scripts/dev.mjs`, non-blocking optional NVR dependencies, Camera Retry / Retry All + green/yellow Header status badge, RecordingSettings button clipping fix); fixed fresh-install startup when `~/.config/tns` does not yet exist (`_setup_logging()` + `load_config()` create `CONFIG_DIR`, `LoggerRoot` defaults `LoggerConfig` in safe mode); fixed `NoCamerasConfigured` absolute overlay blocking **Add NVR / DVR** and **+ Add Camera** clicks and updated empty-state copy to `Start with adding cameras or nvr/dvr` (`viseron/frontend/dist/` rebuilt). Also verified Ubuntu `26.10` package mapping (`postgresql` 18, `libglib2.0-0t64`, `uv` Python `3.12`).
