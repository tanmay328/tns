---
phase: 3
plan: 5
wave: 2
depends_on:
  - "3-1"
files_modified:
  - viseron/tns/components/ffmpeg/const.py
  - viseron/tns/components/ffmpeg/camera.py
  - viseron/tns/components/ffmpeg/stream.py
  - viseron/tns/components/ffmpeg/pipe.py
  - viseron/tns/components/gstreamer/const.py
  - viseron/tns/components/gstreamer/gst_process.py
  - viseron/tns/components/gstreamer/stream.py
  - viseron/tns/components/gstreamer/pipeline.py
  - viseron/tests/components/ffmpeg/test_stream_native.py
  - viseron/tests/components/gstreamer/test_gstreamer_native.py
autonomous: true
gap_closure: false

must_haves:
  truths:
    - "FFmpeg and FFprobe resolve natively via find_ffmpeg_binary()/find_ffprobe_binary() on Windows and Ubuntu without requiring /home/abc/bin symlinks or TNS_FFMPEG_PATH in non-container mode"
    - "FFmpeg HLS segment args use Windows-compatible %Y%m%d%H%M%S.m4s instead of %s.m4s on Windows so MSVCRT strftime never exits with Invalid argument"
    - "FFmpeg hardware acceleration supports Windows (d3d11va, dxva2, cuda, qsv) and Ubuntu (cuda, guarded vaapi checking /dev/dri/renderD128) with graceful CPU fallback"
    - "GStreamer imports cleanly and exposes CONFIG_SCHEMA when PyGObject (gi) is absent, avoids /home/abc/bin symlinks outside containers, and guards VA-API on Windows"
  artifacts:
    - "viseron/tns/components/ffmpeg/stream.py resolves ffmpeg/ffprobe via platform helpers and avoids %s.m4s on Windows"
    - "viseron/tns/components/ffmpeg/camera.py implements cross-platform get_default_hwaccel_args()"
    - "viseron/tns/components/gstreamer/const.py and gst_process.py guard gi imports cleanly"
    - "viseron/tests/components/ffmpeg/test_stream_native.py and viseron/tests/components/gstreamer/test_gstreamer_native.py exist and pass"
  key_links:
    - "ffmpeg/stream.py calls find_ffmpeg_binary() and find_ffprobe_binary() from tns.helpers.platform"
    - "gstreamer/stream.py raises DomainNotReady when PyGObject (gi) is missing instead of failing import tns.components.gstreamer"
---

# Plan 3.5: FFmpeg & GStreamer Hardware Acceleration, Executable Discovery & `gi` Guards

## Objective
Adapt `ffmpeg` and `gstreamer` camera components for native Windows 10/11 and Ubuntu Linux execution by replacing `/home/abc/bin` symlinks with `find_ffmpeg_binary()`/`find_ffprobe_binary()`, fixing the Windows MSVCRT `-strftime 1 %s.m4s` crash, adding cross-platform hardware acceleration profiles with graceful CPU fallback, and guarding PyGObject (`gi`) imports in GStreamer.

Purpose: Eliminate all Docker-image assumptions from both camera backends while keeping FFmpeg/GStreamer schemas importable everywhere and streaming reliably on Windows and Ubuntu.
Output: Cross-platform `ffmpeg` and `gstreamer` modules plus `test_stream_native.py` and `test_gstreamer_native.py`.

## Context
Load these files for context:
- .gsd/SPEC.md
- .gsd/phases/3/RESEARCH.md
- viseron/tns/helpers/platform.py
- viseron/tns/components/ffmpeg/const.py
- viseron/tns/components/ffmpeg/camera.py
- viseron/tns/components/ffmpeg/stream.py
- viseron/tns/components/ffmpeg/pipe.py
- viseron/tns/components/gstreamer/const.py
- viseron/tns/components/gstreamer/gst_process.py
- viseron/tns/components/gstreamer/stream.py
- viseron/tns/components/gstreamer/pipeline.py
- viseron/tests/components/ffmpeg/test_stream.py

## Tasks

