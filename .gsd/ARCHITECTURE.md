# Architecture

> Updated 2026-12-21 — native `viseron/tns/` (Phases 1–5.10, 5.15 in flight), target Electron packaging (`Phase 6`). Sections 3–6 added as a change-oriented reference (data flows, concurrency, storage, "where to change X").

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
  - `recording_config.py` (7-mode profiles + `analytics` block + recording-store `compute:` / `playback`), `compute_config.py` (accelerator catalog, probe, apply-on-enable), `filesystem_browser.py`, `onvif_discovery.py`, `nvr_presets.py`, `go2rtc_streams.py`, `rtsp_throttle.py` (`acquire_host_slot`)
- **8 Functional Domains (`tns/domains/`):**
  `camera` (including `fragmenter.py`, `fragmenter_process.py`, `hourly_compactor.py`, `recorder.py`; clean `get_cached_snapshot_path` / `grab_mainstream_still` for `?hd=1`), `face_recognition`, `image_classification`, `license_plate_recognition`, `motion_detector`, `nvr`, `object_detector` (incl. `tripwire.py`), `post_processor`.
- **25 Components (`tns/components/`):**
  - *Media/Streaming:* `ffmpeg`, `gstreamer`, `go2rtc`
  - *Motion:* `background_subtractor`, `mog2`
  - *Object Detection:* `yolo` (default), `darknet`, `edgetpu`, `hailo` (Linux-only), `deepstack`, `codeprojectai`
  - *Post-Processing (Face/LPR):* `compreface`, `dlib`, `fastalpr`
  - *Core/Control/Storage:* `nvr`, `storage` (SQLAlchemy lazy `get_engine`/`get_worker_engine` + Alembic + managed PG `55432`), `webserver` (Tornado `:8888` + RBAC + REST/WS), `data_stream`, `logger`, `onvif`
  - *Ecosystem & Notifications:* `mqtt`, `discord`, `telegram`, `gotify`, `webhook`

### 2. Frontend Web UI (`viseron/frontend/`)
- **Framework:** React 19 + TypeScript + Vite 8 (single `react-vendor` chunk) + MUI v7 + Zustand + TanStack Query v5.
- **Key Pages (`src/pages/`):** `Cameras.tsx`, `Live.tsx` (numeric matrix grid `4…1024`, `NUMERIC_GRID_TIERS`), `Events.tsx`, `Recordings` (`Recordings.tsx`, `CameraRecordings.tsx` + Clips/Snapshots analytics filters), `Components.tsx`, `Configuration.tsx`, `Tuning.tsx`, `Entities.tsx`, `Settings` (`RecordingSettings.tsx` tabs include Analytics + Compute & Accelerators; `/settings` redirects here; also `Users.tsx`, `Health.tsx`, `Logs.tsx`, `StorageCleanup.tsx`, `SystemEvents.tsx`, `TemplateEditor.tsx`, `StreamEncoder.tsx`), `Profile.tsx`, `Login.tsx`, `Onboarding.tsx`.
- **Recording UI pieces (`src/components/recording/`):** `AnalyticsConfigCard.tsx`, `ComputeAcceleratorsPanel.tsx`, `ClipsSnapshotsToggle.tsx`, `AnalyticsSnapshotGrid.tsx`, `RecordingTypeFilter.tsx`.
- **State & data (`src/stores/`, `src/lib/api/`):** Zustand stores (e.g. `RecordingTypeFilterStore.ts` — direction/scope filters incl. `matchesDirectionFilter`/`matchesAnalyticsSnapshotScope`); TanStack Query hooks in `lib/api/` (`recordings.ts`, `recording.ts`, `health.ts`, …) wrap `viseronAPI` axios calls and own cache invalidation.

## 3. Runtime Data Flows

