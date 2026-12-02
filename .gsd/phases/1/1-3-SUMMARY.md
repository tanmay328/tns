---
phase: 1
plan: 3
completed_at: 2026-12-03T01:33:30+05:30
duration_minutes: 13
---

# Summary: Cross-Platform Multiprocessing and Watchdog Process Management

## Results
- 2/2 tasks completed (+ 1 formatting follow-up commit)
- All verifications, Ruff lint checks, Ruff format checks, and Windows `spawn` end-to-end multiprocessing/watchdog checks passed

## Tasks Completed
| Task | Description | Commit | Status |
|------|-------------|--------|--------|
| 1 | Support `spawn` start method in `child_process_context` and `child_process_worker` | `357ffcac` | ✅ |
| 2 | Replace POSIX process-group signals in `ProcessWatchDog` and audit `SharedMemory` | `ed8939ff` | ✅ |
| - | Format `tns/helpers/child_process_context.py` with `ruff format` | `ed38fc4f` | ✅ |

## Deviations Applied
- **[Rule 1 - Bug]** In `viseron/tns/helpers/mprt_monkeypatch.py`, removed the undefined `self` argument passed to `resource_tracker._resource_tracker.register` and `unregister` (which are bound methods taking `(name, rtype)` and previously raised `NameError` for any `rtype != "shared_memory"`), guarded `_resource_tracker` and `_CLEANUP_FUNCS` lookups with `getattr` / `isinstance` + `.pop("shared_memory", None)` for Windows compatibility, and added an idempotency check.
- **[Rule 3 - Blocking]** Formatted `viseron/tns/helpers/child_process_context.py` with `ruff format` (`ed38fc4f`) so `ruff format --check` passes across all four modified files.

## Files Changed
- `viseron/tns/helpers/child_process_context.py` - Selected `"spawn"` on `win32` and `"forkserver"` on POSIX via `CHILD_PROCESS_START_METHOD`, updated `get_child_process_context()` return annotation to `mp.context.BaseContext`, and guarded `set_forkserver_preload(["tns.helpers.child_process_preload"])` behind `CHILD_PROCESS_START_METHOD == "forkserver"`.
- `viseron/tns/helpers/child_process_worker.py` - Guarded `os.setsid()` in `_process_frames()` with `hasattr(os, "setsid")` and updated the module docstring for `forkserver`/`spawn`.
- `viseron/tns/watchdog/process_watchdog.py` - Guarded `os.setsid()` in `_ChildProcessTarget.__call__()` with `hasattr(os, "setsid")`, added Windows/non-`killpg` process-tree cleanup in `RestartableProcess._signal_process_group()` using `psutil.Process(pid).children(recursive=True)` before terminating/killing the child process while preserving `os.getpgid`/`os.killpg` on POSIX, and replaced unconditional `signal.SIGKILL` references with `getattr(signal, "SIGKILL", signal.SIGTERM)`.
- `viseron/tns/helpers/mprt_monkeypatch.py` - Fixed `fix_register`/`fix_unregister` bound-method calls, guarded `_resource_tracker` and `_CLEANUP_FUNCS` internals against Windows/non-POSIX differences, and made `remove_shm_from_resource_tracker()` idempotent.

## Verification
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); from tns.helpers.child_process_context import get_child_process_context, CHILD_PROCESS_START_METHOD; ctx = get_child_process_context(); print(CHILD_PROCESS_START_METHOD, type(ctx).__name__)"` -> `spawn SpawnContext` (exit 0)
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); from tns.watchdog.process_watchdog import RestartableProcess; print('OK')"` -> `OK` (exit 0)
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import logging, sys; sys.path.insert(0, 'viseron'); from tns.helpers.child_process_context import get_child_process_context; ... ctx.Process(target=enable_child_logging, ...)"` -> `exitcode: 0` (spawned child logging initialization succeeded)
- Post-final-edit Windows `spawn` verification (`verify_1_3.py` in scratch):
  - `CHECK 1 PASS: context = SpawnContext` (singleton `get_child_process_context()` with `spawn`)
  - `CHECK 2 PASS: mprt_monkeypatch + SharedMemory` (idempotent monkeypatch + Windows `SharedMemory` create/write/close/unlink)
  - `CHECK 3 PASS: RestartableProcess terminate/kill/restart tree cleanup` (descendant subprocess cleanup via `psutil` without touching sibling process)
  - `CHECK 4 PASS: ChildLogLevels + enable_child_logging under spawn` (initial `INFO` level + `refresh_child_log_levels()` propagation to `DEBUG`)
  - `CHECK 5 PASS: ChildProcessWorker + ChildProcessWork under spawn` (work initialization and round-trip item processing in spawned child)
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe check viseron/tns/helpers/child_process_context.py viseron/tns/helpers/child_process_worker.py viseron/tns/watchdog/process_watchdog.py viseron/tns/helpers/mprt_monkeypatch.py` -> `All checks passed!` (exit 0)
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe format --check viseron/tns/helpers/child_process_context.py viseron/tns/helpers/child_process_worker.py viseron/tns/watchdog/process_watchdog.py viseron/tns/helpers/mprt_monkeypatch.py` -> `4 files already formatted` (exit 0)

## Deferred
- Existing upstream unit tests in `viseron/tests/helpers/test_child_process_context.py`, `viseron/tests/helpers/test_child_process_worker.py` (`_LegacyWorker` pickling and `"forkserver"` assertions), and `viseron/tests/watchdog/test_process_watchdog.py` (`os.getsid`, `"forkserver"`, `["sleep", "60"]`), as well as `pytest-postgresql` availability in `viseron/tests/conftest.py` -> addressed in Plan 1.4 / later test portability work.
- Linux `forkserver` execution path was verified by inspection and preserved behind `sys.platform == "win32"` / `hasattr(os, "killpg")` guards (not executed on Linux host in this Windows session).
