---
phase: 1
plan: 1
completed_at: 2026-12-03T01:05:30+05:30
duration_minutes: 12
---

# Summary: Plan 1.1 — Backend Rebrand (viseron -> tns / TNS)

## Results
- 3 tasks completed inside nested repository `viseron/`
- All Task verifications, `ast.parse` checks, `git grep` zero-stale-reference checks, `ruff check`, and `ruff format --check` passed

## Tasks Completed
| Task | Description | Commit | Status |
|------|-------------|--------|--------|
| 1 | Rename Python package directory and update packaging metadata | `50693da3` | ✅ |
| 2 | Rebrand backend imports, classes, env vars, loggers, and identifiers to TNS | `8df6e8ce` | ✅ |
| 3 | Update test suite imports and fixtures to tns / TNS | `7dcf8a4a` | ✅ |

## Deviations Applied
- `[Rule 3 - Blocking] Updated viseron/.gitignore source allowlist (!/viseron -> !/tns)` — `viseron/.gitignore` starts with `*` and explicitly allowlists `!/viseron/**`; leaving it pointing at `viseron` caused `ruff` to report `No Python files found` under `tns/` and would have silently blocked `git add -A` on new files under `tns/` in Plans 1.2–1.4.
- `[Rule 3 - Blocking] Ran ruff format after identifier shortening` — Shortening `viseron`/`Viseron` to `tns`/`TNS` reduced line lengths under 88 chars in 6 files in `tns/` and 21 files in `tests/`; formatted with `ruff format` (`ruff==0.17.2`) so `ruff format --check tns tests scripts` passes across all 454 files.

## Files Changed
- `viseron/tns/` (renamed from `viseron/viseron/` via `git mv viseron tns`; `tns/viseron_types.py` renamed to `tns/tns_types.py`; 237 files updated across `tns/` and `scripts/` in Task 2) — Rebranded package imports (`from tns`, `import tns`), classes (`TNS`, `TNSError`, `TNSData`, `EdgeTPUTNSData`, `FastAlprTNSData`, `LoggerTNSData`, `TelegramTNSData`, `TNSLogger`, `TNSLogFormat`, `TNSRequestHandler`, `TNSWebserverError`), signals (`TNS_SIGNAL_*`, `TNS_SIGNALS`), env vars (`TNS_*`), paths (`.tns`, `tns.log`, `/tmp/tns`), loggers (`tns.*`), process prefixes (`tns_*`), PostgreSQL default URL (`postgresql://postgres@localhost/tns`), MQTT default client ID (`"tns"`) & Home Assistant manufacturer (`"TNS"`), and WS command `restart_tns`.
- `viseron/setup.py`, `viseron/pyproject.toml`, `viseron/tox.ini`, `viseron/.gitignore` — Updated package metadata, Ruff `src`/`include`/`known-first-party`, tox targets, and git allowlist to `tns`. (`.mypy.ini`, `.pylintrc`, and `.coveragerc` contained no `viseron` references.)
- `viseron/scripts/` — Updated doc-generation and DB-recreation scripts to import and inspect `tns`.
- `viseron/tests/` (126 files updated; `tests/container/test_viseron_app.py` renamed to `tests/container/test_tns_app.py`) — Updated all test imports, fixtures (`MockTNS`, `tns_container`), mock patch targets (`patch("tns...")`), env vars (`TNS_*`), logger assertions, and DB assertions while preserving the two upstream Docker Hub image help references (`roflcoopter/amd64-viseron:dev`).

## Verification
- `py -3.12 -c "import os; assert os.path.isdir('viseron/tns') and not os.path.exists('viseron/viseron'); print('OK')"` -> `OK`
- `py -3.12 -c "import ast, glob; [ast.parse(open(f, encoding='utf-8').read()) for f in glob.glob('viseron/tns/**/*.py', recursive=True) + glob.glob('viseron/scripts/**/*.py', recursive=True)]; print('AST OK')"` -> `AST OK` (291 `.py` files)
- `py -3.12 -c "import ast, glob; [ast.parse(open(f, encoding='utf-8').read()) for f in glob.glob('viseron/tests/**/*.py', recursive=True)]; print('TEST AST OK')"` -> `TEST AST OK` (163 `.py` files)
- `git -C viseron grep -n -E -e "(from|import) viseron" -e "patch\(.viseron" -- tns/ tests/` -> exit code `1` (0 matches)
- `git -C viseron grep -n -i "viseron" -- tns/ tests/ scripts/` -> only 2 help-text lines referencing upstream `roflcoopter/amd64-viseron:dev` in `tests/container/conftest.py`
- `uvx --from ruff==0.17.2 ruff check tns tests scripts` (cwd `viseron/`) -> `All checks passed!`
- `uvx --from ruff==0.17.2 ruff format --check tns tests scripts` (cwd `viseron/`) -> `454 files already formatted`

## Deferred (Out of Scope for Plan 1.1)
- **Frontend WS command alignment (Phase 4)**: `viseron/frontend/src/lib/messages.ts:135` and `viseron/frontend/tests/mocks/wsHandlers.ts:133` still send/mock `type: "restart_viseron"`, while `viseron/tns/components/webserver/websocket_api/commands.py` now defines `restart_tns` (`type: "restart_tns"`). Update the frontend caller and mock in Phase 4 alongside the UI rebrand.
- **Other out-of-scope directories in `viseron/`**: `viseron/.pre-commit-config.yaml`, `viseron/docs/`, `viseron/docker/`, `viseron/rootfs/`, `viseron/azure-pipelines/`, and `viseron/.github/` were outside Plan 1.1 scope and remain untouched.
- **Full `pytest` execution**: Not run yet because Plan 1.1 precedes the Wave 2–3 Windows portability fixes (Plans 1.2–1.4) and the Python 3.12 runtime venv with `requirements.txt` (`voluptuous`, etc.) is not yet provisioned.
