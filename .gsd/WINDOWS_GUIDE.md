---
platform: windows
supported_targets:
  - Windows 10 (64-bit)
  - Windows 11 (64-bit)
updated: 2026-12-10T17:35:00+05:30
synced_through: Post-Phase 5 Item 44
---

# TNS Surveillance — Windows Native Guide (GSD Reference)

> **Purpose:** Authoritative, living GSD reference for running, developing, testing, troubleshooting, and packaging **TNS Surveillance** natively on Windows 10/11 (zero Docker, zero Nginx, zero s6-overlay).
>
> **Mandatory Sync Rule (`.gemini/rules/viseron-native.md`):**
> - Every agent/developer session starting on Windows MUST read this file alongside `.gsd/STATE.md` and `.gsd/POST_PHASE_5_CHANGES.md`.
> - Every future code, component, dependency, API, UI, or runtime change MUST update this file in the same commit as `.gsd/POST_PHASE_5_CHANGES.md` and `.gsd/LINUX_GUIDE.md`.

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
From repo root `c:\Users\ACER\Desktop\tns`:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip wheel
.\.venv\Scripts\pip.exe install -r viseron\requirements.txt
.\.venv\Scripts\pip.exe install opencv-python opencv-contrib-python zeep compreface-sdk
.\.venv\Scripts\pip.exe install -r viseron\requirements_test.txt
```
> **Windows wheel notes:** `dlib` may require Visual Studio C++ Build Tools + `cmake` unless a prebuilt wheel is installed; `PyGObject` (`gstreamer`) is optional on Windows; `hailo` is Linux-only.

### 1.3 Build the React Frontend (`viseron\frontend\dist\`)
Tornado serves `viseron\frontend\dist\` directly on port `8888`. Rebuild after every frontend edit or `git pull`:

```powershell
Set-Location c:\Users\ACER\Desktop\tns\viseron\frontend
npm ci
npm run build
```

### 1.4 Launch TNS Surveillance
```powershell
Set-Location c:\Users\ACER\Desktop\tns\viseron
c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -m tns
```
Open `http://localhost:8888`.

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
3. **Graceful Self-Restart (`tns/__main__.py`, `websocket_api/commands.py`):**
   - `restart_tns` calls `signal.raise_signal(signal.SIGINT)` — **NEVER** `os.kill(os.getpid(), signal.SIGINT)` (which calls `TerminateProcess` on Windows, skipping graceful shutdown and exit code `100`).
   - `python -m tns` runs a built-in supervisor loop that relaunches the child on `RESTART_EXIT_CODE = 100` so UI **Restart TNS** works natively without Docker/s6.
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
| **Local AI (Default)** | `yolo` | Full native support (`ultralytics` + `torch` CPU or NVIDIA CUDA). Auto-downloads `yolov8n.pt`. Recommended default (`[DECISION-007]`). |
| **Local AI** | `fastalpr` | Full native support (`fast-alpr[onnx]`, in-process ONNX). |
| **Local AI** | `dlib` | Supported on Windows if `dlib` wheel (or Visual Studio C++ Build Tools + CMake) + `face-recognition` are installed. |
| **Local AI (Legacy)** | `darknet` | Supported only if manual `.weights` & `.cfg` are provided (prefer `yolo`). |
| **Hardware AI** | `edgetpu` | Requires Coral USB Windows runtime driver + compatible `tflite-runtime` / `pycoral` wheel. |
| **Hardware AI** | `hailo` | **Unsupported on Windows** (`platforms=("linux",)` in `registry.py`; guarded cleanly so imports never crash). |
| **External AI Server** | `codeprojectai`, `deepstack`, `compreface` | Supported when pointing at a running server (`:32168`, `:5000`, `:8000`). Do not enable if server is not running. |
| **Notifications** | `discord`, `webhook`, `gotify`, `telegram` | Full native support (`python-telegram-bot` for `telegram`; running Gotify server for `gotify`). |

---

## 5. Implemented TNS Surveillance Features (Through Phase 5.9)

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

---

## 6. Windows Testing & Verification Commands

