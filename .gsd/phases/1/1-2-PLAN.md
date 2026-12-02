---
phase: 1
plan: 2
wave: 2
depends_on:
  - 1.1
files_modified:
  - viseron/tns/helpers/platform.py
  - viseron/tns/const.py
  - viseron/tns/__main__.py
  - viseron/tns/helpers/__init__.py
autonomous: true
must_haves:
  truths:
    - "tns.__main__ and tns.helpers import cleanly on Windows and Ubuntu without ModuleNotFoundError or AttributeError"
    - "Default CONFIG_DIR and TEMP_DIR resolve to writable OS-appropriate native paths (e.g. %LOCALAPPDATA%\\TNS\\config and ~/.config/tns) when not running in Docker"
    - "TNS_CONFIG_DIR and TNS_TEMP_DIR environment overrides take precedence"
  artifacts:
    - "viseron/tns/helpers/platform.py exists with OS path, signal, and process helpers"
    - "viseron/tns/__main__.py runs shutdown/reload event loop without SIGHUP, signal.pause, or SIGKILL on Windows"
---

# Plan 1.2: Cross-Platform Paths, Constants, and Entrypoint Signals

## Objective
Create a central cross-platform compatibility module (`tns/helpers/platform.py`) and update TNS's core constants, main entrypoint, and helper utilities so `tns` starts, handles shutdown/reload events, and shuts down cleanly on both Windows and Ubuntu Linux without POSIX-only APIs or hardcoded `/config`/`/tmp` paths.

## Context
Load these files for context:
- `.gsd/SPEC.md`
- `.gsd/phases/1/RESEARCH.md`
- `viseron/tns/const.py`
- `viseron/tns/__main__.py`
- `viseron/tns/helpers/__init__.py`

## Tasks

<task type="auto">
  <name>Create cross-platform helpers and native TNS path resolution</name>
  <files>
    viseron/tns/helpers/platform.py
    viseron/tns/const.py
  </files>
  <action>
    Create `viseron/tns/helpers/platform.py` providing:
    1. `is_windows() -> bool` (`sys.platform == "win32"`) and `is_container() -> bool` (checks `/.dockerenv` or `TNS_DOCKER` env).
    2. `get_default_config_dir() -> str`: returns `TNS_CONFIG_DIR` if set, else `"/config"` if `os.path.isdir("/config")` or `is_container()`, else on Windows `os.path.join(os.getenv("LOCALAPPDATA", os.path.expanduser("~")), "TNS", "config")`, else on non-container Linux `os.path.join(os.getenv("XDG_CONFIG_HOME", os.path.expanduser("~/.config")), "tns")`.
    3. `get_default_temp_dir() -> str`: returns `TNS_TEMP_DIR` if set, else `os.path.join(tempfile.gettempdir(), "tns")`.
    4. `force_exit_process(pid: int | None = None, exit_code: int = 1) -> None`: uses `os.kill(pid, signal.SIGKILL)` on POSIX and `psutil.Process(pid).kill()` (or `os._exit(exit_code)` for self) on Windows.

    Update `viseron/tns/const.py` to derive `CONFIG_DIR` and `TEMP_DIR` from `get_default_config_dir()` and `get_default_temp_dir()` using `os.path.join(...)` for `CONFIG_PATH`, `SECRETS_PATH`, `STORAGE_PATH` (`.tns`), and `TNS_LOG_PATH` (`tns.log`).

    AVOID: Using `pathlib.Path` because `viseron/pyproject.toml` ignores `PTH` and standardizes on `os.path`.
    USE: `os.path` and `tempfile.gettempdir()` with Ruff-compliant Google docstrings and type annotations.
  </action>
  <verify>python -c "import sys; sys.path.insert(0, 'viseron'); from tns import const; print(const.CONFIG_DIR, const.TEMP_DIR)"</verify>
  <done>`tns.const` imports without error on Windows and prints valid native `TNS` `CONFIG_DIR` and `TEMP_DIR` paths.</done>
</task>

<task type="auto">
  <name>Make tns.__main__ signal handling and wait loop cross-platform</name>
  <files>
    viseron/tns/__main__.py
  </files>
  <action>
    Update `viseron/tns/__main__.py`:
    1. Guard `signal.SIGHUP` registration with `if hasattr(signal, "SIGHUP"): signal.signal(signal.SIGHUP, signal_hup)`.
    2. Replace `while shutdown_thread is None and not tns.shutdown_event.is_set(): signal.pause()` with a cross-platform wait loop (`tns.shutdown_event.wait(timeout=1.0)`) so `SIGINT` / `SIGTERM` and programmatic `tns.shutdown_event` wakes work identically on Windows and Linux.
    3. Replace `os.kill(os.getpid(), signal.SIGKILL)` in `shutdown_failed()` with `force_exit_process(exit_code=tns.exit_code if tns else 1)`.

    AVOID: Busy-waiting without timeout in `while` loop because it burns CPU; use `tns.shutdown_event.wait(timeout=1.0)`.
  </action>
  <verify>python -c "import sys; sys.path.insert(0, 'viseron'); import tns.__main__; print('OK')"</verify>
  <done>`tns.__main__` imports cleanly on Windows without `SIGHUP`, `signal.pause`, or `SIGKILL` AttributeErrors.</done>
</task>

<task type="auto">
  <name>Guard POSIX-only resource module in tns.helpers</name>
  <files>
    viseron/tns/helpers/__init__.py
  </files>
  <action>
    Update `viseron/tns/helpers/__init__.py`:
    1. Replace top-level `import resource` with a guarded import (`try: import resource except ImportError: resource = None`).
    2. In `check_fd_usage(logger)`, check `if resource is None: return` before inspecting `/proc/self/fd` and calling `resource.getrlimit(resource.RLIMIT_NOFILE)`.

    AVOID: Swallowing real exceptions inside `check_fd_usage`; return early cleanly when `resource is None`.
  </action>
  <verify>python -c "import sys, logging; sys.path.insert(0, 'viseron'); from tns.helpers import check_fd_usage; check_fd_usage(logging.getLogger('test')); print('OK')"</verify>
  <done>`tns.helpers` imports cleanly and `check_fd_usage()` returns gracefully on Windows.</done>
</task>

## Must-Haves
- [ ] `viseron/tns/helpers/platform.py` created and Ruff-clean
- [ ] `tns.const`, `tns.__main__`, and `tns.helpers` import and execute cleanly on Windows without POSIX errors
- [ ] `TNS_CONFIG_DIR` and `TNS_TEMP_DIR` env overrides verified

## Success Criteria
- [ ] All tasks verified passing
- [ ] Must-haves confirmed
- [ ] No regressions in Linux POSIX behavior
