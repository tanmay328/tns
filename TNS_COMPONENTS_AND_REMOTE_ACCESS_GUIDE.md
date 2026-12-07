# TNS Surveillance — Complete Component, Configuration & Remote Access Guide

> Reference guide for all **25 components** in TNS Surveillance (native Windows & Ubuntu Linux), how to configure each one, their limitations, and how to set up **Remote Access** (both manually and inside Windows/Ubuntu installers).

---

## 1. How TNS Surveillance Works (End-to-End Pipeline)

```text
IP Camera / NVR (RTSP/RTMP/MJPEG)i should run 
   │
   ├─► go2rtc (:1984) ──► Tornado /live WS proxy (:8888) ──► Browser Live View (WebRTC / MSE)
   │
   └─► ffmpeg / gstreamer (Camera Domain)
          │
          ▼
        nvr (Orchestrator per camera)
          ├─► Motion Detector (background_subtractor / mog2 / mqtt)
          ├─► Object Detector (yolo / darknet / edgetpu / hailo / codeprojectai / deepstack)
          ├─► Face / Plate Recognition (dlib / compreface / fastalpr / codeprojectai / deepstack)
          ├─► Recorder & storage (PostgreSQL :55432 + Disk Tiers: Continuous / Events / Snapshots)
          └─► Notifications (discord / gotify / telegram / webhook)
```

Everything communicates internally over **`data_stream`** (in-memory pub/sub bus) and is served through **Tornado (`webserver` on port `8888`)** with no Docker or Nginx required.

### Where Configuration Lives
- **Windows:** `%LOCALAPPDATA%\TNS\config\config.yaml` (e.g. `C:\Users\<User>\AppData\Local\TNS\config\config.yaml`) and `secrets.yaml`
- **Ubuntu Linux:** `~/.config/tns/config.yaml` or `/etc/tns/config.yaml` (override with `TNS_CONFIG_DIR`)
- **Web UI Shortcuts:**
  - Cameras & NVRs: **`+ Add Camera`** and **`+ Add NVR / DVR`** on `/#/`
  - Recording, Storage Path, Motion & YOLO: **Settings → Recording & Storage** (`/#/settings/recording`)
  - All 24 Components & Dependency Diagnostics: **Components** (`/#/components`)
  - Raw YAML Editor: **Settings → Configuration** (`/#/settings/configuration`)

---

## 2. All 25 Components — Setup & Limitations

### A. Core System & Streaming (6 Components)

#### 1. `data_stream` *(Internal — Auto-Loaded)*
- **What it does:** Internal publish/subscribe event and data bus coordinating all components and domains.
- **How to configure:** Automatic; no YAML needed.
- **Limitations:** Single-process only (cannot cluster across multiple machines).

#### 2. `webserver` *(Default — Auto-Loaded)*
- **What it does:** Native Tornado HTTP/WebSocket server on port `8888`. Serves the built React UI (`viseron/frontend/dist`), REST/WS APIs, `/files` media, and the authenticated `/live` WebSocket proxy to `go2rtc`.
- **How to configure:** Works out of the box. Optional YAML:
  ```yaml
  webserver:
    port: 8888
    # subpath: /tns   # Optional when behind a reverse proxy subpath
  ```
- **Limitations:**
  - Changing `port` or `subpath` requires a TNS restart (`DEFAULT_COMPONENT`).
  - Does not terminate HTTPS directly (use Tailscale Serve, Cloudflare Tunnel, Caddy, or Nginx for HTTPS).
  - Requires `viseron/frontend/dist/` to be built (`npm run build`).

