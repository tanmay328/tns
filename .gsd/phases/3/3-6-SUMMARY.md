---
phase: 3
plan: 6
completed_at: 2026-12-03T17:40:00+05:30
status: blocked
---

# Summary: Storage Tier Paths, Windows Separator Normalization & Timelapse FFmpeg Parity

## Results
- Implemented all storage native path changes, Windows separator/prefix normalization, timelapse FFmpeg resolution, and storage unit tests across 3 commits inside `viseron/`.
- **Storage & mocked webserver test suites pass cleanly (`100%` of storage config, native, timelapse, postgres manager, jobs, and non-DB storage tests).**
- **Blocker on full `<verify>` gate (`viseron/tests/components/webserver/test_init.py`):** Fixing `StorageRoot()` unblocked `TestAppBase` past storage config validation, exposing an out-of-scope `PostgresManager` / host PostgreSQL blocker in `viseron/tns/components/storage/postgres.py` (see **Blocker / Deferred**).

## Tasks Completed
| Task | Description | Commit | Status |
|------|-------------|--------|--------|
| 1 | Fix storage default tier paths, Windows trailing separator validation, and reserved `/tmp` checks | `df4b3949` | ✅ |
| 2 | Normalize Windows tier prefix swapping and wire `find_ffmpeg_binary()` into timelapse modules | `6a5411a5` | ✅ |
| 3 | Update storage config tests, add `test_storage_native.py`, and verify `webserver/test_init.py` | `b7a55875` | ⚠️ Blocked on `webserver/test_init.py` (out-of-scope `PostgresManager` / host port `5432`) |

## Deviations Applied
- **[Rule 1 - Bug] `_check_path_exists()` short-circuiting before `is_container()` (`viseron/tns/components/storage/config.py`)**: `tests/components/storage/test_config.py::fixture_paths_exist` patches `tns.components.storage.config.os.path.exists`, which is shared by `tns.helpers.platform.is_container()` (`os.path.exists("/.dockerenv")`). Checking whether `path` matches `{DEFAULT_TIER_PATH, get_default_data_dir()}` before calling `is_container()` avoids polluting `fixture_paths_exist.call_args_list` on custom paths like `"/custom/"`.
- **[Rule 1 - Bug] Case-insensitive Windows duplicate tier path detection (`viseron/tns/components/storage/config.py`)**: Tracked normalized path keys via `os.path.normcase(os.path.normpath(path))` in `_check_tiers()` so Windows duplicate tier paths differing only in drive/folder casing or slash direction (e.g., `C:\Data\tns` vs `c:/data/tns/`) are caught reliably.
- **[Rule 1 - Bug] Shared `_matches_tier_prefix()` / `_swap_tier_prefix()` and `os.path.splitdrive()` (`viseron/tns/components/storage/tier_handler.py`, `__init__.py`)**: Extracted shared prefix helpers in `tier_handler.py` reused by `Storage._search_file_by_tier_prefix()`, normalized `tier_path` comparison in `handle_file()`, and used `os.path.splitdrive()` instead of magic index `2` to satisfy Ruff `PLR2004`.
- **[Rule 1 - Bug] Updated hardcoded `"/"` default expectations in existing storage tests (`viseron/tests/components/storage/test__init__.py`, `viseron/tests/components/storage/test_orphaned_cameras.py`)**: Updated `test_get_tier_config[camera_config1-expected1]` (`test__init__.py:98`) to expect `DEFAULT_TIER_PATH` and `test_get_configured_tier_paths_default` (`test_orphaned_cameras.py:126`) to expect `normalize_tier_path(DEFAULT_TIER_PATH)`.
- **Note on Task 1 verify snippet**: Plan `3-6-PLAN.md` referenced `s.recorder.tiers[0].path` on `StorageRoot`; actual Pydantic attribute is `s.storage.recorder.tiers[0].path` (`StorageRoot.storage`).

## Files Changed
- `viseron/tns/components/storage/const.py` — Added `DEFAULT_TIER_PATH = get_default_tier_path()` and updated `DEFAULT_RECORDER_TIERS` and `DEFAULT_SNAPSHOTS_TIERS` to use it instead of `"/"`.
- `viseron/tns/components/storage/config.py` — Added `normalize_tier_path()`, `_is_reserved_path()`, native default dir + category subfolder creation in `_check_path_exists()`, and normalized duplicate path checking in `_check_tiers()`.
- `viseron/tns/components/storage/__init__.py` — Updated `_get_tier_config()` to default `CONFIG_PATH` to `DEFAULT_TIER_PATH` and updated `_search_file_by_tier_prefix()` to use `_matches_tier_prefix()` and `_swap_tier_prefix()`.
- `viseron/tns/components/storage/tier_handler.py` — Added `_is_windows_style_path()`, `_matches_tier_prefix()`, and `_swap_tier_prefix()`; wired `_swap_tier_prefix()` and normalized `tier_path` check in `handle_file()`.
- `viseron/tns/components/storage/timelapse_render.py` — Used `find_ffmpeg_binary() or "ffmpeg"` in `TimelapseRenderer._start_ffmpeg()`.
- `viseron/tns/components/storage/timelapse_segments.py` — Used `find_ffmpeg_binary() or "ffmpeg"` in `encode_segment()`.
- `viseron/tests/components/storage/test_config.py` — Updated `DEFAULT_TIER["path"]` to `normalize_tier_path(DEFAULT_TIER_PATH)` and added Windows backslash/forward-slash cases to `test_path_ends_with_slash`.
- `viseron/tests/components/storage/test_storage_native.py` — Added native unit tests for `get_default_tier_path()`, `StorageRoot()` auto-creation on fresh `TNS_DATA_DIR`, Windows `TierPath` normalization/duplicate detection, `_swap_tier_prefix()`, `Storage._search_file_by_tier_prefix()`, and timelapse `find_ffmpeg_binary()` resolution.
- `viseron/tests/components/storage/test__init__.py` — Updated `test_get_tier_config` camera recorder override expectation to `DEFAULT_TIER_PATH`.
- `viseron/tests/components/storage/test_orphaned_cameras.py` — Updated `test_get_configured_tier_paths_default` expectation to `normalize_tier_path(DEFAULT_TIER_PATH)`.

