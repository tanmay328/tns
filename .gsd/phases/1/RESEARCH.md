# Phase 1 Research: Cross-Platform Core & Native Portability

> **Phase:** 1 — Cross-Platform Core & Native Portability
> **Discovery Level:** 2 (Codebase audit + platform compatibility mapping)
> **Date:** 2026-12-03

## Objective
Identify every Docker/Linux/POSIX-specific assumption in `viseron/viseron/` that prevents Viseron from importing, initializing, spawning workers, and shutting down natively on Windows 10/11 while keeping Ubuntu Linux behavior intact.

## Findings (Exact File & Symbol Inventory)

### 1. Entrypoint & Signal Handling (`viseron/viseron/__main__.py`)
- Line 67: `signal.signal(signal.SIGHUP, signal_hup)` — `AttributeError` on Windows (`SIGHUP` does not exist).
- Line 77: `signal.pause()` — `AttributeError` on Windows (`signal.pause` does not exist). Replace with `viseron.shutdown_event.wait(timeout=1.0)` loop (or `threading.Event` wait) which handles `SIGINT`/`SIGTERM` cleanly on both Windows and POSIX.
- Line 87: `os.kill(os.getpid(), signal.SIGKILL)` — `SIGKILL` does not exist on Windows. Use `signal.SIGTERM` or `os._exit(viseron.exit_code if viseron else 1)` fallback after timeout.

### 2. Hardcoded POSIX Paths (`viseron/viseron/const.py` + component `const.py`)
- `viseron/const.py`:
  - `CONFIG_DIR = os.getenv("VISERON_CONFIG_DIR", "/config")` (line 9) -> On Windows/native non-Docker runs without `/config`, default should resolve to OS app data directory (`%LOCALAPPDATA%\Viseron\config` or `%PROGRAMDATA%\Viseron\config` on Windows, `~/.config/viseron` or `/var/lib/viseron/config` on non-container Linux, preserving `/config` if it exists or inside containers).
  - `TEMP_DIR = "/tmp/viseron"` (line 14) -> Use `os.getenv("VISERON_TEMP_DIR", os.path.join(tempfile.gettempdir(), "viseron"))`.
- `viseron/components/go2rtc/const.py`: `GO2RTC_CONFIG = "/tmp/go2rtc.yaml"` (line 7) -> Use `TEMP_DIR` or `os.path.join(tempfile.gettempdir(), "viseron", "go2rtc.yaml")`.
- `viseron/components/storage/const.py`: `TIMELAPSE_SEGMENT_CACHE_PATH = "/tmp/timelapse_segments"` (line 79) -> Use `os.path.join(TEMP_DIR, "timelapse_segments")`.
- `viseron/components/webserver/const.py`: `DOWNLOAD_PATH = "/tmp/downloads"` (line 17) -> Use `os.path.join(TEMP_DIR, "downloads")`.
- `viseron/components/ffmpeg/const.py`:
  - `DEFAULT_SEGMENTS_FOLDER = "/segments"` (line 173) -> Default to `os.getenv("VISERON_SEGMENTS_DIR", os.path.join(CONFIG_DIR, "segments"))` (preserving `/segments` if `/segments` exists or env var set).
  - `HWACCEL_VAAPI = ["-hwaccel", "vaapi", "-vaapi_device", "/dev/dri/renderD128"]` (line 62) -> Linux-only constant; keep defined for config schema compatibility, guard hardware probing on Windows.

### 3. Multiprocessing & Watchdog (`child_process_*`, `process_watchdog.py`)
- `viseron/helpers/child_process_context.py`:
  - `CHILD_PROCESS_START_METHOD = "forkserver"` (line 18) -> Windows only supports `"spawn"`. Set `"spawn" if sys.platform == "win32" else "forkserver"` and guard `context.set_forkserver_preload(...)` for `"forkserver"` only.
  - Note: `ChildProcessWork` already enforces picklable payloads for `forkserver`, so `"spawn"` is structurally compatible!
- `viseron/helpers/child_process_worker.py` (line 281) & `viseron/watchdog/process_watchdog.py` (lines 60, 232, 234, 245, 286):
  - `os.setsid()`, `os.getpgid()`, `os.killpg()` and `signal.SIGKILL` do not exist on Windows.
  - On Windows: skip `os.setsid()` in child wrapper, and in `RestartableProcess` use `psutil.Process(pid).children(recursive=True)` to terminate/kill child tree alongside `self._process.terminate()` / `self._process.kill()`.

### 4. POSIX-Only Imports & Utilities
- `viseron/helpers/__init__.py`:
  - Line 13: `import resource` fails with `ModuleNotFoundError` on Windows. Guard import (`try: import resource except ImportError: resource = None`) and return early in `check_fd_usage()` when `resource is None` or `/proc/self/fd` is absent.
- `viseron/components/darknet/__init__.py`:
  - Line 9: `import pwd` fails with `ModuleNotFoundError` on Windows. Guard `import pwd` (or inspect usage and replace with cross-platform user lookup / `getpass.getuser()`).
- `viseron/components/ffmpeg/frame_reader.py`:
  - Line 127: `os.kill(os.getpid(), signal.SIGKILL)` -> Use `signal.SIGTERM` or `os._exit(1)` on Windows.

## Verification Strategy
- Install/use Python test runner with `pytest` and `ruff` to verify syntax, imports on Windows (`python -c "import viseron"`), Ruff compliance (`viseron/pyproject.toml`), and targeted cross-platform unit tests (`tests/test_cross_platform_native.py`) exercising path defaults, signal-safe shutdown loop, `get_child_process_context()` (`spawn` vs `forkserver`), and `RestartableProcess` termination on Windows.
