---
phase: 1
plan: 1
wave: 1
depends_on: []
files_modified:
  - viseron/viseron/helpers/platform.py
  - viseron/viseron/const.py
  - viseron/viseron/__main__.py
  - viseron/viseron/helpers/__init__.py
autonomous: true
must_haves:
  truths:
    - "viseron.__main__ and viseron.helpers import cleanly on Windows and Ubuntu without ModuleNotFoundError or AttributeError"
    - "Default CONFIG_DIR and TEMP_DIR resolve to writable OS-appropriate native paths when not running in Docker"
    - "VISERON_CONFIG_DIR and VISERON_TEMP_DIR environment overrides continue to take precedence"
  artifacts:
    - "viseron/viseron/helpers/platform.py exists with OS path, signal, and process helpers"
    - "viseron/viseron/__main__.py runs shutdown/reload event loop without SIGHUP, signal.pause, or SIGKILL on Windows"
---

# Plan 1.1: Cross-Platform Paths, Entrypoint Signals, and OS Helpers

## Objective
Create a central cross-platform compatibility module (`viseron/helpers/platform.py`) and update Viseron's core constants, main entrypoint, and helper utilities so Viseron starts, handles shutdown/reload events, and shuts down cleanly on both Windows and Ubuntu Linux without POSIX-only APIs or hardcoded `/config`/`/tmp` paths.

## Context
Load these files for context:
- `.gsd/SPEC.md`
- `.gsd/phases/1/RESEARCH.md`
- `viseron/viseron/const.py`
- `viseron/viseron/__main__.py`
- `viseron/viseron/helpers/__init__.py`

## Tasks

<task type="auto">
  <name>Create cross-platform helpers and native path resolution</name>
  <files>
    viseron/viseron/helpers/platform.py
    viseron/viseron/const.py
  </files>
  <action>
    Create `viseron/viseron/helpers/platform.py` providing:
    1. `is_windows() -> bool` (`sys.platform == "win32"`) and `is_container() -> bool` (checks `/.dockerenv` or `VISERON_DOCKER` env).
    2. `get_default_config_dir() -> str`: returns `VISERON_CONFIG_DIR` if set, else `"/config"` if `os.path.isdir("/config")` or `is_container()`, else on Windows `os.path.join(os.getenv("LOCALAPPDATA", os.path.expanduser("~")), "Viseron", "config")`, else on non-container Linux `os.path.join(os.getenv("XDG_CONFIG_HOME", os.path.expanduser("~/.config")), "viseron")`.
    3. `get_default_temp_dir() -> str`: returns `VISERON_TEMP_DIR` if set, else `os.path.join(tempfile.gettempdir(), "viseron")`.
    4. `force_exit_process(pid: int | None = None, exit_code: int = 1) -> None`: uses `os.kill(pid, signal.SIGKILL)` on POSIX and `psutil.Process(pid).kill()` (or `os._exit(exit_code)` for self) on Windows.

    Update `viseron/viseron/const.py` to derive `CONFIG_DIR` and `TEMP_DIR` from `get_default_config_dir()` and `get_default_temp_dir()` using `os.path.join(...)` for `CONFIG_PATH`, `SECRETS_PATH`, `STORAGE_PATH`, and `VISERON_LOG_PATH`.

    AVOID: Using `pathlib.Path` because `viseron/pyproject.toml` ignores `PTH` and standardizes on `os.path`.
    USE: `os.path` and `tempfile.gettempdir()` with Ruff-compliant Google docstrings and type annotations.
  </action>
  <verify>python -c "import sys; sys.path.insert(0, 'viseron'); from viseron import const; print(const.CONFIG_DIR, const.TEMP_DIR)"</verify>
  <done>`viseron.const` imports without error on Windows and prints valid native `CONFIG_DIR` and `TEMP_DIR` paths.</done>
</task>

<task type="auto">
  <name>Make viseron.__main__ signal handling and wait loop cross-platform</name>
  <files>
    viseron/viseron/__main__.py
  </files>
  <action>
    Update `viseron/viseron/__main__.py`:
    1. Guard `signal.SIGHUP` registration with `if hasattr(signal, "SIGHUP"): signal.signal(signal.SIGHUP, signal_hup)`.
    2. Replace `while shutdown_thread is None and not viseron.shutdown_event.is_set(): signal.pause()` with a cross-platform wait loop (`viseron.shutdown_event.wait(timeout=1.0)`) so `SIGINT` / `SIGTERM` and programmatic `viseron.shutdown_event` wakes work identically on Windows and Linux.
    3. Replace `os.kill(os.getpid(), signal.SIGKILL)` in `shutdown_failed()` with `force_exit_process(exit_code=viseron.exit_code if viseron else 1)` (which falls back to `os._exit` on Windows and `SIGKILL` on POSIX).

    AVOID: Busy-waiting without timeout in `while` loop because it burns CPU; use `viseron.shutdown_event.wait(timeout=1.0)`.
  </action>
  <verify>python -c "import sys; sys.path.insert(0, 'viseron'); import viseron.__main__; print('OK')"</verify>
  <done>`viseron.__main__` imports cleanly on Windows without `SIGHUP`, `signal.pause`, or `SIGKILL` AttributeErrors.</done>
</task>

<task type="auto">
  <name>Guard POSIX-only resource module in viseron.helpers</name>
  <files>
    viseron/viseron/helpers/__init__.py
  </files>
  <action>
    Update `viseron/viseron/helpers/__init__.py`:
    1. Replace top-level `import resource` with a guarded import (`try: import resource except ImportError: resource = None`).
    2. In `check_fd_usage(logger)`, check `if resource is None: return` before inspecting `/proc/self/fd` and calling `resource.getrlimit(resource.RLIMIT_NOFILE)`.

    AVOID: Swallowing real exceptions inside `check_fd_usage`; return early cleanly when `resource is None`.
  </action>
  <verify>python -c "import sys, logging; sys.path.insert(0, 'viseron'); from viseron.helpers import check_fd_usage; check_fd_usage(logging.getLogger('test')); print('OK')"</verify>
  <done>`viseron.helpers` imports cleanly and `check_fd_usage()` returns gracefully on Windows.</done>
</task>

## Must-Haves
- [ ] `viseron/viseron/helpers/platform.py` created and Ruff-clean
- [ ] `viseron.const`, `viseron.__main__`, and `viseron.helpers` import and execute cleanly on Windows without POSIX errors
- [ ] `VISERON_CONFIG_DIR` and `VISERON_TEMP_DIR` env overrides verified

## Success Criteria
- [ ] All tasks verified passing
- [ ] Must-haves confirmed
- [ ] No regressions in Linux POSIX behavior