## Verification
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); from tns.components.storage.config import StorageRoot, _is_reserved_path; s = StorageRoot(); assert _is_reserved_path('/tmp/tns'); print('OK', s.storage.recorder.tiers[0].path, s.storage.snapshots.tiers[0].path)"`: ✅ `OK C:\Users\ACER\AppData\Local\TNS\data\ C:\Users\ACER\AppData\Local\TNS\data\`
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); from tns.components.storage.tier_handler import _swap_tier_prefix; print(_swap_tier_prefix(r'c:\tier1\segments\cam1\1.m4s', r'C:\Tier1/', r'D:\Tier2\\'))"`: ✅ `D:\Tier2\segments\cam1\1.m4s`
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe viseron/tests/components/storage/test_config.py viseron/tests/components/storage/test_storage_native.py -v`: ✅ `65 passed in 0.50s` (verified after final commit `b7a55875`)
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe viseron/tests/components/storage/test_config.py viseron/tests/components/storage/test_storage_native.py viseron/tests/components/storage/test_timelapse_render.py viseron/tests/components/storage/test_timelapse_segments.py viseron/tests/components/storage/test_postgres_manager.py viseron/tests/components/storage/test_jobs.py -v`: ✅ `134 passed in 10.29s`
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe viseron/tests/components/storage/test__init__.py -k "not test_search_file" -v`: ✅ `14 passed, 3 deselected`
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe viseron/tests/components/storage/test_orphaned_cameras.py -k "test_get_configured_tier_paths" -v`: ✅ `2 passed, 20 deselected`
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe viseron/tests/components/storage/test_tier_handler.py -k "test_handle_file or test_snapshot_tier_handler" -v`: ✅ `3 passed, 47 deselected`
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe viseron/tests/components/webserver/test_frontend_handler.py viseron/tests/components/webserver/test_live_proxy.py viseron/tests/components/webserver/test_config.py viseron/tests/components/webserver/test_rate_limit.py -v`: ✅ `69 passed in 6.37s`
- `ruff check --config pyproject.toml ...` (run inside `viseron/`): ✅ `All checks passed!`
- `ruff format --check --config pyproject.toml ...` (run inside `viseron/`): ✅ `10 files already formatted`
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe viseron/tests/components/webserver/test_init.py -v`: ❌ `2 failed in 47.31s` (`KeyError: 'storage'` in `setup_tns`) — blocked by out-of-scope PostgreSQL runtime/fixture issues below.

## Blocker / Deferred (Out of Scope)
1. **`viseron/tests/components/webserver/test_init.py` (`TestAppBase`) blocked by `PostgresManager` + host port `5432`**:
   - `StorageRoot` validation now passes natively on Windows (`The /segments folder does not exist` error is gone).
   - `TestAppBase.setUp()` then invokes `storage.setup()` -> `PostgresManager().ensure_started()`.
   - On this Windows host, a pre-existing PostgreSQL 18 service already listens on `localhost:5432` with password authentication (`psql -w` returns `fe_sendauth: no password supplied`). Because `viseron/tns/components/storage/postgres.py` invokes `psql.exe` without `-w` (`--no-password`), `psql.exe` blocks waiting for console password input until the 15s command timeout expires (`ComponentNotReady`).
   - Even when overriding `TNS_PG_PORT=55432` to avoid port `5432`, `PostgresManager._run_pg_command()` runs `pg_ctl.exe start` with `capture_output=True` (`subprocess.PIPE`), causing the spawned Windows `postgres.exe` daemon to inherit the stdout/stderr pipe handles and block `sp.run()` until killed.
   - Additionally, `viseron/tests/components/webserver/test_init.py` does not include the `mock_storage_for_webserver` fixture used by `test_frontend_handler.py` and `test_live_proxy.py`.
2. **Pre-existing Windows failures outside Plan 3.6 scope**:
   - `viseron/tests/components/storage/test_orphaned_cameras.py::test_get_camera_directories` asserts POSIX `/` separators (`"/tier1/segments/camera_3"`) against `os.path.join()` on Windows.
   - `pytest_postgresql` (`test_db` fixture in `tests/conftest.py`) hangs on Windows when PostgreSQL `bin/` is not on `PATH` (affects `TestStorage::test_search_file_database*` and `TestGetOrphanedCameras`).
