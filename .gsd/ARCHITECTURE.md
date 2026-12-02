# Architecture

> Auto-generated from codebase inspection on 2026-12-03

## Overview

Viseron upstream (`viseron/`) is a modular Python + React/TypeScript NVR system originally packaged inside an Ubuntu 24.04 Docker image orchestrated by **s6-overlay**, **Nginx**, **PostgreSQL 16**, and **go2rtc**. Our target architecture preserves Viseron's core Python engine (`viseron/viseron/`) and React UI (`viseron/frontend/`) while replacing the Docker/s6/Nginx layer with cross-platform native abstractions and OS installers.

```
UPSTREAM DOCKER ARCHITECTURE:
  Client (:8888) ─► Nginx (:8888)
                      ├─► /assets, / (static /src/viseron/frontend)
                      ├─► /api, /websocket, /file* ─► Tornado (:9999)
                      └─► /live (auth_request) ─────► go2rtc (:1984)
  s6-overlay supervises: postgres, go2rtc, viseron (Tornado), nginx

TARGET NATIVE ARCHITECTURE (Windows & Ubuntu):
  Client (:8888) ─► Viseron Tornado Webserver (:8888)
                      ├─► /, /assets (built viseron/frontend/dist)
                      ├─► /api, /websocket, /file*, /mjpeg*
                      └─► /live (native auth check + WS proxy) ─► go2rtc (:1984)
  Native Supervisor / OS Service (Windows Service or systemd) manages:
    ├─► PostgreSQL (local managed cluster or POSTGRES_DATABASE_URL)
    ├─► go2rtc binary (managed by Viseron / launcher)
    └─► Viseron Python Core (Tornado + NVR + FFmpeg/GStreamer + AI Workers)
```

## Components Mapped

### 1. Core Python Engine (`viseron/viseron/`)
- **Entrypoint & Lifecycle:** `viseron/__main__.py` (signal handling, logging, `kill_zombie_processes()`, `setup_viseron()`), `viseron/__init__.py`, `viseron/reload.py`, `viseron/const.py`.
- **Multiprocessing & Watchdogs:**
  - `viseron/helpers/child_process_context.py` (currently hardcodes `CHILD_PROCESS_START_METHOD = "forkserver"`)
  - `viseron/helpers/child_process_worker.py` (uses picklable `ChildProcessWork` payloads + `os.setsid()`)
  - `viseron/watchdog/process_watchdog.py` (uses `os.getpgid()`, `os.killpg()`, `signal.SIGKILL`)
  - `viseron/watchdog/subprocess_watchdog.py` & `thread_watchdog.py`
  - `viseron/helpers/mprt_monkeypatch.py` (`SharedMemory` resource tracker patch)
- **8 Functional Domains (`viseron/viseron/domains/`):**
  `camera`, `face_recognition`, `image_classification`, `license_plate_recognition`, `motion_detector`, `nvr`, `object_detector`, `post_processor`.
- **26 Components (`viseron/viseron/components/`):**
  - *Media/Streaming:* `ffmpeg`, `gstreamer`, `go2rtc`
  - *Motion:* `background_subtractor`, `mog2`
  - *Object Detection:* `darknet`, `yolo`, `edgetpu`, `hailo`, `deepstack`, `codeprojectai`
  - *Post-Processing (Face/LPR):* `compreface`, `dlib`, `fastalpr`
  - *Core/Control/Storage:* `nvr`, `storage` (SQLAlchemy + Alembic), `webserver` (Tornado), `data_stream`, `logger`, `onvif`
  - *Ecosystem & Notifications:* `mqtt` (Home Assistant discovery), `discord`, `telegram`, `gotify`, `webhook`

### 2. Frontend Web UI (`viseron/frontend/`)
- **Framework:** React 19 + TypeScript + Vite 8 + MUI v7 + Zustand + TanStack Query v5.
- **Key Pages (`src/pages/`):** `Cameras.tsx`, `Live.tsx`, `Events.tsx`, `Recordings` (`recordings/`), `Timelapse` (`timelapse/`), `Configuration.tsx` (Monaco YAML editor), `Tuning.tsx` (mask/zone/ONVIF tuning), `Entities.tsx`, `Settings` (`settings/`), `Profile.tsx`, `Login.tsx`, `Onboarding.tsx`.
- **Testing & Tooling:** ESLint 9, Prettier 3, `tsc`, Vitest 5 + MSW, Playwright e2e.

### 3. Docker & s6 Layer to Replace (`viseron/docker/`, `viseron/rootfs/`)
- `rootfs/etc/cont-init.d/` (`10-adduser` .. `80-postgres`): OS user setup, permissions, env var probing, PostgreSQL `initdb`/`pg_upgrade`.
- `rootfs/etc/services.d/` (`postgres`, `go2rtc`, `viseron`, `nginx`): Service supervision & logging.
- `rootfs/usr/local/nginx/conf/nginx.conf`: Port `8888` edge router, Home Assistant Ingress `baseUrl` injection, `/live` `auth_request` proxy to `go2rtc:1984`, static serving from `/src/viseron/frontend`.

## Identified POSIX / Docker Blockers (Phase 1 Target)
1. `viseron/__main__.py`: `signal.SIGHUP`, `signal.pause()`, `signal.SIGKILL`.
2. `viseron/helpers/child_process_context.py`: `forkserver` unsupported on Windows (`spawn` required).
3. `viseron/helpers/child_process_worker.py` & `viseron/watchdog/process_watchdog.py`: `os.setsid()`, `os.getpgid()`, `os.killpg()`, `signal.SIGKILL`.
4. `viseron/helpers/__init__.py`: Top-level `import resource` & `/proc/self/fd` in `check_fd_usage()`.
5. `viseron/components/darknet/__init__.py`: Top-level `import pwd`.
6. `viseron/components/ffmpeg/frame_reader.py`: `signal.SIGKILL`.
7. Hardcoded POSIX paths: `/config` (`viseron/const.py`), `/tmp/viseron` (`viseron/const.py`), `/tmp/go2rtc.yaml` (`components/go2rtc/const.py`), `/tmp/timelapse_segments` (`components/storage/const.py`), `/tmp/downloads` (`components/webserver/const.py`), `/segments` (`components/ffmpeg/const.py`), `/dev/dri/renderD128` (`components/ffmpeg/const.py`).

---

*Last updated: 2026-12-03*
