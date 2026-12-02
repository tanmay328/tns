---
milestone: v1.0-native
version: 1.0.0
updated: 2026-12-03T00:40:00+05:30
---

# Roadmap

> **Current Phase:** 1 - Cross-Platform Core & Native Portability
> **Status:** planning

## Must-Haves (from SPEC)

- [ ] Viseron runs natively on Windows 10/11 and Ubuntu Linux without Docker, s6-overlay, or Nginx
- [ ] All 26 upstream Viseron components and 8 domains remain functional or gracefully degrade per hardware
- [ ] Native Tornado webserver serves built React UI and authenticated `/live` WebSocket proxy to `go2rtc` on port `8888`
- [ ] Native PostgreSQL & `go2rtc` lifecycle management works cleanly on Windows and Ubuntu
- [ ] User-specified frontend UI customizations are implemented, tested, and bundled
- [ ] Turnkey installers built for Windows and Ubuntu Linux

---

## Phases

### Phase 1: Cross-Platform Core & Native Portability
**Status:** 🔄 In Progress (Planned)
**Objective:** Eliminate all POSIX-only locks, hardcoded `/config` / `/tmp` / `/segments` paths, and `forkserver`-only multiprocessing so Viseron's core engine imports, configures, spawns workers, and shuts down cleanly on both Windows and Ubuntu Linux.
**Requirements:** REQ-01, REQ-02, REQ-03, REQ-04

**Plans:**
- [ ] Plan 1.1: Cross-platform paths, constants, and OS signal/resource abstractions (Wave 1)
- [ ] Plan 1.2: Cross-platform multiprocessing (`spawn`/`forkserver`) and watchdog process termination (Wave 1)
- [ ] Plan 1.3: Component POSIX import/path guards and cross-platform test verification (Wave 2)

---

### Phase 2: Native Service Runtime (Replacing Docker, s6 & Nginx)
**Status:** ⬜ Not Started
**Objective:** Replace Docker's s6-overlay and Nginx container with native process supervision for `go2rtc` and PostgreSQL, plus native Tornado static UI serving and authenticated `/live` WebSocket proxying on port `8888`.
**Depends on:** Phase 1
**Requirements:** REQ-05, REQ-06, REQ-07, REQ-08

**Plans:**
- [ ] Plan 2.1: Native Tornado static frontend serving, SPA fallback, and Ingress baseUrl injection
- [ ] Plan 2.2: Native authenticated `/live` WebSocket proxy to `go2rtc` (`localhost:1984`)
- [ ] Plan 2.3: Native `go2rtc` binary manager & PostgreSQL cluster bootstrap/migration runner

---

### Phase 3: Full Component, Hardware Acceleration & AI Pipeline Parity
**Status:** ⬜ Not Started
**Objective:** Verify and adapt all 26 upstream components and 8 domains on native Windows and Ubuntu — including FFmpeg hardware acceleration (NVDEC/CUDA, D3D11VA, VA-API), GStreamer, YOLO/Darknet, FastALPR, dlib, EdgeTPU, Hailo, CompreFace, CodeProject.AI, DeepStack, ONVIF, MQTT, notifications, and tiered storage.
**Depends on:** Phase 2
**Requirements:** REQ-09, REQ-10, REQ-11

**Plans:**
- [ ] Plan 3.1: Camera & hardware acceleration parity (FFmpeg Windows D3D11VA/CUDA & Ubuntu VA-API/CUDA, GStreamer)
- [ ] Plan 3.2: AI detectors & post-processors parity (Darknet, YOLO, FastALPR, dlib, EdgeTPU/Hailo/external AI graceful handling)
- [ ] Plan 3.3: Protocols, notifications & tiered storage end-to-end verification (ONVIF/PTZ, MQTT, Discord/Telegram/Gotify/Webhook)

---

### Phase 4: Frontend UI Customization & Native UX
**Status:** ⬜ Not Started
**Objective:** Implement user-specified UI customizations in `viseron/frontend/`, add native runtime/service status indicators where helpful, and verify with Vitest, ESLint, TypeScript, and Vite production bundling.
**Depends on:** Phase 2 (can run in parallel with late Phase 3 once UI specs are confirmed)
**Requirements:** REQ-12

**Plans:**
- [ ] Plan 4.1: Confirm UI customization scope & design tokens (checkpoint with user)
- [ ] Plan 4.2: Implement UI customizations in `viseron/frontend/src/` & verify lint/tests
- [ ] Plan 4.3: Build production `frontend/dist` and verify live rendering via native Tornado server

---

### Phase 5: Windows & Ubuntu Linux Installers
**Status:** ⬜ Not Started
**Objective:** Build reproducible, turnkey native installers for Windows (Inno Setup `.exe` + PowerShell bootstrapper + Windows Service/launcher) and Ubuntu Linux (`.deb` / `install.sh` + `systemd` units + `viseron` system user), bundling or provisioning Python runtime, PostgreSQL, FFmpeg, go2rtc, and built UI.
**Depends on:** Phase 3, Phase 4
**Requirements:** REQ-13, REQ-14

**Plans:**
- [ ] Plan 5.1: Shared native build & packaging pipeline (Python wheelhouse/venv + frontend dist + binary manifest)
- [ ] Plan 5.2: Windows installer (`installers/windows/` — Inno Setup + PowerShell service/tray setup + uninstaller)
- [ ] Plan 5.3: Ubuntu Linux installer (`installers/ubuntu/` — `.deb` / `install.sh` + `systemd` units + PostgreSQL/FFmpeg/go2rtc setup)

---

## Progress Summary

| Phase | Status | Plans | Complete |
|-------|--------|-------|----------|
| 1 | 🔄 | 0/3 | 0% |
| 2 | ⬜ | 0/3 | 0% |
| 3 | ⬜ | 0/3 | 0% |
| 4 | ⬜ | 0/3 | 0% |
| 5 | ⬜ | 0/3 | 0% |

---

## Timeline

| Phase | Started | Completed | Duration |
|-------|---------|-----------|----------|
| 1 | 2026-12-03 | — | — |
| 2 | — | — | — |
| 3 | — | — | — |
| 4 | — | — | — |
| 5 | — | — | — |
