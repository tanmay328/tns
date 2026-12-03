---
updated: 2026-12-03T00:48:00+05:30
---

# Project State

## Current Position

**Milestone:** v1.0-native
**Phase:** 5 - Surveillance UX Reference Port (Grid UI, 3-Tier RBAC, Enhanced Logs & Health Monitoring)
**Status:** executing (Wave 1 complete: 5.1–5.3 committed; Wave 2 Plan 5.4 starting)
**Plan:** 5.4 (in progress)

## Last Action

- Wave 1 completed & committed inside `viseron/`:
  - `bf01c77`: Plan 5.1 (`SurveillanceGridMatrix.tsx` 4/8/16/32/48/64 matrix in `Live.tsx`, `LiveGrid.test.tsx` 10/10 passed).
  - `c743fac5`: Plan 5.2 (backend playback `[Role.ADMIN, Role.WRITE]` gates + `access_requests` APIs, `test_auth_roles_and_requests.py` 9/9 passed).
  - `e463c636`: Plan 5.3 (`Logs.tsx` Live Refresh, Camera Only toggle, Camera dropdown, Event Category filters + `Logs.test.tsx` 3/3 passed).

## Next Steps

1. Execute Phase 5 Wave 2 (`5-4` Frontend 3-Tier Role Labels, Login Access Requests, Super Admin Approval UI & Route/Drawer Guards).
2. Execute Phase 5 Wave 3 (`5-5` System & Camera Health Monitoring + Header offline badge + `frontend/dist` build).
3. Proceed to **Phase 6** (Windows & Ubuntu Linux Installers).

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