```powershell
# Backend lint + Phase 5.6 / core Windows suite (run from viseron\)
Set-Location c:\Users\ACER\Desktop\tns\viseron
c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe check tns tests
c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe tests/components/storage/test_lazy_engine.py tests/domains/camera/test_fragmenter.py tests/components/ffmpeg/test_camera.py tests/components/ffmpeg/test_stream_native.py tests/helpers/test_nvr_stagger.py tests/components/onvif/test_init.py tests/domains/camera/test_view_first_idle.py tests/components/webserver/api/v1/test_camera.py tests/components/webserver/api/v1/test_cameras_add.py tests/components/webserver/api/v1/test_cameras_credentials.py tests/components/webserver/api/v1/test_nvr_api.py tests/components/webserver/api/v1/test_recording_api.py tests/components/webserver/api/v1/test_system.py tests/helpers/test_recording_config.py tests/test_reload.py tests/test_reload_nondisruptive.py tests/test_main_supervisor.py -q

# Full backend suite on Windows (stop any live TNS/PostgreSQL on 55432 first):
c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe tests --ignore=tests\components\storage\test_migrations.py --ignore=tests\components\hailo\test_hailo_process.py -q
```
> **Known Windows-deferred test exclusions:** `47 failed, 5 errors` on Windows come from upstream Linux-only `forkserver`/`SIGHUP`/Orin tests, Windows `NamedTemporaryFile` lock semantics, POSIX `/` path tests, and 7 isolated host items — all tracked in `.gsd/LINUX_VERIFICATION.md` for Ubuntu verification.

```powershell
# Frontend lint + typecheck + full Vitest suite + production build
Set-Location c:\Users\ACER\Desktop\tns\viseron\frontend
npm run lint:eslint
npx tsc --noEmit
npm run test -- --run
npm run build
```

---

## 7. Windows Change History (Keep Updated After Every Change)

> For the full cross-OS Symptom → Root Cause → Fix diagnostic index of every Windows & Linux issue resolved through Item 44, see **`.gsd/DEBUG.md`** and **`.gsd/LINUX_GUIDE.md` Section 7**.

- **2026-12-11 (`Post-Phase 5 Item 48` — Shared `TierObserverManager` & Rollback Cleanup):** Added `TierObserverManager` (`tier_handler.py`, `storage/__init__.py`) sharing one `watchdog` `Observer` per parent subcategory directory (`os.path.dirname(self._path)`, eliminating `8 × N_cameras` observer threads on Windows and fixing Linux `[Errno 24] inotify instance limit reached`), added `PollingObserverVFS` fallback on `EMFILE`/`ENOSPC`/`ENOMEM`, idempotent cleanup in `_stop_observer()`, and partial setup rollback via `Storage.stop_tier_handlers()`.
- **2026-12-11 (`Post-Phase 5 Item 47` — Cross-Subnet Unicast WS-Discovery, HTTP `/onvif/device_service` Fallback & Target Subnet UI):** Added unicast UDP `3702` + bounded TCP `[80, 8000, 8080, 8899]` / SOAP `GetSystemDateAndTime` ONVIF fallback (`onvif_discovery.py`), `subnets`/`hint_hosts` validation & auto configured-camera hints (`api/v1/onvif.py`), and **Target Subnet / IP (optional)** UI in `AddNvrDialog.tsx` & `AddCameraDialog.tsx` (`viseron/frontend/dist/` rebuilt) so cameras on routed VLANs/subnets and secondary IPs on dual-NIC NVRs are discovered cleanly alongside local LAN multicast.
- **2026-12-11 (`Post-Phase 5 Item 46` — Fix ONVIF LAN Scan Discovering Only 1 Device):** Replaced `ONVIFDiscovery`'s single `tds:Device` / single-NIC probe with `_discover_ws_devices()` (`viseron/tns/helpers/onvif_discovery.py`) probing `dn:NetworkVideoTransmitter`, `tds:Device`, and untyped `<tns:Probe/>` across all active non-loopback IPv4 interfaces (`psutil.net_if_addrs` + `selectors`), filtering out non-ONVIF WSD printers/PCs (`wprt:`, `wscn:`, `pub:Computer`, `wsdp:Device`), prioritizing responder IPv4 XAddrs ahead of `169.254.x.x`/`fe80::`, and ignoring `"(none)"` hostnames.

