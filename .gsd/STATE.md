---
updated: 2026-12-03T00:48:00+05:30
---

# Project State

## Current Position

**Milestone:** v1.0-native
**Phase:** 3 - Full Component, Hardware Acceleration & AI Pipeline Parity
**Status:** Active (resumed 2026-12-03T16:51:04+05:30)
**Plan:** 3.3 (Wave 1 — Task 1 committed, resuming Tasks 2-3)

## Last Action

- Completed Phase 1 (`1-1`–`1-4`) and Phase 2 (`2-1`–`2-4`), verified with `102 passed`.
- Researched and planned Phase 3 (`3-1`–`3-7` across 3 waves, passed `plan-checker` in 1 iteration).

## Next Steps

1. Execute Phase 3 Wave 1 (`3-1`–`3-4`), Wave 2 (`3-5`–`3-6`), and Wave 3 (`3-7`: `/api/v1/components`).
2. Plan and execute Phase 4 (**TNS Surveillance** frontend UI rebrand, logo, and Components page).
3. Plan and execute Phase 5 (Windows & Ubuntu Linux installers).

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
