---
phase: 1
plan: 3
wave: 2
depends_on:
  - 1.1
  - 1.2
files_modified:
  - viseron/viseron/components/darknet/__init__.py
  - viseron/viseron/components/ffmpeg/const.py
  - viseron/viseron/components/ffmpeg/frame_reader.py
  - viseron/viseron/components/go2rtc/const.py
  - viseron/viseron/components/storage/const.py
  - viseron/viseron/components/webserver/const.py
  - viseron/tests/test_cross_platform_native.py
autonomous: true
must_haves:
  truths:
    - "No component const or module fails to import on Windows due to pwd, /tmp, /segments, or SIGKILL"
    - "All component temp/media paths resolve inside TEMP_DIR or CONFIG_DIR when running natively"
    - "Automated pytest suite validates cross-platform path resolution, spawn multiprocessing, and signal-safe shutdown"
  artifacts:
    - "viseron/tests/test_cross_platform_native.py exists and passes under pytest"
    - "Updated component constants use TEMP_DIR / CONFIG_DIR from viseron.const"
---

# Plan 1.3: Component POSIX Guards, Native Paths, and Cross-Platform Test Suite

## Objective
Remove the remaining component-level POSIX locks (`pwd` in `darknet`, `SIGKILL` in `ffmpeg/frame_reader.py`, hardcoded `/tmp/*` and `/segments` paths across `go2rtc`, `storage`, `webserver`, and `ffmpeg`), and add an empirical `pytest` suite verifying cross-platform core behavior on Windows and Linux.

## Context
Load these files for context:
- `.gsd/SPEC.md`
- `.gsd/phases/1/RESEARCH.md`
- `viseron/viseron/helpers/platform.py` (created in Plan 1.1)
- `viseron/viseron/components/darknet/__init__.py`
- `viseron/viseron/components/ffmpeg/const.py`
- `viseron/viseron/components/ffmpeg/frame_reader.py`
- `viseron/viseron/components/go2rtc/const.py`
- `viseron/viseron/components/storage/const.py`
- `viseron/viseron/components/webserver/const.py`

## Tasks

<task type="auto">
  <name>Guard POSIX imports and signals in darknet and ffmpeg frame_reader</name>
  <files>
    viseron/viseron/components/darknet/__init__.py
    viseron/viseron/components/ffmpeg/frame_reader.py
  </files>
  <action>
    1. Search `viseron/viseron/components/darknet/__init__.py` for `pwd` usage; replace `import pwd` with a guarded import + cross-platform fallback (`getpass.getuser()` on Windows) or remove unused `pwd` usage if obsolete.
    2. In `viseron/viseron/components/ffmpeg/frame_reader.py` (line 127), replace `os.kill(os.getpid(), signal.SIGKILL)` with `force_exit_process()` from `viseron.helpers.platform` so Windows child frame readers terminate cleanly instead of raising `AttributeError`.

    AVOID: Leaving unguarded `import pwd` at module top level because importing `viseron.components.darknet` crashes on Windows.
  </action>
  <verify>python -c "import sys; sys.path.insert(0, 'viseron'); import viseron.components.darknet; import viseron.components.ffmpeg.frame_reader; print('OK')"</verify>
  <done>`darknet` and `ffmpeg.frame_reader` import cleanly on Windows.</done>
</task>

<task type="auto">
  <name>Replace hardcoded /tmp and /segments paths across component constants</name>
  <files>
    viseron/viseron/components/go2rtc/const.py
    viseron/viseron/components/storage/const.py
    viseron/viseron/components/webserver/const.py
    viseron/viseron/components/ffmpeg/const.py
  </files>
  <action>
    Update component path constants to derive from `viseron.const.TEMP_DIR` and `viseron.const.CONFIG_DIR` via `os.path.join(...)`:
    1. `go2rtc/const.py`: `GO2RTC_CONFIG = os.path.join(TEMP_DIR, "go2rtc.yaml")`.
    2. `storage/const.py`: `TIMELAPSE_SEGMENT_CACHE_PATH = os.path.join(TEMP_DIR, "timelapse_segments")`.
    3. `webserver/const.py`: `DOWNLOAD_PATH = os.path.join(TEMP_DIR, "downloads")`.
    4. `ffmpeg/const.py`: `DEFAULT_SEGMENTS_FOLDER = os.getenv("VISERON_SEGMENTS_DIR", "/segments" if os.path.isdir("/segments") else os.path.join(CONFIG_DIR, "segments"))`.

    AVOID: Changing existing schema field names or breaking Docker `/segments` behavior when `/segments` actually exists on Linux.
  </action>
  <verify>python -c "import sys; sys.path.insert(0, 'viseron'); from viseron.components.go2rtc import const as g; from viseron.components.storage import const as s; from viseron.components.webserver import const as w; from viseron.components.ffmpeg import const as f; print(g.GO2RTC_CONFIG, s.TIMELAPSE_SEGMENT_CACHE_PATH, w.DOWNLOAD_PATH, f.DEFAULT_SEGMENTS_FOLDER)"</verify>
  <done>All four component constants resolve to valid native paths on Windows and preserve `/segments` when present on Linux.</done>
</task>

<task type="auto">
  <name>Add and run cross-platform native portability test suite</name>
  <files>
    viseron/tests/test_cross_platform_native.py
  </files>
  <action>
    Create `viseron/tests/test_cross_platform_native.py` testing real behavior (no mocked tautologies):
    1. `get_default_config_dir()` and `get_default_temp_dir()` resolve native directories on Windows and honor `VISERON_CONFIG_DIR` / `VISERON_TEMP_DIR` overrides.
    2. `get_child_process_context()` returns `"spawn"` on `win32` and can start/join a real `RestartableProcess` or `mp.Process` worker without POSIX errors.
    3. `check_fd_usage()` executes without raising on Windows.
    4. `viseron.const`, `viseron.__main__`, `viseron.components.darknet`, `viseron.components.go2rtc.const`, `viseron.components.storage.const`, `viseron.components.webserver.const`, and `viseron.components.ffmpeg.const` all import cleanly.

    Run `pytest tests/test_cross_platform_native.py` inside `viseron/` and verify all tests pass.
  </action>
  <verify>pytest viseron/tests/test_cross_platform_native.py -v</verify>
  <done>All tests in `test_cross_platform_native.py` pass with 0 failures and 0 skipped core assertions.</done>
</task>

## Must-Haves
- [ ] Zero unguarded `pwd`, `resource`, `SIGHUP`, `SIGKILL`, `signal.pause`, or `/tmp/` hardcodes left in modified modules
- [ ] `pytest viseron/tests/test_cross_platform_native.py -v` passes on Windows
- [ ] Ruff formatting/lint check passes on all modified Python files

## Success Criteria
- [ ] All tasks verified passing
- [ ] Must-haves confirmed
- [ ] Phase 1 ready for `/verify 1`