- **2026-12-10 (`Post-Phase 5 Item 45` — Fix ONVIF Event Loop Reload Crash, Stub-PTZ 500/400 Spam & Aborted Live Proxy Warnings):** Moved `ONVIF.initialize()` before `loop.run_until_complete()` (plus worker-thread fallback if already inside a running loop) in `onvif/__init__.py` and reset `camera.ptz_support = None` in `unload()` / error paths; rejected zero-capability stub `PTZ000` nodes in `PTZ.initialize()` (`ptz.py`) and returned `[]` on `PTZNotSupported` in `get_presets()`; added `retry: false` on `useGetPtzNodes`, gated `useGetPtzPresets` on `supportsPresets`, and hid dead PTZ FABs in `OnvifPtzController.tsx`; downgraded aborted WS handshakes (`self._closed` / `ConnectionAbortedError` / `[WinError 10053]`) to `DEBUG` in `live_proxy_handler.py` (`viseron/frontend/dist/` rebuilt).
- **2026-12-10 (`Post-Phase 5 Item 44` — Linux GSD Consolidation & Windows-to-Linux Debugging Playbook):** Consolidated the full Windows-solved debugging playbook into `.gsd/LINUX_GUIDE.md` Section 7 and expanded `.gsd/DEBUG.md` + `.gsd/LINUX_VERIFICATION.md` so pulling onto Linux (`77a9354` → `82496ad`+) documents every symptom, root cause, and fix across startup, DB/storage, FFmpeg, NVR/ONVIF, reload/safe mode, and frontend UI.

