# Requirements

> Milestone: `v1.0-native`. Goals since 2026-12-30: DECISION-029.
> No status here: see the Progress table in [`ROADMAP.md`](ROADMAP.md).

## Overview
Requirements derived from `SPEC.md`. REQ-00 to REQ-21 built the native TNS on one PC, and their sources name the goals of the first SPEC. REQ-22 and later are the foundation for 300+ cameras.

---

## Functional Requirements

| ID | Requirement | Source | Phase |
|----|-------------|--------|-------|
| REQ-00 | Complete backend rebrand: rename Python package `viseron/viseron/` -> `viseron/tns/`, update `pyproject.toml`, `setup.py`, core class `TNS`, loggers (`tns.*`), env vars (`TNS_*`), `tns.log`, `.tns` storage, `tns` DB/service identifiers, and all `tests/` imports & references | SPEC Goal 1 | 1 |
| REQ-01 | Cross-platform path & temp directory resolution (`TNS_CONFIG_DIR`, `TNS_TEMP_DIR`, `TNS_DATA_DIR`, `TNS_SEGMENTS_DIR`, OS app-data defaults e.g. `%LOCALAPPDATA%\TNS\config` and `~/.config/tns`) replacing `/config`, `/tmp/*`, `/segments` | SPEC Goal 2 | 1 |
| REQ-02 | Cross-platform process entrypoint & signal handling (`SIGINT`/`SIGTERM` + cross-platform reload/shutdown events without `SIGHUP`/`SIGKILL`/`signal.pause()`) | SPEC Goal 2 | 1 |
| REQ-03 | Cross-platform multiprocessing (`spawn` on Windows, `forkserver` on Linux) and `psutil`-based process tree termination replacing `os.setsid`/`os.killpg` | SPEC Goal 2 | 1 |
| REQ-04 | Guarded OS-specific imports & helpers (`resource`, `pwd`, `/proc/self/fd`, `/dev/dri`) across core and components | SPEC Goal 2 | 1 |
| REQ-05 | Native Tornado static frontend serving (`frontend/dist`), SPA fallback, and Ingress/baseUrl handling on port `8888` without Nginx | SPEC Goal 4 | 2 |
| REQ-06 | Native authenticated `/live` WebSocket proxy in Tornado forwarding to `go2rtc` (`localhost:1984/api/ws`) with camera access token check | SPEC Goal 4 | 2 |
| REQ-07 | Native `go2rtc` subprocess supervisor managed by TNS (auto-start, config write, restart, shutdown on Windows & Ubuntu) | SPEC Goal 4 | 2 |
| REQ-08 | Native PostgreSQL initialization, lifecycle management, and Alembic migration runner (local managed `tns` cluster + external `POSTGRES_DATABASE_URL` support) | SPEC Goal 4 | 2 |
| REQ-09 | The components TNS offers and the domains (`camera`, `face_recognition`, `image_classification`, `license_plate_recognition`, `motion_detector`, `nvr`, `object_detector`, `post_processor`) work natively. Parity with all of Viseron is no requirement any more | DECISION-029 | 3 |
| REQ-10 | Native hardware acceleration profiles for Windows (CUDA/NVDEC, D3D11VA/DXVA2, CPU) and Ubuntu (CUDA, VA-API, OpenCL, Hailo/EdgeTPU) with graceful fallback | SPEC Goal 3 | 3 |
| REQ-11 | Protocol & notification parity (`onvif` + PTZ, `mqtt` + HA discovery, `discord`, `telegram`, `gotify`, `webhook`) plus `/api/v1/components` registry & status API on native Windows & Ubuntu | SPEC Goal 3 | 3 |
| REQ-12 | Complete Frontend UI rebrand to **"TNS Surveillance"** everywhere, replace all Viseron logos/favicons/PWA icons using `assets/tns-logo.png`, and add a dedicated **Components** UI page displaying all user-facing components (live status, domains, visual configuration/actions) | SPEC Goal 1, 3 | 4 |
| REQ-13 | Offline installer **TNS Server** for Windows: installs the services, PostgreSQL, FFmpeg without GPL parts, `go2rtc` as long as it is needed, the four free AI models and the web interface. No PyTorch, no YOLO | DECISION-029, DECISION-025, DECISION-028 | 6 |
| REQ-14 | Offline installer **TNS Client** for Windows (Electron) for operator PCs: finds or is told its server, holds no video and no server parts. Installers for Ubuntu follow later | DECISION-029 | 6 |
| REQ-15 | High-density live grid matrix (numeric tiers from `NUMERIC_GRID_TIERS` in `GridLayoutTypes.ts`, now 4 to 1024 slots, with pagination & empty-slot actions) in `Live.tsx` (`SurveillanceGridMatrix.tsx`) using native `/live` WebRTC/MSE pipeline | User Request (`viseron_old` ref) | 5 |
| REQ-16 | 3-tier user role access (`Super Admin` full access, `Live View + Playback`, `Live View Only`) enforcing playback/API gates + Login Access Requests & Super Admin Approval UI | User Request (`viseron_old` ref) | 5 |
| REQ-17 | Enhanced Surveillance Logs UI (`Logs.tsx` Live Refresh, Show All/Camera Only toggle, dynamic Camera display-name filter, Event Category & Level filters) | User Request (`viseron_old` ref) | 5 |
| REQ-18 | Real-time System & Camera Health Monitoring (`/api/v1/system/health` + `/api/v1/health` reporting native `:8888`, `go2rtc :1984`, PostgreSQL, CPU/RAM/Disk, camera status/FPS + `Health.tsx` + `Header.tsx` offline badge) | User Request (`viseron_old` ref) | 5 |
| REQ-19 | KVMS-grade multi-channel decode/motion/AI performance & end-to-end recording pipeline audit across all 7 presets: auto hwaccel (`cuda`/`d3d11va`/`vaapi`) with CPU fallback per camera, `-skip_frame nokey` + long-GOP guard, shared per-host ONVIF Edge Motion (`PullMessages`) defaulting ONVIF cameras with `mog2` auto-fallback, demand-gated `frame_reader`, async 640px thumbnails + continuous event coalescing, interval-aware `check_tier.py` retention & sub-range 4-format downloads on compacted hourly `.mp4`s, tiered offline-ready `yolo` (`CUDA`/`OpenVINO`/bounded `CPU`), and Option C View-First Smart Idle (`Off` by default) | User Request, DECISION-009 | 5.10 |
| REQ-20 | Three roles limited to `assigned_cameras`, plus switches per user for single permissions (`tns/components/webserver/permissions.py`), enforced across API, WebSockets, `/files` and UI | User Request, DECISION-010 | 5.11 |
| REQ-21 | Analytics event recording (trespass / people counter / LPR) off-by-default, per-camera tripwire draw on clean HD stills, Compute & Accelerators settings (recording-store prefs), and Recordings Clips/Snapshots browsing with analytics type filters | User Request, DECISION-013–015 | 5.12 |
| REQ-22 | One server records 300 simulated cameras for 30 days without losing video through TNS, with power cuts, full drives and network failures | DECISION-029 | 12, 16 |
| REQ-23 | Recorder as a program of its own (Go): one connection per camera stream for recording, live view and AI; goes on without management, AI and database | DECISION-029 | 13 |
| REQ-24 | Recording format and index that need far fewer rows, use 64-bit numbers, and can be rebuilt from the video files | DECISION-029 | 12, 13 |
| REQ-25 | IDs of servers, cameras and recordings that are unique everywhere and never change | DECISION-029 | 12, 13 |
| REQ-26 | The server parts run as Windows services with the least rights, and start without a login | DECISION-029 | 14 |
| REQ-27 | API with version numbers between client, management, recorder and AI | DECISION-029 | 12, 14 |
| REQ-28 | Recordings and settings of existing TNS installations are moved over, with a way back | DECISION-029 | 14 |
| REQ-29 | HTTPS between client and server, encrypted connections between the parts, camera passwords stored encrypted | DECISION-029 | 15 |
| REQ-30 | Signed updates, also offline, that return to the old version if they fail | DECISION-029 | 15 |
| REQ-31 | Licences that work without the internet. A licence problem never stops a running recording without a warning long before | DECISION-029 | 15 |
| REQ-32 | Recordings can be encrypted on the drive, with a recovery key that must be saved first | DECISION-030 | 12, 13 |
| REQ-33 | TNS is complete with one server. A second recorder can be added later without changing format, IDs or API | DECISION-030 | 12, 13, 19 |
| REQ-34 | Login with accounts of the company (Active Directory / LDAP), and two-factor login that also works without the internet | DECISION-030 | 17 |
| REQ-35 | The activity log shows if entries were changed or removed, and can be copied to another computer | DECISION-030 | 17 |
| REQ-36 | An alarm names the camera when it is covered, moved, out of focus or black | DECISION-030 | 17 |
| REQ-37 | AI rules on top of the detection of today: loitering, zone intrusion, queue length, wrong way, stopped vehicle, illegal parking | DECISION-030 | 18 |
| REQ-38 | Site maps with cameras, bookmarks in recordings, several cameras in one export | DECISION-030 | 18 |
| REQ-39 | Backup and restore of the settings, also on a new server | DECISION-030 | 15 |
| REQ-40 | Finished recordings can be moved to network storage by a schedule. New video goes to a local drive first, and recording goes on when the network is away | DECISION-030 | 13 |
| REQ-41 | Before the first sale every part has a licence that allows it (table in `FOUNDATION.md`, point 10). All components stay in the code | DECISION-029 | 15 |
| REQ-42 | Settings are stored in the database with history, undo and encrypted passwords, and are changed only on pages | User Request, DECISION-031 | 21 |
| REQ-43 | Everything about one camera is on one page; every setting has one place and can be found by its name | User Request, DECISION-031 | 21 |

