---
phase: 2
plan: 4
completed_at: 2026-12-03T10:43:00+05:30
duration_minutes: 13
---

# Summary: Native PostgreSQL 16 Bootstrap, Lifecycle, Migrations & Subprocess `sys.executable` Fix

## Results
- 3 tasks completed across `viseron/tns/components/storage/` and `viseron/tests/components/storage/`
- All plan verifications passed (`34 passed` across `test_postgres_manager.py` and `test_storage_subprocess.py`, `13 passed` across `test_const.py` and `test_cross_platform_native.py`, and `ruff check` clean with zero errors)

## Tasks Completed
| Task | Description | Commit (`viseron/`) | Status |
|------|-------------|---------------------|--------|
| 1 | Create cross-platform PostgresManager and add storage PG environment constants | `3ad624d4` | ✅ |
| 2 | Wire PostgresManager into storage lifecycle and fix TierCheckWorker `sys.executable` invocation | `c659c991` | ✅ |
| 3 | Add unit tests for PostgresManager, Storage lifecycle ordering, Alembic integration, and `sys.executable` subprocess | `3ff359f2` | ✅ |

## Deviations Applied
None — executed as planned.

## Files Changed
- `viseron/tns/components/storage/const.py` — Added `ENV_POSTGRES_DATABASE_URL`, `ENV_TNS_PGDATA_DIR`, `ENV_TNS_PG_BIN`, `ENV_TNS_PG_PORT`, `DEFAULT_PG_PORT` (`5432`), `DEFAULT_PG_DB` (`"tns"`), `get_pg_port()`, and `get_default_database_url()`, wiring `DATABASE_URL = _database_url(get_default_database_url())` while preserving `ENGINE`.
- `viseron/tns/components/storage/postgres.py` — Added `is_external_database()`, `find_pg_bin()` (`TNS_PG_BIN`, bundled dirs, Windows `%ProgramFiles%\PostgreSQL\<ver>\bin` and Linux `/usr/lib/postgresql/<ver>/bin` preferring major 16 descending, and `shutil.which("pg_ctl")` verifying `pg_ctl`/`initdb`/`psql`/`pg_isready`), and `PostgresManager` (`ensure_started()` / `stop()`) handling `initdb -U postgres -A trust --encoding=UTF8`, `PG_VERSION` mismatch `ComponentNotReady`, `postgresql.conf` tuning (`log_checkpoints = off`, `listen_addresses = 'localhost'`, `port`, POSIX `unix_socket_directories`), stale `postmaster.pid` cleanup via `psutil.pid_exists()`, `pg_ctl` start/stop with Windows `CREATE_NO_WINDOW`, and `tns` DB creation.
- `viseron/tns/components/storage/__init__.py` — Integrated `PostgresManager.ensure_started()` into `setup()` before `_check_database_readiness(ENGINE)` with failure cleanup (`engine.dispose()` and `postgres_manager.stop()`), added optional `postgres_manager` parameter to `Storage.__init__`, and called `self._postgres_manager.stop()` in `Storage._shutdown()` strictly after `self.engine.dispose()`.
- `viseron/tns/components/storage/storage_subprocess.py` — Updated `TierCheckWorker.spawn_subprocess()` to invoke `[sys.executable, "-u", "-m", "tns.components.storage.storage_subprocess", ...]` with conditional `--cpulimit` and `PYTHONPATH` containing the `viseron/` package root, and updated `initializer()` to use `BELOW_NORMAL_PRIORITY_CLASS` on Windows and guard `cpulimit` with `not is_windows()` and `shutil.which("cpulimit")`.
- `viseron/tests/components/storage/test_postgres_manager.py` — Added 26 unit tests covering `POSTGRES_DATABASE_URL` bypass, `get_default_database_url()`, `find_pg_bin()` precedence/errors, fresh cluster bootstrap vs existing cluster idempotency, version mismatch preservation, stale `postmaster.pid` cleanup, already-running server behavior, `setup()` / `_shutdown()` ordering, Alembic create/upgrade branches, and `TierCheckWorker` / `initializer()` cross-platform execution.

## Verification
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); from tns.components.storage.postgres import PostgresManager, find_pg_bin; print('OK')"` -> `OK` (exit 0)
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); from tns.components.storage import setup, Storage; from tns.components.storage.storage_subprocess import TierCheckWorker; print('OK')"` -> `OK` (exit 0)
- `Set-Location viseron; ..\.venv\Scripts\ruff.exe check tns\components\storage tests\components\storage\test_postgres_manager.py` -> `All checks passed!` (exit 0)
- `Set-Location viseron; ..\.venv\Scripts\pytest.exe tests\components\storage\test_postgres_manager.py tests\components\storage\test_storage_subprocess.py -v` -> `34 passed, 1 warning in 0.96s` (`test_postgres_manager.py` 26 passed, `test_storage_subprocess.py` 8 passed; exit 0)
- `Set-Location viseron; ..\.venv\Scripts\pytest.exe tests\components\storage\test_const.py tests\test_cross_platform_native.py -v` -> `13 passed, 1 warning in 33.51s` (exit 0)

## Deferred
- Out-of-scope subprocess workers in `viseron/tns/components/darknet/__init__.py` (`python3 ...`) and `viseron/tns/components/edgetpu/__init__.py` (`python3.9 ...`) still use hardcoded Python binary names (scoped to Phase 3 AI component parity).
- Pre-existing Windows failure in `viseron/tests/components/storage/test_config.py` (`test_reserved_path[/tmp*]` and `test_validate_camera_tiers` 9 failures where `os.path.normpath("/tmp")` produces `\tmp` on `win32`).
- Cosmetic `ruff format --check` line wrapping differences in `viseron/tns/components/storage/postgres.py` and `viseron/tests/components/storage/test_postgres_manager.py`.
- Bundling real PostgreSQL 16 binaries for Windows and Ubuntu remains scoped to Phase 5 installers (`installers/windows/`, `installers/ubuntu/`).
