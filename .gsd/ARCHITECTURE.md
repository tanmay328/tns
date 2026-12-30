# Architecture

> How TNS works, and where to change what. No phase status here (see [`ROADMAP.md`](ROADMAP.md)). Correct the matching section in the same change that alters how something works.

## Overview

**TNS Surveillance** runs natively on **Windows 10/11** and **Ubuntu Linux** with zero Docker, s6-overlay, or Nginx. Tornado serves the built React UI (`viseron/frontend/dist/`), REST APIs, WebSocket commands, and authenticated `/live` WebSocket proxy directly on port `8888`, while supervising managed PostgreSQL 16 (`55432`) and `go2rtc` (`1984`).

```text
NATIVE ARCHITECTURE (Windows & Ubuntu). The Electron shell is planned (Phase 6); today `npm run dev` or `python -m tns` starts the process:
  Electron Desktop Shell + Tray (planned)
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
                ├─► Motion and most AI detectors (detr, ...): threads in the main process
                └─► Child processes only for darknet, hailo, gstreamer and storage jobs
                    (`spawn` on Windows, `forkserver` on POSIX)
```

## Components Mapped

### 1. Core Python Engine (`viseron/tns/`)
- **Entrypoint & Lifecycle:** `tns/__main__.py` (built-in supervisor on exit code `100` unless `TNS_NO_SUPERVISOR=1`, Windows Job Object attachment, pre-logging zombie cleanup), `tns/__init__.py`, `tns/reload.py` (non-disruptive per-camera reload), `tns/const.py`.
- **Cross-Platform Helpers (`tns/helpers/`):**
  - `platform.py` (OS app-data/config/temp/PG/FFmpeg/`go2rtc`/TNS Player discovery, `to_files_url()`, `attach_windows_job_object()`, `prefer_python_threads()`)
  - `child_process_context.py` (`spawn` on `win32`, `forkserver` on POSIX), `watchdog/process_watchdog.py` (`psutil` on Windows, `killpg` on POSIX)
  - `recording_config.py` (7-mode profiles + `analytics` block + recording-store `compute:` / `playback`), `compute_config.py` (accelerator catalog, probe, apply-on-enable), `accelerators.py` (picks the best device for the AI), `ai_models.py` (list of the AI models with source, checksum and confidence limit, and the lock of YOLO), `ai_info.py` (state of the AI for pages and alerts), `filesystem_browser.py`, `onvif_discovery.py` (scans the own networks, those of hosts that answer, and those where devices were found before: `<CONFIG_DIR>/onvif_discovery_subnets.json`), `nvr_presets.py`, `go2rtc_streams.py`, `rtsp_throttle.py` (`acquire_host_slot`)
  - `stream_health.py` (is the saved video complete, and why not) and `sub_stream_fallback.py` (which camera records its sub stream): pure logic, fed by `domains/camera/stream_health.py`; `recording_files.py` (names of pieces, headers and joined hours); `hang_watchdog.py` (records pauses of the web server and of the whole process); `memory.py` (keeps garbage collections short); `ffmpeg_progress.py` (percentage of an export, ends it when nobody waits)
  - `alerts.py` (when a problem becomes an alert) and `disk_space.py` (how full a drive is): pure logic, fed by `alert_monitor.py`, which stores alerts and sends them through `notifications.py` (`register_alert_channel`). It keeps one `AlertBook` for the bell (fast, always true) and one for messages (slower, holds back what comes and goes); `video_arrival.py` (cameras that are connected but send nothing), `power.py` (keep the PC awake, find out when it slept)
- **Lifecycle contract:** `tns/lifecycle_contract.py` (`CameraAttachment`, `ResourceBudget`, `ComponentAttachmentRegistry`) and `helpers/resource_pool.py` (`SharedResourcePool`).
- **Domains (`tns/domains/`):**
  `camera` (including `fragmenter.py`, `fragmenter_process.py`, `joining.py`, `hourly_compactor.py`, `stream_health.py`, `recorder.py`, `lifecycle.py`; clean `get_cached_snapshot_path` / `grab_mainstream_still` for `?hd=1`), `face_recognition`, `image_classification`, `license_plate_recognition`, `motion_detector`, `nvr`, `object_detector` (incl. `tripwire.py`, `tripwire_capture.py`), `post_processor`. `events` is no detection domain: it holds the registry of event types, so a new type needs no database migration.