---

## Non-Functional Requirements

| ID | Requirement | Category | Phase |
|----|-------------|----------|-------|
| NFR-01 | Settings and recordings of earlier TNS versions can be moved over. Compatibility with Viseron is not required (DECISION-029) | Compatibility | 14 |
| NFR-02 | Clean shutdown terminates all child processes (`ffmpeg`, `go2rtc`, worker processes) with zero orphaned processes on Windows and Ubuntu | Reliability | 1-2 |
| NFR-03 | Web UI & live streams load with <500ms proxy overhead via Tornado native server on `:8888` | Performance | 2, 4 |
| NFR-04 | Code passes `ruff check`, `mypy` (where applicable), `pytest`, `go vet`, `go test`, `npm run lint`, and `npm run build` | Quality | All |
| NFR-05 | Fresh-machine install completes end-to-end without Docker or manual file patching | Deployability | 6 |

---

## Constraints

| ID | Constraint | Source | Impact |
|----|------------|--------|--------|
| CON-01 | Zero Docker / s6-overlay / Nginx runtime dependency | SPEC | Requires native process, DB, and proxy replacement |
| CON-02 | The Python parts need Python 3.12 with the packages of `viseron/requirements.txt` | Technical | Installers bring a tested Python and never use the one of the PC |
| CON-03 | `viseron/pyproject.toml` Ruff rules (`os.path` over `pathlib`, Google docstrings) | Codebase | All new Python code must follow Ruff lint standards |

