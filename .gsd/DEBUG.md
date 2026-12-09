---
status: resolved
trigger: "PermissionError: [WinError 32] The process cannot access the file because it is being used by another process: 'C:\\Users\\ACER\\AppData\\Local\\TNS\\config\\tns.log' -> 'C:\\Users\\ACER\\AppData\\Local\\TNS\\config\\tns.log.1'"
created: 2026-12-09T13:07:36+05:30
updated: 2026-12-09T13:14:00+05:30
---

# Debug Session: WINERROR-32-LOG-ROLLOVER

## Symptoms
- **Expected:** `npm run dev` rotates `tns.log` cleanly and starts TNS Surveillance on `http://localhost:8888/`.
- **Actual:** `python -m tns` crashes immediately inside `enable_logging()` -> `_setup_logging()` -> `file_handler.doRollover()` -> `os.rename(...)` with `PermissionError: [WinError 32]`.
- **Errors:** `PermissionError: [WinError 32] The process cannot access the file because it is being used by another process: 'C:\\Users\\ACER\\AppData\\Local\\TNS\\config\\tns.log' -> 'C:\\Users\\ACER\\AppData\\Local\\TNS\\config\\tns.log.1'`

## Evidence
1. `Get-CimInstance Win32_Process` showed 33 orphaned processes whose `ParentProcessId = 22628` (plus 6 earlier orphaned `ffmpeg.EXE` processes writing to `%TEMP%\tns\segments\...`): 17+ `multiprocessing.spawn` Python workers, their `ffmpeg.exe` children, and `go2rtc.exe` — while `Get-Process -Id 22628` confirmed parent PID `22628` was dead and port `8888` was not listening.
2. Each `multiprocessing.spawn` worker calls `enable_child_logging()`, holding an open Windows file handle on `tns.log`.
3. `scripts/dev.mjs` called `child.kill("SIGINT")` on `Ctrl+C`, which on Windows invokes `TerminateProcess` (hard-killing only the parent Python process without letting `tns.shutdown()` stop its child tree).
4. `viseron/tns/helpers/logs.py` called `file_handler.doRollover()` unconditionally with no `PermissionError` guard.
5. `viseron/tns/__main__.py` ran `enable_logging()` before `kill_zombie_processes()`, and `kill_zombie_processes()` in `viseron/tns/helpers/__init__.py` only matched POSIX `setproctitle` prefixes (`tns_`, `ffmpeg_`), missing Windows `--multiprocessing-fork` orphans and `ffmpeg.exe` orphans.

## Resolution
- **Root Cause:** On Windows, `scripts/dev.mjs` calling `child.kill("SIGINT")` invoked `TerminateProcess`, leaving `multiprocessing.spawn` workers, `ffmpeg.exe`, and `go2rtc.exe` orphaned holding `tns.log`. On next start, `enable_logging()` crashed with `WinError 32` before `kill_zombie_processes()` ran, and `kill_zombie_processes()` did not detect Windows orphans.
- **Fix:**
  1. `viseron/tns/helpers/logs.py`: Added `SafeRotatingFileHandler(RotatingFileHandler)` catching `PermissionError` during `doRollover()` (warns on `stderr` and continues logging to `baseFilename` instead of crashing).
  2. `viseron/tns/helpers/platform.py`: Added `attach_windows_job_object()` (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | JOB_OBJECT_LIMIT_BREAKAWAY_OK`, no-op on non-Windows) so any crash or hard kill on Windows automatically terminates all child workers, `ffmpeg.exe`, and `go2rtc.exe`.
  3. `viseron/tns/helpers/__init__.py`: Extended `kill_zombie_processes()` to detect and clean up orphaned Windows `--multiprocessing-fork` Python workers (dead `parent_pid`, matching `cwd`) with their recursive child trees, plus orphaned `ffmpeg.exe` processes targeting `TEMP_DIR`, waiting up to `2.0s` (`psutil.wait_procs`) for handles to release.
  4. `viseron/tns/__main__.py`: Call `attach_windows_job_object()` and `kill_zombie_processes()` before `enable_logging()` in `main()`.
  5. `scripts/dev.mjs`: On Windows, let the first `Ctrl+C` (`SIGINT`) propagate via native console `CTRL_C_EVENT` for graceful `tns.shutdown()`, and force-kill the process tree (`taskkill /PID <pid> /T /F`) on a second `Ctrl+C` or `SIGTERM`.
  6. `viseron/tests/helpers/test_logs.py`: Added `test_enable_logging_tolerates_locked_log_file_on_rollover`.
- **Verification:** Stopped all 33 orphaned processes from PID `22628`; live `kill_zombie_processes()` caught & stopped 6 older orphaned `ffmpeg.EXE` processes; `attach_windows_job_object()` returned `True`; `node scripts/dev.mjs --check` exited `0`; `ruff check` passed (`0` errors); `pytest tests/helpers/test_logs.py` passed (`17/17`).
