---
updated: 2026-12-03T00:48:00+05:30
---

# Project State

## Current Position

**Milestone:** v1.0-native
**Phase:** 5 - Windows & Ubuntu Linux Installers
**Status:** paused (Phases 1–4 complete; Phase 5 research paused before writing RESEARCH.md)
**Plan:** None (resume with Phase 5 research & planning)

## Last Action

- Completed all 5 plans of Phase 4 (`4-1` through `4-5`): generated TNS SVG/PNG/ICO brand assets from `assets/tns-logo.png`, rebranded all UI surfaces to **"TNS Surveillance"**, aligned `restart_tns` WS command, built the **Components** UI page (`Components.tsx`) displaying all 24 user-facing + 1 internal component, built `viseron/frontend/dist`, and verified Vitest, ESLint, `tsc`, and Tornado `TestFrontendHandler`.

## Next Steps

1. Research & plan **Phase 5** (`installers/windows/` and `installers/ubuntu/`).
2. Build and test the Windows installer (`TNS-Surveillance-Setup.exe` / Inno Setup + PowerShell bootstrapper + Windows service/launcher) and Ubuntu installer (`.deb` / `install.sh` + `systemd` units).

## Active Decisions

| Decision | Choice | Made | Affects |
|----------|--------|------|---------|
| Workspace layout | Keep `viseron/` as upstream git repo; root `tns` holds `.gsd/`, rules, `assets/`, `native/`, `installers/` | 2026-12-03 | All phases |
| Replace Nginx natively | Serve `frontend/dist` and `/live` WS proxy directly from Tornado on port `8888` | 2026-12-03 | Phase 2, 4, 5 |
| Windows multiprocessing | Use `spawn` on `win32` and `forkserver` on POSIX via `child_process_context.py` | 2026-12-03 | Phase 1 |
| Native DB strategy | Support native local PostgreSQL 16 service (`tns` DB) + external `POSTGRES_DATABASE_URL` | 2026-12-03 | Phase 2, 5 |
| TNS Rebrand | Backend `viseron` -> `tns`/`TNS` in Plan 1.1; Frontend `"TNS Surveillance"` + `assets/tns-logo.png` in Phase 4 | 2026-12-03 | Phase 1, 4, 5 |

## Blockers

- None for Phase 1 execution.
- Host has global Python `3.15.0`; ML wheels in `viseron/requirements.txt` target Python `3.10–3.12` (provision a 3.11/3.12 venv for Phase 3/5).

## Concerns

- Renaming `viseron` -> `tns` touches ~232 backend files + `tests/`; Plan 1.1 must run AST/symbol-aware replacement and verify with `ruff` + `pytest` so zero broken imports remain.
- `SharedMemory` lifecycle on Windows (`mprt_monkeypatch.py`) must be tested explicitly in Phase 1.

## Session Context

- Brand logo saved at `assets/tns-logo.png`.
- Upstream source at `viseron/` (v3.7.x base, 72 frontend files + 232 backend files referencing `viseron`).