#### 3. `storage` *(Default — Auto-Loaded)*
- **What it does:** Manages local PostgreSQL (`tns` database on dedicated port **`55432`**) or an external `POSTGRES_DATABASE_URL`, runs Alembic migrations, and manages tiered disk retention (`max_age` / `max_size`) for continuous segments, event clips, snapshots, and timelapses.
- **How to configure:** Use **Settings → Recording & Storage** (`/#/settings/recording`) to pick a folder (Windows drives `C:\`, `D:\`, etc. or Linux paths) and retention limits, or configure `storage:` in YAML.
- **Limitations:**
  - **Changing the storage directory requires a TNS restart** (`DEFAULT_COMPONENT`).
  - Managed PostgreSQL uses port `55432` to avoid collisions with an existing host PostgreSQL on `5432`.

#### 4. `logger` *(Default — Auto-Loaded)*
- **What it does:** Writes application logs to `tns.log` and powers **Settings → Logs**.
- **How to configure:**
  ```yaml
  logger:
    default_level: info   # debug | info | warning | error | critical
  ```
- **Limitations:** Changing `default_level` in YAML requires a restart. Setting `debug` globally grows `tns.log` rapidly on multi-camera systems.

#### 5. `nvr` *(Required for Every Camera)*
- **What it does:** Orchestrates each camera's pipeline (frame scanning, motion/AI triggers, pre-event lookback, idle timeout, and recording lifecycle).
- **How to configure:** Auto-created when using **+ Add Camera** / **+ Add NVR / DVR**, or manually:
  ```yaml
  nvr:
    camera_1: {}
  ```
- **Limitations:** Required for any camera to detect or record. Without a recording trigger (`trigger_event_recording: true` or continuous storage), cameras only stream live.

#### 6. `go2rtc` *(Featured — Live Streaming)*
- **What it does:** Runs the native `go2rtc` binary on `127.0.0.1:1984` to deliver low-latency WebRTC and MSE live streams to the browser via Tornado's `/live` WebSocket proxy.
- **How to configure:** Auto-synced from `ffmpeg.camera` on every config load (`go2rtc_streams.py`); toggle per camera in **+ Add Camera** / **+ Add NVR / DVR**, or add `go2rtc: {}` in YAML.
- **Limitations:**
  - Requires the `go2rtc` binary (`go2rtc.exe` on Windows, `go2rtc` on Linux) in `<app>/bin`, `<CONFIG_DIR>/bin`, `PATH`, or `TNS_GO2RTC_BIN`.
  - Special characters in RTSP passwords (like `@`) must be percent-encoded (`%40`) — handled automatically by TNS helpers.
  - Direct WebRTC over WAN/NAT requires Tailscale/VPN or STUN/TURN; over HTTPS-only tunnels it falls back to MSE over WebSocket.

---

### B. Camera Ingestion (2 Components — Choose One Per Camera)

#### 7. `ffmpeg` *(Recommended Default)*
- **What it does:** Connects to RTSP/RTMP/MJPEG cameras and NVRs, writes rolling HLS `.m4s` segments (`init.mp4` + `index.m3u8`), and decodes frames into SharedMemory for motion/AI detection.
- **How to configure:** Use **+ Add Camera** or **+ Add NVR / DVR** on `/#/`, or YAML:
  ```yaml
  ffmpeg:
    camera:
      camera_1:
        name: Entrance Cam
        host: 192.168.11.24
        port: 554
        path: /video/live?channel=1&subtype=0
        username: admin
        password: !secret cam_password
        stream_format: rtsp
        substream:
          path: /video/live?channel=1&subtype=1
          port: 554
          stream_format: rtsp
  ```
- **Limitations:**
  - Requires `ffmpeg` and `ffprobe` binaries on `PATH` (compatible with FFmpeg 4.4 through 9+).
  - Software decoding of many high-res cameras consumes CPU — use **`substream`** for detection or configure GPU `hwaccel_args` (`d3d11va`/`cuda` on Windows; `vaapi`/`cuda`/`qsv` on Linux).

#### 8. `gstreamer`
- **What it does:** Alternative camera ingestion using GStreamer pipelines instead of FFmpeg.
- **How to configure:**
  ```yaml
  gstreamer:
    camera:
      camera_1:
        name: Camera 1
        host: 192.168.1.10
        port: 554
        path: /Streaming/Channels/101/
  ```
- **Limitations:** Requires Python **`gi` (PyGObject)**, system GStreamer plugins, and `ffprobe`. Significantly harder to bundle on Windows than `ffmpeg` — use `ffmpeg` unless you specifically need custom GStreamer pipelines on Linux/Jetson.

---

### C. Motion Detectors (3 Components)

#### 9. `background_subtractor` *(Recommended Lightweight Default)*
- **What it does:** Fast OpenCV frame-difference motion detector. Can trigger recordings directly or gate AI detectors (`scan_on_motion_only: true`).
- **How to configure:** Select a Motion mode in **Settings → Recording & Storage**, or YAML:
  ```yaml
  background_subtractor:
    motion_detector:
      cameras:
        camera_1:
          fps: 1
          trigger_event_recording: true
  ```
- **Limitations:** `trigger_event_recording` defaults to `false` if omitted. Pixel-based motion can false-trigger on shadows, rain, headlights, or moving trees unless paired with zones/masks or YOLO confirmation.

#### 10. `mog2`
- **What it does:** OpenCV MOG2 adaptive Gaussian mixture motion detector; adapts slightly better to gradual lighting changes.
- **How to configure:** Select **MOG2** in **+ Add Camera / + Add NVR** or **Settings → Recording & Storage**, or YAML under `mog2: motion_detector: cameras:`.
- **Limitations:** Slightly higher CPU than `background_subtractor`; still pixel-based (sensitive to sudden light/weather changes).

#### 11. `mqtt` *(Broker Client + Event-Driven Motion)*
- **What it does:** Connects to an MQTT broker (`:1883`) to publish TNS camera/sensor states (e.g. for Home Assistant) and accept external motion events (e.g. PIR sensors or camera alarm topics).
- **How to configure:**
  ```yaml
  mqtt:
    broker: 127.0.0.1
    port: 1883
    username: !secret mqtt_user
    password: !secret mqtt_pass
  ```
- **Limitations:** Requires `paho-mqtt` (`paho`) AND an **external MQTT broker** (like Mosquitto) running separately.

---

### D. AI Object Detection & Classification (6 Components)

#### 12. `yolo` *(Recommended Native AI Detector)*
- **What it does:** Local **Ultralytics YOLO** (`yolov8n.pt`, `yolov8s.pt`, `yolov8m.pt`) running in-process on CPU or NVIDIA CUDA GPU. Auto-downloads the `.pt` model on first run.
- **How to configure:** Select any AI/Hybrid mode in **Settings → Recording & Storage**, or toggle **Enable AI Detection (YOLO)** in **+ Add Camera / + Add NVR**, or YAML:
  ```yaml
  yolo:
    object_detector:
      model_path: yolov8n.pt
      cameras:
        camera_1:
          fps: 1
          scan_on_motion_only: true
          labels:
            - label: person
              confidence: 0.75
              trigger_event_recording: true
  ```
- **Limitations:**
  - Requires `ultralytics` (+ `torch`).
  - Needs internet on first run to download `yolov8n.pt` (unless pre-bundled in the installer).
  - CPU inference on many cameras at high FPS is heavy — always pair with `fps: 1`, `scan_on_motion_only: true`, and `substream`.

#### 13. `darknet` *(Legacy YOLOv3/v4/v7)*
- **What it does:** Runs Darknet `.weights` + `.cfg` models via OpenCV DNN.
- **How to configure:**
  ```yaml
  darknet:
    object_detector:
      model_path: C:/path/to/yolov4.weights
      model_config: C:/path/to/yolov4.cfg
      label_path: C:/path/to/coco.names
      cameras:
        camera_1:
          fps: 1
          labels:
            - label: person
              confidence: 0.75
  ```
- **Limitations:** **Does NOT auto-download weights.** Missing `.weights` or `.cfg` fails with `NoSectionError` and blocks `nvr` setup for that camera. Prefer `yolo` on native installs.

#### 14. `edgetpu` *(Google Coral)*
- **What it does:** Offloads TFLite object detection and image classification to a Google Coral USB or M.2 EdgeTPU accelerator.
- **How to configure:**
  ```yaml
  edgetpu:
    object_detector:
      cameras:
        camera_1:
          fps: 1
  ```
- **Limitations:** Requires physical Coral EdgeTPU hardware, `libedgetpu`, `tflite_runtime`, `pycoral`, and `.tflite` model files. `pycoral` wheels have strict Python version limits (often unavailable on Windows Python 3.12+).

#### 15. `hailo` *(Hailo-8 / Hailo-8L NPU)*
- **What it does:** High-speed object detection on Hailo-8 PCIe AI accelerators (e.g. Raspberry Pi AI Kit / Ubuntu edge box).
- **How to configure:**
  ```yaml
  hailo:
    object_detector:
      cameras:
        camera_1:
          fps: 1
  ```
- **Limitations:** **Linux only** (`platforms=("linux",)` — will not run on Windows). Requires Hailo-8 hardware, HailoRT driver, `hailo_platform`, and `hailortcli`.

#### 16. `codeprojectai` *(External AI Server)*
- **What it does:** Sends frames over HTTP to an external **CodeProject.AI** server (`:32168`) for object detection, face recognition, and license plate recognition.
- **How to configure:** Install & start CodeProject.AI Server separately, then add:
  ```yaml
  codeprojectai:
    host: 127.0.0.1
    port: 32168
    object_detector:
      cameras:
        camera_1:
          fps: 1
  ```
- **Limitations:** Requires an external CodeProject.AI server running; if stopped, logs `[WinError 10061]` connection refused on every scan.

#### 17. `deepstack` *(External AI Server — Legacy)*
- **What it does:** Sends frames over HTTP to an external **DeepStack** server (`:5000`) for object and face detection.
- **How to configure:** Run DeepStack separately, then add `deepstack: { host: 127.0.0.1, port: 5000, ... }`.
- **Limitations:** External server required; DeepStack is largely unmaintained upstream (prefer `yolo` or `codeprojectai`).

---

### E. Face Recognition & License Plate Recognition (3 Dedicated Components)

#### 18. `fastalpr` *(Local License Plate Recognition)*
- **What it does:** Local, in-process license plate detection + OCR using ONNX Runtime (`fast-alpr`) — no external server needed.
- **How to configure:** `pip install fast-alpr`, then:
  ```yaml
  fastalpr:
    license_plate_recognition:
      cameras:
        camera_1: {}
  ```
- **Limitations:** Requires `fast_alpr` + `onnxruntime`. Accuracy requires a clear, well-lit, close-up view of plates (high-res main stream, good shutter speed at night).

#### 19. `dlib` *(Local Face Recognition)*
- **What it does:** Local C++ face detection and recognition matching against folders of known faces.
- **How to configure:** Install `dlib`, `face_recognition`, `pillow`, `scikit-learn`, place known face images in the TNS `face_recognition` faces folder, and add:
  ```yaml
  dlib:
    face_recognition:
      cameras:
        camera_1: {}
  ```
- **Limitations:** Compiling `dlib` on Windows requires CMake + Visual Studio C++ Build Tools unless a matching prebuilt wheel is installed. CPU-heavy on high-resolution streams.

#### 20. `compreface` *(External Face Recognition Server)*
- **What it does:** High-accuracy face recognition via a self-hosted **CompreFace** server (`:8000`).
- **How to configure:** Run CompreFace separately, store your API key in `secrets.yaml`, and add:
  ```yaml
  compreface:
    host: 127.0.0.1
    port: 8000
    face_recognition:
      recognition_api_key: !secret compreface_api_key
      cameras:
        camera_1: {}
  ```
- **Limitations:** Requires running a separate CompreFace server (heavier to host natively on Windows without Docker).

---

### F. Notifications & Camera Control (5 Components)

#### 21. `onvif` *(Camera PTZ & Device Control)*
- **What it does:** Controls ONVIF-compatible cameras (PTZ pan/tilt/zoom, presets, device settings) directly from TNS.
- **How to configure:** Requires `onvif` (`onvif-zeep`) + `zeep`, then:
  ```yaml
  onvif:
    cameras:
      camera_1:
        port: 80
        username: !secret onvif_user
        password: !secret onvif_pass
  ```
- **Limitations:** Camera/NVR must have ONVIF enabled on the configured port (some models use `8000`, `8080`, or `8899`). Budget DVRs often omit full ONVIF PTZ support.

#### 22. `discord`
- **What it does:** Sends motion/detection alerts and media to a Discord channel via webhook.
- **How to configure:** Put `discord_webhook_url` in `secrets.yaml`, then:
  ```yaml
  discord:
    webhook_url: !secret discord_webhook_url
    cameras:
      camera_1: {}
  ```
- **Limitations:** Requires outbound internet; Discord enforces webhook rate limits and attachment file-size caps (~8–25 MB).

#### 23. `gotify`
- **What it does:** Sends self-hosted push notifications when recordings start.
- **How to configure:**
  ```yaml
  gotify:
    url: http://127.0.0.1:8080
    token: !secret gotify_token
    cameras:
      camera_1: {}
  ```
- **Limitations:** Requires a running Gotify server reachable from the TNS host.

#### 24. `telegram`
- **What it does:** Sends snapshot/clip notifications via Telegram Bot API **and** supports controlling ONVIF PTZ cameras from Telegram commands.
- **How to configure:** Requires `python-telegram-bot` (`telegram`), bot token from `@BotFather`, and chat IDs:
  ```yaml
  telegram:
    telegram_bot_token: !secret telegram_bot_token
    telegram_chat_ids:
      - 123456789
  ```
- **Limitations:** Requires internet access to `api.telegram.org`. PTZ commands also require `onvif` configured. Never share one bot token across two running TNS instances.

#### 25. `webhook`
- **What it does:** Sends custom HTTP POST payloads to any external URL on any TNS `data_stream` event.
- **How to configure:**
  ```yaml
  webhook:
    motion_alert:
      trigger:
        event: camera_1/motion_detected
      url: http://example.com/webhook
  ```
- **Limitations:** Configured via YAML (**Settings → Configuration**); target HTTP server must be reachable from the TNS host.

---

## 3. Remote Access Setup Steps (For Windows & Ubuntu Installers)

When packaging TNS Surveillance into a Windows installer (`TNS-Surveillance-Setup.exe`) and an Ubuntu installer (`install.sh` / `.deb`), follow these exact steps so customers can access TNS safely from both local Wi-Fi and outside networks.

### Step 1 — Network & Security Baseline (Always Applied by Installer)
1. **Expose ONLY Tornado (`:8888`):**
   - Keep **PostgreSQL (`55432`)** and **`go2rtc` (`1984`)** bound to `127.0.0.1` so nobody can bypass authentication.
   - Tornado (`0.0.0.0:8888`) already proxies `/live` WebSockets to `go2rtc` after verifying JWT/session auth and already sets `xheaders=True`.
2. **Open LAN Firewall Port `8888`:**
   - **Windows (PowerShell step in Inno Setup):**
     ```powershell
     New-NetFirewallRule -DisplayName "TNS Surveillance Web UI" `
       -Direction Inbound -Protocol TCP -LocalPort 8888 `
       -Profile Private,Domain -Action Allow
     ```
   - **Ubuntu (`postinst` / `install.sh`):**
     ```bash
     if command -v ufw >/dev/null 2>&1 && ufw status | grep -q "Status: active"; then
       sudo ufw allow 8888/tcp comment "TNS Surveillance"
     fi
     ```
3. **Require Authentication Before Remote Exposure:**
   - Ensure first-run **Onboarding** (`/onboarding`) creates the `Super Admin` account (`auth.enabled: true`) and uses the 3-tier role model (`Super Admin`, `Live View + Playback`, `Live View Only`). Never expose `:8888` publicly without login enabled.

---

### Step 2 — Choose Remote Access Mode in the Installer Wizard

Give the user 3 clean choices during setup:

#### Option A: Local / LAN Only *(Default)*
- No external agent installed.
- Any phone or PC on the same Wi-Fi/LAN opens `http://<TNS-PC-IP>:8888`.

#### Option B: Tailscale Private Mesh VPN *(Recommended — Best for WebRTC + Zero Port Forwarding)*
Works behind CGNAT/double-NAT, keeps WebRTC + MSE live streams fast, and works identically on Windows and Ubuntu.

- **Windows Installer Steps:**
  1. Check if `tailscale.exe` is installed; if not, install silently via `winget install -e --id Tailscale.Tailscale --silent` (or bundled Tailscale MSI).
  2. Start the `Tailscale` Windows service and run:
     ```powershell
     tailscale up
     tailscale serve --bg http://127.0.0.1:8888
     ```
  3. Read `tailscale ip -4` and display both `http://<100.x.y.z>:8888` and `https://<hostname>.<tailnet>.ts.net` on the Finish screen.
- **Ubuntu Installer Steps:**
  1. Install Tailscale:
     ```bash
     curl -fsSL https://tailscale.com/install.sh | sh
     sudo systemctl enable --now tailscaled
     ```
  2. Authenticate and proxy port `8888` with automatic HTTPS:
     ```bash
     sudo tailscale up
     sudo tailscale serve --bg http://127.0.0.1:8888
     ```
- **Client Device (Phone/Laptop):** Install the Tailscale app, sign in with the same account, and open the TNS URL.

#### Option C: Cloudflare Tunnel (`cloudflared`) *(Best for Public HTTPS URL Without Phone VPN App)*
Users open `https://cameras.yourdomain.com` from any browser with zero port forwarding.

- **Windows Installer Steps:**
  1. Bundle `cloudflared.exe` into `<InstallDir>\bin\`.
  2. Prompt for the Cloudflare Zero Trust Tunnel Token (optional; can be skipped and run later).
  3. Register as a Windows Service:
     ```powershell
     & "$InstallDir\bin\cloudflared.exe" service install <TUNNEL_TOKEN>
     ```
  4. In Cloudflare Zero Trust Dashboard, map public hostname `https://cam.yourdomain.com` → `http://127.0.0.1:8888` (WebSockets enabled).
- **Ubuntu Installer Steps:**
  1. Install `cloudflared` `.deb` / apt repo.
  2. Register as a `systemd` service:
     ```bash
     sudo cloudflared service install <TUNNEL_TOKEN>
     ```
- **Note:** Over HTTPS-only tunnels, live streams automatically use **MSE over WebSocket (`/live`)**; WebRTC UDP may not traverse Cloudflare unless STUN/TURN is configured.

#### Option D: Customer's Own Reverse Proxy (Caddy / Nginx)
- Forward `/`, `/websocket`, and `/live` (with WebSocket `Upgrade` / `Connection` headers) to `http://127.0.0.1:8888`.
- Example **Caddyfile**:
  ```caddy
  cam.yourdomain.com {
      reverse_proxy 127.0.0.1:8888
  }
  ```

---

### Step 3 — Installer Post-Install Verification
At the end of both Windows and Ubuntu installers:
1. Wait for `http://127.0.0.1:8888/api/v1/health` to return HTTP `200`.
2. Print and save the **Local URL** (`http://<LAN-IP>:8888`) and **Remote URL** (Tailscale or Cloudflare hostname) to a desktop shortcut / `ACCESS_INFO.txt`.