- **2026-12-10 (`Post-Phase 5 Item 43` — Unify Camera Cards on TNS Compact Dark UI):** Removed Viseron's legacy `compact = false` fallbacks (`CardContent` header, full-width uptime banner, and `CardActionButton.tsx` `RECORDINGS`/`EDIT CONFIG` text buttons) from `CameraCard.tsx`, `CameraUptime.tsx`, and `FailedCameraCard.tsx`; unified `FailedCameraCard` onto the 16:9 dark overlay + icon-only bottom toolbar matching healthy/idle camera cards across both `Show Cameras` and `Show NVR / DVR` regardless of channel count (`viseron/frontend/dist/` rebuilt).
- **2026-12-10 (`Post-Phase 5 Item 42` — Prevent Cascading Reload Re-Setup of Removed Components):** Updated `_handle_removed_components()`, `_reload_config()`, and `_apply_setup_plan()` (`reload.py`) to strip all `diff.get_removed_components()` from `plan.components` / `plan.domain_components` and filter `domains_only=True` targets to components present in `new_config`, fixing `required key not provided @ data['background_subtractor']. Got None` and `@ data['nvr']. Got None` `Setup Errors` after removing all cameras.
- **2026-12-10 (`Post-Phase 5 Item 41` — Fix Add Dialog Reopen on Empty-to-Populated Transition, FFprobe `FPS: 0` fallback, and Unconfigured `0x0` ONVIF Substream Selection):** Rendered `<AddCameraDialog>` and `<AddNvrDialog>` once outside `Cameras.tsx` empty/loading/grid branches and switched submission to `await mutateAsync(...)` so dialogs never stay open/reappear after adding channels from an empty state; added `r_frame_rate` fallback in `FFprobe.stream_information()` (`stream.py`) when RTSP streams report `avg_frame_rate="0/1"` (verified live on `CP-VNR-3216` ch13); updated `_select_main_and_substream()` (`onvif_discovery.py`) to prefer active configured substreams (`width*height > 0` or `bitrate/fps > 0`) over disabled `0x0 / 0fps / 0kbps` `SubStream2` profiles (verified live on `CP-VNR-3216` ch14, `viseron/frontend/dist/` rebuilt).
- **2026-12-10 (`Post-Phase 5 Item 40` — Fix ONVIF `GetOSDs` Channel Name Sync for Echoed OSD Tokens):** Updated `_fetch_osd_names()` and `_extract_osd_text()` (`onvif_discovery.py`) to fall back to non-foreign OSD references returned by scoped `GetOSDs(ConfigurationToken=...)` calls so NVR firmwares (verified live on `CPPLUS CP-VNR-3216`) that set `VideoSourceConfigurationToken` to `osd.token` (`00101` vs `00100`) still populate real channel names (`TRANING ENTRY`, `WASH ROOM ENTRY`, etc.) without accepting foreign-channel OSDs.
- **2026-12-10 (`Post-Phase 5 Item 39` — Fix `"Waiting for cameras to register"` After Removing All Cameras):** Updated `unload_component()` (`tns/components/__init__.py`) to emit `EVENT_COMPONENT_SETUP_STATUS` (`status="unloaded"`) after clearing loaded/failed components, and updated `ViseronContext.tsx` to also subscribe to `domain/unregistered/*` with a monotonic sequence guard (`statusSeqRef`) so removing all cameras immediately clears stale `setupStatus` and shows the empty add-camera state without needing a browser refresh (`viseron/frontend/dist/` rebuilt).
- **2026-12-10 (`Post-Phase 5 Item 38` — Fix Reload Config Ordering for Option C, `TierHandler` `.tmp.<pid>.<tid>` Crash Loop, and Non-PTZ ONVIF Error Spam):** Updated `_reload_config()` and `retry_camera_domains()` (`reload.py`) to publish `vis.set_config(new_config)` before `_apply_setup_plan()` so switching to `Off (Live View Only)` transitions cameras to `view_first_idle` immediately rather than reading stale `background_subtractor` config; updated `_is_temp_staging_file()` & `_on_created()` (`tier_handler.py`) to ignore `*.tmp` / `*.tmp.<pid>.<tid>` staging files and catch `FileNotFoundError`; added `PTZNotSupportedError` (`onvif/ptz.py`, `onvif/__init__.py`) so non-PTZ NVR channels skip PTZ at `DEBUG` instead of logging `'NoneType' ... 'token'` errors.
- **2026-12-10 (`Phase 5.9` — Multi-Channel NVR Scalability, Option C View-First Smart Idle & Everything Off by Default):** Implemented lazy `get_engine()` (`10/90`) & bounded `get_worker_engine()` (`2/5`) DB pools (`const.py`), in-process `FragmenterThreadPoolWorker` + lazy `_log_pipe_ffmpeg` (`fragmenter.py`), in-process `run_frame_reader_thread` (`frame_reader.py`), max-3 per-host `acquire_host_slot()` RTSP throttle (`rtsp_throttle.py`, `stream.py`, `nvr_presets.py` with `<=3.0s` cap for `>8`ch probes), shared password-digest-keyed `ONVIFClient` + WSDL cache + clean `ThreadWatchDog` teardown (`onvif/__init__.py`); added Option C `view_first_idle` lifecycle & `Stream(..., lazy_probe=True)` / `ensure_probed()` (`domains/camera/__init__.py`, `ffmpeg/camera.py`, `nvr.py`, `system.py`), zero-burst `GET /snapshot` + `POST /api/v1/camera/<id>/snapshot/cache` (`api/v1/camera.py`), and Everything Off by Default across `cameras.py` (`substream_path`), `nvr.py`, `_default_global_profile()` & `_apply_mode_preset_to_profile()` (`recording_config.py`); updated `CameraCard`, `LivePlayer`, `CustomControls`, `EditCredentialsDialog`, `Health`, `AddCameraDialog`, `AddNvrDialog`, and `RecordingSettings` + full backend/frontend test coverage (`viseron/frontend/dist/` rebuilt).
- **2026-12-09 (`Post-Phase 5 Item 36` — Per-Section Bottom-Right "Remove All Cameras" & Empty-Section Config Pruning):** Added admin-only bottom-right **Remove All Cameras (N)** / **Remove All NVR / DVR Cameras (N)** button with confirm dialog in both `Show Cameras` and `Show NVR / DVR` sections on `Cameras.tsx`, and hardened `remove_cameras_from_config()` (`cameras.py`) to prune empty `ffmpeg`/`nvr`/`onvif`/detector/`go2rtc.streams` sections when all cameras are removed (`viseron/frontend/dist/` rebuilt).
- **2026-12-09 (`Post-Phase 5 Item 35` — Fix `WinError 32` `tns.log` Rollover Crash & Prevent Orphaned Workers):** Added `SafeRotatingFileHandler` (`logs.py`) catching `PermissionError` during `doRollover()`; added `attach_windows_job_object()` (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`) in `platform.py` + `__main__.py` so hard exits automatically terminate spawned workers/`ffmpeg.exe`/`go2rtc.exe`; ran `kill_zombie_processes()` before `enable_logging()` with Windows dead-parent `--multiprocessing-fork` & `TEMP_DIR` `ffmpeg.exe` cleanup (`psutil.wait_procs`); updated `scripts/dev.mjs` so first `Ctrl+C` triggers graceful `tns.shutdown()` and second `Ctrl+C` force-kills the process tree via `taskkill /T /F`.
- **2026-12-09 (`Phase 5.8` — ONVIF UX Polish, Channel Ordering/OSD Names, Exclusive Mode & Explicit Probing):** Sorted `discover_onvif_devices()` numerically by IP/port (`onvif_discovery.py`); filtered out `video_source_token=None` bogus profiles, grouped by `video_source_token` before natural numeric channel ordering, ranked `Main`/`Sub` hints ahead of `0x0` pixel size, and extracted `GetOSDs` `channel_name` + `rtsp_port`; added explicit `channel_paths` probing and optional `path_template` in `nvr_presets.py` & `nvr.py`; updated `AddNvrDialog` and `AddCameraDialog` with exclusive `ONVIF` vs `Manual RTSP` mode, searchable `Autocomplete` selectors, full device/profile sync, OSD channel names, `Search Channels`, and aligned action toolbars (`viseron/frontend/dist/` rebuilt).
- **2026-12-08 (`Post-Phase 5 Item 33` — Prevent Unresolved `!secret` Safe Mode & Order Safe-Mode Startup):** Added `_find_unresolved_secrets()` validation in `ComponentsAPIHandler.update_component()` (`components.py`) rejecting unresolved `!secret` tags with HTTP `400` before modifying `config.yaml`, replaced `!secret` placeholders in 6 component starter `yaml_template` defaults (`registry.py`: `compreface`, `discord`, `gotify`, `mqtt`, `onvif`, `telegram`) with safe literal placeholders, and ordered `storage` before `webserver` in `activate_safe_mode()` (`tns/components/__init__.py`) to prevent `KeyError: 'storage'` on reconnect.
- **2026-12-08 (`Phase 5.7` — ONVIF Discovery, Stream-Through-ONVIF & Global Enablement):** Added `tns/helpers/onvif_discovery.py` (UDP `3702` WS-Discovery — allow Private-network discovery in Windows Defender Firewall, auto-port `[80, 8000, 8080, 8899]` probing, `CacheMode.MEM` RTSP profile extraction + Digest fallback, NVR multi-channel grouping, `!secret`-safe config upsert), hardened `onvif/__init__.py` hot-reload attachment/error isolation, added `/api/v1/onvif/discover`, `/api/v1/onvif/profiles`, `/api/v1/onvif/enable-all` (`onvif.py`), defaulted `enable_onvif: true` & `onvif_port: "auto"` in `cameras.py` and `nvr.py` (with per-channel RTSP overrides), and updated `AddCameraDialog`, `AddNvrDialog`, and `Cameras` 1-click `"Enable ONVIF"` toolbar button (`viseron/frontend/dist/` rebuilt).

- **2026-12-05 (`Phase 1`–`Phase 5.6` + Post-Phase 5 items 1–17):** Initial canonical Windows guide consolidated covering PowerShell 5.1 discipline, native Tornado `:8888`, `go2rtc.exe` `:1984`, managed PostgreSQL `55432`, Windows `/files` path escaping, FFmpeg 8/9+ `-vsync` & `-hls_fmp4_init_filename`, `fragmenter_process` `index.m3u8` fast path, `signal.raise_signal` graceful self-restart supervisor, all 25 components, Phase 5 UX port, Phase 5.5 NVR/DVR bulk import & non-disruptive hot-add, and Phase 5.6 Recording/Storage Directory/Playback Settings.
- **2026-12-08 (`Post-Phase 5 Item 31`):** Added `DELETE /api/v1/cameras/remove?identifiers=...` + bottom-right trash button with confirm dialog on camera / failed-camera cards (NVR cards can remove all channels) (`viseron/frontend/dist/` rebuilt).
- **2026-12-08 (`Post-Phase 5 Item 30`):** Disabled playback on the actively recording in-progress Live Hour (`in_progress` flag in `get_continuous_recordings()` + non-clickable `"Recording in progress"` overlay & disabled `"Recording..."` button in `ContinuousRecordingCard.tsx`); added `GET /api/v1/recordings/continuous/<cam>/download?start_timestamp=...&end_timestamp=...&format=<copy|mp4|h265|h265_plus>` (zero-CPU direct stream when matching recorded format, FFmpeg transcode using `RECORDING_FORMAT_PRESETS` otherwise) and replaced `"Download MP4"` with a 4-format `"Download"` dropdown menu in the player dialog (`viseron/frontend/dist/` rebuilt).
- **2026-12-08 (`Post-Phase 5 Item 29`):** Removed inline video player from `/#/recordings` overview cards so clicking any card opens `/recordings/<camera>` directly; removed `24/7: <retention>` chip from `RecordingModeBanner` and `24/7: <size>` labels from `RecordingCardLatest`; scoped `RecordingTypeFilter` to specific camera recordings pages only (`viseron/frontend/dist/` rebuilt).
- **2026-12-08 (`Post-Phase 5 Item 28`):** Added automatic hourly single-file `.mp4` compactor (`hourly_compactor.py` + `Storage` 5-min/startup scheduler merging completed hours into `YYYY-MM-DD_HH-00.mp4` via zero-CPU `-c copy` and deleting tiny 5s chunks); removed `create_event_clip` side-effect from `recording_format`; added `RecordingTypeFilter` (`All`, `24/7 Continuous`, `Motion Events`, `AI Object Detection`, `Motion + AI`) and direct 1-hour `<video>` playback + format badges (`H.265+`/`H.265`/`MP4`/`1h MP4`) across Recordings pages (`viseron/frontend/dist/` rebuilt).
- **2026-12-07 (`Post-Phase 5 Item 27`):** Switched stored segments from `.m4s` to standalone directly playable `.mp4` files (`fragmenter_process.py` + `tier_handler.py` atomic rename indexing + `check_tier.py`); added `POST /api/v1/recording/directories/open-native` (`os.startfile`/`explorer`) + **Open in File Explorer** button on every camera card; bypassed intermediate date-card page on `/#/recordings`; replaced Events/Timeline grid toolbar & empty slots with an auto-adjusted camera grid and added `All Cameras` / per-camera `TimelineCameraSelect` in the Timeline sidebar (`viseron/frontend/dist/` rebuilt).
- **2026-12-07 (`Post-Phase 5 Item 26`):** Surfaced playable 24/7 continuous recordings (hourly HLS blocks) alongside event recordings on `/#/recordings`, `/#/recordings/<cam>`, and `/#/recordings/<cam>/<date>`, and added specific-recording, per-day, per-camera, and **Delete All Recordings** APIs + UI with confirmation dialogs (`viseron/frontend/dist/` rebuilt).
- **2026-12-07 (`Post-Phase 5 Item 25`):** Added `Show Cameras` / `Show NVR / DVR` toggle (`camera_sources` store + `<SourceFilterToggle />`) across `/`, `/#/recordings`, `/#/events`, `/#/live`; removed `Timeline` from sidebar; aligned `RecordingSettings` header chips side-by-side and browse buttons flush with input; removed snapshots/subfolders preview from Recording Storage card; added native Windows OS folder picker (`POST /api/v1/recording/directories/browse-native` via `tkinter`/PowerShell `FolderBrowserDialog`) and `Recording Format` selector (`mp4`, `h265`, `h265_plus`, `copy`) (`viseron/frontend/dist/` rebuilt).
- **2026-12-07 (`Post-Phase 5 Item 24`):** Added `Grid Layout` preset bar (`Auto`, `4`, `8`, `16`, `32`, `48`, `64` + `Layouts` dialog) and `SurveillanceGridMatrix` / `CustomGridLayout` support to Events/Timeline `PlayerCard.tsx` (`viseron/frontend/dist/` rebuilt).
- **2026-12-07 (`Post-Phase 5 Item 23`):** Scoped full-path `-hls_fmp4_init_filename <temp_segments_folder>/init.mp4` to Windows (`is_windows()`), using relative `init.mp4` on POSIX so Linux FFmpeg 8.1+ does not double-prefix `/tmp/tns/segments/<cam>/`.
- **2026-12-07 (`Post-Phase 5 Items 18–22`):** Merged `origin/win` (`npm run dev` root launcher via `package.json` + `scripts/dev.mjs`, non-blocking optional NVR dependencies, Camera Retry / Retry All + green/yellow Header status badge, RecordingSettings button clipping fix); fixed fresh-install startup when `%LOCALAPPDATA%\TNS\config` does not yet exist (`_setup_logging()` + `load_config()` create `CONFIG_DIR`, `LoggerRoot` defaults `LoggerConfig` in safe mode); fixed `NoCamerasConfigured` absolute overlay blocking **Add NVR / DVR** and **+ Add Camera** clicks and updated empty-state copy to `Start with adding cameras or nvr/dvr` (`viseron/frontend/dist/` rebuilt).
