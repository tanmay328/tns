# Architecture

> Updated 2026-12-24 (Phase 5.21) — native `viseron/tns/` (Phases 1–5.10, 5.15 in flight), target Electron packaging (`Phase 6`). Sections 3–6 added as a change-oriented reference (data flows, concurrency, storage, "where to change X").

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
  - `platform.py` (OS app-data/config/temp/PG/FFmpeg/`go2rtc` discovery, `to_files_url()`, `attach_windows_job_object()`, `prefer_python_threads()`)
  - `child_process_context.py` (`spawn` on `win32`, `forkserver` on POSIX), `watchdog/process_watchdog.py` (`psutil` on Windows, `killpg` on POSIX)
  - `recording_config.py` (7-mode profiles + `analytics` block + recording-store `compute:` / `playback`), `compute_config.py` (accelerator catalog, probe, apply-on-enable), `filesystem_browser.py`, `onvif_discovery.py`, `nvr_presets.py`, `go2rtc_streams.py`, `rtsp_throttle.py` (`acquire_host_slot`)
  - `stream_health.py` (is the saved video complete, and why not) and `sub_stream_fallback.py` (which camera records its sub stream): pure logic, fed by `domains/camera/stream_health.py`; `recording_files.py` (names of pieces, headers and joined hours); `hang_watchdog.py` (records pauses of the web server and of the whole process); `memory.py` (keeps garbage collections short); `ffmpeg_progress.py` (percentage of an export, ends it when nobody waits)
  - `alerts.py` (when a problem becomes an alert) and `disk_space.py` (how full a drive is): pure logic, fed by `alert_monitor.py`, which stores alerts and sends them through `notifications.py` (`register_alert_channel`). It keeps one `AlertBook` for the bell (fast, always true) and one for messages (slower, holds back what comes and goes); `video_arrival.py` (cameras that are connected but send nothing), `power.py` (keep the PC awake, find out when it slept)
- **8 Functional Domains (`tns/domains/`):**
  `camera` (including `fragmenter.py`, `fragmenter_process.py`, `joining.py`, `hourly_compactor.py`, `stream_health.py`, `recorder.py`; clean `get_cached_snapshot_path` / `grab_mainstream_still` for `?hd=1`), `face_recognition`, `image_classification`, `license_plate_recognition`, `motion_detector`, `nvr`, `object_detector` (incl. `tripwire.py`), `post_processor`.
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
- **Recording:** NVR thread + `recorder.py` write fragments via the in-process `Fragmenter` (`fragmenter.py` / `fragmenter_process.py`); `hourly_compactor.py` joins the pieces of a finished hour with `joining.py`. An hour is one file, or several if the recorder was restarted, the format changed or nothing came for more than 10 s. Pieces are deleted only when the joined file holds every frame. Modes/tiers come from `helpers/recording_config.py`.
- **Completeness:** `FragmenterWork` reports every saved piece → `StreamHealthMonitor` (one per TNS, every 5 s) → `/system/recording_quality`, `/system/health`, and the optional switch of one camera at a time to its sub stream (`Stream` restarts only the recorder process). Sub stream files end in `_sd` and use `init_sd.mp4`.
- **Analytics / tripwire:** `object_detector` (YOLO) runs at the configured fps; `object_detector/tripwire.py` `TripwireTracker` matches feet-points across a drawn line, keeps a bounded `_frame_buffer` ring (last 16 scans), and emits **one `PendingCrossingCapture` per crossing** with the exact-moment frame (smallest `|signed_side|`). NVR drains captures → `tripwire_events` rows + `_in.jpg`/`_out.jpg` snapshots; people-counter counts read from `tripwire_events`.
- **Delete / purge:** `_run_recording_purge` pauses writers → settle → delete (DB + disk) → staggered resume on the single-worker `_PURGE_EXECUTOR`. `delete_all_recordings` and `reset_people_counter_api` are **fire-and-forget**: respond immediately, run purge in background (`asyncio.create_task` tracked in `_PENDING_BACKGROUND_PURGES`; `wait_pending_background_purges()` for tests).

## 4. Concurrency & Threading Model (critical)

