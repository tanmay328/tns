# Roadmap

> **Phase status is only in the [Progress](#progress) table below.** What is happening now: [`STATE.md`](STATE.md). The ticks in the plan lists are history.

## Must-Haves (from SPEC)

- Backend completely rebranded from `Viseron`/`viseron` to `TNS`/`tns` (package, CLI, symbols, env vars, logs, DB, services)
- Frontend completely rebranded to **"TNS Surveillance"** with `assets/tns-logo.png` replacing all Viseron logos/icons
- TNS runs natively on Windows 10/11 and Ubuntu Linux without Docker, s6-overlay, or Nginx
- The components TNS offers (listed in `components/registry.py`) and the domains work natively and appear in the **TNS Surveillance** Web UI (`Components` page)
- Native Tornado webserver serves built React UI and authenticated `/live` WebSocket proxy to `go2rtc` on port `8888`
- Native PostgreSQL (`55432`) & `go2rtc` (`1984`) lifecycle management works cleanly on Windows and Ubuntu
- KVMS-grade multi-channel hardware/keyframe decode, ONVIF edge motion (`PullMessages`), tiered YOLO runtime, and all 7 recording modes, hourly compaction, retention cleanup, and playback/timeline verified end-to-end (`Phase 5.10`)
- Granular per-user RBAC permissions enforced across API, WebSockets, and UI (`Phase 5.11`)
- One server records 300 cameras and more as Windows services, proven for 30 days (phases 12 to 16, DECISION-029)
- Offline installers TNS Server and TNS Client for Windows, Ubuntu later (phase 6)

---

## Order of work

Since 2026-12-30 (DECISION-029) the foundation comes before the installer. The numbers stay, the order is:

1. **12** Design and proof
2. **21** Settings in the database, one page per camera
3. **13** Recorder
4. **14** Services and move
5. **15** Security, backup, updates, licences
6. **17** Login of companies, protected log, covered cameras
7. **6** Installers
8. **16** Long test and pilot customer
9. **18** AI rules, maps, bookmarks, exports with several cameras
10. **7 to 10** as before, in this order
11. **19 and 20** when a customer asks

## Phases

### Phase 1: Backend TNS Rebrand & Cross-Platform Core Portability
**Objective:** Rebrand the Python backend package, symbols, env vars, and identifiers from `viseron`/`Viseron` to `tns`/`TNS`, and eliminate all POSIX-only locks, hardcoded `/config` / `/tmp` / `/segments` paths, and `forkserver`-only multiprocessing so TNS starts, spawns workers, and shuts down cleanly on both Windows and Ubuntu Linux.
**Requirements:** REQ-00, REQ-01, REQ-02, REQ-03, REQ-04

**Plans:**
- [x] Plan 1.1: Backend rebrand (`viseron` -> `tns` / `TNS` package, imports, symbols, env vars, `pyproject.toml`, `setup.py`, `tests/`) (Wave 1)
- [x] Plan 1.2: Cross-platform paths, `TNS` constants, and OS signal/resource abstractions (Wave 2)
- [x] Plan 1.3: Cross-platform multiprocessing (`spawn`/`forkserver`) and watchdog process termination (Wave 2)
- [x] Plan 1.4: Component POSIX import/path guards and cross-platform `pytest` verification (Wave 3)

---

### Phase 2: Native Service Runtime (Replacing Docker, s6 & Nginx)
**Objective:** Replace Docker's s6-overlay and Nginx container with native process supervision for `go2rtc` and PostgreSQL (`tns` database), plus native Tornado static UI serving and authenticated `/live` WebSocket proxying on port `8888`.
**Depends on:** Phase 1
**Requirements:** REQ-05, REQ-06, REQ-07, REQ-08

**Plans:**
- [x] Plan 2.1: Native Tornado port 8888, static frontend serving, TieredFileHandler-safe SPA fallback, and sanitized Ingress baseUrl injection (Wave 1)
- [x] Plan 2.2: Authenticated Tornado `/live` WebSocket proxy bridging text and binary frames to `go2rtc` (Wave 2)
- [x] Plan 2.3: Native `go2rtc` binary discovery and `RestartablePopen` supervision with reload and shutdown cleanup (Wave 1)
- [x] Plan 2.4: Native PostgreSQL 16 bootstrap/lifecycle, Alembic migration runner, external `POSTGRES_DATABASE_URL` bypass, and `sys.executable` subprocess fix (Wave 1)

---

### Phase 3: Full Component, Hardware Acceleration & AI Pipeline Parity
**Objective:** Verify and adapt all 25 backend components (24 user-facing + `data_stream`) and 8 domains on native Windows and Ubuntu — including FFmpeg hardware acceleration (NVDEC/CUDA, D3D11VA, VA-API), GStreamer, YOLO/Darknet, FastALPR, dlib, EdgeTPU, Hailo, CompreFace, CodeProject.AI, DeepStack, ONVIF, MQTT, notifications, tiered storage — and expose a `/api/v1/components` registry, live status, and schema API for the frontend.
**Depends on:** Phase 2
**Requirements:** REQ-09, REQ-10, REQ-11

**Plans:**
- [x] Plan 3.1: Platform media/data helpers and camera/fragmenter/recorder Windows & Ubuntu parity (Wave 1)
- [x] Plan 3.2: Subprocess and accelerator AI detectors parity for `darknet`, `edgetpu`, and `hailo` (Wave 1)
- [x] Plan 3.3: Optional-dependency guards for `codeprojectai`, `deepstack`, `compreface`, `dlib`, `fastalpr`, `yolo`, and tuning APIs (Wave 1)
- [x] Plan 3.4: Native parity and optional-dependency guards for `onvif`, `mqtt`, `telegram`, and `gotify` (Wave 1)
- [x] Plan 3.5: FFmpeg and GStreamer executable discovery, Windows `strftime` fix, hwaccel profiles, and `gi` import guards (Wave 2)
- [x] Plan 3.6: Storage default tier paths, Windows separator/reserved-path normalization, and timelapse FFmpeg parity (Wave 2)
- [x] Plan 3.7: Runtime schema serializer, 25-component registry, and `/api/v1/components` status and config API (Wave 3)

---

### Phase 4: Frontend UI Rebrand ("TNS Surveillance"), Components UI & Custom UX
**Objective:** Rebrand the entire React frontend (`viseron/frontend/`) to **"TNS Surveillance"**, replace all Viseron logos/favicons/PWA icons using `assets/tns-logo.png`, build a dedicated **Components** page (`Components.tsx`) displaying all 24 user-facing components with live status, domain tags, and visual configuration/enablement, and verify with ESLint, TypeScript, Vitest, and Vite production bundling.
**Depends on:** Phase 2, Phase 3 (Plan 3.7 `/api/v1/components` registry API)
**Requirements:** REQ-12

**Plans:**
- [x] Plan 4.1: Generate TNS vector SVGs, padded favicons, and PWA icons from `assets/tns-logo.png` (Wave 1)
- [x] Plan 4.2: Rebrand page titles/dialogs/tooltips to `"TNS Surveillance"` and align `restart_tns` WS command (Wave 1)
- [x] Plan 4.3: Build Components API types, React Query hooks, card/detail dialog UI, and 25-component MSW mocks (Wave 1)
- [x] Plan 4.4: Rebrand HTML/manifests, Header/Drawer/Footer, and 6 UI views for landscape TNS logo and copy (Wave 2)
- [x] Plan 4.5: Assemble `Components.tsx`, wire admin route/navigation, add tests, build `dist`, and verify Tornado serving (Wave 3)

---

### Phase 5: Surveillance UX Reference Port (Grid UI, 3-Tier RBAC, Enhanced Logs & Health Monitoring)
**Objective:** Port UI and operational options from `viseron_old` without altering our native TNS backend/streaming/database logic: (1) `4/8/16/32/48/64` Live Surveillance Grid Matrix (`SurveillanceGridMatrix.tsx` in `Live.tsx`), (2) 3-tier Role-Based Access Control (`Super Admin` full access, `Live View + Playback`, `Live View Only`) with Login Access Requests & Approval UI, (3) Enhanced `Logs.tsx` (Live Refresh, All/Camera Only toggle, Camera display-name & event filters), and (4) Real-time System & Camera Health Monitoring (`/api/v1/system/health`, `Health.tsx`, and numeric Header offline counter).
**Depends on:** Phase 2, Phase 3, Phase 4
**Requirements:** REQ-15, REQ-16, REQ-17, REQ-18

**Plans:**
- [x] Plan 5.1: Live Grid Layout UI (`SurveillanceGridMatrix.tsx` 4/8/16/32/48/64 matrix + `Live.tsx` integration & tests) (Wave 1)
- [x] Plan 5.2: Backend 3-Tier Role Enforcement (`Super Admin`, `Live View + Playback`, `Live View Only`) & Access Requests APIs (Wave 1)
- [x] Plan 5.3: Enhanced Surveillance Logs UI (`Logs.tsx` Live Refresh, All/Camera toggle, Camera & Level filters) (Wave 1)
- [x] Plan 5.4: Frontend 3-Tier Role Labels, Login Access Requests, Super Admin Approval UI & Route/Drawer Guards (Wave 2)
- [x] Plan 5.5: System & Camera Health Monitoring (`/api/v1/system/health`, `Health.tsx`, numeric `Header.tsx` offline badge & full verification) (Wave 3)

---

### Phase 5.5: Multi-Vendor NVR / DVR Bulk Import & Non-Disruptive Hot-Add
**Objective:** Support onboarding multi-channel NVRs/DVRs from 14+ brands (Hikvision, Dahua, CP Plus, Uniview, TVT/Matrix, Reolink, Tiandy, Hanwha, Xiongmai, TP-Link VIGI, Axis, Bosch, Custom) via concurrent channel probing and atomic bulk import, while making camera/NVR hot-add non-disruptive to existing running cameras (`nvr` per-identifier reload + `go2rtc` REST live stream sync).
**Depends on:** Phase 5

**Plans:**
- [x] Plan 5.5.1: Non-disruptive hot-add reload (`nvr` per-identifier diff + `go2rtc` live stream sync) (Wave 1)
- [x] Plan 5.5.2: Multi-vendor NVR/DVR presets, concurrent `ffprobe` channel probe & `/api/v1/nvr/bulk` API (Wave 1)
- [x] Plan 5.5.3: "+ Add NVR / DVR" frontend UI (`AddNvrDialog.tsx`), `Cameras.tsx` integration, Vitest tests & build (Wave 2)

---

### Phase 5.6: Recording, Storage Directory & Playback Settings
**Objective:** Give admins full UI control over recording modes, storage directory selection, retention/quotas, and playback window configuration via a dedicated **Settings → Recording & Storage** page (`/settings/recording`) backed by `/api/v1/recording/*` APIs: (1) Server-side filesystem directory picker (supporting Windows drives `C:\`, `D:\`, etc. & Linux paths, folder creation, disk free/used space, writability check) writing `storage.recorder.tiers` in `config.yaml`, (2) Complete recording mode presets & combinations (`Off`, `Motion Only`, `24/7 Continuous Only`, `24/7 Continuous + Motion Events`, `AI Object Detection (YOLO)`, `24/7 Continuous + AI (YOLO)`, `Motion + AI Hybrid`) with Motion Detector (`background_subtractor`/`mog2`, `trigger_event_recording`), YOLO AI labels/confidence/model, Lookback/Idle Timeout, Continuous & Event retention (`max_age` days + `max_size` GB), optional Recording Schedule, and per-camera overrides, (3) Playback window configuration (default tab `events`/`timeline`, default playback speed, retention & active mode indicators, smart empty-state guidance on `Recordings.tsx` & `Events.tsx`), and (4) Syncing default recording triggers (`trigger_event_recording`, etc.) into `+ Add Camera` and `+ Add NVR / DVR`.
**Depends on:** Phase 5.5

**Plans:**
- [x] Plan 5.6.1: Cross-platform directory browser, 7-mode recording/tier/schedule/override config helper, playback store & unit tests (Wave 1)
- [x] Plan 5.6.2: `RecordingAPIHandler` (`/api/v1/recording/*`), v1 endpoint registration, camera/NVR default trigger sync & Tornado API tests (Wave 2)
- [x] Plan 5.6.3: Frontend typed recording API hooks, `DirectoryPickerDialog`, `RecordingScheduleSection` & MSW mocks (Wave 2)
- [x] Plan 5.6.4: `Settings → Recording & Storage` page (`RecordingSettings.tsx`), admin route & Settings index card (Wave 3)
- [x] Plan 5.6.5: Playback defaults (tab/speed), active mode/retention strip & smart empty-state guidance on `Events` & `Recordings` (Wave 3)
- [x] Plan 5.6.6: Sync default recording triggers & mode switches into `+ Add Camera` and `+ Add NVR / DVR` dialogs (Wave 3)
- [x] Plan 5.6.7: `RecordingSettings` & `PlaybackGuidance` Vitest suites, full lint/test/build/pytest/ruff pass & GSD changelog sync (Wave 4)

---

### Phase 5.7: ONVIF Discovery, Stream-Through-ONVIF & Global ONVIF Enablement
**Objective:** Enable ONVIF across all cameras and NVRs/DVRs with zero manual RTSP path guessing: (1) LAN WS-Discovery (`ONVIFDiscovery`) and multi-port (`Auto: 80/8000/8080/8899` + manual) Media `GetProfiles`/`GetStreamUri` probing helper & `/api/v1/onvif/*` endpoints (`discover`, `profiles`, `enable-all`), (2) Graceful per-camera ONVIF setup + auto-writing `onvif: cameras:` entries from `Add Camera` & `Add NVR / DVR` (`enable_onvif: true` default), and (3) UI support in `AddCameraDialog.tsx`, `AddNvrDialog.tsx` ("Scan LAN ONVIF", "Fetch ONVIF Streams / Stream through ONVIF", "Enable ONVIF"), plus 1-click "Enable ONVIF for Existing Cameras" action, backend/frontend tests, Vite build, and dual-OS + GSD changelog sync (`POST_PHASE_5_CHANGES.md`, `LINUX_GUIDE.md`, `WINDOWS_GUIDE.md`).
**Depends on:** Phase 5.6

**Plans:**
- [x] Plan 5.7.1: Harden ONVIF runtime/hot-reload lifecycle and build `onvif_discovery` helper + unit tests (Wave 1)
- [x] Plan 5.7.2: Add `/api/v1/onvif/*` endpoints, default ONVIF + auto-port in cameras/NVR APIs, and backend API tests (Wave 2)
- [x] Plan 5.7.3: Add frontend ONVIF API hooks/types/MSW mocks and upgrade `AddCameraDialog` with LAN scan & Stream-through-ONVIF (Wave 3)
- [x] Plan 5.7.4: Upgrade `AddNvrDialog` & `Cameras` 1-click Enable ONVIF, extend Vitest + full verification build, and sync GSD/OS guides (Wave 4)

---

### Phase 5.8: ONVIF UX Polish, Channel Ordering/Names Sync, Exclusive ONVIF Mode & Accurate Channel Probing
**Objective:** Fix live-verified ONVIF NVR/camera onboarding defects and polish UX: (1) Backend IP-sorted WS-Discovery, exclusion of bogus `video_source_token=None` profiles, pre-ranking channel grouping with natural numeric channel ordering (`1..16`), Main/Substream hint-aware ranking (`0x0` MainStream outranking `352x288` SubStream1), ONVIF `GetOSDs(ConfigurationToken=vsc.token)` real channel name extraction (`channel_name`) + `rtsp_port` parsing, and `channel_paths` explicit probing + template-optional NVR probe/bulk APIs; (2) Frontend exclusive `ONVIF` vs `Manual RTSP` mode (default `ONVIF` hiding manual RTSP fields), searchable MUI `Autocomplete` device/profile dropdowns, full device/profile field sync on switch, OSD channel names + channel search bar, non-wrapping toolbar alignment, and ONVIF-aware `Probe Online Channels`; (3) Comprehensive backend/frontend tests, Vite `dist` rebuild, and dual-OS + GSD changelog sync.
**Depends on:** Phase 5.7

**Plans:**
- [x] Plan 5.8.1: Backend ONVIF discovery IP sorting, channel ordering, OSD `channel_name`, Main/Sub ranking & explicit-path NVR probe/bulk (Wave 1)
- [x] Plan 5.8.2: Frontend exclusive `ONVIF` mode, searchable `Autocomplete` selectors, field sync, OSD channel names, search bar & toolbar polish (Wave 2)
- [x] Plan 5.8.3: Backend/Frontend verification suites, `npm run build`, and `LINUX_GUIDE.md` / `WINDOWS_GUIDE.md` sync (Wave 3)

---

### Phase 5.9: Multi-Channel NVR Scalability, Option C View-First Smart Idle & Resource Optimization
**Objective:** Eliminate multi-channel CPU, RAM, DB connection, and RTSP connection explosions across Windows and Linux NVR setups (16–32+ channels) using **Option C (KVMS Pro On-Demand + View-First Smart Idle + Everything Off by Default)**: (1) **Lazy SQLAlchemy Engine & Bounded Worker Pools** — defer `ENGINE` creation with `get_engine()` (`10/90`) and `get_worker_engine()` (`2/5`); (2) **In-Process Threads for Fragmenter & FFmpeg `frame_reader`** — convert both 148 MB child-process workers into lightweight shared thread-pool / `RestartableThread` + zero-copy `queue.Queue(maxsize=2)` pipelines (leaving `AbstractMotionDetectorScanner` untouched); (3) **Per-Host RTSP Throttle & Shared ONVIF Client** — bound concurrent `ffprobe` probes per host to 3 (`acquire_host_slot`) and reuse one `ONVIFClient` + cached WSDL handles per `(host, port, username)` with clean `ThreadWatchDog` teardown on `unload()`; (4) **View-First Smart Idle & Lazy `ffprobe`** — let `go2rtc` stay naturally pull-on-demand for `/live` with zero manual boot gate or streaming-mode toggle, boot Everything-Off cameras/channels in `view_first_idle=True, is_on=True, connected=True, live_stream_available=True` (`Stream(..., lazy_probe=True)` with ZERO eager `ffprobe`, ZERO `ffmpeg.exe`, and `<1s` boot for 17+ channels), wake lazily via `ensure_probed()` under `acquire_host_slot(3)` only on manual recording (returning to idle on stop), and keep active Recording/Motion/AI/Timelapse cameras running across restarts; (5) **Browser Canvas JPEG Cache & "Everything Off by Default"** — serve zero-burst cached `latest_snapshot.jpg` or `404` on `GET /api/v1/camera/<id>/snapshot`, upload browser `<canvas>` last-preview JPEGs from `LivePlayer` to `POST /api/v1/camera/<id>/snapshot/cache` (skipping `CameraCard` snapshot `setInterval` timers with `"Live View Ready"` placeholder when cold, while leaving `/live` and `Enable ONVIF` intact), and enforce `"motion_detector": "none"`, `enable_yolo: false`, `trigger_motion_recording: false`, and explicit `continuous_recording: false` across single cameras (`cameras.py` + `AddCameraDialog`), NVR/DVR bulk additions (`nvr.py` + `AddNvrDialog`), and global recording defaults/preset switching (`recording_config.py` + `RecordingSettings`).
**Depends on:** Phase 5.8

**Plans:**
- [x] Plan 5.9.1: Backend Resource Layer — Lazy DB Engine, In-Process `Fragmenter` & `frame_reader` Threads, RTSP Host Throttle & Shared ONVIF (`fbbf266`, `c9ab7ec`, `17abc3e`)
- [x] Plan 5.9.2: View-First Smart Idle (`75ece8a`), `5.9-1` Option C Hardening (`f766599`), Zero-Burst JPEG Cache (`2ddd494`), `system.py` Health & "Everything Off by Default" (`06c4e44`)
- [x] Plan 5.9.3: Frontend Option C UI — Minimal Add Dialogs, View-First `CameraCard`, `<canvas>` Cache, `EditCredentialsDialog` Substream, `Live` Record Wake Feedback & `Health` `"Live Ready"` (`cf81e5b`, `365e53e`, `f809250`)
- [x] Plan 5.9.4: Backend & Frontend Regression Tests, Production Build & Mandatory Dual-OS GSD Sync (`5c68113`, `2af3620`, `efe02c0`)

---

### Phase 5.10: KVMS-Grade Multi-Channel Performance, ONVIF Edge Motion & End-to-End Recording Pipeline Audit
**Objective:** Achieve KVMS Pro–grade smooth 16–32+ channel Live View + Motion + AI + 24/7 Recording across Windows and Ubuntu Linux while auditing and hardening the end-to-end recording pipeline across all 7 recording modes (`off`, `motion_only`, `continuous_only`, `continuous_motion`, `ai_yolo`, `continuous_ai`, `motion_ai_hybrid`) and all 4 formats (`copy`, `mp4`, `h265`, `h265_plus`), preserving all 25 native TNS components and **Option C View-First Smart Idle (`Off` by default)**:
1. **Auto Hardware Decode + Global All-Camera CPU Fallback + `-skip_frame nokey` (`5.10-1`, Wave 1):** Single global startup FFmpeg hardware decode probe (`cuda` -> `d3d11va` on Windows / `vaapi` on Ubuntu -> `cpu`) with a **process-wide global circuit-breaker fallback** (if *any single camera* hits consecutive initial hardware-decode failures, fall back to software CPU decode across *all* auto-hwaccel cameras immediately without checking each camera individually), pre-input `-skip_frame nokey` (`output_fps <= 1.5`) with automatic long-GOP (`>2.8s`) hot-swap guard, and `-vf scale=640:-2` detection cap when no face/plate post-processor (`dlib`/`compreface`/`fastalpr`) is attached (`build_segment_command()` untouched `-c:v copy`).
2. **Recording Retention, Event Concatenation & Continuous Sub-Range Download Audit (`5.10-2`, Wave 1):** Fix `check_tier.py` interval-aware `[orig_ctime, orig_ctime + duration]` matching so compacted hourly `YYYY-MM-DD_HH-00.mp4` files are never prematurely evicted while overlapping events or active continuous schedules remain inside retention; harden `Fragmenter.concatenate_fragments()` with `-f concat` fallback and compacted-hour sub-clip trimming for `create_event_clip: True`; fix `prepare_continuous_download()` (`hourly_compactor.py`) overlap queries & `-ss`/`-t` sub-range trimming across all 4 formats; remove duplicate download route in `api/v1/recordings.py`.
3. **Async Off-Transaction Thumbnails & Continuous Event Coalescing (`5.10-3`, Wave 2):** Move JPEG thumbnail encoding (`<=640px`, `q=82`, atomic `.tmp` rename, single-flight `latest_thumbnail.jpg`, `shared_frame=None` cached/go2rtc fallback) off the SQLAlchemy transaction into a bounded 2-worker pool (`recorder.py`), add a `20s` continuous-mode event merge grace window (`continuous_recording=True, create_event_clip=False`), downgrade 1s stop countdowns to `DEBUG`, and throttle `OperationStateSensor` / `ThumbnailImage` WS updates (`<= 1 / 2s`).
4. **Shared Per-Host ONVIF Edge Motion (`PullMessages`) + Auto-Fallback to `mog2` + Demand-Gated `frame_reader` (`5.10-4`, Wave 3):** Add `onvif` `motion_detector` domain sharing **one** `CreatePullPointSubscription` / `PullMessages` loop per NVR IP (`(host, port)`), defaulting ONVIF-configured cameras (when Motion/Motion+AI modes are enabled) to try **ONVIF Hardware Events first and auto-fallback to `mog2`** if unsupported, wake `NVR._run()` immediately on external motion events when `_frame_queue` is empty, and demand-gate `frame_reader` (`acquire_frame_reader` / `release_frame_reader(cooldown_sec=15)`) so pure external-motion cameras run **0** idle `frame_reader` decoders and wake on-demand for `yolo` (`scan_on_motion_only`) verification.
5. **Multi-System YOLO Tiering, Offline Model Lookup & Health/Settings UI Guardrails (`5.10-5`, Wave 4):** Fix Windows `AMD64` `requirements.txt` markers (`torch`, `torchvision`, `ultralytics`), resolve bundled offline `yolov8n.pt` paths before download (Phase 6 air-gapped readiness), auto-tier `yolo` runtime (`cuda:0` -> Intel `OpenVINO` -> bounded-thread `cpu`), expose `hwaccel_backend` / `global_hwaccel_fallback` / `ai_accelerator` / `active_frame_readers` / per-camera `decode_mode` & `motion_backend` in `/api/v1/system/health`, and surface Motion Engine selector + CPU-only AI capacity guardrails in `RecordingSettings.tsx`, `AddCameraDialog.tsx`, `AddNvrDialog.tsx`, and `Health.tsx`.
6. **7-Mode End-to-End Matrix Verification, Production Build & Dual-OS GSD Sync (`5.10-6`, Wave 5):** Full backend pytest matrix across all 7 recording modes, 4 formats, and Option C wake/sleep transitions, Vitest + ESLint + `tsc` + `npm run build` (`viseron/frontend/dist/`), and mandatory `.gsd/WINDOWS_GUIDE.md`, `.gsd/LINUX_GUIDE.md`, `.gsd/LINUX_VERIFICATION.md`, `.gsd/DEBUG.md`, and `.gsd/STATE.md` synchronization.
**Depends on:** Phase 5.9
**Requirements:** REQ-10, REQ-18, REQ-19, DECISION-007, DECISION-009

**Plans:**
- [x] Plan 5.10-1: Auto Hardware Decode Probe, Global All-Camera CPU Fallback, `-skip_frame nokey` & Dynamic GOP/Scale Guard (Wave 1) (`2722512`, `e1cf8ab`, `d728fb9`, `4e15e48`)
- [x] Plan 5.10-2: Recording Retention, Event Concatenation & Continuous Sub-Range Download Audit Fixes (Wave 1) (`68f2eed`, `1b9f5f9`, `450fbe8`, `6630a95`)
- [x] Plan 5.10-3: Async Off-Transaction Thumbnails, Continuous Event Coalescing & Throttled WS State Hygiene (Wave 2) (`80109d0`, `2289595`, `1aaab1a`)
- [x] Plan 5.10-4: Shared Per-Host ONVIF Edge Motion (`PullMessages`), Auto-Fallback to `mog2` & Demand-Gated `frame_reader` (Wave 3) (`86f27f6`, `2d89067`, `00d6e3e`, `7501bb4`)
- [x] Plan 5.10-5: Multi-System YOLO Runtime Tiering, Offline Model Lookup & Health/Settings UI Guardrails (Wave 4) (`25779c9`, `86c1fbe`, `8ece69b`, `cdbbcd9`)
- [x] Plan 5.10-6: 7-Mode Recording Pipeline Verification, Vitest/Production Build & Mandatory Dual-OS GSD Sync (Wave 5) (`dcbcbb8`, `185f7cd`, `62de792`, `9ac4a37`)

---

### Phase 5.15: Camera Lifecycle, Extensible Event Registry & Backpressure Contract
**Objective:** Introduce a component-agnostic per-camera lifecycle state machine (`CameraLifecycleManager` + ordered `10 -> 60` `CameraAttachment` contract carrying `ResourceBudget` + `capabilities()` + reusable refcounted `SharedResourcePool`), replace the closed PostgreSQL `triggertypes` enum with an extensible `EventTypeRegistry` + backward-compatible `VARCHAR(64)` migration chained off `f3b8d5c2a1e4` (`tripwire_events`), surface per-camera/per-attachment health to the operator, and add a **backpressure & concurrency contract** (bounded drop-aware frame queues + request-class Tornado executors) that fixes the multi-camera live-view freeze and all-camera `motion_detector` timeouts — all preserving `trigger_direction`, `TripwireEvents`, `yolo/_model_pool`, and existing analytics/people-counter flows.
**Depends on:** Phase 5.10
**Plans:** `.gsd/phases/5.15/` (`01-PLAN.md` – `05-PLAN.md`)
- [x] Wave 1 (`01`, `02`): `CameraAttachment` contract (+ `ResourceBudget`, `capabilities()`, `AttachmentHealth` telemetry) + `SharedResourcePool`; `EventTypeRegistry` + `GET /api/v1/events/types` + `VARCHAR(64)` migration `a1b2c3d4e5f6` (`LOWER(col::text)`) chained off `f3b8d5c2a1e4`
- [x] Wave 2 (`03`): `CameraState`, `CameraLifecycleController`, `CameraLifecycleManager` wired into `TNS`, `AbstractCamera`, `NVR.stop()`, `remove_cameras_endpoint()` + read-only per-camera/attachment health on `/api/v1/system/health`
- [x] Wave 3 (`04`): Registry-driven recorder clip paths + dynamic `RecordingTypeFilter` + synthetic `0`/`1`/`N` fault-isolation & refcount-swap test suite
- [x] Wave 4 (`05`): Backpressure contract — bounded drop-aware per-subscriber delivery driven by `ResourceBudget`, backpressure telemetry into health, and request-class Tornado executors (`hls_live` / `media_api` / `config_api`) with a shared `run_background()` fire-and-forget helper

---

> **Camera Control Plane roadmap (phases 7 to 9).** To be a true drop-in replacement for Milestone / Genetec / Hikvision iVMS / Dahua DSS, the operator must never leave TNS — including camera-side configuration. These phases build a single **Camera Control Plane** that owns every outbound write to the camera (generic ONVIF first, vendor adapters as overrides, capability-gated UI, desired-state reconciliation). They depend on the 5.15 `CameraAttachment.capabilities()` contract.

### Phase 5.20: Direct Cameras & Device Tools (no NVR needed)
**Objective:** Run a site without a recorder: add many IP cameras directly, move NVR channels to direct connections, and set up and administer the cameras (first password, password, address, clock) from TNS.

### Phase 5.21: Notice Lost Video, Handle a Slow Network
**Objective:** Say when recordings are incomplete and why, lose less on a slow network, and optionally record the sub stream until it recovers. Includes the fixes found on the way: joining, exports, times, web server pauses, damaged pictures.

### Phase 5.22: Alerts
**Objective:** One alert service with a bell menu and optional sending: camera offline, video being lost, disk filling (warns by default; deleting the oldest continuous recordings is optional), recorder failing.

### Phase 5.24: Evidence
**Objective:** Audit log of who did what, locks for important video that every way of deleting respects, and a signed proof file for exports with a page to check it.

---

### Phase 5.11: User Roles & Permissions
**Objective:** Three roles (Super Admin, Live View + Playback, Live View Only) limited to the assigned cameras, plus switches per user for single permissions, enforced in REST, WebSocket, `/files` and the UI. Login is always on, with a secure first run. Built with switches instead of the 10 checkboxes of DECISION-010; the permissions are in `tns/components/webserver/permissions.py`.
**Depends on:** Phase 5.10
**Requirements:** REQ-20
**Plans:** `.gsd/phases/5.11/PLAN.md`

---

### Phase 6: Installers TNS Server and TNS Client
**Order:** After phase 15. Windows first; Ubuntu waits for the Linux check (`.gsd/LINUX_VERIFICATION.md`).
**Objective:** Two offline installers for Windows. **TNS Server** installs the services with Python 3.12, the four free AI models with their licence texts (DECISION-025; no PyTorch, no YOLO), PostgreSQL, FFmpeg without GPL parts with its licence text (`scripts/fetch_ffmpeg.py`, DECISION-028), `go2rtc` as long as it is needed, and `viseron/frontend/dist/`. **TNS Client** is an Electron window for operator PCs, without server parts.
**Depends on:** Phases 14 and 15
**Requirements:** REQ-13, REQ-14, DECISION-029

**Plans:**
- [ ] Plan 6.1: TNS Server: build of the bundle, installer, removal, fresh machine
- [ ] Plan 6.2: TNS Client: window, choice of the server, several windows and full screen, installer, fresh machine
  - **Killer Wi-Fi software (decided by the user, 28 December):** the installer looks for the service `Killer Network Service`. If the PC has it, it stops it and sets its start to disabled, like on the development laptop. Its part `KAPS.exe` asks for a Wi-Fi scan every 5 minutes, and live view pauses (LAPTOP-JUMPS-BETWEEN-ACCESS-POINTS in the bug log). The Wi-Fi driver is separate and stays. The installer has the administrator rights this needs. It says that it did this, remembers the start type that was set before, and removing TNS puts it back. A PC without the service: nothing happens, no error. An update of the Killer software can switch it on again, so an update of TNS checks again.
- [ ] Plan 6.3: Measure 16, 25, 36 and 64 live pictures in TNS Client on a usual PC. The result decides whether a native video wall is needed
- [ ] Plan 6.4: Ubuntu installers (`.deb`), later

---

### Phase 7: Camera Settings from TNS
**Already there:** clock, password and IP changes (`tns/helpers/onvif_admin.py`, `camera_provisioning.py`). Reuse them.
**Objective:** (1) New `tns/components/camera_control/` component owning outbound camera writes via generic ONVIF `Media`/`Imaging`/`Device` services (vendor adapters stubbed): network discovery (ONVIF WS-Discovery + vendor search), **encoder config (substream GOP/FPS/bitrate/codec/resolution)** — directly fixing the long-GOP live-view "freeze on open" — time/NTP push on add + drift re-sync, image basics (brightness/contrast/WDR/day-night), OSD overlays, and a TNS-managed per-camera service user. Every write is read-back-and-verified; config is stored desired-state and re-applied on reconnect/factory-reset. Capability-probed UI (`control.encoder`, `control.image`, …) gated on `CameraAttachment.capabilities()`. Closes ~60% of reasons to open the camera web UI. (2) Extend the control plane with privacy masks, camera-side motion zones (offloading motion off the VMS CPU), PTZ presets/tours/home/idle-return, audio config + two-way talk, and alarm I/O (dry-contact inputs → relay outputs, event-to-output wiring). Vendor adapters fleshed out where generic ONVIF falls short (Hikvision ISAPI, Dahua CGI, CP Plus), always with a generic ONVIF fallback.
**Depends on:** Phase 5.15 (`capabilities()`, lifecycle, health surface)

### Phase 8: Upkeep (Firmware, Camera Settings)
**Moved:** backup and restore of the TNS settings is in phase 15 since 2026-12-30.
**Objective:** Firmware inventory + vendor-approved update (config backed up first), per-camera config backup/restore (RMA replacement), drift self-heal loop (re-apply desired config when a camera drops it), and fully capability-driven UI gating so only supported controls show per model.
**Depends on:** Phase 7

### Phase 9: Use the Analytics of the Cameras
**Objective:** When a camera exposes NPU-side analytics (line-cross/intrusion/loitering/people-count/face-capture), prefer the camera's native events over on-VMS YOLO via the `EventTypeRegistry` + `edge.*` capabilities, falling back to VMS analytics when absent — large CPU savings on 16+ channel installs (directly relieves the load behind the 5.15.05 backpressure problem).
**Depends on:** Phase 5.15 (event registry, capabilities), phase 7

### Phase 10: Fill Gaps from the Camera's Memory Card (direct cameras)
**Objective:** Fetch missing video over ONVIF Profile G once the connection is healthy again. Stops after the check if the cameras do not support it.
**Depends on:** The user's OK and a direct camera with a memory card

### Phase 11: Own File Type TNS Video and TNS Player
**Objective:** Downloads as one signed `.tnsv` file, optionally locked with a password, that plays in TNS Player, a separate program that can go into the export (DECISION-026).
**Order:** Built before the owed checks and phases 6 to 10 (user, 29 December).
**Plans:** `.gsd/phases/11/PLAN.md`

### Phase 12: Design and Proof for 300 Cameras
**Objective:** The user approves `.gsd/FOUNDATION.md`. Then two small programs prove the risky parts: a recorder in Go with 300 simulated cameras, a power cut and a rebuilt index; and AI on the graphics card from a Windows service. The old recorder is measured the same way with 50, 100, 200 and 300 cameras, to compare. If a proof fails, DECISION-029 is looked at again.
**Depends on:** A server or strong PC for the numbers that count
**Also measured:** encrypted recording. **Also tried:** two recorders on one PC, one ended by force; no second server is needed.
**Requirements:** REQ-22, REQ-24, REQ-25, REQ-27, REQ-32, REQ-33

### Phase 13: The Recorder in Go
**Objective:** Records, indexes, serves live view, playback and the pictures for the AI, over one connection per camera stream. Runs next to the old recorder on the same cameras until it has recorded for 30 days without losing video. What the old one does stays: locks, retention, reasons for lost video, formats, camera times.
**Depends on:** Phase 12
**Requirements:** REQ-23, REQ-24, REQ-25, REQ-32, REQ-33, REQ-40

### Phase 14: Services and Move
**Objective:** Management and AI become services of their own. Recordings of existing installations are moved over, with a way back (settings: phase 21).
**Depends on:** Phase 13
**Requirements:** REQ-26, REQ-27, REQ-28

### Phase 15: Security, Backup, Updates and Licences
**Objective:** Backup and restore of the TNS settings, also on a new server (most customers have only one). HTTPS, encrypted camera passwords, encrypted connections between the parts, signed updates with a way back, licences without the internet.
**Depends on:** Phase 14
**Requirements:** REQ-29, REQ-30, REQ-31, REQ-39, REQ-41

### Phase 16: Long Test and Pilot Customer
**Objective:** 300 cameras for 30 days with power cuts, full drives, network failures and restarted cameras. Then one real site, first with 16 to 50 cameras, then 100, then 300.
**Depends on:** Phase 6
**Requirements:** REQ-22

### Phase 17: Company Login, Protected Log and Covered Cameras
**Objective:** What large customers expect before they buy: Active Directory / LDAP, two-factor login with an app that needs no internet, an activity log that shows changes and can be copied to another computer, and an alarm when a camera is covered, moved, out of focus or black (sheet VA-02).
**Depends on:** Phase 15
**Requirements:** REQ-34, REQ-35, REQ-36

### Phase 18: AI Rules, Maps, Bookmarks and Exports with Several Cameras
**Objective:** Rules on top of the detection of today (sheet VA-04, VA-05, VA-12, VA-27, ITMS-06, VIDS-01, VIDS-03), each with a test on recorded video that counts right and wrong alarms. Site maps, bookmarks, and TNS Video with several cameras at the same time.
**Depends on:** Phase 16
**Requirements:** REQ-37, REQ-38

### Phase 19: A Second Server That Takes Over
**Objective:** A second recorder takes over cameras when the first one fails, and the timeline joins both. Optional for the customer.
**Starts when:** a customer wants it. The user has no spare server; until then the design and the test on one PC are enough.
**Requirements:** REQ-33

### Phase 20: Large Extras
**Objective:** Native video wall for 64 to 100 pictures, mobile app, search for people by clothing, traffic functions, connection to door systems. Each one gets its own phase when it starts.
**Starts when:** a customer wants one of them.

### Phase 21: Settings in the Database, One Page per Camera
**Objective:** Settings move from `config.yaml` into the database, with a check at the field, history, undo, encrypted passwords, export and import. Forms replace the text editor of the components. Every camera gets one page with everything about it, and the menu is arranged by subject like at Axis and Nx.
**Order:** After phase 12, before phase 13, because the new recorder gets its orders from these settings.
**Depends on:** Phase 12
**Requirements:** REQ-42, REQ-43

---

## Progress

✅ built · ⬜ not started · 🔄 in progress · ⏸️ set aside. "Check owed" items are listed in [`STATE.md`](STATE.md).

| Phase | Status | Started | Completed | Notes |
|---|---|---|---|---|
| 1 | ✅ | 2026-12-03 | 2026-12-03 |  |
| 2 | ✅ | 2026-12-03 | 2026-12-03 |  |
| 3 | ✅ | 2026-12-03 | 2026-12-03 |  |
| 4 | ✅ | 2026-12-03 | 2026-12-03 |  |
| 5 | ✅ | 2026-12-04 | 2026-12-04 |  |
| 5.5 | ✅ | 2026-12-04 | 2026-12-04 |  |
| 5.6 | ✅ | 2026-12-04 | 2026-12-04 |  |
| 5.7 | ✅ | 2026-12-08 | 2026-12-08 |  |
| 5.8 | ✅ | 2026-12-09 | 2026-12-09 |  |
| 5.9 | ✅ | 2026-12-09 | 2026-12-10 |  |
| 5.10 | ✅ | 2026-12-14 | 2026-12-15 |  |
| 5.11 | ✅ | 2026-12-23 | 2026-12-23 | Real-camera check owed |
| 5.12 | ✅ | 2026-12-15 | 2026-12-17 | Analytics, tripwire, compute settings. Folders of 5.12–5.14 removed at the user's request; tripwire rewritten 2026-12-22 |
| 5.15 | ✅ | 2026-12-19 | 2026-12-22 | Check with 16 live channels owed |
| 5.20 | ✅ | 2026-12-23 | 2026-12-23 | Real-camera check owed |
| 5.21 | ✅ | 2026-12-24 | 2026-12-24 | Real-camera check partly done |
| 5.22 | ✅ | 2026-12-25 | 2026-12-25 | Real-camera check owed |
| 5.24 | ✅ | 2026-12-26 | 2026-12-26 | Real-camera check owed |
| 5.25 | ✅ | 2026-12-28 | 2026-12-28 | Built as part of the plan for all open bugs |
| 6 | ⬜ | — | — | Rewritten 2026-12-30: TNS Server and TNS Client. After phase 15 |
| 7 | ⬜ | — | — | Was 5.16 and 5.17 |
| 8 | ⬜ | — | — | Was 5.18 |
| 9 | ⬜ | — | — | Was 5.19 |
| 10 | ⬜ | — | — | Was 5.23 |
| 11 | ✅ | 2026-12-30 | 2026-12-30 | Not built on Ubuntu yet |
| 12 | ⬜ | — | — | Next. The design waits for the user |
| 13 | ⬜ | — | — |  |
| 14 | ⬜ | — | — |  |
| 15 | ⬜ | — | — |  |
| 16 | ⬜ | — | — |  |
| 17 | ⬜ | — | — | Before phase 6 |
| 18 | ⬜ | — | — |  |
| 19 | ⬜ | — | — | Only when a customer wants it |
| 20 | ⬜ | — | — | Only when a customer wants it |
| 21 | ⬜ | — | — | Before phase 13 |
