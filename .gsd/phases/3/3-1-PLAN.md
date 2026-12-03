---
phase: 3
plan: 1
wave: 1
depends_on: []
files_modified:
  - viseron/tns/helpers/platform.py
  - viseron/tns/domains/camera/__init__.py
  - viseron/tns/domains/camera/const.py
  - viseron/tns/domains/camera/recorder.py
  - viseron/tns/domains/camera/fragmenter.py
  - viseron/tns/domains/camera/fragmenter_process.py
  - viseron/tests/domains/camera/test_fragmenter.py
  - viseron/tests/domains/camera/test_fragmenter_native.py
autonomous: true
gap_closure: false

must_haves:
  truths:
    - "Platform helpers resolve native data dirs, default tier paths, ffmpeg, ffprobe, and MP4Box executables cleanly on both Windows and Ubuntu without container assumptions"
    - "Camera temp segment/timelapse folders use os.path.join rather than string concatenation so Windows drive letters never produce malformed paths"
    - "Fragmenter process matching, open-file detection, timestamp parsing, timelapse frame extraction, and recorded clip filenames work on Windows NTFS and POSIX without bash/cat or illegal filename colons"
  artifacts:
    - "viseron/tns/helpers/platform.py exports get_default_data_dir, get_default_tier_path, find_executable, find_ffmpeg_binary, find_ffprobe_binary, find_mp4box_binary, sanitize_filename"
    - "viseron/tns/domains/camera/fragmenter_process.py contains zero bash/cat shell invocations and normalizes Windows paths in _get_open_files"
    - "viseron/tests/domains/camera/test_fragmenter_native.py exists and passes on Windows"
  key_links:
    - "domains/camera/fragmenter.py and fragmenter_process.py call find_ffmpeg_binary() and find_mp4box_binary() from tns.helpers.platform"
    - "domains/camera/recorder.py uses sanitize_filename() from tns.helpers.platform in video_name()"
---

# Plan 3.1: Platform Media/Data Helpers & Camera Domain / Fragmenter / Recorder Parity

## Objective
Add cross-platform data-directory, binary-discovery, and NTFS filename helpers to `tns/helpers/platform.py`, and eliminate all POSIX/Docker assumptions in `tns/domains/camera/` (`TEMP_DIR + ...` string concatenation, `/usr/bin/MP4Box`, POSIX `"/"` splitting in `_get_open_files()`, `"bash -c cat ... | ffmpeg ..."`, `%s`-only segment timestamps, and illegal `:` characters in Windows recording filenames).

Purpose: Camera recording, segmentation, fragmentation, and timelapse frame extraction must run natively on Windows 10/11 and Ubuntu Linux without Docker or WSL.
Output: Updated `tns/helpers/platform.py`, updated `tns/domains/camera/` modules, Windows-compatible `test_fragmenter.py`, and new `test_fragmenter_native.py`.

## Context
Load these files for context:
- .gsd/SPEC.md
- .gsd/phases/3/RESEARCH.md
- viseron/tns/helpers/platform.py
- viseron/tns/components/go2rtc/__init__.py
- viseron/tns/domains/camera/__init__.py
- viseron/tns/domains/camera/const.py
- viseron/tns/domains/camera/recorder.py
- viseron/tns/domains/camera/fragmenter.py
- viseron/tns/domains/camera/fragmenter_process.py
- viseron/tests/domains/camera/test_fragmenter.py

## Tasks

