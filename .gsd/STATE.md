---
updated: 2026-12-03T00:48:00+05:30
---

# Project State

## Current Position

**Milestone:** v1.0-native
**Phase:** 5 - Surveillance UX Reference Port (Grid UI, 3-Tier RBAC, Enhanced Logs & Health Monitoring)
**Status:** executing (Wave 2 complete: 5.4 committed; Wave 3 Plan 5.5 starting)
**Plan:** 5.5 (in progress)

## Last Action

- Wave 2 completed & committed inside `viseron/` (`bf658705`, `46e44a29`, `f9ccd2f0`): Plan 5.4 (Frontend 3-tier role labels `Super Admin` / `Live View + Playback` / `Live View Only`, `RequestAccessDialog`, `ApproveRequestDialog`, `Users` Access Requests tab, `Drawer` & `App` playback route guards).

## Next Steps

1. Execute Phase 5 Wave 3 (`5-5` Native System & Camera Health Monitoring `/api/v1/system/health`, `Health.tsx`, numeric `Header.tsx` offline counter, full Phase 5 verification & `frontend/dist` build).
2. Run Phase 5 verification (`gsd-verifier`), then proceed to **Phase 6** (Windows & Ubuntu Linux Installers).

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