- **Components (`tns/components/`, listed in `registry.py`):**
  - *Media/Streaming:* `ffmpeg`, `gstreamer`, `go2rtc`
  - *Motion:* `background_subtractor`, `mog2`
  - *Object Detection:* `detr` (default, four free models), `yolo` (locked, DECISION-025), `darknet`, `edgetpu`, `hailo` (Linux-only), `deepstack`, `codeprojectai`
  - *Post-Processing (Face/LPR):* `compreface`, `dlib`, `fastalpr`
  - *Core/Control/Storage:* `nvr`, `storage` (SQLAlchemy lazy `get_engine`/`get_worker_engine` + Alembic + managed PG `55432`), `webserver` (Tornado `:8888` + RBAC + REST/WS), `data_stream`, `logger`, `onvif`
  - *Ecosystem & Notifications:* `mqtt`, `discord`, `telegram`, `gotify`, `webhook`

### 2. Frontend Web UI (`viseron/frontend/`)
- **Framework:** React 19 + TypeScript + Vite 8 (single `react-vendor` chunk) + MUI v7 + Zustand + TanStack Query v5.
- **Key Pages (`src/pages/`):** `Cameras.tsx`, `Live.tsx` (numeric matrix grid `4…1024`, `NUMERIC_GRID_TIERS`), `Events.tsx`, `Recordings` (`Recordings.tsx`, `CameraRecordings.tsx` + Clips/Snapshots analytics filters), `Components.tsx`, `Configuration.tsx`, `Tuning.tsx`, `Entities.tsx`, `Settings` (`RecordingSettings.tsx` tabs include Analytics + Compute & Accelerators; `/settings` redirects here; also `Users.tsx`, `Health.tsx`, `Logs.tsx`, `StorageCleanup.tsx`, `SystemEvents.tsx`, `TemplateEditor.tsx`, `StreamEncoder.tsx`), `Profile.tsx`, `Login.tsx`, `Onboarding.tsx`.
- **Recording UI pieces (`src/components/recording/`):** `AnalyticsConfigCard.tsx`, `ComputeAcceleratorsPanel.tsx`, `ClipsSnapshotsToggle.tsx`, `AnalyticsSnapshotGrid.tsx`, `RecordingTypeFilter.tsx`.
- **State & data (`src/stores/`, `src/lib/api/`):** Zustand stores (e.g. `RecordingTypeFilterStore.ts` — direction/scope filters incl. `matchesDirectionFilter`/`matchesAnalyticsSnapshotScope`); TanStack Query hooks in `lib/api/` (`recordings.ts`, `recording.ts`, `health.ts`, …) wrap `viseronAPI` axios calls and own cache invalidation.

## 3. Runtime Data Flows

