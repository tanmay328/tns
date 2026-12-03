---
phase: 2
plan: 3
completed_at: 2026-12-03T10:29:00+05:30
duration_minutes: 10
---

# Summary: Native `go2rtc` Binary Discovery and Subprocess Supervision

## Results
- 3 tasks completed across `viseron/tns/components/go2rtc/` and `viseron/tests/components/go2rtc/`
- All verifications passed (`30 passed` across `tests/components/go2rtc/`, `ruff check` and `ruff format --check` clean)

## Tasks Completed
| Task | Description | Commit (`viseron/`) | Status |
|------|-------------|---------------------|--------|
| 1 | Add native go2rtc binary discovery and port/log constants | `a060c40c` | ✅ |
| 2 | Supervise go2rtc lifecycle with RestartablePopen, readiness polling, reload, and shutdown cleanup | `caf9c772` | ✅ |
| 3 | Add unit tests for native go2rtc discovery, supervision lifecycle, and cleanup | `752dedde` | ✅ |

## Deviations Applied
- **[Rule 3 - Blocking]** Installed pinned dependency `onvif-python==0.4.7` (pulling in `zeep==4.3.3`, `isodate==0.7.2`, `lxml==6.2.1`, `pyreadline3==3.5.6`, `requests-file==3.0.1`) from `viseron/requirements.txt` into `.venv` to resolve `ModuleNotFoundError: No module named 'onvif'` triggered when `viseron/tests/components/go2rtc/test_init.py` imports `tns.components.onvif.utils`.

## Files Changed
- `viseron/tns/components/go2rtc/const.py` — Added `ENV_GO2RTC_BIN` (`TNS_GO2RTC_BIN`), `ENV_GO2RTC_PORT` (`TNS_GO2RTC_PORT`), `DEFAULT_GO2RTC_PORT` (`1984`), `GO2RTC_API_PORT`, `GO2RTC_API_URL` (`http://127.0.0.1:{GO2RTC_API_PORT}`), and `GO2RTC_LOG_PATH` (`CONFIG_DIR/go2rtc.log`), preserving `COMPONENT`, `GO2RTC_CONFIG`, and `DESC_COMPONENT`.
- `viseron/tns/components/go2rtc/__init__.py` — Implemented cross-platform `find_go2rtc_binary()` (`TNS_GO2RTC_BIN`, bundled Windows/POSIX directories, `shutil.which("go2rtc")` fallback), thread-safe `Go2RTC` process supervision via `RestartablePopen` (`name="tns_go2rtc"`, `stage=TNS_SIGNAL_SHUTDOWN`, Windows `CREATE_NO_WINDOW`), `/api/streams` readiness polling with premature-exit guard, `restart()` (`POST /api/restart` with `proc.restart()` fallback), `configured_cameras()` catching `requests.RequestException`, `stop()` (`terminate()` + `communicate(timeout=5)` + `kill()` fallback + log closure), `TNS_SIGNAL_SHUTDOWN` registration (handling `DataStreamNotLoaded`), and `unload(vis)` teardown.
- `viseron/tests/components/go2rtc/test_native_go2rtc.py` — Added 14 unit tests verifying binary discovery precedence, missing binary `ComponentNotReady` and spawn-failure handle safety, YAML generation and `RestartablePopen` arguments, readiness polling and early-exit short-circuiting, `DataStreamNotLoaded` tolerance, HTTP/fallback restart, `configured_cameras()`, `unload(vis)`, and `TimeoutExpired` kill escalation.

## Verification
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); from tns.components.go2rtc import const; print(const.GO2RTC_CONFIG, const.GO2RTC_API_URL, const.GO2RTC_LOG_PATH)"` -> `C:\Users\ACER\AppData\Local\Temp\tns\go2rtc.yaml http://127.0.0.1:1984 C:\Users\ACER\AppData\Local\TNS\config\go2rtc.log` (exit 0)
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe viseron/tests/components/go2rtc/ -v` -> `30 passed, 1 warning in 2.28s` (`test_config.py` 12 passed, `test_init.py` 4 passed, `test_native_go2rtc.py` 14 passed; exit 0)
- `Set-Location viseron; c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe check tns/components/go2rtc tests/components/go2rtc; exit $LASTEXITCODE` -> `All checks passed!` (exit 0)
- `Set-Location viseron; c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe format --check tns/components/go2rtc tests/components/go2rtc; exit $LASTEXITCODE` -> `6 files already formatted` (exit 0)

## Deferred
- Bundling real `go2rtc` / `go2rtc.exe` release binaries into OS installer payloads (`installers/windows/`, `installers/ubuntu/`) remains scoped to Phase 5; `find_go2rtc_binary()` is pre-wired for the bundled paths, `TNS_GO2RTC_BIN`, and `PATH`.