<task type="auto">
  <name>Add native data-dir, media-binary discovery, and NTFS filename helpers in platform.py</name>
  <files>
    viseron/tns/helpers/platform.py
  </files>
  <action>
    Extend `viseron/tns/helpers/platform.py` with cross-platform storage and media-tool helpers matching the pattern established by `find_go2rtc_binary()` in `viseron/tns/components/go2rtc/__init__.py`:

    Steps:
    1. Add `get_default_data_dir() -> str`:
       - Honor `TNS_DATA_DIR` environment variable if set and non-empty.
       - On Windows (`is_windows()`): `os.path.join(os.getenv("LOCALAPPDATA") or os.path.expanduser("~"), "TNS", "data")`.
       - On POSIX: `os.path.join(os.getenv("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share"), "tns")`.
    2. Add `get_default_tier_path() -> str`:
       - Return `"/"` when `is_container()` or (`not is_windows()` and `os.path.isdir("/segments")`).
       - Otherwise return `get_default_data_dir()`.
    3. Add generic `find_executable(binary_name: str, env_var: str | None = None) -> str | None`:
       - If `env_var` is set and `os.getenv(env_var)` is set: return that path if `os.path.isfile(...)`, otherwise return `None` (log warning/debug without raising).
       - Append `.exe` when `is_windows()` and `not binary_name.lower().endswith(".exe")`.
       - Search candidate directories in order: `os.path.dirname(sys.executable)`, `os.path.join(os.path.dirname(sys.executable), "bin")`, `<tns_dir>/bin`, `<repo_root>/native/bin` (from `tns.__file__` -> `..`, `..`, `native`, `bin`), `os.path.join(get_default_config_dir(), "bin")`.
       - Fall back to `shutil.which(binary_name)` (without `.exe` duplicate suffix).
    4. Add convenience wrappers:
       - `find_ffmpeg_binary() -> str | None` (`find_executable("ffmpeg", "TNS_FFMPEG_PATH")`)
       - `find_ffprobe_binary() -> str | None` (`find_executable("ffprobe", "TNS_FFPROBE_PATH")`)
       - `find_mp4box_binary() -> str | None` (`find_executable("MP4Box", "TNS_MP4BOX_PATH")` plus `os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "GPAC", "MP4Box.exe")` on Windows / `"/usr/bin/MP4Box"` on POSIX fallback if `os.path.isfile` matches).
    5. Add `sanitize_filename(name: str, replacement: str = "-") -> str`:
       - When `is_windows()`, replace characters in `<>:"/\\|?*` with `replacement` and strip trailing dots/spaces so NTFS never rejects generated filenames. On POSIX, return `name` unchanged.

    AVOID: Using `pathlib.Path` because `viseron/pyproject.toml` standardizes on `os.path`.
    AVOID: Importing `tns.const` at top level in `platform.py` because `tns/const.py` imports `tns/helpers/platform.py` (circular import).
    USE: Local imports (`import tns` inside `find_executable`) and `os.path` functions.
  </action>
  <verify>
    c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); from tns.helpers.platform import find_executable, find_ffmpeg_binary, find_ffprobe_binary, find_mp4box_binary, get_default_data_dir, get_default_tier_path, sanitize_filename; assert sanitize_filename('12:34:56.mp4') == '12-34-56.mp4'; print(get_default_data_dir(), get_default_tier_path(), find_ffmpeg_binary())"
  </verify>
  <done>
    All 7 new helpers import cleanly without circular dependencies, `sanitize_filename('12:34:56.mp4')` returns `'12-34-56.mp4'` on Windows, and `get_default_tier_path()` resolves to native data dir outside containers.
  </done>
</task>

