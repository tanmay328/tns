---
phase: 1
plan: 4
completed_at: 2026-12-03T01:49:00+05:30
duration_minutes: 15
---

# Summary: Component POSIX Guards, Native Paths, and Cross-Platform Test Suite

## Results
- 3/3 tasks completed inside nested repository `viseron/`
- All task verifications, Ruff lint checks, Ruff format checks, POSIX/hardcode checks, and pytest suites passed on Windows

## Tasks Completed
| Task | Description | Commit | Status |
|------|-------------|--------|--------|
| 1 | Guard POSIX imports and signals in darknet and ffmpeg frame_reader | `9ecf08dc` | ✅ |
| 2 | Replace hardcoded `/tmp` and `/segments` paths across component constants | `4c885321` | ✅ |
| 3 | Add and run cross-platform native portability test suite | `d0ae02bb` | ✅ |

## Deviations Applied
- **[Rule 1 - Bug] Updated `viseron/tests/components/ffmpeg/test_frame_reader.py`**: Replaced `patch(f"{module}.os.kill")` with `patch(f"{module}.force_exit_process")` in `_enter_patches()` (and updated its docstring) after replacing `os.kill(os.getpid(), signal.SIGKILL)` with `force_exit_process()` and removing unused `os`/`signal` imports in `viseron/tns/components/ffmpeg/frame_reader.py`.
- **[Rule 3 - Blocking] Installed `pytest-postgresql==9.1.1` and `psycopg[binary]==3.3.9` in `.venv`**: `viseron/tests/conftest.py` imports `pytest_postgresql.factories` unconditionally; installing the pinned `viseron/requirements_test.txt` dependency and Windows `psycopg-binary` wheel enabled `pytest viseron/tests/test_cross_platform_native.py -v` to load `conftest.py` cleanly.

## Files Changed
- `viseron/tns/components/darknet/__init__.py` - Guarded `import pwd` with `try/except ImportError` (`pwd: ModuleType | None = None`) and added cross-platform fallback in `DarknetNative.darknet_data_path` using `getpass.getuser()` / `os.path.expanduser("~")` and `os.path.join(...)` when `pwd` or `os.geteuid` is unavailable.
- `viseron/tns/components/ffmpeg/frame_reader.py` - Replaced `os.kill(os.getpid(), signal.SIGKILL)` with `force_exit_process()` from `tns.helpers.platform` and removed unused `os` and `signal` imports.
- `viseron/tests/components/ffmpeg/test_frame_reader.py` - Updated `_enter_patches()` mock target from `os.kill` to `force_exit_process`.
- `viseron/tns/components/go2rtc/const.py` - Set `GO2RTC_CONFIG = os.path.join(TEMP_DIR, "go2rtc.yaml")`.
- `viseron/tns/components/storage/const.py` - Set `TIMELAPSE_SEGMENT_CACHE_PATH = os.path.join(TEMP_DIR, "timelapse_segments")`.
- `viseron/tns/components/webserver/const.py` - Set `DOWNLOAD_PATH = os.path.join(TEMP_DIR, "downloads")`.
- `viseron/tns/components/ffmpeg/const.py` - Set `DEFAULT_SEGMENTS_FOLDER = os.getenv("TNS_SEGMENTS_DIR", "/segments" if os.path.isdir("/segments") else os.path.join(CONFIG_DIR, "segments"))`.
- `viseron/tests/test_cross_platform_native.py` - Added cross-platform unit/process test suite covering clean imports, TNS rebrand constants, `get_default_config_dir()` / `get_default_temp_dir()` native defaults and env overrides, `DEFAULT_SEGMENTS_FOLDER` override/fallback, `get_child_process_context()` real `"spawn"` worker execution, `RestartableProcess` start/join/terminate, `force_exit_process()` child termination, `check_fd_usage()`, and `tns.__main__.main()` signal-safe shutdown loop.

