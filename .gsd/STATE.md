---
updated: 2026-12-03T00:48:00+05:30
---

# Project State

## Current Position

**Milestone:** v1.0-native
**Phase:** 1 - Backend TNS Rebrand & Cross-Platform Core Portability
**Status:** planning (Phase 1 plans updated & ready for `/execute 1`)
**Plan:** 1.1 (next up)

## Last Action

- Saved user-uploaded TNS brand logo to `assets/tns-logo.png`.
- Updated `PROJECT_RULES.md`, `.gemini/rules/viseron-native.md`, `.gemini/GEMINI.md`, `.gsd/SPEC.md`, `.gsd/REQUIREMENTS.md`, `.gsd/ROADMAP.md`, `.gsd/DECISIONS.md`, and `.gsd/phases/1/` plans to include full backend `viseron` -> `TNS`/`tns` rebrand (Plan 1.1) and frontend `"TNS Surveillance"` + logo rebrand (Phase 4).

## Next Steps

1. Run `/execute 1` to execute Phase 1 (Plan 1.1 Wave 1 backend TNS rebrand -> Plans 1.2 & 1.3 Wave 2 cross-platform portability -> Plan 1.4 Wave 3 component guards & tests).
2. Confirm spelling preference (`"TNS Surveillance"` vs literal `"TNS survilliance"`) and whether any extra frontend UI layout/feature changes beyond rebranding are wanted for Phase 4.
3. Confirm Python 3.11/3.12 venv target for native ML dependencies (`torch`, `dlib`, `fast-alpr`).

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