<task type="auto">
  <name>Fix camera temp paths, NTFS filenames, and Windows/Ubuntu fragmenter subprocesses</name>
  <files>
    viseron/tns/domains/camera/__init__.py
    viseron/tns/domains/camera/const.py
    viseron/tns/domains/camera/recorder.py
    viseron/tns/domains/camera/fragmenter.py
    viseron/tns/domains/camera/fragmenter_process.py
  </files>
  <action>
    Update the camera domain and fragmenter modules for native Windows & Ubuntu parity:

    Steps:
    1. In `viseron/tns/domains/camera/__init__.py` (lines 203 & 221):
       - Replace `self.temp_segments_folder: str = TEMP_DIR + self.segments_folder` with `os.path.join(TEMP_DIR, "segments", self.identifier)`.
       - Replace `self.temp_timelapse_folder: str | None = TEMP_DIR + self.timelapse_folder if self.timelapse_folder else None` with `os.path.join(TEMP_DIR, "timelapse", self.identifier) if self.timelapse_folder else None`.
    2. In `viseron/tns/domains/camera/const.py`:
       - Import `find_mp4box_binary, is_windows` from `tns.helpers.platform`.
       - Add `ENV_MP4BOX_PATH = "TNS_MP4BOX_PATH"` and set `MP4BOX_PATH = find_mp4box_binary() or "/usr/bin/MP4Box"` (preserving the `MP4BOX_PATH` symbol for existing callers/tests).
       - Set `DEFAULT_FILENAME_PATTERN = "%H-%M-%S" if is_windows() else "%H:%M:%S"` (avoids illegal `:` on Windows NTFS while preserving POSIX default).
    3. In `viseron/tns/domains/camera/recorder.py` (`video_name`, lines 409-414):
       - Apply `sanitize_filename(filename_pattern)` from `tns.helpers.platform` before appending `.{self._camera.extension}` so even user-overridden patterns with `:` remain valid on Windows.
    4. In `viseron/tns/domains/camera/fragmenter.py` (`concatenate_fragments`, line 246):
       - Resolve `ffmpeg_bin = find_ffmpeg_binary() or "ffmpeg"` instead of hardcoded `"ffmpeg"`.
    5. In `viseron/tns/domains/camera/fragmenter_process.py`:
       - Remove unused `from path import Path` if replaced, OR keep `os.scandir` / `os.walk` / `Path` clean; in `_get_open_files(path, process)`: normalize `norm_dir = os.path.normcase(os.path.normpath(path))` with `prefix = norm_dir if norm_dir.endswith(os.sep) else norm_dir + os.sep`, normalize `norm_file = os.path.normcase(os.path.normpath(file.path))`, match `norm_file.startswith(prefix)`, and append `os.path.basename(file.path)` (NOT `split("/")[-1]`).
       - In `_get_mp4_files_to_fragment()`: match `process.name().lower()` against `("ffmpeg", "gstreamer")` so `ffmpeg.exe` on Windows is detected.
       - In `_get_orig_ctime(file, program_date_time)`: if `program_date_time` is provided return it; otherwise parse `stem = file.split(".", maxsplit=1)[0]` supporting BOTH epoch integers (`len(stem) != 14`) and 14-digit `%Y%m%d%H%M%S` timestamps (`datetime.datetime.strptime(stem, "%Y%m%d%H%M%S").replace(tzinfo=datetime.timezone.utc)`).
       - In `_mp4box_command()`: use `find_mp4box_binary() or MP4BOX_PATH`.
       - Add module helper `_read_segment_payload(init_path: str, segment_path: str) -> bytes` reading both files with `with open(..., "rb")`, and update `_extract_timelapse_frame()` to replace `["bash", "-c", f"cat ... | ffmpeg ..."]` with `sp.run([find_ffmpeg_binary() or "ffmpeg", "-skip_frame", "nokey", "-i", "pipe:0", "-frames:v", "1", "-update", "true", "-f", "mjpeg", tmp_frame_path, "-y"], input=_read_segment_payload(init_path, segment_path), capture_output=True, timeout=TIMELAPSE_FFMPEG_TIMEOUT, check=False)`. Note: decode `result.stderr.decode(errors="replace")` if `text=False` (required when passing `bytes` as `input=`).

    AVOID: Passing `text=True` alongside `input=bytes` to `subprocess.run` because Python raises `TypeError`.
    AVOID: Using `ffmpeg -i concat:a|b` on Windows because drive colons (`C:\...`) are misparsed as URL protocols.
    USE: `input=bytes` with `sp.run(..., text=False)` and `find_ffmpeg_binary()`.
  </action>
  <verify>
    c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); from tns.domains.camera import const, fragmenter, fragmenter_process, recorder; import datetime; dt = fragmenter_process._get_orig_ctime('20261203101530.m4s', None); assert dt == datetime.datetime(2026, 12, 3, 10, 15, 30, tzinfo=datetime.timezone.utc); print('OK', const.DEFAULT_FILENAME_PATTERN)"
  </verify>
  <done>
    Camera temp folder construction uses `os.path.join(TEMP_DIR, ...)`, `DEFAULT_FILENAME_PATTERN` is `"%H-%M-%S"` on Windows, `fragmenter_process.py` has zero `"bash"`/`"cat"` calls, parses both epoch and `%Y%m%d%H%M%S` segment stems, and normalizes Windows paths in `_get_open_files()`.
  </done>
</task>