---

## Traceability Matrix

| Requirement | Phase | Plans |
|-------------|-------|-------|
| REQ-00 | 1 | 1.1 |
| REQ-01 | 1 | 1.2, 1.4 |
| REQ-02 | 1 | 1.2 |
| REQ-03 | 1 | 1.3 |
| REQ-04 | 1 | 1.2, 1.4 |
| REQ-05 | 2 | 2.1 |
| REQ-06 | 2 | 2.2 |
| REQ-07 | 2 | 2.3 |
| REQ-08 | 2 | 2.4 |
| REQ-09 | 3 | 3.1–3.6 |
| REQ-10 | 3 | 3.1, 3.2, 3.5 |
| REQ-11 | 3 | 3.4, 3.7 |
| REQ-12 | 4 | 4.1–4.5 |
| REQ-13 | 6 | TBD |
| REQ-14 | 6 | TBD |
| REQ-15 | 5 | 5.1 |
| REQ-16 | 5 | 5.2, 5.4 |
| REQ-17 | 5 | 5.3 |
| REQ-18 | 5 | 5.5 |
| REQ-19 | 5.10 | 5.10-1–5.10-6 |
| REQ-20 | 5.11 | `phases/5.11/PLAN.md` |
| REQ-21 | 5.12 | — (folder removed) |
| REQ-22 | 12, 16 | TBD |
| REQ-23 | 13 | TBD |
| REQ-24 | 12, 13 | TBD |
| REQ-25 | 12, 13 | TBD |
| REQ-26 | 14 | TBD |
| REQ-27 | 12, 14 | TBD |
| REQ-28 | 14 | TBD |
| REQ-29 | 15 | TBD |
| REQ-30 | 15 | TBD |
| REQ-31 | 15 | TBD |
| REQ-32 | 12, 13 | TBD |
| REQ-33 | 12, 13, 19 | TBD |
| REQ-34 | 17 | TBD |
| REQ-35 | 17 | TBD |
| REQ-36 | 17 | TBD |
| REQ-37 | 18 | TBD |
| REQ-38 | 18 | TBD |
| REQ-39 | 15 | TBD |
| REQ-40 | 13 | TBD |
| REQ-41 | 15 | TBD |
| REQ-42 | 21 | TBD |
| REQ-43 | 21 | TBD |
