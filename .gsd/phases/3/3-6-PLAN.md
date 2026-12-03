---
phase: 3
plan: 6
wave: 2
depends_on:
  - "3-1"
files_modified:
  - viseron/tns/components/storage/const.py
  - viseron/tns/components/storage/config.py
  - viseron/tns/components/storage/__init__.py
  - viseron/tns/components/storage/tier_handler.py
  - viseron/tns/components/storage/timelapse_render.py
  - viseron/tns/components/storage/timelapse_segments.py
  - viseron/tests/components/storage/test_config.py
  - viseron/tests/components/storage/test_storage_native.py
autonomous: true
gap_closure: false

must_haves:
  truths:
    - "Storage component default tiers use get_default_tier_path() and auto-create native tier directories instead of failing on /segments container mount checks"
    - "TierPath and CoerceEndsWithSlash preserve Windows drive separators (os.sep) while maintaining POSIX trailing slash compatibility"
    - "Tier prefix comparisons and moves in storage/__init__.py and tier_handler.py work reliably with Windows paths and case-insensitivity"
    - "Timelapse render and segment encoding resolve ffmpeg via find_ffmpeg_binary()"
  artifacts:
    - "viseron/tns/components/storage/const.py defines DEFAULT_TIER_PATH via get_default_tier_path()"
    - "viseron/tns/components/storage/config.py handles cross-platform trailing separators and /tmp + TEMP_DIR reserved path validation on Windows"
    - "viseron/tests/components/storage/test_config.py and viseron/tests/components/storage/test_storage_native.py pass on Windows"
  key_links:
    - "storage/const.py calls get_default_tier_path() from tns.helpers.platform"
    - "storage/timelapse_render.py and timelapse_segments.py call find_ffmpeg_binary() from tns.helpers.platform"
    - "Fixing StorageRoot default startup unblocks TestAppBase in tests/components/webserver/"
---

# Plan 3.6: Storage Tier Paths, Windows Separator Normalization & Timelapse FFmpeg Parity

## Objective
Replace container-only `"/"` storage tier defaults with cross-platform native `DEFAULT_TIER_PATH` resolution and automatic directory creation, fix Windows backslash/separator mismatches in `TierPath` validation and tier prefix swapping, fix Windows `/tmp` reserved path normalization, and wire `find_ffmpeg_binary()` into timelapse encoding/rendering.

Purpose: Enable TNS's core `storage` component (and all `TestAppBase` webserver tests!) to start cleanly out-of-the-box on native Windows and Ubuntu without container volume mounts, and ensure multi-tier file moves work on Windows NTFS paths.
Output: Native-safe `storage` component modules, passing `test_config.py`, and new `test_storage_native.py`.

## Context
Load these files for context:
- .gsd/SPEC.md
- .gsd/phases/3/RESEARCH.md
- viseron/tns/helpers/platform.py
- viseron/tns/components/storage/const.py
- viseron/tns/components/storage/config.py
- viseron/tns/components/storage/__init__.py
- viseron/tns/components/storage/tier_handler.py
- viseron/tns/components/storage/timelapse_render.py
- viseron/tns/components/storage/timelapse_segments.py
- viseron/tests/components/storage/test_config.py

## Tasks