Everything runs in **one Python process** (plus per-camera `ffmpeg` subprocesses and `spawn`/`forkserver` AI child workers):

- **Tornado IOLoop + default ThreadPoolExecutor** serve all HTTP/WS and relay all live video on one thread. A long synchronous handler blocks the UI — hence the dedicated `_PURGE_EXECUTOR` and fire-and-forget pattern. Never open or fingerprint a file there: use `send_file` / `NonBlockingFileHandler`.
- **File calls that stop every thread (Windows):** `os.listdir`, `os.utime`, `shutil.copystat` and `Path.iterdir` keep the GIL while they wait for the drive. Use `list_names`, `set_file_time`, `move_file` (`helpers/platform.py`), `os.scandir` or `os.walk` in the main process.
- **Priority (Windows):** Python threads run one step above normal, because the one that holds the GIL must not wait for a processor. Native libraries, FFmpeg and go2rtc stay normal.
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
| Direct cameras (bulk add, RTSP detection, move from NVR, undo) | `api/v1/direct.py`, `tns/helpers/direct_cameras.py`, `frontend/src/components/camera/AddDirectCamerasDialog.tsx`, `MigrateToDirectDialog.tsx` |
| Camera setup / password / IP / clock (Device tools) | `api/v1/provision.py`, `tns/helpers/camera_provisioning.py`, `onvif_admin.py`, `item_jobs.py`, vendor calls in `tns/helpers/camera_control/`, `frontend/src/components/camera/DeviceToolsMenu.tsx` |
| ONVIF (PTZ/events; future encoder/image) | `tns/components/onvif/` |
| Live player / HLS | `frontend/src/components/player/`, `api/v1/hls.py` |
| Lost video: thresholds, cause, advice | `tns/helpers/stream_health.py`, `tns/domains/camera/stream_health.py`, `frontend/src/components/camera/VideoLossBanner.tsx`, `pages/settings/Health.tsx` |
| Slow network: when to record the sub stream | `tns/helpers/sub_stream_fallback.py`, `api/v1/recording.py`, `frontend/src/components/recording/SlowNetworkCard.tsx` |
| Activity log: what is recorded, texts, saving | `tns/components/webserver/audit_actions.py`, `tns/helpers/audit_log.py`, `api/v1/audit.py`, `frontend/src/pages/settings/ActivityLog.tsx` |
| Locked video: what must not be deleted (every way of deleting asks here) | `tns/components/storage/locks.py`, `api/v1/locks.py`, `frontend/src/components/recording/Lock*.tsx`, `pages/recordings/LockedRecordings.tsx` |
| Proof for downloads, and checking it | `tns/helpers/export_proof.py`, `api/v1/proof.py`, `frontend/src/lib/api/proof.ts`, `pages/CheckFile.tsx` |
| Alerts: kinds, texts, timing, sending | `tns/helpers/alerts.py`, `alert_monitor.py`, `video_arrival.py`, `power.py`, `notifications.py`, `api/v1/alerts.py`, `frontend/src/components/header/AlertsMenu.tsx`, `components/recording/AlertSettingsCard.tsx` |
| Full drives, deleting the oldest recordings | `tns/helpers/disk_space.py`, `tns/components/storage/low_space.py` |
| Joining, clips, downloads | `tns/domains/camera/joining.py`, `hourly_compactor.py`, `fragmenter.py`; times in `fragmenter_process.py`, `mp4_fmp4.py` |
| Names of recorded files | `tns/helpers/recording_files.py` |
| Recorder / decoder processes and restarts | `tns/components/ffmpeg/stream.py`, `pipe.py`, `tns/watchdog/subprocess_watchdog.py` |
| Pauses of the web server | `tns/helpers/hang_watchdog.py`, `memory.py`, `components/webserver/static_file_handler.py` |
| Damaged pictures during playback | `frontend/src/components/player/hlsplayer/utils.ts`, `components/events/SyncManager.tsx` |
| Recording filters UI | `frontend/src/stores/RecordingTypeFilterStore.ts`, `components/recording/` |
| OS paths / platform detection | `tns/helpers/platform.py` |
