# Architecture

> Updated on 2026-12-11 to reflect native `viseron/tns/` (Phases 1–5.9) and target Electron packaging (`Phase 6`).

## Overview

**TNS Surveillance** runs natively on **Windows 10/11** and **Ubuntu Linux** with zero Docker, s6-overlay, or Nginx. Tornado serves the built React UI (`viseron/frontend/dist/`), REST APIs, WebSocket commands, and authenticated `/live` WebSocket proxy directly on port `8888`, while supervising managed PostgreSQL 16 (`55432`) and `go2rtc` (`1984`).

```text
TARGET DESKTOP & NATIVE ARCHITECTURE (Windows & Ubuntu):
  Electron Desktop Shell + Tray (Phase 6)
    ├─► Embedded Chromium Window -> http://127.0.0.1:8888
    └─► Managed Child Process (`python -m tns`, TNS_NO_SUPERVISOR=1)
          ├─► Tornado Webserver (:8888)
          │     ├─► /, /assets (built viseron/frontend/dist)
          │     ├─► /api/v1/*, /websocket, /files*, /mjpeg*
          │     └─► /live (authenticated WS proxy) ─► go2rtc (:1984)
          ├─► Managed PostgreSQL 16 (:55432, or external POSTGRES_DATABASE_URL)
          └─► NVR / Camera Pipeline (Option C View-First Smart Idle + In-Process Threads)
                ├─► FragmenterThreadPoolWorker (in-process) + hourly_compactor.py
                ├─► FrameReader RestartableThread (in-process)
                └─► AI / Motion Child Workers (`spawn` on Windows, `forkserver` on POSIX)
```

## Components Mapped

### 1. Core Python Engine (`viseron/tns/`)
- **Entrypoint & Lifecycle:** `tns/__main__.py` (built-in supervisor on exit code `100` unless `TNS_NO_SUPERVISOR=1`, Windows Job Object attachment, pre-logging zombie cleanup), `tns/__init__.py`, `tns/reload.py` (non-disruptive per-camera reload), `tns/const.py`.
- **Cross-Platform Helpers (`tns/helpers/`):**
  - `platform.py` (OS app-data/config/temp/PG/FFmpeg/`go2rtc` discovery, `to_files_url()`, `attach_windows_job_object()`)
  - `child_process_context.py` (`spawn` on `win32`, `forkserver` on POSIX), `watchdog/process_watchdog.py` (`psutil` on Windows, `killpg` on POSIX)
  - `recording_config.py`, `filesystem_browser.py`, `onvif_discovery.py`, `nvr_presets.py`, `go2rtc_streams.py`, `rtsp_throttle.py` (`acquire_host_slot`)
- **8 Functional Domains (`tns/domains/`):**
  `camera` (including `fragmenter.py`, `fragmenter_process.py`, `hourly_compactor.py`, `recorder.py`), `face_recognition`, `image_classification`, `license_plate_recognition`, `motion_detector`, `nvr`, `object_detector`, `post_processor`.
- **25 Components (`tns/components/`):**
  - *Media/Streaming:* `ffmpeg`, `gstreamer`, `go2rtc`
  - *Motion:* `background_subtractor`, `mog2`
  - *Object Detection:* `yolo` (default), `darknet`, `edgetpu`, `hailo` (Linux-only), `deepstack`, `codeprojectai`
  - *Post-Processing (Face/LPR):* `compreface`, `dlib`, `fastalpr`
  - *Core/Control/Storage:* `nvr`, `storage` (SQLAlchemy lazy `get_engine`/`get_worker_engine` + Alembic + managed PG `55432`), `webserver` (Tornado `:8888` + RBAC + REST/WS), `data_stream`, `logger`, `onvif`
  - *Ecosystem & Notifications:* `mqtt`, `discord`, `telegram`, `gotify`, `webhook`

### 2. Frontend Web UI (`viseron/frontend/`)
- **Framework:** React 19 + TypeScript + Vite 8 (single `react-vendor` chunk) + MUI v7 + Zustand + TanStack Query v5.
- **Key Pages (`src/pages/`):** `Cameras.tsx`, `Live.tsx` (`4/8/16/32/48/64` grid), `Events.tsx`, `Recordings` (`Recordings.tsx`, `CameraRecordings.tsx`), `Components.tsx`, `Configuration.tsx`, `Tuning.tsx`, `Entities.tsx`, `Settings` (`RecordingSettings.tsx`, `Users.tsx`, `Health.tsx`, `Logs.tsx`, `StorageCleanup.tsx`, `SystemEvents.tsx`, `TemplateEditor.tsx`), `Profile.tsx`, `Login.tsx`, `Onboarding.tsx`.
