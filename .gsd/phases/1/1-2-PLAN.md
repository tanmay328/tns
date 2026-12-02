---
phase: 1
plan: 2
wave: 1
depends_on: []
files_modified:
  - viseron/viseron/helpers/child_process_context.py
  - viseron/viseron/helpers/child_process_worker.py
  - viseron/viseron/watchdog/process_watchdog.py
  - viseron/viseron/helpers/mprt_monkeypatch.py
autonomous: true
must_haves:
  truths:
    - "get_child_process_context() returns a spawn context on Windows and forkserver context on POSIX"
    - "RestartableProcess starts, terminates, and kills child process trees on Windows without os.setsid, os.getpgid, os.killpg, or SIGKILL"
    - "SharedMemory resource tracker monkeypatch behaves safely under Windows spawn"
  artifacts:
    - "viseron/viseron/helpers/child_process_context.py supports both spawn and forkserver"
    - "viseron/viseron/watchdog/process_watchdog.py uses psutil tree termination on Windows"
---

# Plan 1.2: Cross-Platform Multiprocessing and Watchdog Process Management

## Objective
Adapt Viseron's multiprocessing context, worker wrapper, `SharedMemory` monkeypatch, and `ProcessWatchDog` / `RestartableProcess` so child worker processes spawn, log, share memory, and terminate cleanly on Windows without `forkserver`, `os.setsid`, `os.killpg`, or `SIGKILL`.

## Context
Load these files for context:
- `.gsd/SPEC.md`
- `.gsd/phases/1/RESEARCH.md`
- `viseron/viseron/helpers/child_process_context.py`
- `viseron/viseron/helpers/child_process_worker.py`
- `viseron/viseron/watchdog/process_watchdog.py`
- `viseron/viseron/helpers/mprt_monkeypatch.py`

## Tasks

<task type="auto">
  <name>Support spawn start method in child_process_context and child_process_worker</name>
  <files>
    viseron/viseron/helpers/child_process_context.py
    viseron/viseron/helpers/child_process_worker.py
  </files>
  <action>
    1. In `viseron/viseron/helpers/child_process_context.py`:
       - Set `CHILD_PROCESS_START_METHOD = "spawn" if sys.platform == "win32" else "forkserver"`.
       - Update return type annotation of `get_child_process_context()` to `mp.context.BaseContext` (or `ForkServerContext | SpawnContext`).
       - Guard `context.set_forkserver_preload(...)` behind `if CHILD_PROCESS_START_METHOD == "forkserver":`.
    2. In `viseron/viseron/helpers/child_process_worker.py`:
       - Guard `os.setsid()` (line 281) with `if hasattr(os, "setsid"): os.setsid()`.
       - Verify child logging initialization still works under `"spawn"` where child does not fork from a preloaded server.

    AVOID: Changing `ChildProcessWork` pickling contract because `spawn` also requires picklable targets and arguments.
  </action>
  <verify>python -c "import sys; sys.path.insert(0, 'viseron'); from viseron.helpers.child_process_context import get_child_process_context, CHILD_PROCESS_START_METHOD; ctx = get_child_process_context(); print(CHILD_PROCESS_START_METHOD, type(ctx).__name__)"</verify>
  <done>`get_child_process_context()` returns `SpawnContext` (`spawn`) on Windows and `ForkServerContext` (`forkserver`) on Linux.</done>
</task>

<task type="auto">
  <name>Replace POSIX process-group signals in ProcessWatchDog and audit SharedMemory</name>
  <files>
    viseron/viseron/watchdog/process_watchdog.py
    viseron/viseron/helpers/mprt_monkeypatch.py
  </files>
  <action>
    1. In `viseron/viseron/watchdog/process_watchdog.py`:
       - Guard `os.setsid()` in the child process target wrapper with `if hasattr(os, "setsid"): os.setsid()`.
       - In `RestartableProcess._signal_process_group(sig)` / `restart()` / `terminate()` / `kill()`:
         - On POSIX (`hasattr(os, "killpg")`): keep existing `os.getpgid` / `os.killpg` logic.
         - On Windows (`sys.platform == "win32"`): use `psutil.Process(pid).children(recursive=True)` to terminate or kill descendants before `self._process.terminate()` / `self._process.kill()`, and replace `signal.SIGKILL` references with `getattr(signal, "SIGKILL", signal.SIGTERM)`.
    2. Inspect `viseron/viseron/helpers/mprt_monkeypatch.py` and guard any POSIX-only `resource_tracker` internals so Windows `SharedMemory` creation/cleanup does not raise `KeyError` or `AttributeError`.

    AVOID: Calling `os.killpg` or referencing `signal.SIGKILL` unconditionally, as both crash on Windows.
  </action>
  <verify>python -c "import sys; sys.path.insert(0, 'viseron'); from viseron.watchdog.process_watchdog import RestartableProcess; print('OK')"</verify>
  <done>`RestartableProcess` and `mprt_monkeypatch` import and clean up child process trees cleanly on Windows.</done>
</task>

## Must-Haves
- [ ] `get_child_process_context()` selects `spawn` on Windows and `forkserver` on POSIX
- [ ] `RestartableProcess` kills child process trees on Windows using `psutil` without `SIGKILL` or `os.killpg`
- [ ] No overlapping modified files with Plan 1.1

## Success Criteria
- [ ] All tasks verified passing
- [ ] Must-haves confirmed
- [ ] Existing POSIX forkserver behavior preserved on Linux