<task type="auto">
  <name>Update fragmenter tests and add native Windows/POSIX camera & fragmenter parity tests</name>
  <files>
    viseron/tests/domains/camera/test_fragmenter.py
    viseron/tests/domains/camera/test_fragmenter_native.py
  </files>
  <action>
    Update existing fragmenter tests for Windows compatibility and add comprehensive unit tests for the new cross-platform camera & platform helpers:

    Steps:
    1. In `viseron/tests/domains/camera/test_fragmenter.py`:
       - Line 546 (`test_worker_child_state`): import `CHILD_PROCESS_START_METHOD` from `tns.helpers.child_process_context` and assert `worker._mp_context.get_start_method() == CHILD_PROCESS_START_METHOD` instead of hardcoding `"forkserver"`.
       - Lines 762-781 (`test_timelapse_frame_metadata_uses_segment_orig_ctime`): patch `tns.domains.camera.fragmenter_process._read_segment_payload` returning `b"fake-segment-bytes"`, and use `os.path.join("/timelapse/test_camera", "1723111156.jpg")` and `os.path.join("/tmp/timelapse/test_camera", "1723111156.jpg")` so assertions pass with native path separators on both Windows and Linux.
    2. Create `viseron/tests/domains/camera/test_fragmenter_native.py` testing:
       - `platform.py`: `get_default_data_dir()` (`TNS_DATA_DIR`, Windows `%LOCALAPPDATA%\TNS\data`, Linux XDG fallback), `get_default_tier_path()` (container `"/"` vs native data dir), `find_executable()` / `find_ffmpeg_binary()` / `find_ffprobe_binary()` / `find_mp4box_binary()` env override + directory precedence + missing env path returning `None`, and `sanitize_filename()` replacing `<>:"/\|?*` on Windows.
       - `_get_open_files()`: Windows backslash + case-insensitive path matching (`C:\Temp\seg\1.m4s` vs `c:\temp\seg`) and `_get_mp4_files_to_fragment()` recognizing `ffmpeg.exe`.
       - `_get_orig_ctime()`: both epoch (`1723111156.m4s`), 14-digit (`20261203101530.m4s`), and `program_date_time` precedence.
       - `_extract_timelapse_frame()`: reads real temp `init.mp4` + `segment.m4s` files from `tmp_path` and passes concatenated bytes via `input=` to `sp.run` without invoking `"bash"` or `"cat"`.
       - `Recorder.video_name()`: produces Windows-safe filename without `:` when `DEFAULT_FILENAME_PATTERN` or custom colon pattern is used on Windows.
       - `Fragmenter.concatenate_fragments()`: passes `find_ffmpeg_binary()` result to `sp.run`.

    AVOID: Breaking existing tests in `test_fragmenter.py` when run on Linux (`posix`) or Windows (`win32`).
    USE: `monkeypatch` + `tmp_path` + `unittest.mock.patch` for deterministic tests with zero external binary assumptions.
  </action>
  <verify>
    c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe viseron/tests/domains/camera/test_fragmenter.py viseron/tests/domains/camera/test_fragmenter_native.py viseron/tests/domains/camera/test_recorder.py -v && c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe check --config viseron/pyproject.toml viseron/tns/helpers/platform.py viseron/tns/domains/camera viseron/tests/domains/camera/test_fragmenter.py viseron/tests/domains/camera/test_fragmenter_native.py && c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe format --check --config viseron/pyproject.toml viseron/tns/helpers/platform.py viseron/tns/domains/camera/const.py viseron/tns/domains/camera/recorder.py viseron/tns/domains/camera/fragmenter.py viseron/tns/domains/camera/fragmenter_process.py viseron/tests/domains/camera/test_fragmenter.py viseron/tests/domains/camera/test_fragmenter_native.py
  </verify>
  <done>
    All tests in `test_fragmenter.py`, `test_fragmenter_native.py`, and `test_recorder.py` pass on Windows with 0 failures, and `ruff check` + `ruff format --check` exit 0.
  </done>
</task>

## Must-Haves
After all tasks complete, verify:
- [ ] `tns/helpers/platform.py` provides `get_default_data_dir`, `get_default_tier_path`, `find_executable`, `find_ffmpeg_binary`, `find_ffprobe_binary`, `find_mp4box_binary`, and `sanitize_filename`
- [ ] `domains/camera/__init__.py` constructs `temp_segments_folder` and `temp_timelapse_folder` via `os.path.join`
- [ ] `domains/camera/fragmenter_process.py` handles Windows paths, `ffmpeg.exe`, `%Y%m%d%H%M%S` segment names, `find_mp4box_binary()`, and Python stdin pipe for timelapse frame extraction without `bash`/`cat`
- [ ] `domains/camera/recorder.py` generates valid NTFS filenames without `:` on Windows

## Success Criteria
- [ ] All tasks verified passing
- [ ] Must-haves confirmed
- [ ] No regressions in `tests/domains/camera/`
