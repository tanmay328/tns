---
updated: 2026-12-03T00:48:00+05:30
---

# Project State

## Current Position

**Milestone:** v1.0-native
**Phase:** 4 - Frontend UI Rebrand ("TNS Surveillance"), Components UI & Custom UX
**Status:** planning (Phase 3 complete)
**Plan:** None (starting Phase 4 planning)

## Last Action

- Completed all 7 plans of Phase 3 (`3-1` through `3-7`): cross-platform media/camera/fragmenter/storage parity, all 25 backend components guarded/adapted for Windows & Ubuntu, `PostgresManager` Windows pipe/password fixes, and `/api/v1/components` registry + config/reload API (`9 passed` in `test_components.py`, `ruff check` clean).

## Next Steps

1. Research & plan **Phase 4** (`4-1`–`4-4`: TNS Surveillance rebrand, `assets/tns-logo.png` icon generation, **Components** UI page wired to `/api/v1/components`, and `npm run lint`/`test`/`build`).
2. Execute Phase 4 and then proceed to **Phase 5** (Windows & Ubuntu Linux installers).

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