- **Ingest:** camera RTSP → `ffmpeg`/`gstreamer` → `go2rtc` local restream (`rtsp://127.0.0.1:8554/<id>` main, `<id>__sub` sub). FrameReader (in-process `RestartableThread`) pulls frames into `SharedFrame`/`SharedFrames`.
- **Live view:** React `LivePlayer` → `HlsPlayer` → `GET /api/v1/hls/<id>/index.m3u8` (Tornado) → HLS segments off the **mainstream**. Authenticated `/live` WS can proxy go2rtc. Analytics decode is a separate low-fps software path so Live keeps GPU/decoder sessions.
- **Recording:** NVR thread + `recorder.py` write fragments via the in-process `Fragmenter` (`fragmenter.py` / `fragmenter_process.py`); `hourly_compactor.py` compacts. Modes/tiers come from `helpers/recording_config.py`.
- **Analytics / tripwire:** `object_detector` (YOLO) runs at the configured fps; `object_detector/tripwire.py` `TripwireTracker` matches feet-points across a drawn line, keeps a bounded `_frame_buffer` ring (last 16 scans), and emits **one `PendingCrossingCapture` per crossing** with the exact-moment frame (smallest `|signed_side|`). NVR drains captures → `tripwire_events` rows + `_in.jpg`/`_out.jpg` snapshots; people-counter counts read from `tripwire_events`.
- **Delete / purge:** `_run_recording_purge` pauses writers → settle → delete (DB + disk) → staggered resume on the single-worker `_PURGE_EXECUTOR`. `delete_all_recordings` and `reset_people_counter_api` are **fire-and-forget**: respond immediately, run purge in background (`asyncio.create_task` tracked in `_PENDING_BACKGROUND_PURGES`; `wait_pending_background_purges()` for tests).

## 4. Concurrency & Threading Model (critical)

Everything runs in **one Python process** (plus per-camera `ffmpeg` subprocesses and `spawn`/`forkserver` AI child workers):

- **Tornado IOLoop + default ThreadPoolExecutor** serve all HTTP/WS. A long synchronous handler blocks the UI — hence the dedicated `_PURGE_EXECUTOR` and fire-and-forget pattern.
- **DataStream dispatcher** fans frames to subscribers (motion/object detectors). It is **shared**: one slow consumer (e.g. a multi-second YOLO infer on CPU) back-pressures the dispatcher and can mass-timeout every camera's `motion_detector` at once. Queues (`frame_q`) currently grow rather than drop → the main scalability risk.
- **GIL contention** is the core live-view-freeze cause on CPU-only hosts: YOLO infer holding the GIL stalls the IOLoop that serves HLS. Mitigations that belong in a future **5.15.05 backpressure contract**: per-attachment bounded queues + drop-oldest, request-class executors, GPU/subprocess inference.
- **Per-camera isolation** is the Phase 5.15 goal: `CameraAttachment` phases 10→60, `AttachmentHealth.DEGRADED`, hot add/edit/retry/remove with no restart.

## 5. Storage & Database

- **PostgreSQL 16** managed on `:55432` (or external `POSTGRES_DATABASE_URL`). SQLAlchemy via `components/storage` (lazy `get_engine`/`get_worker_engine`), schema by **Alembic** (`components/storage/alembic/versions/`). Recent: `tripwire_events` (`f3b8d5c2a1e4`), `trigger_direction` (`e2a7c4b9d1f3`); 5.15 widens trigger types to `VARCHAR`.
- **Tiers:** storage tiers + retention from `recording_config.py`; `StorageCleanup`/timelapse manage disk. Files tracked in the `Files` table (category/subcategory); snapshots live under `snapshots/<kind>/<camera>/`.

## 6. Where to change X

| Change | File(s) |
|---|---|
| Recording modes / tiers / schedule / analytics config | `tns/helpers/recording_config.py` |
| YOLO fps / scan-on-motion / min-confidence | `tns/domains/object_detector/__init__.py`, `recording_config.py` |
| Tripwire counting / crossing capture | `tns/domains/object_detector/tripwire.py` |
| Snapshot drawing / overlays (`show_filter`) | `tns/helpers/__init__.py`, `domains/camera/recorder.py`, `domains/camera/__init__.py` |
| Recordings/purge/people-counter APIs | `tns/components/webserver/api/v1/recordings.py` |
| Camera add/edit/remove lifecycle | `tns/domains/camera/`, `components/nvr/nvr.py`, `api/v1/cameras.py` |
| ONVIF (PTZ/events; future encoder/image) | `tns/components/onvif/` |
| Live player / HLS | `frontend/src/components/player/`, `api/v1/hls.py` |
| Recording filters UI | `frontend/src/stores/RecordingTypeFilterStore.ts`, `components/recording/` |
| OS paths / platform detection | `tns/helpers/platform.py` |
