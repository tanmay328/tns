---
phase: 3
plan: 1
completed_at: 2026-12-03T13:01:00+05:30
---

# Summary: Plan 3.1 — Platform Media/Data Helpers & Camera Domain / Fragmenter / Recorder Parity

## Results
- 3/3 tasks completed atomically inside `viseron/` (`4c34a843`, `b93766bd`, `a44e5ea8`)
- All task verifications, Ruff checks/formatting, and 78 targeted pytest cases (`test_fragmenter.py`, `test_fragmenter_native.py`, `test_recorder.py`) passed on Windows (`win32`, Python 3.12.1)

## Tasks Completed
| Task | Description | Commit | Status |
|------|-------------|--------|--------|
| 1 | Add native data-dir, media-binary discovery, and NTFS filename helpers in `platform.py` | `4c34a843` | ✅ |
| 2 | Fix camera temp paths, NTFS filenames, and Windows/Ubuntu fragmenter subprocesses | `b93766bd` | ✅ |
| 3 | Update fragmenter tests, fix `_extract_program_date_time` timezone offset bug, and add native Windows/POSIX parity suite | `a44e5ea8` | ✅ |

## Deviations Applied
- **[Rule 1 - Bug]** Fixed `_extract_program_date_time()` in `viseron/tns/domains/camera/fragmenter_process.py`: previously stripped `+0000` and subtracted `get_utc_offset()`, which shifted explicit-offset HLS `#EXT-X-PROGRAM-DATE-TIME` timestamps by the host's local UTC offset on non-UTC machines (failing `test_extract_program_date_time` and `test_timelapse_frame_metadata_uses_segment_orig_ctime[encoder_program_date_time]` on IST UTC+05:30). Updated to normalize `Z` / `+HHMM` ISO offsets, convert offset-aware timestamps via `.astimezone(datetime.timezone.utc)`, and only apply `- get_utc_offset()` to genuinely naive timestamps.
- **[Rule 3 - Blocking]** Added `_pickle_work_for_child()` wrapper inside `viseron/tests/domains/camera/test_fragmenter.py` for `sys.platform == "win32"` so `test_fragmenter_work_is_picklable` and `test_worker_child_state` exercise real `ForkingPickler` round-tripping with `_winapi.DuplicateHandle` without editing out-of-scope `tests/common.py`.
- **[Rule 3 - Blocking]** Extracted `_STRFTIME_SEGMENT_STEM_LENGTH = 14` in `fragmenter_process.py` and updated `PROGRAMFILES` env lookup in `platform.py` to satisfy Ruff `PLR2004` and `SIM112`.

## Deferred (Out-of-Scope Discoveries)
- `viseron/tests/common.py:57` (`pickle_for_child_process`): passes `set_spawning_popen(object())`, which raises `AttributeError: 'object' object has no attribute 'duplicate_for_child'` on Windows when pickling multiprocessing `Event`/`SemLock` objects (affects other suites using `pickle_for_child_process` such as `tests/components/darknet/test_native_process.py` and `tests/components/hailo/test_hailo_process.py`).
- `viseron/tests/domains/camera/test_camera.py:217-247` (`TestWriteSnapshot`): 4 pre-existing assertions hardcode POSIX `"/"` separators (`f"{SNAPSHOTS_FOLDER}/snapshot.jpg"`) whereas `AbstractCamera.write_snapshot()` returns native `os.path.join(...)` backslashes on Windows.

## Files Changed
- `viseron/tns/helpers/platform.py` — Added `get_default_data_dir`, `get_default_tier_path`, `find_executable`, `find_ffmpeg_binary`, `find_ffprobe_binary`, `find_mp4box_binary`, and `sanitize_filename`.
- `viseron/tns/domains/camera/__init__.py` — Updated `temp_segments_folder` and `temp_timelapse_folder` to use `os.path.join(TEMP_DIR, ...)`.
- `viseron/tns/domains/camera/const.py` — Added `ENV_MP4BOX_PATH`, resolved `MP4BOX_PATH` via `find_mp4box_binary()`, and set `DEFAULT_FILENAME_PATTERN = "%H-%M-%S" if is_windows() else "%H:%M:%S"`.
- `viseron/tns/domains/camera/recorder.py` — Sanitized `video_name()` output via `sanitize_filename()`.
- `viseron/tns/domains/camera/fragmenter.py` — Resolved `ffmpeg` via `find_ffmpeg_binary()` in `concatenate_fragments()`.
- `viseron/tns/domains/camera/fragmenter_process.py` — Normalized Windows paths in `_get_open_files()`, case-folded process names (`ffmpeg.exe`), added 14-digit `%Y%m%d%H%M%S` stem support in `_get_orig_ctime()`, fixed timezone-aware parsing in `_extract_program_date_time()`, used `find_mp4box_binary()`, and replaced `bash -c "cat ... | ffmpeg ..."` with `_read_segment_payload()` + `sp.run(..., input=payload)` using `find_ffmpeg_binary()`.
- `viseron/tests/domains/camera/test_fragmenter.py` — Used `CHILD_PROCESS_START_METHOD`, patched `_read_segment_payload`, normalized expected timelapse frame paths with `os.path.join`, and added `_pickle_work_for_child()` for Windows `SemLock` pickling.
- `viseron/tests/domains/camera/test_fragmenter_native.py` — Added 16 native Windows/POSIX unit tests covering `platform.py`, camera temp folders, `_get_open_files`, `_get_mp4_files_to_fragment`, `_get_orig_ctime`, `_extract_program_date_time`, `_extract_timelapse_frame`, `Recorder.video_name`, and `Fragmenter.concatenate_fragments`.

## Verification
- Task 1 `<verify>` (`python -c` importing all 7 helpers & asserting `sanitize_filename('12:34:56.mp4') == '12-34-56.mp4'`): ✅ Passed (`C:\Users\ACER\AppData\Local\TNS\data C:\Users\ACER\AppData\Local\TNS\data C:\Users\ACER\AppData\Local\Microsoft\WinGet\Links\ffmpeg.EXE`)
- Task 2 `<verify>` (`python -c` verifying `_get_orig_ctime('20261203101530.m4s', None)` & `DEFAULT_FILENAME_PATTERN`): ✅ Passed (`OK %H-%M-%S`)
- `ruff check tns/helpers/platform.py tns/domains/camera tests/domains/camera/test_fragmenter.py tests/domains/camera/test_fragmenter_native.py` (in `viseron/`): ✅ Passed
- `ruff format --check` on all 8 touched files (in `viseron/`): ✅ Passed (`8 files already formatted`)
- `pytest viseron/tests/domains/camera/test_fragmenter.py viseron/tests/domains/camera/test_fragmenter_native.py viseron/tests/domains/camera/test_recorder.py -v`: ✅ `78 passed in 41.83s`
- `pytest viseron/tests/domains/camera/ -v`: `151 passed, 4 failed` (4 pre-existing `TestWriteSnapshot` POSIX-slash assertions in out-of-scope `test_camera.py`)
