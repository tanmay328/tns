# Requirements

> Milestone: `v1.0-native`
> Updated: 2026-12-17 (Phase 5.12 code-complete; Phase 5.11 next)

## Overview
Requirements derived from `SPEC.md` to rebrand Viseron to **TNS** (backend) / **TNS Surveillance** (frontend) and run natively on Windows and Ubuntu Linux with full component parity and OS installers.

---

## Functional Requirements

| ID | Requirement | Source | Phase | Status |
|----|-------------|--------|-------|--------|
| REQ-00 | Complete backend rebrand: rename Python package `viseron/viseron/` -> `viseron/tns/`, update `pyproject.toml`, `setup.py`, core class `TNS`, loggers (`tns.*`), env vars (`TNS_*`), `tns.log`, `.tns` storage, `tns` DB/service identifiers, and all `tests/` imports & references | SPEC Goal 1 | 1 | Complete |
| REQ-01 | Cross-platform path & temp directory resolution (`TNS_CONFIG_DIR`, `TNS_TEMP_DIR`, `TNS_DATA_DIR`, `TNS_SEGMENTS_DIR`, OS app-data defaults e.g. `%LOCALAPPDATA%\TNS\config` and `~/.config/tns`) replacing `/config`, `/tmp/*`, `/segments` | SPEC Goal 2 | 1 | Complete |
| REQ-02 | Cross-platform process entrypoint & signal handling (`SIGINT`/`SIGTERM` + cross-platform reload/shutdown events without `SIGHUP`/`SIGKILL`/`signal.pause()`) | SPEC Goal 2 | 1 | Complete |
| REQ-03 | Cross-platform multiprocessing (`spawn` on Windows, `forkserver` on Linux) and `psutil`-based process tree termination replacing `os.setsid`/`os.killpg` | SPEC Goal 2 | 1 | Complete |
| REQ-04 | Guarded OS-specific imports & helpers (`resource`, `pwd`, `/proc/self/fd`, `/dev/dri`) across core and components | SPEC Goal 2 | 1 | Complete |
| REQ-05 | Native Tornado static frontend serving (`frontend/dist`), SPA fallback, and Ingress/baseUrl handling on port `8888` without Nginx | SPEC Goal 4 | 2 | Complete |
| REQ-06 | Native authenticated `/live` WebSocket proxy in Tornado forwarding to `go2rtc` (`localhost:1984/api/ws`) with camera access token check | SPEC Goal 4 | 2 | Complete |
| REQ-07 | Native `go2rtc` subprocess supervisor managed by TNS (auto-start, config write, restart, shutdown on Windows & Ubuntu) | SPEC Goal 4 | 2 | Complete |
| REQ-08 | Native PostgreSQL initialization, lifecycle management, and Alembic migration runner (local managed `tns` cluster + external `POSTGRES_DATABASE_URL` support) | SPEC Goal 4 | 2 | Complete |
| REQ-09 | Full component & domain parity verification across all 25 backend components (24 user-facing + `data_stream`) and 8 domains (`camera`, `face_recognition`, `image_classification`, `license_plate_recognition`, `motion_detector`, `nvr`, `object_detector`, `post_processor`) | SPEC Goal 3 | 3 | Complete |
| REQ-10 | Native hardware acceleration profiles for Windows (CUDA/NVDEC, D3D11VA/DXVA2, CPU) and Ubuntu (CUDA, VA-API, OpenCL, Hailo/EdgeTPU) with graceful fallback | SPEC Goal 3 | 3 | Complete |
| REQ-11 | Protocol & notification parity (`onvif` + PTZ, `mqtt` + HA discovery, `discord`, `telegram`, `gotify`, `webhook`) plus `/api/v1/components` registry & status API on native Windows & Ubuntu | SPEC Goal 3 | 3 | Complete |
| REQ-12 | Complete Frontend UI rebrand to **"TNS Surveillance"** everywhere, replace all Viseron logos/favicons/PWA icons using `assets/tns-logo.png`, and add a dedicated **Components** UI page displaying all 24 user-facing components (live status, domains, visual configuration/actions) | SPEC Goal 1, 3 | 4 | Complete |
| REQ-13 | Windows offline Electron desktop installer (`TNS-Surveillance-Setup.exe` via `electron-builder` NSIS) bundling Electron shell + tray + Electron-managed backend (`TNS_NO_SUPERVISOR=1`), portable Python 3.12, CUDA PyTorch wheels, pre-cached `yolov8n.pt`, PostgreSQL 16 (port `55432`), FFmpeg/FFprobe, `go2rtc.exe`, and `viseron/frontend/dist/` | SPEC Goal 5, DECISION-011 | 6 | Pending |
| REQ-14 | Ubuntu Linux offline Electron desktop installer (`tns-surveillance.deb` / `.AppImage` via `electron-builder`) bundling Electron shell + tray + Electron-managed backend (`TNS_NO_SUPERVISOR=1`), portable Python 3.12, CUDA PyTorch wheels, pre-cached `yolov8n.pt`, PostgreSQL 16 (port `55432`), static FFmpeg/FFprobe, `go2rtc`, and `viseron/frontend/dist/` | SPEC Goal 5, DECISION-011 | 6 | Pending |
| REQ-15 | High-density live grid matrix (`4, 8, 16, 32, 48, 64` slots with pagination & empty-slot actions) in `Live.tsx` (`SurveillanceGridMatrix.tsx`) using native `/live` WebRTC/MSE pipeline | User Request (`viseron_old` ref) | 5 | Complete |
| REQ-16 | 3-tier user role access (`Super Admin` full access, `Live View + Playback`, `Live View Only`) enforcing playback/API gates + Login Access Requests & Super Admin Approval UI | User Request (`viseron_old` ref) | 5 | Complete |
| REQ-17 | Enhanced Surveillance Logs UI (`Logs.tsx` Live Refresh, Show All/Camera Only toggle, dynamic Camera display-name filter, Event Category & Level filters) | User Request (`viseron_old` ref) | 5 | Complete |
| REQ-18 | Real-time System & Camera Health Monitoring (`/api/v1/system/health` + `/api/v1/health` reporting native `:8888`, `go2rtc :1984`, PostgreSQL, CPU/RAM/Disk, camera status/FPS + `Health.tsx` + `Header.tsx` offline badge) | User Request (`viseron_old` ref) | 5 | Complete |
| REQ-19 | KVMS-grade multi-channel decode/motion/AI performance & end-to-end recording pipeline audit across all 7 presets: auto hwaccel (`cuda`/`d3d11va`/`vaapi`) with global all-camera CPU fallback, `-skip_frame nokey` + long-GOP guard, shared per-host ONVIF Edge Motion (`PullMessages`) defaulting ONVIF cameras with `mog2` auto-fallback, demand-gated `frame_reader`, async 640px thumbnails + continuous event coalescing, interval-aware `check_tier.py` retention & sub-range 4-format downloads on compacted hourly `.mp4`s, tiered offline-ready `yolo` (`CUDA`/`OpenVINO`/bounded `CPU`), and Option C View-First Smart Idle (`Off` by default) | User Request, DECISION-009 | 5.10 | Complete |
| REQ-20 | Granular per-user RBAC permission checkboxes on top of the 3 base roles (`admin`/`write`/`read`), scoped to `assigned_cameras`, covering all 10 surveillance/admin capabilities across API, WebSockets, and UI | User Request, DECISION-010 | 5.11 | Pending |
| REQ-21 | Analytics event recording (trespass / people counter / LPR) off-by-default, per-camera tripwire draw on clean HD stills, Compute & Accelerators settings (recording-store prefs), and Recordings Clips/Snapshots browsing with analytics type filters | User Request, DECISION-013–015 | 5.12 | Complete (commit pending) |

