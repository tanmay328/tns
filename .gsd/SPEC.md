# SPEC.md — Project Specification

> **Status**: `FINALIZED`
>
> **Updated**: 2026-12-11 (Electron Desktop App & Offline Installers + Phases 5.10–5.11 scope)

## Vision
Transform the upstream **Viseron** NVR and AI computer vision platform (`roflcoopter/viseron`) into **TNS Surveillance** — a **100% native, zero-Docker cross-platform surveillance & AI vision suite** running directly on **Windows 10/11** and **Ubuntu Linux** with full component and domain parity, complete backend rebranding (`viseron` -> `TNS`/`tns`), full frontend rebranding (**"TNS Surveillance"** + custom TNS logo from `assets/tns-logo.png`), and turnkey OS installers for both operating systems.

## Goals
1. **Complete TNS Rebrand (Backend & Frontend)** — Replace `Viseron`/`viseron` with `TNS`/`tns` across the Python backend (package, CLI, core class, loggers, env vars, DB, logs, paths, services) and rebrand the entire React frontend to **"TNS Surveillance"** with the custom TNS logo (`assets/tns-logo.png`) replacing all Viseron logos and icons.
2. **Zero-Docker Native Core** — Eliminate all hard dependencies on Docker, s6-overlay, Nginx, and POSIX-only Python APIs so TNS runs natively on Windows and Ubuntu Linux.
3. **Full Component & AI Parity** — Preserve and natively support all **25 backend components** (all 24 documented components on `viseron.netlify.app` plus internal `data_stream`) and **8 domains**, plus expose component discovery, live status, and visual configuration in the Web UI.
4. **Native Service & Web Runtime** — Replace Docker's s6 + Nginx + external service scripts with native supervision of PostgreSQL, `go2rtc`, and Tornado serving the built React UI and authenticated `/live` WebSocket stream proxy directly on port `8888`.
5. **Electron Desktop App & Offline Native Installers** — Deliver 100% offline, self-contained **Electron** desktop installers for **Windows** (`.exe` via `electron-builder`) and **Ubuntu Linux** (`.deb` / `.AppImage`), managing the native Python/CUDA/PostgreSQL/FFmpeg/`go2rtc` backend as a tray-supervised child process branded for **TNS Surveillance**.

## Non-Goals (Out of Scope)
- Dropping or rewriting Viseron's core NVR, recording, storage tier, or AI detection pipelines from scratch.
- Requiring Docker Desktop, WSL2, or container runtimes to run TNS Surveillance.
- Supporting deprecated Raspberry Pi 3 (`rpi3`) builds (dropped upstream in v3.7.0).

## Users
- Self-hosted security/NVR operators and developers deploying **TNS Surveillance** natively on Windows desktops/servers or Ubuntu Linux hosts without Docker.

## Constraints
- **OS Targets:** Windows 10/11 (x64) and Ubuntu 22.04 / 24.04 LTS (x64 / arm64).
- **Upstream Compatibility:** Maintain `config.yaml` / `secrets.yaml` component schema structure and Alembic database migration parity with upstream Viseron (`v3.7.x+`), while normalizing app/DB/config naming to `TNS` / `tns`.
- **Code Style:** Python backend must comply with `viseron/pyproject.toml` Ruff rules; frontend must pass ESLint, Prettier, `tsc`, and `vite build`.
- **Hardware Graceful Degradation:** Linux-only accelerators (e.g., `/dev/dri` VA-API, Hailo PCIe driver) or optional native binaries must degrade gracefully when absent on Windows.

## Success Criteria
- [x] Backend has `viseron` replaced with `TNS`/`tns` across package, symbols, env vars, logs, DB, and services, and passes `pytest` + `ruff`.
- [x] `tns` starts natively on Windows and Ubuntu Linux without Docker, s6, or Nginx, serving the **TNS Surveillance** Web UI on `http://localhost:8888`.
- [x] Internal/local PostgreSQL (with Alembic migrations) and `go2rtc` (`1984`) launch, reload, and shut down cleanly under native supervision on both OSes.
- [x] All 25 components (24 user-facing + `data_stream`) and 8 domains pass native verification and appear visually in the **TNS Surveillance** Web UI (`Components` page) with live status and configuration support.
- [x] Frontend displays **"TNS Surveillance"** and the TNS logo (`assets/tns-logo.png`) everywhere, and passes Vitest, lint, and `vite build`.
- [ ] Recording pipeline across all 7 modes, hourly compaction, retention, and playback/timeline passes end-to-end audit (Phase 5.10).
- [ ] Granular per-user RBAC permissions (`admin` / `write` / `read` base roles + customizable permission checkboxes scoped to `assigned_cameras`) are enforced across API and UI (Phase 5.11).
- [ ] Windows (`.exe`) and Ubuntu (`.deb` / `.AppImage`) offline Electron desktop installers install, launch/minimize-to-tray, record, and uninstall **TNS Surveillance** reliably on fresh machines (Phase 6).

---

*Last updated: 2026-12-11*