## Verification
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); import tns.components.darknet; import tns.components.ffmpeg.frame_reader; print('OK')"` -> `OK` (exit 0)
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); from tns.components.darknet import DarknetNative; print(DarknetNative.darknet_data_path.fget(None))"` -> `C:\Users\ACER\darknet_data.data` (exit 0)
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); from tns.components.go2rtc import const as g; from tns.components.storage import const as s; from tns.components.webserver import const as w; from tns.components.ffmpeg import const as f; print(g.GO2RTC_CONFIG, s.TIMELAPSE_SEGMENT_CACHE_PATH, w.DOWNLOAD_PATH, f.DEFAULT_SEGMENTS_FOLDER)"` -> `C:\Users\ACER\AppData\Local\Temp\tns\go2rtc.yaml C:\Users\ACER\AppData\Local\Temp\tns\timelapse_segments C:\Users\ACER\AppData\Local\Temp\tns\downloads C:\Users\ACER\AppData\Local\TNS\config\segments` (exit 0)
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe viseron/tests/components/darknet/test_init.py viseron/tests/components/ffmpeg/test_frame_reader.py -v` -> `11 passed, 1 warning in 0.37s` (exit 0)
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe viseron/tests/test_cross_platform_native.py -v` -> `9 passed, 1 warning in 37.17s` (exit 0)
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe check viseron/tns/components/darknet/__init__.py viseron/tns/components/ffmpeg/frame_reader.py viseron/tns/components/ffmpeg/const.py viseron/tns/components/go2rtc/const.py viseron/tns/components/storage/const.py viseron/tns/components/webserver/const.py viseron/tests/components/ffmpeg/test_frame_reader.py viseron/tests/test_cross_platform_native.py` -> `All checks passed!` (exit 0)
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe format --check ...` (all 8 files) -> `8 files already formatted` (exit 0)
- `Select-String` scan on modified `tns/` files -> only guarded `import pwd` inside `try/except ImportError` (`darknet/__init__.py:69`) and user-facing `DESC_PATH` help string (`storage/const.py:260`); zero unguarded `pwd`, `resource`, `SIGHUP`, `SIGKILL`, `signal.pause`, or `/tmp/` constant hardcodes.

## Deferred (Out-of-Scope Discoveries)
- `viseron/tns/domains/camera/__init__.py` lines 203 & 221 (`TEMP_DIR + self.segments_folder` / `TEMP_DIR + self.timelapse_folder`) concatenate `TEMP_DIR` and `segments_folder` using string `+`, which on Windows would produce invalid drive-letter paths when `segments_folder` is absolute (`C:\...\TNS\config\segments`); plus `viseron/tns/components/storage/const.py` lines 127 & 138 (`DEFAULT_RECORDER_TIERS` / `DEFAULT_SNAPSHOTS_TIERS` `CONFIG_PATH: "/"`) and `viseron/tns/components/go2rtc/__init__.py` line 57 (`open(GO2RTC_CONFIG, "w")` assuming `TEMP_DIR` already exists) -> address in Phase 2/3 runtime supervision & storage portability.
- `viseron/tests/components/darknet/test_native_process.py::test_work_is_picklable` fails on Windows (`AttributeError: 'object' object has no attribute 'duplicate_for_child'`) because `viseron/tests/common.py::pickle_for_child_process` mocks `_Popen` with `object()`, alongside the existing POSIX-specific upstream unit tests deferred in Plan 1.3 (`test_child_process_context.py`, `test_child_process_worker.py`, `test_process_watchdog.py`) -> address in Phase 5 / test portability cleanup.
- `viseron/tns/components/darknet/__init__.py` line 266 launches `"python3 -u tns/components/darknet/darknet_subprocess.py ..."` instead of `sys.executable`, and `viseron/tns/components/ffmpeg/const.py` line 62 defines `HWACCEL_VAAPI` with `/dev/dri/renderD128` -> address in Phase 3 component/accelerator compatibility.
