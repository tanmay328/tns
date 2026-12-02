# SPEC.md — Project Specification

> **Status**: `FINALIZED`
>
> ⚠️ **Planning Lock**: Unlocked for Phase 1–3 native architecture & Phase 5 installer scaffolding. Specific custom UI changes in Phase 4 will be refined with user input prior to Phase 4 execution.

## Vision
Transform the upstream **Viseron** NVR and AI computer vision platform (`roflcoopter/viseron`) from a Docker/s6-overlay/Linux-only container deployment into a **100% native cross-platform application** running directly on **Windows 10/11** and **Ubuntu Linux** with full component and domain parity, custom Web UI enhancements, and first-class native installers for both operating systems.

## Goals
1. **Zero-Docker Native Core** — Eliminate all hard dependencies on Docker, s6-overlay, Nginx, and POSIX-only Python APIs so Viseron runs natively on Windows and Ubuntu Linux.
2. **Full Component & AI Parity** — Preserve all 26 upstream Viseron components and 8 domains (FFmpeg/GStreamer, go2rtc, Darknet/YOLO, FastALPR, dlib, EdgeTPU, Hailo, CompreFace, CodeProject.AI, DeepStack, MOG2, Background Subtractor, ONVIF, MQTT, Discord/Telegram/Gotify/Webhook, Tiered Storage, Webserver).
3. **Native Service & Web Runtime** — Replace Docker's s6 + Nginx + external service scripts with native supervision of PostgreSQL, `go2rtc`, and Tornado serving the built React UI and authenticated `/live` WebSocket stream proxy directly on port `8888`.
4. **Custom Web UI** — Apply user-directed UI customizations in `viseron/frontend/` (React 19 + TypeScript + MUI v7) alongside native runtime diagnostics/controls.
5. **Native OS Installers** — Deliver turnkey installers for **Windows** (e.g., Inno Setup / PowerShell installer + Windows Service/launcher) and **Ubuntu Linux** (`.deb` / `install.sh` + `systemd` service units).

## Non-Goals (Out of Scope)
- Dropping or rewriting Viseron's core NVR, recording, storage tier, or AI detection pipelines from scratch.
- Requiring Docker Desktop, WSL2, or container runtimes to run the native builds.
- Supporting deprecated Raspberry Pi 3 (`rpi3-viseron`) builds (dropped upstream in v3.7.0).

## Users
- Self-hosted security/NVR operators and developers deploying Viseron directly on Windows desktops/servers or Ubuntu Linux hosts without Docker.

## Constraints
- **OS Targets:** Windows 10/11 (x64) and Ubuntu 22.04 / 24.04 LTS (x64 / arm64).
- **Upstream Compatibility:** Maintain `config.yaml` / `secrets.yaml` schema compatibility and Alembic database migration parity with upstream Viseron (`v3.7.x+`).
- **Code Style:** Python backend must comply with `viseron/pyproject.toml` Ruff rules; frontend must pass ESLint, Prettier, `tsc`, and `vite build`.
- **Hardware Graceful Degradation:** Linux-only accelerators (e.g., `/dev/dri` VA-API, Hailo PCIe driver) or optional native binaries must degrade gracefully when absent on Windows.

## Success Criteria
- [ ] `viseron` starts natively on Windows and Ubuntu Linux without Docker, s6, or Nginx, serving the Web UI on `http://localhost:8888`.
- [ ] Internal/local PostgreSQL (with Alembic migrations) and `go2rtc` (`1984`) launch, reload, and shut down cleanly under native supervision on both OSes.
- [ ] All core domains (`camera`, `motion_detector`, `object_detector`, `post_processor`, `nvr`, `storage`, `webserver`) and integrations (`onvif`, `mqtt`, notifications) pass unit/integration verification on both platforms.
- [ ] User-specified frontend UI edits build cleanly and pass Vitest/Playwright checks.
- [ ] Clean Windows installer and Ubuntu installer install, configure, start, and uninstall Viseron reliably on fresh machines.

---

*Last updated: 2026-12-03*
