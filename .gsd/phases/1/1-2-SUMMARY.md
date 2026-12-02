---
phase: 1
plan: 2
completed_at: 2026-12-03T01:19:00+05:30
duration_minutes: 13
---

# Summary: Cross-Platform Paths, Constants, and Entrypoint Signals

## Results
- 3/3 tasks completed
- All verifications, Ruff lint checks, and Ruff format checks passed on Windows

## Tasks Completed
| Task | Description | Commit | Status |
|------|-------------|--------|--------|
| 3 | Guard POSIX-only `resource` module in `tns.helpers` | `31a2dd09` | ✅ |
| 1 | Create cross-platform helpers (`tns/helpers/platform.py`) and native TNS path resolution (`tns/const.py`) | `594e1d44` | ✅ |
| 2 | Make `tns.__main__` signal handling and wait loop cross-platform | `bd71b38d` | ✅ |

*(Note: Task 3 ran before Tasks 1 and 2 because `tns/__init__.py` transitively imports `tns.helpers`, making the `resource` import guard a prerequisite for importing `tns.const` and `tns.__main__` on Windows.)*

## Deviations Applied
- **[Rule 3 - Blocking]** Reordered Task 3 ahead of Tasks 1 and 2 so `tns/__init__.py` -> `tns.helpers` imports cleanly on Windows prior to verifying `tns.const` and `tns.__main__`.
- **[Rule 3 - Blocking]** Replaced `from tns.const import (FONT, FONT_SIZE, FONT_THICKNESS, MIN_LABEL_Y_POSITION, ULIMIT_WARNING_THRESHOLD)` with `import tns.const` (referencing `tns.const.<CONST>` inside helper functions) in `viseron/tns/helpers/__init__.py` to break a circular import triggered when `tns/const.py` imported `tns.helpers.platform` before finishing initialization.
- **[Rule 3 - Blocking]** Installed missing pinned dependency `supervision==0.31.1` (pulling in `av==19.0.2`, `pydeprecate==0.13.0`) from `viseron/requirements.txt` into `.venv` to resolve `ModuleNotFoundError: No module named 'supervision'` when importing `tns.helpers`.
- **[Rule 1 - Bug]** Removed now-unused `import os` in `viseron/tns/__main__.py` after replacing `os.kill(..., signal.SIGKILL)` with `force_exit_process(...)`; guarded `os.path.isdir("/config")` with `not is_windows()` in `get_default_config_dir()` so a local `C:\config` folder cannot override `%LOCALAPPDATA%\TNS\config` outside containers.

## Files Changed
- `viseron/tns/helpers/platform.py` - Created cross-platform helper functions `is_windows()`, `is_container()`, `get_default_config_dir()`, `get_default_temp_dir()`, and `force_exit_process()`.
- `viseron/tns/const.py` - Derived `CONFIG_DIR` and `TEMP_DIR` from `get_default_config_dir()` and `get_default_temp_dir()`, and built `CONFIG_PATH`, `SECRETS_PATH`, `STORAGE_PATH`, and `TNS_LOG_PATH` with `os.path.join(...)`.
- `viseron/tns/helpers/__init__.py` - Guarded `import resource` with `try/except ImportError`, returned early in `check_fd_usage()` when `resource is None`, and switched `tns.const` references to `import tns.const` to avoid circular imports.
- `viseron/tns/__main__.py` - Guarded `signal.SIGHUP` registration with `hasattr(signal, "SIGHUP")`, replaced `signal.pause()` with `tns.shutdown_event.wait(timeout=1.0)`, and replaced `os.kill(os.getpid(), signal.SIGKILL)` with `force_exit_process(exit_code=tns.exit_code if tns else 1)`.

## Verification
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys, logging; sys.path.insert(0, 'viseron'); from tns.helpers import check_fd_usage; check_fd_usage(logging.getLogger('test')); print('OK')"` -> `OK` (exit 0)
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); from tns import const; print(const.CONFIG_DIR, const.TEMP_DIR)"` -> `C:\Users\ACER\AppData\Local\TNS\config C:\Users\ACER\AppData\Local\Temp\tns` (exit 0)
- `TNS_CONFIG_DIR` and `TNS_TEMP_DIR` env override check -> `C:\custom\tns_cfg C:\custom\tns_cfg\config.yaml C:\custom\tns_cfg\secrets.yaml C:\custom\tns_cfg\.tns C:\custom\tns_cfg\tns.log C:\custom\tns_tmp` (exit 0)
- Platform branch unit verification (`is_windows`, `is_container`, `TNS_DOCKER=true`, simulated `linux` + `XDG_CONFIG_HOME`) -> `ALL_PLATFORM_CHECKS_OK` (exit 0)
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); import tns.__main__; print('OK')"` -> `OK` (exit 0)
- Post-final-edit end-to-end check (`tns.const`, `tns.helpers.check_fd_usage`, `tns.helpers.platform`, and `tns.__main__.main()` shutdown loop) -> `FINAL_VERIFY_OK` (exit 0)
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe check viseron/tns/helpers/platform.py viseron/tns/const.py viseron/tns/__main__.py viseron/tns/helpers/__init__.py` -> `All checks passed!` (exit 0)
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe format --check viseron/tns/helpers/platform.py viseron/tns/const.py viseron/tns/__main__.py viseron/tns/helpers/__init__.py` -> `4 files already formatted` (exit 0)

## Deferred
- `viseron/tns/helpers/child_process_context.py`, `viseron/tns/helpers/child_process_worker.py`, `viseron/tns/watchdog/process_watchdog.py` (`forkserver`, `os.setsid`, `os.getpgid`, `os.killpg`, `signal.SIGKILL`) -> Plan 1.3.
- `viseron/tns/components/darknet/__init__.py` (`import pwd`) and `viseron/tns/components/ffmpeg/frame_reader.py` (`signal.SIGKILL`) -> Plan 1.4.
- `pytest-postgresql` is not yet installed in `.venv` for running `viseron/tests/conftest.py` suites -> Phase 1.4 / Phase 2 environment setup.
