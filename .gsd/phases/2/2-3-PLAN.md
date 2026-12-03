---
phase: 2
plan: 3
wave: 1
depends_on: []
files_modified:
  - viseron/tns/components/go2rtc/const.py
  - viseron/tns/components/go2rtc/__init__.py
  - viseron/tests/components/go2rtc/test_native_go2rtc.py
gap_closure: false
autonomous: true
must_haves:
  truths:
    - "go2rtc binary is discovered cleanly across Windows and Ubuntu via TNS_GO2RTC_BIN, bundled directories, or PATH"
    - "Go2RTC generates GO2RTC_CONFIG under TEMP_DIR, launches go2rtc natively via RestartablePopen with logging to CONFIG_DIR/go2rtc.log, and waits for API readiness"
    - "Reloads use POST /api/restart with subprocess restart fallback, and unload(vis) / TNS_SIGNAL_SHUTDOWN cleanly terminate and wait/kill go2rtc without orphaned processes"
    - "Existing ONVIF go2rtc config lookup test (tests/components/go2rtc/test_init.py) continues passing unchanged"
  artifacts:
    - "viseron/tns/components/go2rtc/const.py defines GO2RTC_API_PORT, GO2RTC_API_URL, GO2RTC_LOG_PATH, and ENV_GO2RTC_BIN"
    - "viseron/tns/components/go2rtc/__init__.py implements find_go2rtc_binary() and RestartablePopen lifecycle in Go2RTC + unload(vis)"
    - "viseron/tests/components/go2rtc/test_native_go2rtc.py passes under pytest"
  key_links:
    - "Go2RTC registers stop() on TNS_SIGNAL_SHUTDOWN and unload(vis) calls go2rtc.stop() so port 1984 is freed on reload or exit"
    - "RestartablePopen uses stage=TNS_SIGNAL_SHUTDOWN so SubprocessWatchDog auto-restarts crashed go2rtc while shutdown stops it cleanly"
---

# Plan 2.3: Native `go2rtc` Binary Discovery and Subprocess Supervision

## Objective
Replace Docker's s6 `go2rtc` service script (`rootfs/etc/services.d/go2rtc/run`) with native cross-platform binary discovery and `RestartablePopen` supervision inside `viseron/tns/components/go2rtc/`, so `go2rtc` starts on demand, logs to `CONFIG_DIR/go2rtc.log`, reloads config cleanly, and terminates without orphaned processes on Windows and Ubuntu.

## Context
Load these files for context:
- `.gsd/SPEC.md`
- `.gsd/phases/2/RESEARCH.md`
- `viseron/tns/components/go2rtc/const.py`
- `viseron/tns/components/go2rtc/__init__.py`
- `viseron/tns/watchdog/subprocess_watchdog.py`
- `viseron/tns/helpers/platform.py` (from Plan 1.2)
- `viseron/rootfs/etc/services.d/go2rtc/run`
- `viseron/tests/components/go2rtc/test_init.py`

## Tasks