---

## Non-Functional Requirements

| ID | Requirement | Category | Phase | Status |
|----|-------------|----------|-------|--------|
| NFR-01 | Upstream `config.yaml` and `secrets.yaml` component schemas remain compatible with TNS native builds | Compatibility | 1-3 | Complete |
| NFR-02 | Clean shutdown terminates all child processes (`ffmpeg`, `go2rtc`, worker processes) with zero orphaned processes on Windows and Ubuntu | Reliability | 1-2 | Complete |
| NFR-03 | Web UI & live streams load with <500ms proxy overhead via Tornado native server on `:8888` | Performance | 2, 4 | Pending |
| NFR-04 | Code passes `ruff check`, `mypy` (where applicable), `pytest`, `npm run lint`, and `npm run build` | Quality | All | Pending |
| NFR-05 | Fresh-machine install completes end-to-end without Docker or manual file patching | Deployability | 6 | Pending |

---

## Constraints

| ID | Constraint | Source | Impact |
|----|------------|--------|--------|
| CON-01 | Zero Docker / s6-overlay / Nginx runtime dependency | SPEC | Requires native process, DB, and proxy replacement |
| CON-02 | Python ML dependencies (`torch`, `dlib`, `ultralytics`, `fast-alpr`) require Python 3.11/3.12 compatibility in native environments | Technical | Installers must provision a tested Python runtime rather than relying on host Python 3.15 |
| CON-03 | `viseron/pyproject.toml` Ruff rules (`os.path` over `pathlib`, Google docstrings) | Codebase | All new Python code must follow Ruff lint standards |

---

## Traceability Matrix

| Requirement | Phase | Plans | Status |
|-------------|-------|-------|--------|
| REQ-00 | 1 | 1.1 | Complete |
| REQ-01 | 1 | 1.2, 1.4 | Complete |
| REQ-02 | 1 | 1.2 | Complete |
| REQ-03 | 1 | 1.3 | Complete |
| REQ-04 | 1 | 1.2, 1.4 | Complete |
| REQ-05 | 2 | 2.1 | Complete |
| REQ-06 | 2 | 2.2 | Complete |
| REQ-07 | 2 | 2.3 | Complete |
| REQ-08 | 2 | 2.4 | Complete |
| REQ-09 | 3 | 3.1–3.6 | Complete |
| REQ-10 | 3 | 3.1, 3.2, 3.5 | Complete |
| REQ-11 | 3 | 3.4, 3.7 | Complete |
| REQ-12 | 4 | 4.1–4.5 | Complete |
| REQ-13 | 6 | TBD (Phase 6) | Pending |
| REQ-14 | 6 | TBD (Phase 6) | Pending |
| REQ-15 | 5 | 5.1 | Complete |
| REQ-16 | 5 | 5.2, 5.4 | Complete |
| REQ-17 | 5 | 5.3 | Complete |
| REQ-18 | 5 | 5.5 | Complete |
| REQ-19 | 5.10 | 5.10-1–5.10-6 | Complete |
| REQ-20 | 5.11 | TBD (Phase 5.11) | Pending |
| REQ-21 | 5.12 | 5.12 wave + HANDOFF | Complete (commit pending) |
