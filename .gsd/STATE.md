---
updated: 2026-12-03T00:40:00+05:30
---

# Project State

## Current Position

**Milestone:** v1.0-native
**Phase:** 1 - Cross-Platform Core & Native Portability
**Status:** planning (Phase 1 plans ready for `/execute 1`)
**Plan:** 1.1 (next up)

## Last Action

- Cloned `roflcoopter/viseron` into `viseron/`.
- Mapped core Python engine (`viseron/viseron/`), React frontend (`viseron/frontend/`), and Docker/s6/Nginx runtime (`viseron/docker/`, `viseron/rootfs/`).
- Configured GSD rules (`PROJECT_RULES.md`, `.gemini/GEMINI.md`, `.gemini/rules/viseron-native.md`), `.gsd/SPEC.md`, `.gsd/ARCHITECTURE.md`, `.gsd/STACK.md`, `.gsd/REQUIREMENTS.md`, `.gsd/ROADMAP.md`, and Phase 1 plans (`.gsd/phases/1/`).

## Next Steps

1. Review Phase 1 plans (`1-1-PLAN.md`, `1-2-PLAN.md`, `1-3-PLAN.md`) and run `/execute 1` to make Viseron's core cross-platform on Windows and Ubuntu.
2. Confirm Python version strategy for native ML dependencies (`CON-02`: host currently has Python 3.15.0; recommend Python 3.11/3.12 venv for `torch`/`dlib`/`fast-alpr` wheel compatibility).
3. Clarify specific UI customizations desired for Phase 4 and installer preferences (Inno Setup `.exe` vs MSI, `.deb` vs `install.sh`) for Phase 5.

## Active Decisions

| Decision | Choice | Made | Affects |
|----------|--------|------|---------|
| Workspace layout | Keep `viseron/` as upstream git repo; root `tns` holds `.gsd/`, rules, `native/`, `installers/` | 2026-12-03 | All phases |
| Replace Nginx natively | Serve `frontend/dist` and `/live` WS proxy directly from Tornado on port `8888` | 2026-12-03 | Phase 2, 4, 5 |
| Windows multiprocessing | Use `spawn` on `win32` and `forkserver` on POSIX via `child_process_context.py` | 2026-12-03 | Phase 1 |
| Native DB strategy | Support native local PostgreSQL 16 service + external `POSTGRES_DATABASE_URL` | 2026-12-03 | Phase 2, 5 |

## Blockers

- None for Phase 1 execution.
- Note for Phase 3/5: Host has Python `3.15.0` installed globally; ML packages in `viseron/requirements.txt` (`torch`, `dlib`, `ultralytics`, `fast-alpr`, `numpy==1.26.4`) typically lack prebuilt wheels for Python 3.15 — a dedicated Python 3.11 or 3.12 virtual environment should be provisioned before full dependency installation.

## Concerns

- `dlib` compilation on Windows requires CMake + MSVC Build Tools unless a prebuilt wheel is bundled/sourced for the installer.
- `PyGObject` (`gstreamer` component) has complex native GTK/GStreamer deps on Windows and should be optional or bundled selectively in the Windows installer while staying standard on Ubuntu.
- `SharedMemory` lifecycle on Windows (unlinking/resource tracker monkeypatch in `mprt_monkeypatch.py`) must be tested explicitly in Phase 1.

## Session Context

- Host OS: Windows (Python 3.15.0, Node v24.21.0, Git 2.54.0).
- Upstream Viseron cloned at `viseron/` (v3.7.x base, Ubuntu 24.04 + PostgreSQL 16 + FFmpeg 8.1 + go2rtc + React 19).