- **Ingest:** camera RTSP → go2rtc → local restream (`<id>` main, `<id>__sub` sub) → `ffmpeg`/`gstreamer`. If go2rtc has no restream for a camera, FFmpeg reads from the camera directly. FrameReader (in-process `RestartableThread`) pulls frames into `SharedFrame`/`SharedFrames`.
- **Devices:** an address and a port is one device, a camera or a recorder with all its channels (`helpers/device_reachability.py`). Before a stream is checked the device is asked once; if it is away, its cameras count as offline at once and it is asked every 10 s. If it answers, at most 3 channels per host are checked at a time.
- **Reach of go2rtc:** `Go2RTC._config_for_go2rtc` lets the API (`1984`) and RTSP (`8554`) answer on `127.0.0.1` only, unless the user sets `listen`. Other computers use `/live` on `8888` and WebRTC on `8555`. `/live` accepts exactly one `src` and passes on only the camera it checked.
- **Live view:** `pages/Live.tsx` → `LivePlayer` → `<video-stream>` (`liveplayer/video-rtc.js`) → authenticated `/live` WebSocket proxy (`components/webserver/live_proxy_handler.py`) → go2rtc. It negotiates WebRTC first and falls back to MSE on the same socket. The sub stream (`<id>__sub`) is used in automatic quality with more than 4 tiles, on a poor connection, or beyond the browser's decoder limit; fullscreen and zoom use the main stream.
- **HD or SD in live view:** AUTO shows 1 to 4 selected cameras in HD and 5 or more in SD, all alike (`resolveAutoLiveStreamTier`); HD shows all in HD (DECISION-023). Only an enlarged or zoomed tile differs (HD), and one whose stream cannot be played (`mainUnplayable`, `substreamFailed`). The quality of a tile never depends on another tile or on the state of a camera, because every change of stream is a new connection.
- **Places in live view:** a camera that is being started again is in neither list of the server. `lib/lastSeenCameras.ts` keeps its place for up to 2 minutes, and a tile belongs to its camera (`key`), not to its place. Otherwise all tiles behind it connect again.
- **Self-test:** `npm run selftest` (`scripts/selftest/`): a separate TNS with fake cameras and a browser, for what unit tests cannot show. `-- --real [--seconds 60]` measures the running TNS: live tiles with the real player, gaps in recordings, delays, load.
- **Pictures on camera cards:** `GET /camera/<id>/snapshot`. A camera that only records has no decoded picture, so `cache_recorded_picture()` takes one from its newest piece; `X-Picture-Time` says when it was taken.
- **Events page and playback:** HLS from the saved recordings, `HlsPlayer` / `HlsVodPlayer` → `/api/v1/hls/...` (`api/v1/hls.py`).
- **Recording:** NVR thread + `recorder.py` write fragments via the in-process `Fragmenter` (`fragmenter.py` / `fragmenter_process.py`); `hourly_compactor.py` joins the pieces of a finished hour with `joining.py`. An hour is one file, or several if the recorder was restarted, the format changed or nothing came for more than 10 s. Pieces are deleted only when the joined file holds every frame. Before a recorder starts, `set_aside_leftovers` moves pieces that were never saved to `segments/.leftover/<camera>`, and the fragmenter saves them first. Modes/tiers come from `helpers/recording_config.py`.
- **Times in recordings:** (1) The time of day always comes from this PC, never from the date of a camera. (2) The spacing of the pictures comes from the camera (`_camera_clock` in `ffmpeg/stream.py`); `timestamps: auto`, the default, goes back to their arrival if the clock of the camera runs at a wrong speed. Converted video always uses the arrival. (3) Late is not lost: a gap is only saved if the camera's own stamps have one or the connection was new. (4) The least delayed piece sets the clock (`helpers/media_clock.py`). (5) Stamps that cannot be true never break a recording. (6) go2rtc waits `CAMERA_SILENCE_SECONDS` for a late camera, the recorder a little longer.
- **Reason for lost video:** `diagnose()` compares cameras, recorders and CPU. If the network of this PC is only one of several explanations, `StreamHealthMonitor` watches the first station on the way (`helpers/network_path.py`, 30 s, at most every 2 minutes) and `with_path()` decides.
- **Completeness:** `FragmenterWork` reports every saved piece → `StreamHealthMonitor` (one per TNS, every 5 s) → `/system/recording_quality`, `/system/health`, and the optional switch of one camera at a time to its sub stream (`Stream` restarts only the recorder process). Sub stream files end in `_sd` and use `init_sd.mp4`.
- **Motion:** with the engine `onvif`, one `HostPullPointSubscriber` per device (`onvif/events.py`) listens for all its cameras and never gives up. `ONVIFMotionDetector` analyses the video on this PC only while its camera is silent (no event ever, or the device is away) and `fallback_to_mog2` is on; the next event ends that. `helpers/motion_in_use.py` says what works right now, `lib/motionSource.ts` holds the wording. Channel numbers in tokens may be ambiguous (`channel_candidates_from_token`).
- **Decoding for detection:** `resolve_effective_hwaccel()` finds the best way once per PC; a fault counts for one camera only (`_HardwareTrial` in `ffmpeg/frame_reader.py`).
- **24/7 recordings** need `continuous_recording` on the camera and a rule in the storage tier. `ensure_continuous_storage()` adds the rule with the first such camera, in the settings and in the running TNS.
- **Analytics / tripwire:** `object_detector` runs at the configured fps. `TripwireTracker` (`tripwire.py`) follows people and reports a crossing when the feet change side by more than the jitter band **and** their path meets the drawn line (`line_mode`: `segment`, the default, or `extended`, edge to edge via `effective_line`). Two rules keep false ones out: the boxes of a person overlap from picture to picture (`MIN_OVERLAP`), only boxes of about the same height are compared, because the feet of somebody half hidden are not where the box ends. That needs 5 pictures per second; below that `scan_pace.py` raises an alert. `TripwireCaptureWriter` (`tripwire_capture.py`) then writes the snapshot, with the crossing as file time, and the `tripwire_events` row, independent of recording. The NVR only starts or extends a clip, from a `SimpleQueue`. People counts are read from `tripwire_events`.
- **What the AI looks at:** the main stream for cameras with object, face or number plate detection, the sub stream for cameras that only look for motion (`analysed_stream` in `ffmpeg/stream.py`, option `analysis_stream`, DECISION-024). Pictures wider than 1920 are made smaller, for motion 640; faces and number plates get all. The recorder stays a process of its own, so the camera times stay. Masks and zones are saved in pixels of the size they were drawn on (`coordinate_resolution`, `fit_coordinates`). When the detectors of a camera change, only this camera starts again.
- **Pictures in HD:** the saved picture is the one the AI looked at. A camera that only looks for motion has no HD picture at that moment: `picture_of_moment` (`domains/camera/hd_picture.py`) takes it from the recording when it is there (7 to 60 s). Until then the API says `thumbnail_ready: false`, and the card "Picture is being prepared". `to_picture_url` changes the address with the file, or browsers show the old one.
- **Recordings page:** the storage announces every new or deleted file but the 24/7 pieces, and the recorder its start, end and clip, with the same event `<camera>/recordings/changed` (`domains/camera/recordings_changed.py`). All lists of the page listen to it (`useRefreshOnChange` in `lib/api/recordings.ts`), and ask every 30 s in any case. A new kind of recording needs nothing there.
- **Downloads and TNS Video:** `GET .../download` makes MP4, MKV, TS or AVI (`DOWNLOAD_CONTAINER_PRESETS`); with proof, a ZIP file with proof.json (`export_proof.write_with_proof`). `POST .../export` makes a TNS Video file of a period, and `POST /recordings/<camera>/<recording id>/export` of one recording of any kind (from its `adjusted_start_time`, which holds the lookback, to its end): the same MKV, then `tnsv.write_tnsv` (`viseron/tnsv/`, standard library and `cryptography` only, so TNS Player can use it). Layout: `TNSVIDEO`, version, header length, header (JSON with the manifest, the public key and an Ed25519 signature by `export_proof.signing_key`), video. A password locks the video with AES-256-GCM in 1 MiB parts; the key comes from scrypt, and every part carries its number and whether it is the last, so moved or removed parts are found. Three checks: the signature, the fingerprint of the stored video (`/proof/check` checks the header and the page hashes the rest, no password), and the fingerprint after unlocking (TNS Player). The password is never stored, logged or audited. With "Include TNS Player" the ZIP file gets `TNS Player/` from `find_player_bundle()`: `TNS_PLAYER_DIR`, `<config>/player`, `tns/bin/player`, `<python environment>/tns-player`. **TNS Player** (`viseron/tns_player/`, Qt for Python with its own FFmpeg) has its own environment `.venv-player` and `requirements-player.txt`; `npm run player:build` builds it with PyInstaller for the system it runs on. It unpacks the video into a private temporary folder `tns-player-*` and removes it when the file is closed; folders left by a killed player go after 24 h. Controls: the time bar jumps where it is clicked (`tns_player/window.py`), -10 s / +10 s and Left/Right skip 10 s, comma / full stop step one picture; keys are window shortcuts, no control takes the focus. `--self-test=<result.json>` checks a build without a person: it opens, verifies, plays and seeks to the middle.
- **Delete / purge:** `_run_recording_purge` pauses writers → settle → delete (DB + disk) → staggered resume on the single-worker `_PURGE_EXECUTOR`. `delete_all_recordings` and `reset_people_counter_api` are **fire-and-forget**: they respond at once and purge in the background (`wait_pending_background_purges()` for tests).