<task type="auto">
  <name>Fix FFmpeg executable discovery, Windows strftime segments, and hwaccel profiles</name>
  <files>
    viseron/tns/components/ffmpeg/const.py
    viseron/tns/components/ffmpeg/camera.py
    viseron/tns/components/ffmpeg/stream.py
    viseron/tns/components/ffmpeg/pipe.py
  </files>
  <action>
    Update FFmpeg constants, camera hwaccel profiles, stream command builder, and pipe transport for Windows & Ubuntu parity:

    Steps:
    1. In `viseron/tns/components/ffmpeg/const.py`:
       - Add `ENV_FFPROBE_PATH = "TNS_FFPROBE_PATH"` and `ENV_HWACCEL_BACKEND = "TNS_HWACCEL_BACKEND"`.
       - Keep `HWACCEL_VAAPI = ["-hwaccel", "vaapi", "-vaapi_device", "/dev/dri/renderD128"]` and add `HWACCEL_D3D11VA = ["-hwaccel", "d3d11va"]`, `HWACCEL_DXVA2 = ["-hwaccel", "dxva2"]`, `HWACCEL_CUDA = ["-hwaccel", "cuda"]`, `HWACCEL_QSV = ["-hwaccel", "qsv"]`, plus `HWACCEL_PROFILES = {"d3d11va": HWACCEL_D3D11VA, "dxva2": HWACCEL_DXVA2, "cuda": HWACCEL_CUDA, "qsv": HWACCEL_QSV, "vaapi": HWACCEL_VAAPI}`.
    2. In `viseron/tns/components/ffmpeg/camera.py`:
       - Update `get_default_hwaccel_args()` (lines 155-163):
         - Check explicit `os.getenv(ENV_HWACCEL_BACKEND, "").strip().lower()`: if `"cpu"` / `"none"`, return `DEFAULT_HWACCEL_ARGS`; if `"vaapi"` and (`is_windows()` or not `os.path.exists("/dev/dri/renderD128")`), log warning and fall back to `DEFAULT_HWACCEL_ARGS`; if in `HWACCEL_PROFILES`, return that profile list.
         - Else if `os.getenv(ENV_CUDA_SUPPORTED) == "true"`: return `DEFAULT_HWACCEL_ARGS` (CUDA decoder uses `-c:v *_cuvid` in `get_decoder_codec`, or `HWACCEL_CUDA` only if requested — keep `DEFAULT_HWACCEL_ARGS` so existing CUDA behavior with `h264_cuvid` is unchanged!).
         - Else if `not is_windows()` and `os.getenv(ENV_VAAPI_SUPPORTED) == "true"` and `os.path.exists("/dev/dri/renderD128")`: return `HWACCEL_VAAPI`.
         - Else return `DEFAULT_HWACCEL_ARGS` (`[]`, safe CPU fallback on Windows & Ubuntu).
    3. In `viseron/tns/components/ffmpeg/stream.py`:
       - Import `find_ffmpeg_binary, find_ffprobe_binary, is_container, is_windows` from `tns.helpers.platform`.
       - In `Stream.__init__`: resolve `self._ffmpeg_binary = self.resolve_ffmpeg_executable()` (calling `find_ffmpeg_binary() or "ffmpeg"`). Keep `self.create_symlink(self.alias)` and `self.create_symlink(self.segments_alias)` calls (for `test_stream.py` mock compatibility), and update `Stream.create_symlink(alias)` so it ONLY symlinks into `/home/abc/bin/{alias}` when `is_container()` and `os.path.isdir("/home/abc/bin")` (otherwise clean no-op without raising `"FFmpeg path not set"`!).
       - Update `Stream.build_segment_command()` (line 572) and `Stream.build_command()` (line 610) to use `[self.executable_for_command(self.segments_alias)]` / `[self.executable_for_command(self.alias)]` which returns `f"/home/abc/bin/{alias}"` if symlink was created in container, otherwise `self._ffmpeg_binary`!
       - Update `Stream.segment_args()` (lines 527-530): on `is_windows()`, use `os.path.join(self._camera.temp_segments_folder, "%Y%m%d%H%M%S.m4s")` instead of `"%s.m4s"` (because Windows MSVCRT `strftime` rejects `%s` with `Invalid argument`). On POSIX, keep `"%s.m4s"`.
       - In `Stream.get_decoder_codec()`: also support `os.getenv(ENV_HWACCEL_BACKEND, "").strip().lower() == "cuda"` triggering `HWACCEL_CUDA_DECODER_CODEC_MAP`.
       - Update `FFprobe.run_ffprobe()` (line 702): use `find_ffprobe_binary() or "ffprobe"` instead of hardcoded `"ffprobe"`.
    4. In `viseron/tns/components/ffmpeg/pipe.py`:
       - In `_start_decoder_with_rawvideo_fd()` (line 60): guard `if is_windows(): raise RuntimeError("jetson_orin_r39 rawvideo FD transport is not supported on Windows")` before calling `os.pipe()` / `pass_fds=(write_fd,)`.

    AVOID: Breaking `tests/components/ffmpeg/test_stream.py` (which patches `Stream.create_symlink` and calls `Stream.__new__` / `get_decoder_codec` / `stream_command` without `__init__`). Use `getattr(self, "_ffmpeg_binary", None)` safely in helper methods if `Stream.__init__` was bypassed via `__new__`!
    USE: `find_ffmpeg_binary()`, `find_ffprobe_binary()`, and `%Y%m%d%H%M%S.m4s` on Windows.
  </action>
  <verify>
    c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); from tns.components.ffmpeg import const, camera, stream, pipe; print(const.HWACCEL_D3D11VA, camera.get_default_hwaccel_args())"
  </verify>
  <done>
    FFmpeg resolves native binaries without `/home/abc/bin` symlinks, uses `%Y%m%d%H%M%S.m4s` on Windows, exposes `d3d11va`/`dxva2`/`cuda`/`qsv`/`vaapi` profiles with CPU fallback, and guards `pass_fds` in `pipe.py`.
  </done>