<task type="auto">
  <name>Fix storage default tier paths, Windows trailing separator validation, and reserved /tmp checks</name>
  <files>
    viseron/tns/components/storage/const.py
    viseron/tns/components/storage/config.py
  </files>
  <action>
    Adapt storage constants and Pydantic/Voluptuous tier validation for native Windows and Ubuntu hosts:

    Steps:
    1. In `viseron/tns/components/storage/const.py`:
       - Import `get_default_tier_path` from `tns.helpers.platform`.
       - Define `DEFAULT_TIER_PATH: Final = get_default_tier_path()` (`"/"` in containers or POSIX hosts with `/segments`; native `get_default_data_dir()` otherwise).
       - Update `DEFAULT_RECORDER_TIERS` and `DEFAULT_SNAPSHOTS_TIERS` (`lines 153, 164`) to use `CONFIG_PATH: DEFAULT_TIER_PATH` instead of hardcoded `"/"`.
    2. In `viseron/tns/components/storage/config.py`:
       - Import `posixpath` and `is_container, is_windows` from `tns.helpers.platform`, and `DEFAULT_TIER_PATH` from `.const`.
       - Add a shared helper `normalize_tier_path(value: str) -> str`:
         - If `value == "/"`: return `"/"`.
         - If `is_windows()` and (`"\\"` in value or (len(value) >= 2 and value[1] == ":")): normalize with `os.path.normpath(value).rstrip("\\/") + os.sep` (so `C:\TNS\data` and `C:/TNS/data` both become `C:\TNS\data\`).
         - Otherwise (POSIX-style paths like `/mnt/ssd`): return `value if value.endswith("/") else f"{value}/"`.
       - Update `_ends_with_slash()` (line 149) and `CoerceEndsWithSlash.__call__()` (line 594) to use `normalize_tier_path(value)`.
       - Add helper `_is_reserved_path(path: str) -> bool`:
         - Return `True` if `os.path.normcase(os.path.normpath(path)) in {os.path.normcase(os.path.normpath(TEMP_DIR)), os.path.normcase(os.path.normpath("/tmp"))}` OR `posixpath.normpath(path.replace("\\", "/")).rstrip("/") in {"/tmp", "/tmp/tns"}`.
         - Replace `if os.path.normpath(path) in ["/tmp", TEMP_DIR]:` in `_check_tiers()` (line 373) with `if _is_reserved_path(path):` (fixes the 9 pre-existing Windows test failures in `test_config.py`!).
       - Update `_check_path_exists(path: str, category: str)` (lines 339-358):
         - When `path == "/"`: keep checking `["/segments", "/event_clips", "/thumbnails"]` or `[f"/{category}"]` (unless `not is_container()` and `DEFAULT_TIER_PATH != "/"`? Keep explicit `path: "/"` checking `/segments` etc. so `test_check_path_exists` works as tested!).
         - When `not is_container()` and `os.path.normcase(os.path.normpath(path)) == os.path.normcase(os.path.normpath(DEFAULT_TIER_PATH))`: create the directory via `os.makedirs(path, exist_ok=True)` (plus category subfolders if recorder/snapshots) before checking `os.path.exists(folder)` so default native startup succeeds automatically on fresh Windows/Ubuntu machines!
         - Keep `_tier_error(folder, "The {path} folder does not exist...")` when any user-specified custom tier folder (like `/mnt/ssd`) does not exist!

    AVOID: Calling `os.path.normpath` on `"/mnt/ssd"` when it's a POSIX test string on Windows without checking for drive letter/backslash, because `os.path.normpath("/mnt/ssd")` flips `/` to `\`.
    USE: `normalize_tier_path()` preserving `/` on POSIX strings while normalizing Windows drive/backslash paths to `os.sep`.
  </action>
  <verify>
    c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); from tns.components.storage.config import StorageRoot, _is_reserved_path; s = StorageRoot(); assert _is_reserved_path('/tmp/tns'); print('OK', s.recorder.tiers[0].path, s.snapshots.tiers[0].path)"
  </verify>
  <done>
    `StorageRoot()` validates out-of-the-box on native Windows and Ubuntu without `/segments` existing, `C:\TNS\data` normalizes to `C:\TNS\data\`, and `_is_reserved_path("/tmp/tns")` returns `True` on Windows.
  </done>
</task>

<task type="auto">
  <name>Normalize Windows tier prefix swapping and wire find_ffmpeg_binary into timelapse modules</name>
  <files>
    viseron/tns/components/storage/__init__.py
    viseron/tns/components/storage/tier_handler.py
    viseron/tns/components/storage/timelapse_render.py
    viseron/tns/components/storage/timelapse_segments.py
  </files>
  <action>
    Fix Windows path prefix matching/swapping in storage tier handlers and timelapse FFmpeg execution:

    Steps:
    1. In `viseron/tns/components/storage/__init__.py`:
       - Import `DEFAULT_TIER_PATH` from `.const`.
       - In `_get_tier_config()` (line 809): replace `recorder_tiers = [{CONFIG_PATH: "/", **recorder_tier}]` with `recorder_tiers = [{CONFIG_PATH: DEFAULT_TIER_PATH, **recorder_tier}]`.
       - In `_search_file_by_tier_prefix()` (lines 653-672): normalize path comparisons using `norm_path = os.path.normcase(os.path.normpath(path))` and `norm_tier = os.path.normcase(os.path.normpath(tier_handler[subcategory].tier.path))`. Check prefix match (`norm_path == norm_tier` or `norm_path.startswith(norm_tier.rstrip(os.sep) + os.sep)` or `tier_handler[subcategory].tier.path in path`). When swapping `prev_tier_handler[subcategory].tier.path` -> `tier_handler[subcategory].tier.path`, compute relative path via `os.path.relpath(path, prev_tier_path)` and `os.path.join(next_tier_path, rel)` (falling back to `.replace(...)` for `"/"` or abstract paths).
    2. In `viseron/tns/components/storage/tier_handler.py`:
       - In `handle_file()` (line 1140): replace naive `new_path = path.replace(tier_path, next_tier.path, 1)` with a helper `_swap_tier_prefix(path: str, old_tier_path: str, new_tier_path: str) -> str`:
         - If `old_tier_path == "/"` and `path.startswith("/")`: return `os.path.join(new_tier_path, path.lstrip("/"))`.
         - Compare `os.path.normcase(os.path.normpath(path))` against `os.path.normcase(os.path.normpath(old_tier_path))`: if it starts with `norm_old.rstrip("\\/") + os.sep` (or `"/"` separator), compute `rel = os.path.relpath(os.path.normpath(path), os.path.normpath(old_tier_path))` and return `os.path.join(new_tier_path, rel)`.
         - Otherwise fall back to `path.replace(old_tier_path, new_tier_path, 1)`.
    3. In `viseron/tns/components/storage/timelapse_render.py` (line 194) and `viseron/tns/components/storage/timelapse_segments.py` (line 164):
       - Import `find_ffmpeg_binary` from `tns.helpers.platform` and replace `"ffmpeg"` with `find_ffmpeg_binary() or "ffmpeg"`.

    AVOID: Modifying file paths with case-sensitive `str.replace()` on Windows where drive letters (`c:\` vs `C:\`) or `/` vs `\` can differ between DB rows and `watchdog` events.
    USE: `os.path.normcase` + `os.path.normpath` + `os.path.relpath` + `os.path.join`.
  </action>
  <verify>
    c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); from tns.components.storage.tier_handler import _swap_tier_prefix; print(_swap_tier_prefix(r'c:\tier1\segments\cam1\1.m4s', r'C:\Tier1/', r'D:\Tier2\\'))"
  </verify>
  <done>
    `_swap_tier_prefix()` swaps Windows tier prefixes case-insensitively across `\` and `/`, `_get_tier_config()` uses `DEFAULT_TIER_PATH`, and timelapse encoder/renderer invoke `find_ffmpeg_binary()`.
  </done>
</task>

<task type="auto">
  <name>Update storage config tests and add native Windows storage & timelapse tests</name>
  <files>
    viseron/tests/components/storage/test_config.py
    viseron/tests/components/storage/test_storage_native.py
  </files>
  <action>
    Align existing storage config tests and add dedicated native Windows/Ubuntu storage tests:

    Steps:
    1. In `viseron/tests/components/storage/test_config.py`:
       - Import `DEFAULT_TIER_PATH` from `tns.components.storage.const` and `normalize_tier_path` from `tns.components.storage.config`.
       - Set `DEFAULT_TIER["path"] = normalize_tier_path(DEFAULT_TIER_PATH)` (instead of hardcoded `"/"`) so `test_defaults()` accurately validates the OS-appropriate default tier path in both container and native runs!
       - In `test_path_ends_with_slash`: keep all existing POSIX cases (`"/"`, `"/mnt/ssd"`, `"/mnt/ssd/"`) AND add Windows drive cases (`"C:\\tier1"`, `"C:/tier1"` when `is_windows()`).
    2. Create `viseron/tests/components/storage/test_storage_native.py` testing:
       - `DEFAULT_TIER_PATH` resolves to native data dir when not in container and auto-creates folder during `StorageRoot()` validation on a fresh `tmp_path` (`TNS_DATA_DIR`).
       - `TierPath` normalizes `C:\Data\tns` -> `C:\Data\tns\` on Windows and detects duplicates like `C:\Data\tns` vs `C:/Data/tns/` case-insensitively on Windows? (check `os.path.normcase` / exact normalized match).
       - `_swap_tier_prefix()` and `Storage._search_file_by_tier_prefix()` handle mixed `/` and `\` and drive-letter case differences on Windows (`c:\tier1\...` -> `D:\tier2\...`).
       - `timelapse_render._start_ffmpeg()` and `timelapse_segments.encode_segment()` use `find_ffmpeg_binary()` result.
    3. Also run `viseron/tests/components/webserver/test_init.py` in `<verify>` to prove fixing `StorageRoot` default tier validation unblocks `TestAppBase` on Windows!

    AVOID: Weakening reserved path assertions in `test_config.py::test_reserved_path` or `test_validate_camera_tiers`.
    USE: Real `test_config.py` tests plus `test_storage_native.py` and `webserver/test_init.py` verification.
  </action>
  <verify>
    c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe viseron/tests/components/storage/test_config.py viseron/tests/components/storage/test_storage_native.py viseron/tests/components/webserver/test_init.py -v && c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe check --config viseron/pyproject.toml viseron/tns/components/storage viseron/tests/components/storage/test_config.py viseron/tests/components/storage/test_storage_native.py && c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe format --check --config viseron/pyproject.toml viseron/tns/components/storage/const.py viseron/tns/components/storage/config.py viseron/tns/components/storage/__init__.py viseron/tns/components/storage/tier_handler.py viseron/tns/components/storage/timelapse_render.py viseron/tns/components/storage/timelapse_segments.py viseron/tests/components/storage/test_config.py viseron/tests/components/storage/test_storage_native.py
  </verify>
  <done>
    All tests in `test_config.py` (including previously failing `test_reserved_path` & `test_validate_camera_tiers`), `test_storage_native.py`, and `webserver/test_init.py` pass on Windows, and Ruff check + format check pass cleanly.
  </done>
</task>

## Must-Haves
After all tasks complete, verify:
- [ ] `storage` defaults use `DEFAULT_TIER_PATH` (`get_default_tier_path()`) and auto-create native default dirs
- [ ] `TierPath`, `_is_reserved_path`, `_search_file_by_tier_prefix`, and `handle_file` work across Windows `\`/drive letters and POSIX `/`
- [ ] `timelapse_render.py` and `timelapse_segments.py` resolve FFmpeg via `find_ffmpeg_binary()`
- [ ] `tests/components/storage/test_config.py` and `tests/components/webserver/test_init.py` pass natively on Windows

## Success Criteria
- [ ] All tasks verified passing
- [ ] Must-haves confirmed
- [ ] No regressions in `tests/components/storage/` or `tests/components/webserver/`
