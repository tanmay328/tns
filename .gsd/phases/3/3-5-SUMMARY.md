---
phase: 3
plan: 5
completed_at: 2026-12-03T17:22:00+05:30
duration_minutes: 9
---

# Summary: FFmpeg & GStreamer Hardware Acceleration, Executable Discovery & `gi` Guards

## Results
- 3 tasks completed across `viseron/` (`ffmpeg`, `gstreamer`, and native unit test suites)
- All verifications passed (`81 passed` in plan test suites, `10 passed` in supplementary pipe/stream suites, Ruff check and format check clean)

## Tasks Completed
| Task | Description | Commit | Status |
|------|-------------|--------|--------|
| 1 | Fix FFmpeg executable discovery, Windows strftime segments, and hwaccel profiles | `69e35605` | ✅ |
| 2 | Guard PyGObject (gi) imports and remove container symlinks in GStreamer | `2565d562` | ✅ |
| 3 | Add unit tests for FFmpeg and GStreamer native Windows/Ubuntu parity | `e4a040ce` | ✅ |

## Deviations Applied
None — executed as planned.

(Note: Inside `viseron/tns/components/gstreamer/stream.py`, `is_windows()` also guards `ENV_RASPBERRYPI*` / `ENV_JETSON_NANO` pipeline branching so Windows stays on `BasePipeline` and avoids an unused import; inside `viseron/tns/components/ffmpeg/camera.py`, an unrecognized non-empty `TNS_HWACCEL_BACKEND` value logs a warning and falls back to `DEFAULT_HWACCEL_ARGS`.)

## Files Changed
- `viseron/tns/components/ffmpeg/const.py` — Added `ENV_FFPROBE_PATH`, `ENV_HWACCEL_BACKEND`, `HWACCEL_D3D11VA`, `HWACCEL_DXVA2`, `HWACCEL_CUDA`, `HWACCEL_QSV`, and `HWACCEL_PROFILES`.
- `viseron/tns/components/ffmpeg/camera.py` — Updated `get_default_hwaccel_args()` to honor `TNS_HWACCEL_BACKEND`, guard VA-API on Windows or missing `/dev/dri/renderD128`, preserve CUDA CUVID default behavior, and fall back to CPU (`[]`).
- `viseron/tns/components/ffmpeg/stream.py` — Added `resolve_ffmpeg_executable()` and `executable_for_command()` using `find_ffmpeg_binary()`, guarded `/home/abc/bin` symlink creation behind `is_container()` + `/home/abc/bin` check, switched `segment_args()` to `%Y%m%d%H%M%S.m4s` on Windows, enabled `TNS_HWACCEL_BACKEND=cuda` in `get_decoder_codec()`, and updated `FFprobe.run_ffprobe()` to use `find_ffprobe_binary()`.
- `viseron/tns/components/ffmpeg/pipe.py` — Guarded `_start_decoder_with_rawvideo_fd()` on Windows with an explicit `RuntimeError`.
- `viseron/tns/components/gstreamer/const.py` — Guarded `gi` / `Gst` imports with `try/except (ImportError, ValueError)`, added `GI_AVAILABLE`, and provided integer fallback entries in `CONFIG_LOGLEVEL_TO_GSTREAMER` plus empty `GSTREAMER_LOGLEVEL_TO_PYTHON` when `Gst` is unavailable.
- `viseron/tns/components/gstreamer/gst_process.py` — Guarded `gi` / `GLib` / `Gst` / `GstApp` imports with `GI_IMPORT_ERROR`, lazily populated `GSTREAMER_LOGLEVEL_TO_PYTHON` in `GstRunner.run()`, and added a `RuntimeError` guard in `run_gstreamer()` when `Gst is None`.
- `viseron/tns/components/gstreamer/stream.py` — Raised `DomainNotReady` in `Stream.__init__()` when `GI_AVAILABLE` is `False`, guarded `/home/abc/bin` symlink creation behind `is_container()` + directory check, and guarded Jetson/RPi pipeline selection against Windows.
- `viseron/tns/components/gstreamer/pipeline.py` — Guarded `VAAPI_DECODER_ELEMENT_MAP` in `BasePipeline.decoder_element()` with `not is_windows()` so Windows falls back cleanly to `avdec_*`.
- `viseron/tests/components/ffmpeg/test_stream_native.py` — Added unit tests for native `ffmpeg`/`ffprobe` binary discovery, container symlink fallback, platform `strftime` patterns, hardware acceleration profiles, CUDA backend codec selection, and Windows rawvideo FD guard.
- `viseron/tests/components/gstreamer/test_gstreamer_native.py` — Added unit tests for `gi`-free schema import/validation, `DomainNotReady` on missing `gi`, symlink skip outside containers, `run_gstreamer()` error when `Gst` is unavailable, and Windows VA-API decoder guard.

## Verification
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); from tns.components.ffmpeg import const, camera, stream, pipe; print(const.HWACCEL_D3D11VA, camera.get_default_hwaccel_args())"`: ✅ Passed (`['-hwaccel', 'd3d11va'] []`)
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); sys.modules['gi'] = None; import tns.components.gstreamer as gst; import tns.components.gstreamer.camera as gst_cam; assert gst.CONFIG_SCHEMA is not None and gst_cam.CONFIG_SCHEMA is not None; print('OK')"`: ✅ Passed (`OK`)
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe viseron/tests/components/ffmpeg/test_stream.py viseron/tests/components/ffmpeg/test_stream_native.py viseron/tests/components/ffmpeg/test_camera.py viseron/tests/components/gstreamer/test_gstreamer_native.py -v`: ✅ Passed (`81 passed, 1 warning in 7.70s`)
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe viseron/tests/components/ffmpeg/test_pipe.py viseron/tests/components/gstreamer/test_stream.py -v`: ✅ Passed (`10 passed, 1 warning in 1.67s`)
- `Set-Location viseron; c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe check tns/components/ffmpeg tns/components/gstreamer tests/components/ffmpeg/test_stream_native.py tests/components/gstreamer/test_gstreamer_native.py`: ✅ Passed (`All checks passed!`)
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe format --check --config viseron/pyproject.toml viseron/tns/components/ffmpeg/const.py viseron/tns/components/ffmpeg/camera.py viseron/tns/components/ffmpeg/stream.py viseron/tns/components/ffmpeg/pipe.py viseron/tns/components/gstreamer/const.py viseron/tns/components/gstreamer/gst_process.py viseron/tns/components/gstreamer/stream.py viseron/tns/components/gstreamer/pipeline.py viseron/tests/components/ffmpeg/test_stream_native.py viseron/tests/components/gstreamer/test_gstreamer_native.py`: ✅ Passed (`10 files already formatted`)

## Deferred
- Pre-existing Windows failure in `viseron/tests/components/gstreamer/test_gst_process.py:38` (`test_segment_location_uses_temp_folder_and_extension` asserts `location.startswith("/tmp/segments/")`, whereas `os.path.join` produces `"/tmp/segments\\..."` on Windows). Left out of scope for `3-5-PLAN.md`.
- Note on running Ruff from root: passing directory paths like `viseron/tns/components/gstreamer` with `--config viseron/pyproject.toml` from workspace root yields `No Python files found` because `[tool.ruff].include` globs (`tns/**/*.py`) and `per-file-ignores` (`tests/**`) match relative to `viseron/`. Running Ruff inside `viseron/` or passing explicit file paths resolved inside `viseron/` lints all files cleanly.
