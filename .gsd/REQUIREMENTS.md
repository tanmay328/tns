# Requirements

> Milestone: `v1.0-native`
> Updated: 2026-12-03

## Overview
Requirements derived from `SPEC.md` to rebrand Viseron to **TNS** (backend) / **TNS Surveillance** (frontend) and run natively on Windows and Ubuntu Linux with full component parity and OS installers.

---

## Functional Requirements

| ID | Requirement | Source | Phase | Status |
|----|-------------|--------|-------|--------|
| REQ-00 | Complete backend rebrand: rename Python package `viseron/viseron/` -> `viseron/tns/`, update `pyproject.toml`, `setup.py`, core class `TNS`, loggers (`tns.*`), env vars (`TNS_*`), `tns.log`, `.tns` storage, `tns` DB/service identifiers, and all `tests/` imports & references | SPEC Goal 1 | 1 | Pending |
| REQ-01 | Cross-platform path & temp directory resolution (`TNS_CONFIG_DIR`, `TNS_TEMP_DIR`, `TNS_DATA_DIR`, `TNS_SEGMENTS_DIR`, OS app-data defaults e.g. `%LOCALAPPDATA%\TNS\config` and `~/.config/tns`) replacing `/config`, `/tmp/*`, `/segments` | SPEC Goal 2 | 1 | Pending |
| REQ-02 | Cross-platform process entrypoint & signal handling (`SIGINT`/`SIGTERM` + cross-platform reload/shutdown events without `SIGHUP`/`SIGKILL`/`signal.pause()`) | SPEC Goal 2 | 1 | Pending |
| REQ-03 | Cross-platform multiprocessing (`spawn` on Windows, `forkserver` on Linux) and `psutil`-based process tree termination replacing `os.setsid`/`os.killpg` | SPEC Goal 2 | 1 | Pending |
| REQ-04 | Guarded OS-specific imports & helpers (`resource`, `pwd`, `/proc/self/fd`, `/dev/dri`) across core and components | SPEC Goal 2 | 1 | Pending |
| REQ-05 | Native Tornado static frontend serving (`frontend/dist`), SPA fallback, and Ingress/baseUrl handling on port `8888` without Nginx | SPEC Goal 4 | 2 | Pending |
| REQ-06 | Native authenticated `/live` WebSocket proxy in Tornado forwarding to `go2rtc` (`localhost:1984/api/ws`) with camera access token check | SPEC Goal 4 | 2 | Pending |
| REQ-07 | Native `go2rtc` subprocess supervisor managed by TNS (auto-start, config write, restart, shutdown on Windows & Ubuntu) | SPEC Goal 4 | 2 | Pending |
| REQ-08 | Native PostgreSQL initialization, lifecycle management, and Alembic migration runner (local managed `tns` cluster + external `POSTGRES_DATABASE_URL` support) | SPEC Goal 4 | 2 | Pending |
| REQ-09 | Full component & domain parity verification across cameras (`ffmpeg`, `gstreamer`), motion (`mog2`, `background_subtractor`), object detectors (`darknet`, `yolo`, `edgetpu`, `hailo`, `deepstack`, `codeprojectai`), and post-processors (`fastalpr`, `dlib`, `compreface`) | SPEC Goal 3 | 3 | Pending |
| REQ-10 | Native hardware acceleration profiles for Windows (CUDA/NVDEC, D3D11VA/DXVA2, CPU) and Ubuntu (CUDA, VA-API, OpenCL, Hailo/EdgeTPU) with graceful fallback | SPEC Goal 3 | 3 | Pending |
| REQ-11 | Protocol & notification parity (`onvif` + PTZ, `mqtt` + HA discovery, `discord`, `telegram`, `gotify`, `webhook`) on native Windows & Ubuntu | SPEC Goal 3 | 3 | Pending |
| REQ-12 | Complete Frontend UI rebrand to **"TNS Surveillance"** everywhere (titles, `index.html`, `manifest.json`, Header, Drawer, Login, Onboarding, Loading, ErrorMessage, Footer, Timelapse, NoCamerasConfigured) and replace all Viseron logos/favicons/PWA icons using `assets/tns-logo.png`, plus any additional custom UI edits | SPEC Goal 1 | 4 | Pending |
| REQ-13 | Windows native installer (`TNS-Surveillance-Setup.exe` via Inno Setup + PowerShell bootstrapper, bundled/provisioned runtime deps, `TNS` Windows Service & tray/CLI launcher, uninstaller) | SPEC Goal 5 | 5 | Pending |
| REQ-14 | Ubuntu Linux native installer (`tns-surveillance.deb` / `install.sh`, `tns.service` `systemd` unit files, `tns` system user, PostgreSQL/FFmpeg/go2rtc setup, uninstaller) | SPEC Goal 5 | 5 | Pending |

---

## Non-Functional Requirements

| ID | Requirement | Category | Phase | Status |
|----|-------------|----------|-------|--------|
| NFR-01 | Upstream `config.yaml` and `secrets.yaml` component schemas remain compatible with TNS native builds | Compatibility | 1-3 | Pending |
| NFR-02 | Clean shutdown terminates all child processes (`ffmpeg`, `go2rtc`, worker processes) with zero orphaned processes on Windows and Ubuntu | Reliability | 1-2 | Pending |
| NFR-03 | Web UI & live streams load with <500ms proxy overhead via Tornado native server on `:8888` | Performance | 2, 4 | Pending |
| NFR-04 | Code passes `ruff check`, `mypy` (where applicable), `pytest`, `npm run lint`, and `npm run build` | Quality | All | Pending |
| NFR-05 | Fresh-machine install completes end-to-end without Docker or manual file patching | Deployability | 5 | Pending |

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
| REQ-00 | 1 | 1.1 | Planned |
| REQ-01 | 1 | 1.2, 1.4 | Planned |
| REQ-02 | 1 | 1.2 | Planned |
| REQ-03 | 1 | 1.3 | Planned |
| REQ-04 | 1 | 1.2, 1.4 | Planned |
| REQ-05 | 2 | TBD (Phase 2) | Pending |
| REQ-06 | 2 | TBD (Phase 2) | Pending |
| REQ-07 | 2 | TBD (Phase 2) | Pending |
| REQ-08 | 2 | TBD (Phase 2) | Pending |
| REQ-09 | 3 | TBD (Phase 3) | Pending |
| REQ-10 | 3 | TBD (Phase 3) | Pending |
| REQ-11 | 3 | TBD (Phase 3) | Pending |
| REQ-12 | 4 | TBD (Phase 4) | Pending |
| REQ-13 | 5 | TBD (Phase 5) | Pending |
| REQ-14 | 5 | TBD (Phase 5) | Pending |
