---
phase: 2
plan: 4
wave: 1
depends_on: []
files_modified:
  - viseron/tns/components/storage/const.py
  - viseron/tns/components/storage/postgres.py
  - viseron/tns/components/storage/__init__.py
  - viseron/tns/components/storage/storage_subprocess.py
  - viseron/tests/components/storage/test_postgres_manager.py
gap_closure: false
autonomous: true
must_haves:
  truths:
    - "When POSTGRES_DATABASE_URL is set, local PostgreSQL initialization, startup, and shutdown are completely bypassed"
    - "When POSTGRES_DATABASE_URL is unset, PostgresManager locates PostgreSQL 16 binaries on Windows or Ubuntu, initializes PGDATA with postgres superuser and trust localhost auth, sets writable Linux unix_socket_directories and log_checkpoints=off, starts pg_ctl, and ensures the tns database exists"
    - "Storage.setup() bootstraps local PostgreSQL before checking readiness and running Alembic migrations/create_database, and Storage._shutdown() stops local PostgreSQL only after ENGINE.dispose()"
    - "TierCheckWorker spawns storage_subprocess.py via sys.executable (never hardcoded python3) and handles Windows process priority and absent cpulimit cleanly"
  artifacts:
    - "viseron/tns/components/storage/postgres.py exists with PostgresManager and find_pg_bin"
    - "viseron/tns/components/storage/__init__.py integrates PostgresManager into setup() and _shutdown()"
    - "viseron/tns/components/storage/storage_subprocess.py uses sys.executable argv list and cross-platform initializer"
    - "viseron/tests/components/storage/test_postgres_manager.py passes under pytest"
  key_links:
    - "storage.setup() starts PostgresManager before _check_database_readiness(ENGINE) and Storage.initialize() executes Alembic stamp/upgrade on the tns database"
    - "Storage._shutdown() disposes SQLAlchemy ENGINE before calling postgres_manager.stop() so pg_ctl stop does not interrupt active writes"
---

# Plan 2.4: Native PostgreSQL 16 Bootstrap, Lifecycle, Migrations & Subprocess `sys.executable` Fix

## Objective
Replace Docker's PostgreSQL init/service/finish shell scripts (`80-postgres`, `postgres/run`, `10-postgres`, `40-set-env-vars`) with a cross-platform `PostgresManager` integrated into `tns.components.storage`, preserving external `POSTGRES_DATABASE_URL` and Alembic schema migration parity, and fixing `TierCheckWorker` in `storage_subprocess.py` to launch Python via `sys.executable` instead of hardcoded `python3`.

## Context
Load these files for context:
- `.gsd/SPEC.md`
- `.gsd/ROADMAP.md`
- `.gsd/phases/2/RESEARCH.md`
- `viseron/tns/components/storage/const.py`
- `viseron/tns/components/storage/__init__.py`
- `viseron/tns/components/storage/storage_subprocess.py`
- `viseron/tns/components/storage/alembic/env.py`
- `viseron/tns/helpers/platform.py` (from Plan 1.2)
- `viseron/rootfs/etc/cont-init.d/80-postgres`
- `viseron/rootfs/etc/services.d/postgres/run`
- `viseron/rootfs/etc/cont-finish.d/10-postgres`
- `viseron/tests/components/storage/test_storage_subprocess.py`

## Tasks