<task type="auto">
  <name>Add native go2rtc binary discovery and port/log constants</name>
  <files>
    viseron/tns/components/go2rtc/const.py
  </files>
  <action>
    Update `viseron/tns/components/go2rtc/const.py`:
    1. Keep `COMPONENT: Final = "go2rtc"` and `GO2RTC_CONFIG = os.path.join(TEMP_DIR, "go2rtc.yaml")` (using `CONFIG_DIR` and `TEMP_DIR` from `tns.const`).
    2. Add constants:
       - `ENV_GO2RTC_BIN: Final = "TNS_GO2RTC_BIN"`
       - `ENV_GO2RTC_PORT: Final = "TNS_GO2RTC_PORT"`
       - `DEFAULT_GO2RTC_PORT: Final = 1984`
       - `GO2RTC_API_PORT: int = int(os.getenv(ENV_GO2RTC_PORT, str(DEFAULT_GO2RTC_PORT)))`
       - `GO2RTC_API_URL: str = f"http://127.0.0.1:{GO2RTC_API_PORT}"`
       - `GO2RTC_LOG_PATH: str = os.path.join(CONFIG_DIR, "go2rtc.log")`
    3. Keep `DESC_COMPONENT` unchanged.

    AVOID: Using `localhost` instead of `127.0.0.1` for local API calls where Windows IPv6 resolution can cause 2-second connect stalls; keep `127.0.0.1` as the default API host.
  </action>
  <verify>python -c "import sys; sys.path.insert(0, 'viseron'); from tns.components.go2rtc import const; print(const.GO2RTC_CONFIG, const.GO2RTC_API_URL, const.GO2RTC_LOG_PATH)"</verify>
  <done>`tns.components.go2rtc.const` exposes `GO2RTC_CONFIG`, `GO2RTC_API_PORT`, `GO2RTC_API_URL`, and `GO2RTC_LOG_PATH` using `TEMP_DIR` and `CONFIG_DIR`.</done>
</task>

<task type="auto">
  <name>Supervise go2rtc lifecycle with RestartablePopen, readiness polling, reload, and shutdown cleanup</name>
  <files>
    viseron/tns/components/go2rtc/__init__.py
  </files>
  <action>
    Update `viseron/tns/components/go2rtc/__init__.py`:
    1. Implement `find_go2rtc_binary() -> str | None`:
       - If `TNS_GO2RTC_BIN` env var is set: return it if `os.path.isfile(env_path)`, else log clear error and return `None`.
       - Determine executable filename (`"go2rtc.exe"` if `is_windows()` else `"go2rtc"`).
       - Check bundled candidate directories in order: `os.path.dirname(sys.executable)`, `os.path.join(os.path.dirname(sys.executable), "bin")`, `os.path.join(os.path.dirname(tns.__file__), "bin")`, `os.path.abspath(os.path.join(os.path.dirname(tns.__file__), "..", "..", "native", "bin"))`, and `os.path.join(CONFIG_DIR, "bin")`.
       - Fallback to `shutil.which("go2rtc")`.
    2. Update `Go2RTC`:
       - In `_create_config()`: ensure `os.makedirs(os.path.dirname(GO2RTC_CONFIG), exist_ok=True)` before writing YAML.
       - Add thread-safe `self._lock = threading.Lock()`, `self._process: RestartablePopen | None = None`, `self._log_file: TextIO | None = None`, `self._stopping = False`, `self._unsubscribe_shutdown: Callable[[], None] | None = None`.
       - Add `start(self) -> None`: if already running (`poll() is None`), return. Resolve binary via `find_go2rtc_binary()`; if `None`, log actionable installation hint and `raise ComponentNotReady("go2rtc binary not found")`. Open `GO2RTC_LOG_PATH` (creating parent dir), spawn `RestartablePopen([binary, "--config", GO2RTC_CONFIG], name="tns_go2rtc", stage=TNS_SIGNAL_SHUTDOWN, stdout=self._log_file, stderr=sp.STDOUT, ...)` (setting `creationflags=sp.CREATE_NO_WINDOW` on Windows when available), then poll `GET {GO2RTC_API_URL}/api/streams` briefly (up to 10s, checking `proc.poll() is None`) so downstream cameras see live streams immediately.
       - Update `restart(self) -> None`: if `self._process` is not running (`None` or `poll() is not None`), call `self.start()`; otherwise `POST {GO2RTC_API_URL}/api/restart`, falling back to `self._process.restart()` + readiness wait if HTTP restart fails.
       - Update `configured_cameras()` to query `f"{GO2RTC_API_URL}/api/streams"` (catching `requests.RequestException`).
       - Add `stop(self) -> None`: set `_stopping = True`, unsubscribe shutdown handler, grab `proc` and `log_file` under lock, call `proc.terminate()`, `proc.communicate(timeout=5)` with `proc.kill()` fallback on `TimeoutExpired`, and close `log_file` cleanly.
    3. Update `setup(vis, config)` and `unload(vis)`:
       - In `setup()`: instantiate `Go2RTC(vis, {COMPONENT: config.go2rtc})`, store in `vis.data[COMPONENT]`, and register `go2rtc.stop` on `TNS_SIGNAL_SHUTDOWN` (catching `DataStreamNotLoaded` only for isolated unit tests lacking `data_stream`).
       - In `unload()`: pop `COMPONENT` from `vis.data` and call `go2rtc.stop()` if present so port `1984` is released before reload re-setup.

    AVOID: Calling `find_go2rtc_binary()` before `self.restart()` in `Go2RTC.__init__`, because `tests/components/go2rtc/test_init.py` patches `Go2RTC.restart` to test ONVIF config lookup without a real `go2rtc` binary.
    AVOID: Calling `proc.terminate()` without `.communicate()`/`.kill()` in `stop()`, because `RestartablePopen.terminate()` does not wait for process exit and can leave port 1984 bound during reload.
  </action>
  <verify>pytest viseron/tests/components/go2rtc/test_init.py -v</verify>
  <done>`test_onvif_stream_lookup` passes unchanged and `Go2RTC` implements native start, readiness check, reload, unload, and shutdown termination.</done>