## 4. Concurrency & Threading Model (critical)

Nearly everything runs in **one Python process**. Outside it: `ffmpeg` per camera, go2rtc, PostgreSQL, and child processes for darknet, hailo, gstreamer and storage jobs.

- **Tornado IOLoop** serves all HTTP/WS and relays all live video on one thread. Blocking work goes to an executor: the default pool, the named pools `hls_live`, `media_api` and `config_api` (`components/webserver/__init__.py`), or `_PURGE_EXECUTOR`. Long work is fire-and-forget. Never open or fingerprint a file there: use `send_file` / `NonBlockingFileHandler`.
- **File calls that stop every thread (Windows):** `os.listdir`, `os.utime`, `shutil.copystat` and `Path.iterdir` keep the GIL while they wait for the drive. Use `list_names`, `set_file_time`, `move_file` (`helpers/platform.py`), `os.scandir` or `os.walk` in the main process.
- **Priority (Windows):** Python threads run one step above normal, because the one that holds the GIL must not wait for a processor. Native libraries, FFmpeg and go2rtc stay normal.
- **DataStream** (`components/data_stream/`): one thread looks up subscribers and hands the data on; a shared pool runs the callbacks, in order per subscriber. The data queue and the queue of each callback subscriber are bounded, drop data when full and warn (sizes in `const.py`). Signals are never dropped. A subscriber can set its own limits with a `ResourceBudget`; no component does so yet.
- **AI models:** `components/detr/runtime.py` loads one model per PC, shared by all cameras, one picture at a time, nothing older than `max_frame_age`. OpenVINO runs it on Intel graphics and on any processor, ONNX Runtime on NVIDIA and AMD. Before a device is used it has to find a drawn stop sign, because DirectML gave wrong results without an error on the Intel chip; if it fails, the processor takes over and `alert_monitor.py` names the cameras. `AiModel.confidence` translates the value of each model into the one people set. The model file must match its checksum, and nothing is downloaded at runtime. `recording_config.py` moves the cameras between `yolo:` and `detr:` in `config.yaml` with all their settings, after saving a copy. `without_doubles` keeps one box per object for models that draw several (`has_doubles`). Measured on the development PC with fake HD cameras, all together on the graphics chip / processor: D-FINE nano 41 / 18 pictures per second, D-FINE small 21 / 6, RF-DETR nano 17 / 6, RF-DETR small 9 / 3. `measure.py` counts on 80 % of what the time for a single picture allows.
- **GIL contention** is the main cause of live-view freezes on hosts that run AI on the processor: PyTorch holds the GIL and stalls the IOLoop. Use a GPU (`helpers/accelerators.py`) or lower the fps. Measured on the development PC, 1080p with yolov8n: about 19 ms per picture on the Intel graphics chip (OpenVINO), 86 ms with PyTorch on the processor, 110 ms with OpenVINO on the processor; with 16 cameras on the processor 4–20 s, with motion detection timing out and RTSP connections reset.
- **Keyframe interval:** measured on site on 2026-12-22, the sub streams of the recorder (a CP Plus made by Uniview, LAPI) had 2–3.3 s between key frames and the first one within 0.1 s, so there it did not cause the stalls of live view.
- **Per-camera isolation:** `CameraLifecycleManager` (`domains/camera/lifecycle.py`) keeps one state machine per camera and reports it in `/system/health`. The ordered attachments (phases 10→60) are ready to use, but no component registers one yet; components still start through the domain setup and `reload.py`.