<task type="auto">
  <name>Create cross-platform PostgresManager and add storage PG environment constants</name>
  <files>
    viseron/tns/components/storage/const.py
    viseron/tns/components/storage/postgres.py
  </files>
  <action>
    1. In `viseron/tns/components/storage/const.py`:
       - Add constants `ENV_POSTGRES_DATABASE_URL: Final = "POSTGRES_DATABASE_URL"`, `ENV_TNS_PGDATA_DIR: Final = "TNS_PGDATA_DIR"`, `ENV_TNS_PG_BIN: Final = "TNS_PG_BIN"`, `ENV_TNS_PG_PORT: Final = "TNS_PG_PORT"`, `DEFAULT_PG_PORT: Final = 5432`, and `DEFAULT_PG_DB: Final = "tns"`.
       - Add `get_default_database_url() -> str` returning `POSTGRES_DATABASE_URL` if set, else `"postgresql://postgres@localhost:<port>/tns"` when `TNS_PG_PORT` != `5432`, else `"postgresql://postgres@localhost/tns"` (preserving default URL exact format). Keep `DATABASE_URL = _database_url(get_default_database_url())` and `ENGINE = create_engine(...)`.
    2. Create `viseron/tns/components/storage/postgres.py` implementing `find_pg_bin()` and `PostgresManager`:
       - `is_external_database()`: returns `bool(os.getenv(ENV_POSTGRES_DATABASE_URL, "").strip())`.
       - `find_pg_bin() -> str | None`: check `TNS_PG_BIN`, bundled dirs (`<exe_dir>/postgresql/bin`, `native/bin/postgresql/bin`, `CONFIG_DIR/postgresql-bin`), Windows `%ProgramFiles%\PostgreSQL\<ver>\bin` (preferring 16, sorted descending), Linux `/usr/lib/postgresql/<ver>/bin` (preferring 16, sorted descending), and `shutil.which("pg_ctl")` (verifying `initdb` & `psql` / `pg_isready` exist in the bin dir).
       - `ensure_started() -> None`:
         - If `is_external_database()`, log info and return immediately.
         - Find `pg_bin`; if `None`, raise `ComponentNotReady("PostgreSQL binaries not found. Install PostgreSQL 16, set TNS_PG_BIN, or set POSTGRES_DATABASE_URL.")`.
         - Parse installed major version via `pg_ctl --version`.
         - Resolve `pgdata = os.getenv(ENV_TNS_PGDATA_DIR) or os.path.join(CONFIG_DIR, "postgresql")` and `pg_log = os.path.join(CONFIG_DIR, "postgres.log")`, creating dirs with `os.makedirs`.
         - If `PGDATA/PG_VERSION` is missing: run `initdb -D <pgdata> -U postgres -A trust --encoding=UTF8`.
         - Else: read `PG_VERSION`; if it differs from installed major version, log clear error with `pg_upgrade`/backup instructions and raise `ComponentNotReady(...)` (do NOT invoke `apt-get` in Python).
         - Update `PGDATA/postgresql.conf`: set `log_checkpoints = off`, `listen_addresses = 'localhost'`, `port = <port>`, and on POSIX (`not is_windows()`) set `unix_socket_directories = '<pgdata>'` so non-root Ubuntu desktop users do not fail on `/var/run/postgresql` permissions.
         - If `pg_isready -h localhost -p <port> -U postgres` is not ready: check for stale `PGDATA/postmaster.pid` whose line-1 PID is not alive via `psutil.pid_exists()` and remove stale lockfile with warning; then start PostgreSQL via `pg_ctl -D <pgdata> -l <pg_log> -w -t 30 start` (with `CREATE_NO_WINDOW` on Windows) and mark `_started_by_us = True`.
         - Ensure database `tns` exists via `psql -h localhost -p <port> -U postgres -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname = 'tns'"` and `CREATE DATABASE tns OWNER postgres;` if absent.
       - `stop() -> None`: if started by us (`_started_by_us`), run `pg_ctl -D <pgdata> -m fast -w -t 15 stop` and reset `_started_by_us = False`.

    AVOID: Running `s6-setuidgid` or defaulting Linux `unix_socket_directories` to `/var/run/postgresql`, which fails for non-root users and on Windows.
    AVOID: Passing `apt-get` commands or interactive prompts inside `initdb`/`psql`; always pass `-U postgres -A trust` and full executable paths (Ruff `S607`).
  </action>
  <verify>python -c "import sys; sys.path.insert(0, 'viseron'); from tns.components.storage.postgres import PostgresManager, find_pg_bin; print('OK')"</verify>
  <done>`postgres.py` imports cleanly and provides cross-platform binary discovery, `initdb`, config tuning, `pg_ctl` start/stop, and `tns` DB creation.</done>
</task>

<task type="auto">
  <name>Wire PostgresManager into storage lifecycle and fix TierCheckWorker sys.executable invocation</name>
  <files>
    viseron/tns/components/storage/__init__.py
    viseron/tns/components/storage/storage_subprocess.py
  </files>
  <action>
    1. In `viseron/tns/components/storage/__init__.py`:
       - Import `PostgresManager` from `.postgres`.
       - In `setup(vis: TNS, config: StorageRoot) -> bool`:
         - Instantiate `postgres_manager = PostgresManager()` and call `postgres_manager.ensure_started()` BEFORE `_check_database_readiness(ENGINE)`.
         - Wrap `_check_database_readiness(ENGINE)` + `Storage(...)` + `storage.initialize()` in `try/except`: on failure before `_shutdown` is registered, call `postgres_manager.stop()` and re-raise so no orphaned PostgreSQL process leaks on `ComponentNotReady` retries.
       - Update `Storage.__init__(self, vis: TNS, config: StorageConfig, *, postgres_manager: PostgresManager | None = None)`: store `self._postgres_manager = postgres_manager` (default `None` so existing tests constructing `Storage(vis, config)` directly remain compatible).
       - In `Storage._shutdown()`: call `if self._postgres_manager: self._postgres_manager.stop()` strictly AFTER `self.engine.dispose()`, guaranteeing all SQLAlchemy pooled connections close before `pg_ctl stop`.
    2. In `viseron/tns/components/storage/storage_subprocess.py`:
       - In `TierCheckWorker.spawn_subprocess()`:
         - Build the command as an explicit `list[str]` starting with `[sys.executable, "-u", "-m", "tns.components.storage.storage_subprocess", ...]` (never `"python3 ...".split(" ")`, which fails on Windows and breaks on `sys.executable` paths containing spaces).
         - Only include `["--cpulimit", str(self._cpulimit)]` when `self._cpulimit is not None`.
         - Build `env = os.environ.copy()` ensuring the parent package directory (`viseron/` containing `tns` and `manager.py`) is on `PYTHONPATH` so subprocess launch succeeds regardless of `cwd`.
       - In `initializer(cpulimit: int | None)`:
         - On Windows (`is_windows()`), use `ps.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)` instead of POSIX `ps.nice(20)`.
         - Guard `cpulimit` execution with `if not is_windows() and cpulimit is not None and shutil.which("cpulimit"):` using the resolved `shutil.which("cpulimit")` path so missing `cpulimit` never crashes `storage_subprocess.py`.

    AVOID: Stopping `PostgresManager` in a separate `TNS_SIGNAL_STOPPING` callback that might race ahead of `Storage._shutdown()` and `self.engine.dispose()`.
    AVOID: Using `.split(" ")` on `sys.executable` because Windows paths like `C:\Program Files\Python311\python.exe` contain spaces.
  </action>
  <verify>python -c "import sys; sys.path.insert(0, 'viseron'); from tns.components.storage import setup, Storage; from tns.components.storage.storage_subprocess import TierCheckWorker; print('OK')"</verify>
  <done>`storage` bootstraps local PostgreSQL before Alembic setup, disposes `ENGINE` before `pg_ctl stop`, and `TierCheckWorker` launches cleanly via `sys.executable`.</done>