</task>

<task type="auto">
  <name>Guard PyGObject (gi) imports and remove container symlinks in GStreamer</name>
  <files>
    viseron/tns/components/gstreamer/const.py
    viseron/tns/components/gstreamer/gst_process.py
    viseron/tns/components/gstreamer/stream.py
    viseron/tns/components/gstreamer/pipeline.py
  </files>
  <action>
    Make `tns.components.gstreamer` cleanly importable without `gi` (PyGObject) and remove Linux-container hardcodes:

    Steps:
    1. In `viseron/tns/components/gstreamer/const.py`:
       - Wrap `import gi`, `gi.require_version("Gst", "1.0")`, and `from gi.repository import Gst` in `try ... except (ImportError, ValueError):` setting `GI_AVAILABLE = False` and `Gst = None`.
       - Define `CONFIG_LOGLEVEL_TO_GSTREAMER` with string keys `"error"`, `"warning"`, `"fixme"`, `"info"`, `"debug"`, `"trace"` mapping to `Gst.DebugLevel.*` when `Gst is not None`, or standard integer fallback values (`1..6`) when `Gst is None`, so `gstreamer/camera.py`'s `GSTREAMER_LOGLEVEL_SCHEMA = vol.Schema(vol.In(CONFIG_LOGLEVEL_TO_GSTREAMER.keys()))` ALWAYS works even without `gi` installed!
       - Define `GSTREAMER_LOGLEVEL_TO_PYTHON` only when `Gst is not None` (or `{}` when `Gst is None`, populated lazily in `gst_process.py` when `Gst` is available).
    2. In `viseron/tns/components/gstreamer/gst_process.py`:
       - Guard `import gi` / `gi.require_version` / `from gi.repository import GLib, Gst, GstApp` under `try ... except (ImportError, ValueError) as _err:` (`GI_IMPORT_ERROR = _err`, `Gst = None`, `GLib = None`, `GstApp = None`). Keep annotations working via `from __future__ import annotations` and `if TYPE_CHECKING:`.
       - At the start of `run_gstreamer()`, if `Gst is None` raise `RuntimeError(f"PyGObject / GStreamer runtime unavailable: {GI_IMPORT_ERROR}")`.
    3. In `viseron/tns/components/gstreamer/stream.py`:
       - Import `is_container, is_windows` from `tns.helpers.platform` and `DomainNotReady` from `tns.exceptions`.
       - At start of `Stream.__init__()`, check `GI_AVAILABLE` (from `.const`): if `False`, raise `DomainNotReady("GStreamer PyGObject ('gi') runtime is not installed")` so camera domain setup logs a clear diagnostic and retries cleanly instead of crashing later in a child process!
       - Update `Stream.create_symlink()` (lines 118-131): only symlink `/home/abc/bin/{alias}` when `is_container()` and `os.path.isdir("/home/abc/bin")` (otherwise clean no-op — never fail because `TNS_GSTREAMER_PATH` is unset on native hosts!).
       - Guard `ENV_JETSON_NANO` / `ENV_RASPBERRYPI*` gracefully as already done.
    4. In `viseron/tns/components/gstreamer/pipeline.py`:
       - Import `is_windows` from `tns.helpers.platform`.
       - In `BasePipeline.decoder_element()` (line 137): guard VA-API with `if not is_windows() and os.getenv(ENV_VAAPI_SUPPORTED) == "true":` so Windows never attempts Linux `vaapi*dec` elements; keep clean `avdec_{codec}` CPU fallback when no accelerator applies.

    AVOID: Leaving top-level `import gi` unguarded in `gstreamer/const.py` or `gstreamer/gst_process.py` because `import tns.components.gstreamer` crashes on Windows and headless Linux without PyGObject.
    USE: `try/except (ImportError, ValueError)` + `GI_AVAILABLE` + `DomainNotReady` on active camera stream initialization.
  </action>
  <verify>
    c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); sys.modules['gi'] = None; import tns.components.gstreamer as gst; import tns.components.gstreamer.camera as gst_cam; assert gst.CONFIG_SCHEMA is not None and gst_cam.CONFIG_SCHEMA is not None; print('OK')"
  </verify>
  <done>
    `tns.components.gstreamer` and `tns.components.gstreamer.camera` import cleanly and validate configs when `gi` is absent, `/home/abc/bin` symlinks are skipped outside containers, and VA-API is disabled on Windows.
  </done>
