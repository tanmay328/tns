---
updated: 2026-12-03T00:48:00+05:30
---

# Project State

## Current Position

**Milestone:** v1.0-native
**Phase:** 3 - Full Component, Hardware Acceleration & AI Pipeline Parity
**Status:** ready to plan
**Plan:** None (run `/plan 3` next)

## Last Action

- Completed Phase 1 (`1-1`, `1-2`, `1-3`, `1-4`) and Phase 2 (`2-1`, `2-2`, `2-3`, `2-4`).
- Replaced Nginx & s6 with native Tornado `:8888` static serving + `/live` WebSocket proxy, native `go2rtc` `RestartablePopen` supervision, and native PostgreSQL 16 bootstrap/Alembic lifecycle.
- Verified combined Phase 1 + Phase 2 native suite with `pytest` (`102 passed` in 45.27s).

## Next Steps

1. Run `/plan 3` (or ask to execute Phase 3) for full component & hardware acceleration parity.
2. Run `/plan 4` for the **TNS Surveillance** frontend UI rebrand & logo replacement (`assets/tns-logo.png`).
3. Run `/plan 5` for the Windows and Ubuntu Linux installers.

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