## 5. Storage & Database

- **PostgreSQL 16** managed on `:55432` (or external `POSTGRES_DATABASE_URL`). SQLAlchemy via `components/storage` (lazy `get_engine`/`get_worker_engine`), schema by **Alembic** (`components/storage/alembic/versions/`). Before adding a migration, look up the current head there. Trigger types are text columns, not a database enum; known types are in the event-type registry.
- **Tiers:** storage tiers + retention from `recording_config.py`; `StorageCleanup`/timelapse manage disk. Files tracked in the `Files` table (category/subcategory); snapshots live under `snapshots/<kind>/<camera>/`.

## 6. Where to change X

| Change | File(s) |
|---|---|
| Recording modes / tiers / schedule / analytics config | `tns/helpers/recording_config.py` |
| AI models, their texts and limits, lock of YOLO | `tns/helpers/ai_models.py`, page: `components/recording/AiModelSelect.tsx` (chosen once for the PC, the page of a camera only names it) |
| AI fps / scan-on-motion / min-confidence | `tns/domains/object_detector/__init__.py`, `recording_config.py` |
| Tripwire counting / crossing capture | `tns/domains/object_detector/tripwire.py`, `tripwire_capture.py`, `frontend/src/lib/tripwireGeometry.ts` |
| Event types | `tns/domains/events/registry.py` |
| Roles and permissions | `tns/components/webserver/permissions.py`, `frontend/src/lib/permissions.ts` |
| Snapshot drawing / overlays (`show_filter`) | `tns/helpers/__init__.py`, `domains/camera/recorder.py`, `domains/camera/__init__.py` |
| Recordings/purge/people-counter APIs | `tns/components/webserver/api/v1/recordings.py` |
| Camera add/edit/remove lifecycle | `tns/domains/camera/`, `components/nvr/nvr.py`, `api/v1/cameras.py` |
| Direct cameras (bulk add, RTSP detection, move from NVR, undo) | `api/v1/direct.py`, `tns/helpers/direct_cameras.py`, `direct_undo.py` (never holds a login), `MoveBackButton.tsx`, `frontend/src/components/camera/AddDirectCamerasDialog.tsx`, `MigrateToDirectDialog.tsx` |
| Camera setup / password / IP / clock (Device tools) | `api/v1/provision.py`, `tns/helpers/camera_provisioning.py`, `onvif_admin.py`, `item_jobs.py`, vendor calls in `tns/helpers/camera_control/`, `frontend/src/components/camera/DeviceToolsMenu.tsx` |
| ONVIF (PTZ/events; future encoder/image) | `tns/components/onvif/` |
| Live player | `frontend/src/components/player/liveplayer/`, `player/grid/`, `components/webserver/live_proxy_handler.py`, `tns/components/go2rtc/` |
| Playback over HLS | `frontend/src/components/player/hlsplayer/`, `api/v1/hls.py` |
| Lost video: thresholds, cause, advice | `tns/helpers/stream_health.py`, `tns/domains/camera/stream_health.py`, `frontend/src/components/camera/VideoLossBanner.tsx`, `pages/settings/Health.tsx` |
| Slow network: when to record the sub stream | `tns/helpers/sub_stream_fallback.py`, `api/v1/recording.py`, `frontend/src/components/recording/SlowNetworkCard.tsx` |
| Activity log: what is recorded, texts, saving | `tns/components/webserver/audit_actions.py`, `tns/helpers/audit_log.py`, `api/v1/audit.py`, `frontend/src/pages/settings/ActivityLog.tsx` |
| Locked video: what must not be deleted (every way of deleting asks here) | `tns/components/storage/locks.py`, `api/v1/locks.py`, `frontend/src/components/recording/Lock*.tsx`, `pages/recordings/LockedRecordings.tsx` |
| Proof for downloads, and checking it | `tns/helpers/export_proof.py`, `api/v1/proof.py`, `frontend/src/lib/api/proof.ts`, `pages/CheckFile.tsx` |
| TNS Video (.tnsv) and TNS Player | `viseron/tnsv/format.py`, `export_proof.write_tns_video`, `api/v1/recordings.py` (`export_tns_video`, `export_recording_tns_video`), `viseron/tns_player/`, `scripts/build-player.mjs`, `frontend/src/components/recording/TnsVideoOptions.tsx`; the download menu of every recording is `RecordingDownloadButton.tsx` |
| Alerts: kinds, texts, timing, sending | `tns/helpers/alerts.py`, `alert_monitor.py`, `video_arrival.py`, `power.py` (awake, full speed, battery), `wifi.py`, `notifications.py`, `api/v1/alerts.py`, `frontend/src/components/header/AlertsMenu.tsx`, `components/recording/AlertSettingsCard.tsx` |
| Full drives, deleting the oldest recordings | `tns/helpers/disk_space.py`, `tns/components/storage/low_space.py` |
| Joining, clips, downloads | `tns/domains/camera/joining.py`, `hourly_compactor.py`, `fragmenter.py`; times in `fragmenter_process.py`, `mp4_fmp4.py`, `tns/helpers/media_clock.py` |
| Names of recorded files | `tns/helpers/recording_files.py` |
| Recorder / decoder processes and restarts | `tns/components/ffmpeg/stream.py`, `pipe.py`, `tns/watchdog/subprocess_watchdog.py` |
| Pauses of the web server | `tns/helpers/hang_watchdog.py`, `memory.py`, `components/webserver/static_file_handler.py` |
| Damaged pictures during playback | `frontend/src/components/player/hlsplayer/utils.ts`, `components/events/SyncManager.tsx` |
| Recording filters UI | `frontend/src/stores/RecordingTypeFilterStore.ts`, `components/recording/` |
| OS paths / platform detection | `tns/helpers/platform.py` |