</task>

<task type="auto">
  <name>Add unit tests for FFmpeg and GStreamer native Windows/Ubuntu parity</name>
  <files>
    viseron/tests/components/ffmpeg/test_stream_native.py
    viseron/tests/components/gstreamer/test_gstreamer_native.py
  </files>
  <action>
    Create native unit test suites for FFmpeg and GStreamer:

    Steps:
    1. In `viseron/tests/components/ffmpeg/test_stream_native.py`:
       - Test `Stream.build_command()`, `Stream.build_segment_command()`, and `FFprobe.run_ffprobe()` resolve executables via `find_ffmpeg_binary()` / `find_ffprobe_binary()` and do NOT fail or call `os.symlink` outside container.
       - Test `Stream.segment_args()` uses `%Y%m%d%H%M%S.m4s` when `is_windows()` returns `True`, and `%s.m4s` on POSIX.
       - Test `get_default_hwaccel_args()` across `TNS_HWACCEL_BACKEND` (`d3d11va`, `dxva2`, `cuda`, `qsv`, `vaapi` on Windows vs Linux `/dev/dri/renderD128` present/absent, `cpu`), `TNS_VAAPI_SUPPORTED` guarded on Windows, and default CPU `[]` fallback.
       - Test `FFmpegPipe._start_decoder_with_rawvideo_fd()` raises `RuntimeError` cleanly when `is_windows()` is `True`.
    2. In `viseron/tests/components/gstreamer/test_gstreamer_native.py`:
       - Test reloading/importing `tns.components.gstreamer` and `tns.components.gstreamer.camera` with `sys.modules["gi"] = None` succeeds and validates sample camera config against `CONFIG_SCHEMA` and `gst_cam.CONFIG_SCHEMA`.
       - Test `gstreamer.stream.Stream(...)` raises `DomainNotReady` when `GI_AVAILABLE` is `False`, and `create_symlink()` does not call `os.symlink` outside containers.
       - Test `BasePipeline.decoder_element()` skips `vaapi*dec` and falls back to `avdec_*` on Windows even if `TNS_VAAPI_SUPPORTED=true`.

    AVOID: Spawning real FFmpeg/GStreamer camera connections or requiring physical GPU hardware.
    USE: `monkeypatch`, `unittest.mock.patch`, and `pytest` parametrized cases.
  </action>
  <verify>
    c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe viseron/tests/components/ffmpeg/test_stream.py viseron/tests/components/ffmpeg/test_stream_native.py viseron/tests/components/ffmpeg/test_camera.py viseron/tests/components/gstreamer/test_gstreamer_native.py -v && c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe check --config viseron/pyproject.toml viseron/tns/components/ffmpeg viseron/tns/components/gstreamer viseron/tests/components/ffmpeg/test_stream_native.py viseron/tests/components/gstreamer/test_gstreamer_native.py && c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe format --check --config viseron/pyproject.toml viseron/tns/components/ffmpeg/const.py viseron/tns/components/ffmpeg/camera.py viseron/tns/components/ffmpeg/stream.py viseron/tns/components/ffmpeg/pipe.py viseron/tns/components/gstreamer/const.py viseron/tns/components/gstreamer/gst_process.py viseron/tns/components/gstreamer/stream.py viseron/tns/components/gstreamer/pipeline.py viseron/tests/components/ffmpeg/test_stream_native.py viseron/tests/components/gstreamer/test_gstreamer_native.py
  </verify>
  <done>
    All tests in `test_stream.py`, `test_stream_native.py`, `test_camera.py`, and `test_gstreamer_native.py` pass on Windows, and Ruff check + format check pass cleanly.
  </done>
</task>

## Must-Haves
After all tasks complete, verify:
- [ ] `ffmpeg` and `ffprobe` resolve natively without `/home/abc/bin` symlinks
- [ ] FFmpeg segment filenames use `%Y%m%d%H%M%S.m4s` on Windows (no `%s.m4s` crash)
- [ ] `get_default_hwaccel_args()` supports Windows/Ubuntu profiles with safe CPU fallback
- [ ] `gstreamer` imports cleanly without `gi`, skips `/home/abc/bin` symlinks, and guards VA-API on Windows

## Success Criteria
- [ ] All tasks verified passing
- [ ] Must-haves confirmed
- [ ] No regressions in `tests/components/ffmpeg/`