</task>

<task type="auto">
  <name>Add unit tests for PostgresManager, Storage lifecycle ordering, Alembic integration, and sys.executable subprocess</name>
  <files>
    viseron/tests/components/storage/test_postgres_manager.py
  </files>
  <action>
    Create `viseron/tests/components/storage/test_postgres_manager.py` testing:
    1. `POSTGRES_DATABASE_URL` set -> `PostgresManager.ensure_started()` and `stop()` execute zero local `initdb`/`pg_ctl`/`psql` calls.
    2. `find_pg_bin()` discovery order (`TNS_PG_BIN`, Windows `%ProgramFiles%\PostgreSQL\16\bin`, Linux `/usr/lib/postgresql/16/bin`, `PATH`), plus `ComponentNotReady` when missing.
    3. Fresh cluster bootstrap: runs `initdb -D ... -U postgres -A trust --encoding=UTF8`, writes `log_checkpoints = off`, `listen_addresses = 'localhost'`, `port`, and `unix_socket_directories` (on POSIX) in `postgresql.conf`, starts via `pg_ctl`, and creates `tns` database when missing.
    4. Existing cluster idempotency (skips `initdb`), major-version mismatch raises `ComponentNotReady` without deleting `PGDATA`, and stale `postmaster.pid` with dead PID is cleaned up before `pg_ctl start`.
    5. `storage.setup()` starts `PostgresManager` before `_check_database_readiness` and `Storage.initialize()` runs Alembic `create_database()` (`_create_new_db` stamp `"head"` vs `_run_migrations` upgrade `"head"`), while `Storage._shutdown()` calls `engine.dispose()` BEFORE `postgres_manager.stop()`.
    6. `TierCheckWorker.spawn_subprocess()` (imported directly from `tns.components.storage.storage_subprocess`, avoiding the session-autouse mock on `tns.components.storage.TierCheckWorker` in `tests/conftest.py`) passes `[sys.executable, "-u", "-m", "tns.components.storage.storage_subprocess", ...]` cleanly even when `sys.executable` has spaces, sets `PYTHONPATH`, and `initializer()` does not raise on Windows or missing `cpulimit`.
    Run `pytest viseron/tests/components/storage/test_postgres_manager.py viseron/tests/components/storage/test_storage_subprocess.py -v` and `ruff check --config viseron/pyproject.toml viseron/tns/components/storage viseron/tests/components/storage/test_postgres_manager.py`.
  </action>
  <verify>pytest viseron/tests/components/storage/test_postgres_manager.py viseron/tests/components/storage/test_storage_subprocess.py -v && ruff check --config viseron/pyproject.toml viseron/tns/components/storage viseron/tests/components/storage/test_postgres_manager.py</verify>
  <done>All tests in `test_postgres_manager.py` and `test_storage_subprocess.py` pass with 0 failures and pass Ruff lint.</done>
</task>

## Must-Haves
- [ ] `POSTGRES_DATABASE_URL` bypasses local PostgreSQL management cleanly and configures SQLAlchemy/Alembic `DATABASE_URL`
- [ ] Local PostgreSQL 16 bootstrap initializes `PGDATA`, creates `tns` DB, enforces `log_checkpoints = off` + writable socket dir, runs Alembic migrations on `Storage.initialize()`, and stops cleanly after `engine.dispose()`
- [ ] `TierCheckWorker` uses `sys.executable` (list args, `PYTHONPATH` set) and handles missing `cpulimit` / Windows process priority safely
- [ ] All storage/postgres unit tests pass and pass Ruff lint

## Success Criteria
- [ ] All tasks verified passing
- [ ] Must-haves confirmed
- [ ] Ready for Wave 2 (`2-2-PLAN.md`)
