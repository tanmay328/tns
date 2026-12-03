# JOURNAL.md — Project History

## 2026-12-03 — Project Initialized, Viseron Cloned & TNS Rebrand Scope Added
- Researched `https://viseron.netlify.app/` and `roflcoopter/viseron` (v3.7.x architecture).
- Cloned `https://github.com/roflcoopter/viseron.git` into `viseron/`.
- Audited codebase for Docker/s6/Nginx/POSIX dependencies and `viseron` branding occurrences (72 frontend files, 232 backend files).
- Saved uploaded TNS logo to `assets/tns-logo.png`.
- Configured GSD rules (`PROJECT_RULES.md`, `.gemini/GEMINI.md`, `.gemini/rules/viseron-native.md`) and `.gsd/` project artifacts (`SPEC.md`, `ARCHITECTURE.md`, `STACK.md`, `REQUIREMENTS.md`, `ROADMAP.md`, `STATE.md`, `DECISIONS.md`, `TODO.md`).
- Structured Phase 1 plans to execute the backend `viseron` -> `TNS`/`tns` rebrand in Wave 1 (`1-1-PLAN.md`), cross-platform core & multiprocessing in Wave 2 (`1-2-PLAN.md`, `1-3-PLAN.md`), and component guards + tests in Wave 3 (`1-4-PLAN.md`).

## 2026-12-03 — Phase 1 & Phase 2 Complete
- Executed Phase 1 (`1-1` through `1-4`): renamed `viseron/viseron/` -> `viseron/tns/`, rebranded backend symbols/env vars/loggers/DB to `TNS`/`tns`, added `tns/helpers/platform.py`, switched Windows multiprocessing to `spawn` + `psutil` tree kill, and guarded POSIX-only imports/paths.
- Executed Phase 2 (`2-1` through `2-4`): Tornado now serves `frontend/dist` and `/live` authenticated WebSocket proxy to `go2rtc` on port `8888` without Nginx; `go2rtc` is supervised natively via `RestartablePopen`; PostgreSQL 16 cluster bootstrap/migrations run natively (with `POSTGRES_DATABASE_URL` bypass); `storage_subprocess.py` uses `sys.executable`.
- Combined Phase 1 + Phase 2 verification: `86 passed` in `pytest`, `All checks passed!` in `ruff check`.