</task>

<task type="auto">
  <name>Add unit tests for native go2rtc discovery, supervision lifecycle, and cleanup</name>
  <files>
    viseron/tests/components/go2rtc/test_native_go2rtc.py
  </files>
  <action>
    Create `viseron/tests/components/go2rtc/test_native_go2rtc.py` covering:
    1. `find_go2rtc_binary()` precedence: `TNS_GO2RTC_BIN` valid/invalid, bundled bin dir, and `shutil.which("go2rtc")` fallback.
    2. Missing binary in `Go2RTC.start()` raises `ComponentNotReady` with helpful message without leaving dangling file handles.
    3. `setup(vis, config)` writes YAML under mocked `GO2RTC_CONFIG`, spawns `RestartablePopen([binary, "--config", go2rtc_yaml], name="tns_go2rtc", stage=TNS_SIGNAL_SHUTDOWN, ...)`, waits for `/api/streams` readiness, and registers `TNS_SIGNAL_SHUTDOWN` handler.
    4. `Go2RTC.restart()` calls `POST /api/restart` when process is alive, and falls back to `proc.restart()` when HTTP restart fails.
    5. `unload(vis)` and `stop()` call `proc.terminate()` + `communicate(timeout=5)` (and `.kill()` on `TimeoutExpired`), closing log file handles cleanly.
    Run `pytest viseron/tests/components/go2rtc/ -v` and `ruff check --config viseron/pyproject.toml viseron/tns/components/go2rtc viseron/tests/components/go2rtc`.
  </action>
  <verify>pytest viseron/tests/components/go2rtc/ -v && ruff check --config viseron/pyproject.toml viseron/tns/components/go2rtc viseron/tests/components/go2rtc</verify>
  <done>All tests in `viseron/tests/components/go2rtc/` pass with 0 failures and pass Ruff lint.</done>
</task>

## Must-Haves
- [ ] `go2rtc` binary resolves cross-platform (`TNS_GO2RTC_BIN`, bundled, `PATH`) and raises `ComponentNotReady` with clear guidance when missing
- [ ] `Go2RTC` supervises `go2rtc` via `RestartablePopen` (`TNS_SIGNAL_SHUTDOWN`), logs to `CONFIG_DIR/go2rtc.log`, and stops/kills cleanly on `unload(vis)` and shutdown
- [ ] `tests/components/go2rtc/test_init.py` and `test_native_go2rtc.py` pass and pass Ruff lint

## Success Criteria
- [ ] All tasks verified passing
- [ ] Must-haves confirmed
- [ ] No regressions in ONVIF stream extraction
