# Phase 3 Research — Full Component, Hardware Acceleration & AI Pipeline Parity + `/api/v1/components`

> **Researched:** 2026-12-03
> **Mode:** `research` (Level 2)
> **Scope:** All 25 components in `viseron/tns/components/`, all 8 domains in `viseron/tns/domains/`, `domain_registry.py`, `tns/__init__.py`, `tns/const.py`, `webserver/api/v1/`, and `docs/src/pages/components-explorer/`.

---

## Executive Summary

Empirical import testing (`python` on Windows 11, Python 3.15.0) and static/runtime inspection across all 25 backend components and 8 domains revealed **two classes of native Windows/Ubuntu blockers**:

1. **Critical Runtime & Path Blockers (Core Media, Storage & Subprocesses):**
   - `ffmpeg` (`stream.py:222`) and `gstreamer` (`stream.py:129`) hardcode `os.symlink(path, f"/home/abc/bin/{alias}")` and require `TNS_FFMPEG_PATH` / `TNS_GSTREAMER_PATH`, crashing immediately outside Docker.
   - `ffmpeg` (`stream.py:524-530`) passes `-strftime 1` with `%s.m4s`, which **empirically fails on Windows FFmpeg** (`rc: 4294967274`, `Could not get segment filename with strftime: Invalid argument`) because MSVCRT `strftime` does not support `%s`.
   - `domains/camera/__init__.py:203,221` uses `TEMP_DIR + self.segments_folder` / `TEMP_DIR + self.timelapse_folder`, producing invalid Windows drive paths like `C:\...\Temp\tnsD:\...`.
   - `domains/camera/fragmenter_process.py:39-40,190,264-272` hardcodes POSIX `"/"` in `_get_open_files()` (never matches Windows `\` paths, causing file-lock collisions), `MP4BOX_PATH = "/usr/bin/MP4Box"`, and `["bash", "-c", "cat ... | ffmpeg ..."]`.
   - `domains/camera/const.py:110` sets `DEFAULT_FILENAME_PATTERN = "%H:%M:%S"`, producing illegal `:` characters in Windows filenames (`recorder.py:411-414`).
   - `storage/const.py:153,164` and `storage/config.py:341-358` default tiers to `"/"` and assert `os.path.exists("/segments")` etc. (`"Please mount it to the container."`), breaking default startup on both Windows and native Ubuntu. `storage/config.py:149-150` forces trailing `"/"` even on Windows paths, breaking prefix matching in `storage/__init__.py:655-666` and `tier_handler.py:1140`.
   - `darknet/__init__.py:273` hardcodes `"python3 -u tns/components/darknet/darknet_subprocess.py ..."`; `darknet/darknet.py:67` hardcodes `libdarknet.so` / `libdarknet_half.so`.
   - `edgetpu/__init__.py:156,178,200,338` hardcodes `"/usr/bin/python3.9"` and `"python3.9 -u tns/components/edgetpu/edgetpu_subprocess.py"`.

2. **Unguarded Optional Dependency Imports & Missing Graceful Diagnostics:**
   - **6 of 25 components** raise `ModuleNotFoundError` when importing `tns.components.<name>` if their optional package is absent: `codeprojectai`, `deepstack`, `gstreamer` (`gi`), `hailo` (`hailo_platform`), `mqtt` (`paho`), `telegram` (`telegram`). A 7th (`onvif`) imports `onvif` at top level (`onvif/__init__.py:11`).
   - `webserver/api/v1/tuning/labels.py:6` imports `from ultralytics import YOLO` at top level, which breaks `/api/v1/tune` whenever `ultralytics`/`torch` is not installed.
   - Five more components (`compreface`, `dlib`, `edgetpu`, `fastalpr`, `yolo`) defer optional imports to domain submodules (`face_recognition.py`, `edgetpu_subprocess.py`, `license_plate_recognition.py`, `object_detector.py`), which fail when the domain loads (`domains/__init__.py:217-223`) rather than exposing structured `missing_dependency` diagnostics to the UI.

---

## Question 1: Native Blockers, POSIX/Docker Paths & Unguarded Imports (All 25 Components + 8 Domains)

### A. Component Import Audit (Empirical Test on Windows Python 3.15.0)

| Component | `import tns.components.<c>` | `CONFIG_SCHEMA` | `setup` / `setup_domains` | Optional/External Deps & Exact Blocker Location |
|---|---|---|---|---|
| `background_subtractor` | OK | Yes (Voluptuous) | `setup_domains` | Core (`cv2`, `numpy`, `voluptuous`). No blocker. |
| `codeprojectai` | **FAIL** (`ModuleNotFoundError: codeprojectai`) | Voluptuous | Both | `codeprojectai/__init__.py:8` imports `CodeProjectAITrain` from `face_recognition.py:9` (`import codeprojectai.core`). |
| `compreface` | OK | Yes (Voluptuous) | Both | `compreface/face_recognition.py:11` (`from compreface import CompreFace`); `api/v1/compreface.py:7` imports `FaceRecognition`. |
| `darknet` | OK | Yes (Voluptuous) | Both | Subprocess hardcodes `"python3 -u tns/components/darknet/darknet_subprocess.py"` (`darknet/__init__.py:273`); `darknet.py:67` hardcodes `.so` (`libdarknet.so`); `const.py:22-24` defaults `/detectors/models/darknet/*`. |
| `data_stream` | OK | No (core internal) | `setup` | Core internal pub/sub (`const.py:168`). No blocker. |
| `deepstack` | **FAIL** (`ModuleNotFoundError: deepstack`) | Voluptuous | Both | `deepstack/__init__.py:8` imports `DeepstackTrain` from `face_recognition.py:10` (`import deepstack.core`). |
| `discord` | OK | Yes (Pydantic `DiscordRoot`) | `setup` | Uses `aiofiles`, `requests`. No native blocker. |
| `dlib` | OK | Yes (Voluptuous) | Both | `dlib/predict.py:3` & `train.py:7-9` import `face_recognition`, `PIL`, `sklearn` (imported by `dlib/face_recognition.py:15-16`). |
| `edgetpu` | OK | Yes (Voluptuous) | Both | `edgetpu/__init__.py:156,178,200,338` hardcodes `/usr/bin/python3.9` and `python3.9 -u ...`; `const.py:10-22` defaults `/detectors/models/edgetpu/*` and `/classifiers/models/edgetpu/*`; `edgetpu_subprocess.py:21-23` requires `tflite_runtime` + `pycoral`. |
| `fastalpr` | OK | Yes (Voluptuous) | Both | `fastalpr/license_plate_recognition.py:11` (`from fast_alpr import ALPR`); CUDA/CPU ONNX providers (`license_plate_recognition.py:40-44`). |
| `ffmpeg` | OK | Yes (Voluptuous) | `setup_domains` | `stream.py:222` (`os.symlink(path, f"/home/abc/bin/{alias}")`), `stream.py:524-530` (`-strftime 1 %s.m4s`), `stream.py:702` (`"ffprobe"`), `camera.py:155-163` (VA-API only, no Windows `d3d11va`/`dxva2`/`qsv`), `const.py:65` (`/dev/dri/renderD128`). |
| `go2rtc` | OK | Yes (Pydantic `Go2RTCRoot`) | `setup` | Already adapted in Phase 2 (`find_go2rtc_binary()` at `go2rtc/__init__.py:56-91`, `RestartablePopen` with `CREATE_NO_WINDOW`). |
| `gotify` | OK | Yes (Pydantic `GotifyRoot`) | `setup` | Uses `cv2`, `requests`. No native blocker (`gotify/__init__.py:301` uses `PUBLIC_IMAGES_PATH`). |
| `gstreamer` | **FAIL** (`ModuleNotFoundError: gi`) | Voluptuous | `setup_domains` | `gstreamer/__init__.py:12` imports `.const`, and `gstreamer/const.py:9,28-29` imports `gi` & `Gst`; `stream.py:129` hardcodes `os.symlink(path, f"/home/abc/bin/{alias}")`; `pipeline.py:137-140` VA-API only. |
| `hailo` | **FAIL** (`ModuleNotFoundError: hailo_platform`) | Voluptuous | Both | `hailo/__init__.py:48` imports `.hailo_process` (`hailo_process.py:15-16` imports `hailo_platform`); `utils.py:21` requires `hailortcli` CLI; `const.py:32` defaults `/detectors/models/darknet/coco.names`. |
| `logger` | OK | Yes (Pydantic `LoggerRoot`) | `setup` | Pure Python `logging`. No blocker. |
| `mog2` | OK | Yes (Voluptuous) | `setup_domains` | Core (`cv2`, `numpy`). No blocker. |
| `mqtt` | **FAIL** (`ModuleNotFoundError: paho`) | Voluptuous | Both | `mqtt/__init__.py:10,12` imports `paho.mqtt.client` and `paho.mqtt.enums`; `mqtt/helpers.py:7` imports `paho.mqtt.client`. |
| `nvr` | OK | Yes (Voluptuous) | `setup_domains` | Pure Python orchestration. No blocker. |
| `onvif` | OK (installed in env) | Yes (Voluptuous) | `setup` | `onvif/__init__.py:11` imports `from onvif import ONVIFClient` (unguarded if `onvif-python` is missing); `utils.py:11-12` imports `zeep.helpers` and `onvif`. |
| `storage` | OK | Yes (Pydantic `StorageRoot`) | `setup` | `const.py:153,164` & `config.py:341-358` hardcode `"/"` tier path + `/segments`, `/event_clips`, `/thumbnails`, `/snapshots` mount check; `config.py:149-150` forces `"/"` suffix on Windows paths; `timelapse_render.py:194` and `timelapse_segments.py:164` call `"ffmpeg"` via `PATH` without `TNS_FFMPEG_PATH` fallback. `postgres.py` already adapted in Phase 2; `storage_subprocess.py:352` already guards `cpulimit` with `not is_windows()`. |
| `telegram` | **FAIL** (`ModuleNotFoundError: telegram`) | Pydantic (`TelegramRoot`) | `setup` | `telegram/__init__.py:13-22` imports `telegram.*`; `telegram/__init__.py:122` writes `"rescaled_thumbnail.jpg"` to CWD instead of `TEMP_DIR`. |
| `webhook` | OK | Yes (Pydantic `WebhookRoot`) | `setup` | Uses `requests`, `jinja2`. No native blocker. |
| `webserver` | OK | Yes (Pydantic `WebserverRoot`) | `setup` | Lazy API handler `webserver/api/v1/tuning/labels.py:6` imports `from ultralytics import YOLO` at top level (breaks `/api/v1/tune` if `ultralytics` missing); `const.py:26` uses `f"{CONFIG_DIR}/public_images"` (mixes slash on Windows). |
| `yolo` | OK | Yes (Voluptuous) | `setup_domains` | `yolo/object_detector.py:8-9` imports `ultralytics`; CUDA/CPU device string passed to `ultralytics`. |

### B. Detailed Component & Domain Blockers + Adaptation Plan

#### 1. Plan 3.1 — Camera & Hardware Acceleration (`ffmpeg`, `gstreamer`, `domains/camera`)

1. **`ffmpeg` Executable & Symlink Removal (`viseron/tns/components/ffmpeg/stream.py:211-225,572,610,702`)**
   - `Stream.__init__` calls `self.create_symlink(self.alias)` and `self.create_symlink(self.segments_alias)` (`stream.py:181-182`).
   - `create_symlink()` (`stream.py:211-225`) requires `ENV_FFMPEG_PATH` (`TNS_FFMPEG_PATH`) and executes `os.symlink(path, f"/home/abc/bin/{alias}")`. This fails on Windows (no `/home/abc/bin`, `os.symlink` privilege error, missing `.exe` suffix) and native Ubuntu (no `/home/abc/bin`, `TNS_FFMPEG_PATH` unset).
   - `FFprobe.run_ffprobe()` (`stream.py:702`) hardcodes `"ffprobe"` rather than resolving `TNS_FFPROBE_PATH` / bundled binary / `shutil.which("ffprobe")`.
   - **Fix:** Add cross-platform `find_ffmpeg_binary()` / `find_ffprobe_binary()` (mirroring `go2rtc.find_go2rtc_binary()` at `go2rtc/__init__.py:56-91`, checking `TNS_FFMPEG_PATH`/`TNS_FFPROBE_PATH`, `sys.executable` dir, `native/bin`, `CONFIG_DIR/bin`, and `shutil.which`). Use resolved executable path directly in `build_command()` and `build_segment_command()`, and remove `/home/abc/bin` symlink creation (optionally keep symlink only when `is_container()` and `/home/abc/bin` exists).
   - Also propagate `find_ffmpeg_binary()` to `storage/timelapse_render.py:194`, `storage/timelapse_segments.py:164`, and `domains/camera/fragmenter_process.py:269`.

2. **FFmpeg Windows HLS Segment `-strftime 1` Bug (`viseron/tns/components/ffmpeg/stream.py:524-530`) & `fragmenter_process.py:103-112`**
   - Empirical test on Windows 11 FFmpeg (`ffmpeg.exe`): `-strftime 1 -hls_segment_filename "...\%s.m4s"` exits with `Invalid argument` (`Could not get segment filename with strftime`) because Windows MSVCRT `strftime` lacks `%s`.
   - **Fix:** On Windows (or cross-platform), use `os.path.join(self._camera.temp_segments_folder, "%Y%m%d%H%M%S.m4s")` (standard C89 `strftime` supported on both Windows & Ubuntu). In `fragmenter_process.py:103-112` (`_get_orig_ctime`), keep `program_date_time` as primary (already written by FFmpeg `#EXT-X-PROGRAM-DATE-TIME`), and support parsing both epoch integers (`%s`) and 14-digit `%Y%m%d%H%M%S` timestamps.

3. **FFmpeg Hardware Acceleration Profiles (`ffmpeg/const.py:65-82`, `ffmpeg/camera.py:155-163`, `ffmpeg/stream.py:343-368`)**
   - Empirical `ffmpeg -hwaccels` on Windows shows `cuda`, `vaapi`, `dxva2`, `qsv`, `d3d11va`, `opencl`, `vulkan`, `d3d12va`, `amf`.
   - Currently `get_default_hwaccel_args()` (`ffmpeg/camera.py:155-163`) only checks `TNS_VAAPI_SUPPORTED` -> `HWACCEL_VAAPI` (`-hwaccel vaapi -vaapi_device /dev/dri/renderD128`).
   - **Fix:** Add Windows/cross-platform hwaccel constants (`HWACCEL_D3D11VA = ["-hwaccel", "d3d11va"]`, `HWACCEL_DXVA2 = ["-hwaccel", "dxva2"]`, `HWACCEL_CUDA = ["-hwaccel", "cuda"]`, `HWACCEL_QSV = ["-hwaccel", "qsv"]`) and `TNS_HWACCEL_BACKEND` / auto-detection (`cuda` -> `HWACCEL_CUDA_DECODER_CODEC_MAP`; on Windows `d3d11va` if explicitly enabled/detected; on Linux `vaapi` only if `/dev/dri/renderD128` exists and `TNS_VAAPI_SUPPORTED == "true"`). Preserve graceful CPU fallback (`DEFAULT_HWACCEL_ARGS = []`) when no accelerator is present.
   - Note `ffmpeg/pipe.py:70-95` (`_start_decoder_with_rawvideo_fd`) uses `os.pipe()` + `pass_fds=(write_fd,)` which is strictly gated behind `jetson_orin_r39` (`ffmpeg/stream.py:157,198`); guard or raise clear `RuntimeError` if selected on Windows.

4. **`gstreamer` Unguarded `gi` Import & `/home/abc/bin` Symlink (`gstreamer/const.py:9,28-29`, `gstreamer/gst_process.py:17,27-29`, `gstreamer/stream.py:118-131`, `gstreamer/pipeline.py:137-140`)**
   - `gstreamer/__init__.py:12` imports `.const`, which runs `import gi` and `gi.require_version("Gst", "1.0")` at import time, crashing `import tns.components.gstreamer` whenever PyGObject (`gi`) / GStreamer is absent.
   - `gstreamer/stream.py:82-83,129` calls `create_symlink()` to `/home/abc/bin/{alias}` even though `run_gstreamer` runs in-process via PyGObject and never invokes that symlink!
   - **Fix:** Guard `gi` imports in `gstreamer/const.py` and `gstreamer/gst_process.py` (or defer `Gst` debug level mapping to runtime / lazy check) so `CONFIG_SCHEMA` and component metadata remain inspectable, raise `ComponentNotReady` or `ImportError` inside `setup()`/`Camera` when `gi`/`Gst` is unavailable, and remove the unused `/home/abc/bin` symlink call in `gstreamer/stream.py:82-83` (keep `create_symlink` no-op outside container). Also guard `VAAPI_DECODER_ELEMENT_MAP` on Windows (`is_windows()` never enables VA-API; support optional `d3d11h264dec`/`nvh264dec` or fallback to `avdec_*`).

5. **`domains/camera` Native Path & Shell Blockers:**
   - **`domains/camera/__init__.py:203,221`:** Replace `TEMP_DIR + self.segments_folder` and `TEMP_DIR + self.timelapse_folder` with `os.path.join(TEMP_DIR, "segments", self.identifier)` and `os.path.join(TEMP_DIR, "timelapse", self.identifier)`.
   - **`domains/camera/const.py:14` & `fragmenter_process.py:190`:** Replace hardcoded `MP4BOX_PATH = "/usr/bin/MP4Box"` with `find_mp4box_binary()` (`TNS_MP4BOX_PATH`, `native/bin`, `shutil.which("MP4Box")`), with clear error or `ffmpeg` fragmentation fallback if `MP4Box` is not installed.
   - **`domains/camera/fragmenter_process.py:39-40,55`:** Replace `file.path.startswith(f"{path}/")` and `file.path.split("/")[-1]` with `os.path.normcase(os.path.normpath(file.path))` prefix check against `os.path.normcase(os.path.normpath(path)) + os.sep` and `os.path.basename(file.path)`. Use `process_name.lower()` for `"ffmpeg"`/`"gstreamer"` (`ffmpeg.exe` on Windows).
   - **`domains/camera/fragmenter_process.py:264-280` (`_extract_timelapse_frame`):** Replace `["bash", "-c", f"cat '{init_path}' '{segment_path}' | ffmpeg ..."]` with pure Python file read (`init_bytes + segment_bytes`) piped via `sp.run([ffmpeg_bin, "-skip_frame", "nokey", "-i", "pipe:0", "-frames:v", "1", "-update", "true", "-f", "mjpeg", tmp_frame_path, "-y"], input=..., ...)`.
   - **`domains/camera/const.py:110` & `recorder.py:411`:** `DEFAULT_FILENAME_PATTERN = "%H:%M:%S"` contains `:` (illegal on Windows NTFS). Default to `"%H-%M-%S"` on Windows (or sanitize invalid filename chars `<>:"/\|?*` in `Recorder.video_name()` on Windows while keeping `%H:%M:%S` on POSIX for backward compatibility).

---

#### 2. Plan 3.2 — AI Detectors & Post-Processors (`darknet`, `yolo`, `fastalpr`, `dlib`, `edgetpu`, `hailo`, `compreface`, `deepstack`, `codeprojectai`)

1. **`darknet` (`darknet/__init__.py`, `darknet/darknet.py`, `darknet/const.py`):**
   - `darknet/__init__.py:273`: Replace `"python3 -u tns/components/darknet/darknet_subprocess.py ..."` with `[sys.executable, "-u", "-m", "tns.components.darknet.darknet_subprocess", ...]` (works regardless of CWD or OS `python3` alias).
   - `darknet/darknet.py:67-68`: `library = "libdarknet_half.so" if half_precision else "libdarknet.so"` — on Windows, native Darknet DLLs would be `darknet.dll` / `libdarknet.dll` (and `ENV_CUDA_SUPPORTED` is typically unset unless CUDA Darknet is built). Guard `CDLL` load / fallback cleanly to `DarknetDNN` (OpenCV DNN) if native library is missing, or resolve platform library name (`darknet.dll` on Windows, `libdarknet.so` on Linux).
   - `darknet/const.py:22-24`: `DEFAULT_MODEL_PATH`, `DEFAULT_MODEL_CONFIG`, `DEFAULT_LABEL_PATH` point to `/detectors/models/darknet/*` (Docker image paths). Resolve via `TNS_MODELS_DIR` / `os.path.join(CONFIG_DIR, "models", "darknet", ...)` if `/detectors/models/darknet` does not exist, and provide clear diagnostic error or auto-download / setup hint when default model files are absent.
   - `darknet/__init__.py:483-489`: `pwd` is already guarded (`try: import pwd except ImportError: pwd = None`), falling back to `getpass.getuser()` + `os.path.expanduser("~")`.

2. **`edgetpu` (`edgetpu/__init__.py`, `edgetpu/const.py`, `edgetpu/edgetpu_subprocess.py`):**
   - `edgetpu/__init__.py:156,178,200` hardcodes `"/usr/bin/python3.9"` and line 338 hardcodes `"python3.9 -u tns/components/edgetpu/edgetpu_subprocess.py ..."`.
   - **Fix:** Resolve interpreter via `TNS_EDGETPU_PYTHON` env var -> `shutil.which("python3.9")` -> `sys.executable` (fallback when `tflite_runtime`/`pycoral` is installed in the current venv), and invoke `"-m", "tns.components.edgetpu.edgetpu_subprocess"`. If `pycoral`/`tflite_runtime` is unavailable, raise a clear `ComponentNotReady` / `DomainNotReady` diagnostic instead of `FileNotFoundError: /usr/bin/python3.9`.
   - `edgetpu/const.py:10-22`: Same `/detectors/models/edgetpu/*` and `/classifiers/models/edgetpu/*` Docker default paths; add native `TNS_MODELS_DIR` / `CONFIG_DIR/models/edgetpu` fallback.

3. **`hailo` (`hailo/__init__.py`, `hailo/utils.py`, `hailo/const.py`):**
   - `hailo/__init__.py:48` imports `from .hailo_process import Hailo8Work` at module top level, and `hailo_process.py:15-16` imports `hailo_platform` at top level, causing `ModuleNotFoundError` on Windows and any non-Hailo Linux host.
   - **Fix:** Lazy-import `Hailo8Work` inside `Hailo8Detector.__init__` (after checking `sys.platform != "win32"` and `hailo_platform` availability), so `tns.components.hailo` and its `CONFIG_SCHEMA` import cleanly on all platforms. Also check `TNS_MODELS_DIR` fallback for `DEFAULT_LABEL_PATH` (`hailo/const.py:32`).

4. **`dlib` (`dlib/__init__.py`, `dlib/face_recognition.py`, `dlib/predict.py`, `dlib/train.py`):**
   - `dlib/__init__.py` imports cleanly; `dlib/face_recognition.py:15-16` imports `predict` & `train` which do top-level `import face_recognition`, `PIL`, `sklearn`.
   - `dlib/face_recognition.py:9` imports `from tns.components.darknet.object_detector import SETUP_LOCK as DARKNET_SETUP_LOCK` (safe because `darknet` imports cleanly).
   - `dlib/train.py:27` only mentions `/config/` in a docstring; actual default path in `domains/face_recognition/const.py:25` is `f"{CONFIG_DIR}/face_recognition/faces"` (should be `os.path.join(CONFIG_DIR, "face_recognition", "faces")` for clean Windows separators).
   - **Fix:** Wrap `face_recognition` / `dlib` import error in `domains/__init__.py` or `dlib/face_recognition.py` with clear missing-dependency message (`dlib` / `face-recognition` / `scikit-learn` / CMake build tools on Windows).

5. **`yolo` (`yolo/object_detector.py`) & `webserver/api/v1/tuning/labels.py`:**
   - `yolo/__init__.py` imports cleanly; `yolo/object_detector.py:8-9` imports `ultralytics` and uses `pathlib.Path` (cross-platform). `yolo/object_detector.py:15` calls `set_ultralytics_settings()`.
   - **Blocker in `webserver`:** `webserver/api/v1/tuning/labels.py:6` imports `from ultralytics import YOLO` at top level! So calling `/api/v1/tune` fails if `ultralytics` is not installed, even if the user only uses `darknet` or `ffmpeg`!
   - **Fix:** Move `from ultralytics import YOLO` inside `_load_yolo_labels()` in `webserver/api/v1/tuning/labels.py` (with `try/except ImportError`), and guard `set_ultralytics_settings()` when `ultralytics` is absent.

6. **`fastalpr` (`fastalpr/__init__.py`, `fastalpr/license_plate_recognition.py`):**
   - `fastalpr/__init__.py` imports cleanly; `license_plate_recognition.py:11` imports `from fast_alpr import ALPR`.
   - `DEVICE_PROVIDERS` (`license_plate_recognition.py:40-44`) supports `"cuda"`, `"cpu"`, `"auto"` (`onnxruntime`). Note on Windows, `onnxruntime-directml` (`DmlExecutionProvider`) could optionally be supported or `"auto"` falls back cleanly to `CPUExecutionProvider`.

7. **`compreface`, `deepstack`, `codeprojectai`:**
   - **`deepstack/__init__.py:8`** & **`codeprojectai/__init__.py:8`** import `DeepstackTrain` / `CodeProjectAITrain` at module top level, causing `ModuleNotFoundError` when `deepstack-python` / `codeproject-ai-api` are not installed.
   - **Fix:** Defer `DeepstackTrain` / `CodeProjectAITrain` imports into `setup()` (inside `if config[CONFIG_FACE_RECOGNITION][CONFIG_TRAIN]:`) or lazy-import inside `setup()`, and guard `api/v1/compreface.py:7` (`CompreFace` import) cleanly so `/api/v1/components` and schema inspection never crash.

---

#### 3. Plan 3.3 — Protocols, Notifications & Tiered Storage (`onvif`, `mqtt`, `discord`, `telegram`, `gotify`, `webhook`, `logger`, `background_subtractor`, `mog2`, `nvr`, `storage`)

1. **`onvif` (`onvif/__init__.py:11`, `onvif/utils.py:11-12`):**
   - `onvif/__init__.py:11` imports `from onvif import ONVIFClient` at top level. Must be guarded or deferred to `ONVIF.__init__` / `setup()` so `CONFIG_SCHEMA` and component metadata remain loadable when `onvif-python` / `zeep` is absent.
   - `onvif-python` + `zeep` + `asyncio` event loop in `RestartableThread` (`onvif/__init__.py:582-595`) are cross-platform once `onvif-python` is installed. Note `onvif` WSDL directory (`CONFIG_ONVIF_WSDL_DIR`): verify `onvif-python`'s bundled `wsdl` path resolves properly inside PyInstaller/frozen or venv installs.

2. **`mqtt` (`mqtt/__init__.py:10,12`, `mqtt/helpers.py:7`):**
   - `mqtt/__init__.py:10,12` imports `paho.mqtt.client` and `paho.mqtt.enums` at top level, failing with `ModuleNotFoundError` if `paho-mqtt` is absent.
   - **Fix:** Guard `paho.mqtt` imports (`TYPE_CHECKING` + lazy import inside `MQTT` / `setup()`) so `CONFIG_SCHEMA` imports cleanly and missing `paho-mqtt` reports a structured `missing_dependency` state.

3. **Notifications (`discord`, `telegram`, `gotify`, `webhook`):**
   - **`telegram/__init__.py:13-22`:** Top-level `from telegram import ...` fails when `python-telegram-bot` is absent. Also `rescale_image_cv2()` (`telegram/__init__.py:122`) writes `"rescaled_thumbnail.jpg"` to current working directory instead of `os.path.join(TEMP_DIR, f"telegram_thumb_{uuid.uuid4()}.jpg")` (and never deletes it, causing concurrent overwrite/permission issues on Windows service installs where CWD is `Program Files` or `System32`!). Also `telegram/__init__.py:279` opens `open(..., "rb")` without `with` context manager (file descriptor leak on Windows prevents subsequent file moves/deletes!).
   - **`discord/__init__.py`:** Uses `aiofiles.os` + `requests`; cross-platform.
   - **`gotify/__init__.py`:** Uses `cv2`, `requests`, `PUBLIC_IMAGES_PATH` (`webserver/const.py:26` uses `f"{CONFIG_DIR}/public_images"` -> normalize with `os.path.join(CONFIG_DIR, "public_images")`).
   - **`webhook/__init__.py`:** Pure `requests` + `jinja2`; cross-platform.

4. **`logger`, `background_subtractor`, `mog2`, `nvr`, `data_stream`:**
   - All 5 import cleanly and have no POSIX-only dependencies or hardcoded Docker paths.

5. **`storage` (`storage/const.py`, `storage/config.py`, `storage/__init__.py`, `storage/tier_handler.py`, `storage/timelapse_render.py`, `storage/timelapse_segments.py`):**
   - **Default Tier Path `"/"` Blocker (`storage/const.py:153,164`, `storage/config.py:341-358`, `storage/__init__.py:809`):**
     - `DEFAULT_RECORDER_TIERS` and `DEFAULT_SNAPSHOTS_TIERS` set `path: "/"`.
     - `_check_path_exists("/", category)` checks `os.path.exists("/segments")`, `"/event_clips"`, `"/thumbnails"`, `"/snapshots"` — fails on both Windows and native Ubuntu!
     - **Fix:** Add `get_default_data_dir()` in `tns/helpers/platform.py` (`TNS_DATA_DIR`, or `/ ` when `is_container()`, or `%LOCALAPPDATA%\TNS\data` on Windows / `~/.local/share/tns` or `os.path.join(CONFIG_DIR, "data")` on Linux), and in native mode map default `"/"` (or use `DATA_DIR` as default tier `path`) and `os.makedirs(..., exist_ok=True)` for native default storage folders instead of raising `"Please mount it to the container."`.
   - **Windows Separator Mismatch (`storage/config.py:149-150,588-600`):**
     - `_ends_with_slash` appends `"/"` even on Windows `C:\TNS\data` -> `C:\TNS\data/`. Meanwhile `watchdog` emits `C:\TNS\data\segments\...` (backslashes). Consequently `tier_handler[subcategory].tier.path in path` (`storage/__init__.py:655`) and `path.replace(tier_path, next_tier.path, 1)` (`tier_handler.py:1140`, `storage/__init__.py:662-666`) fail on Windows!
     - **Fix:** Normalize tier paths using `os.path.normpath(value) + os.sep` (except when `value == "/"` on POSIX) and use `os.path.normcase(os.path.normpath(...))` when comparing/replacing path prefixes.
   - **Native `ffmpeg` lookup (`timelapse_render.py:194`, `timelapse_segments.py:164`):** Use shared `find_ffmpeg_binary()` helper instead of bare `"ffmpeg"`.

---

## Question 2: Designing `/api/v1/components` (Plan 3.4) for Phase 4's Frontend Components UI

### Existing Backend Building Blocks Inspected

1. **Component Lifecycle & State (`viseron/tns/components/__init__.py:52-241,499-504`):**
   - `TNS.data` tracks active components in `vis.data[LOADING]`, `vis.data[LOADED]`, and `vis.data[FAILED]` (`tns/__init__.py:172-175,575-583`).
   - `Component.as_status_dict()` (`components/__init__.py:229-241`) already serializes `name`, `state` (`loading`/`loaded`/`failed`/`retrying`), `errors` (with `ComponentErrorSource`: `validation`, `setup`, `setup_domains`, `domain`, `import`), `validation_error`, and `domains` (`DomainEntry.as_dict()` from `domain_registry.py:61-77`).
   - `TNS.get_setup_status()` (`tns/__init__.py:575-583`) returns ONLY components that were configured/loaded (`vis.data[LOADING/LOADED/FAILED]`). Unconfigured components (e.g., `discord`, `telegram`, `mqtt`, `yolo`, `onvif`) do **not** appear in `get_setup_status()`!

2. **Component Discovery & Metadata (`viseron/tns/components/*` & `viseron/docs/src/pages/components-explorer/`):**
   - All **25** component directories live under `viseron/tns/components/` (24 user-facing + `data_stream` internal core).
   - `docs/src/pages/components-explorer/components/<name>/_meta.tsx` contains the canonical UI metadata for all **24 user-facing components**:
     - `title` (e.g., `"FFmpeg"`, `"Ultralytics YOLO"`, `"Google Coral EdgeTPU"`, `"Codeproject.AI"`, `"go2rtc"`)
     - `name` (component key in `config.yaml`)
     - `description` (short summary; note `logger/_meta.tsx` mentions `"Viseron"` — rewrite to `"TNS"` in metadata!)
     - `tags` (`camera`, `object_detector`, `face_recognition`, `image_classification`, `license_plate_recognition`, `motion_detector`, `nvr`, `protocol`, `notification`, `system`)
     - `category` (`"choose_one"`, `"required"`, `"featured"`, `"new"`, `null`)
   - **Schema Extraction:**
     - **6 components** use Pydantic `ConfigModel` (`ComponentRoot`): `discord`, `go2rtc`, `gotify`, `logger`, `storage`, `telegram`, `webhook`, `webserver` (actually 8 Pydantic components!). `scripts/gen_docs/model_docs.py` (`convert_model()`) already converts Pydantic `ConfigModel` -> JSON option tree (`name`, `type`, `description`, `required`/`optional`, `default`).
     - **16 components** use Voluptuous `CONFIG_SCHEMA`: `background_subtractor`, `codeprojectai`, `compreface`, `darknet`, `deepstack`, `dlib`, `edgetpu`, `fastalpr`, `ffmpeg`, `gstreamer`, `hailo`, `mog2`, `mqtt`, `nvr`, `onvif`, `yolo`. `scripts/gen_docs/__main__.py` (`convert()`) already converts Voluptuous `CONFIG_SCHEMA` -> the exact same JSON option tree format!
     - `data_stream` has no `CONFIG_SCHEMA` (core internal, `internal: true`).

3. **API Routing Convention (`viseron/tns/components/webserver/api/__init__.py:24-118`):**
   - Requests to `/api/v1/<endpoint>` auto-resolve `tns.components.webserver.api.v1.<endpoint>` and class `<Endpoint.title()>APIHandler` (e.g., `components.py` -> `ComponentsAPIHandler`) inheriting `BaseAPIHandler`.
   - `Route` TypedDict (`api/handlers.py:41-54`) supports `requires_role: [Role.ADMIN]`, `path_pattern`, `supported_methods`, `method`, `json_body_schema`, `request_arguments_schema`.

### Recommended Design for `/api/v1/components` (Plan 3.4)

1. **Component Metadata & Dependency Probe Registry (`tns/components/registry.py` or `webserver/api/v1/components.py` helper):**
   - Define static metadata for all 25 components (24 user-facing + `data_stream` marked `internal: true`): `name`, `title`, `description`, `category` (tags like `camera`, `object_detector`, `face_recognition`, `image_classification`, `license_plate_recognition`, `motion_detector`, `nvr`, `protocol`, `notification`, `system`), `tier` (`required`/`featured`/`choose_one`/`new`/null), `domains` supported, `required_packages` (e.g., `["paho"]` for `mqtt`), `required_binaries` (e.g., `["ffmpeg", "ffprobe"]` for `ffmpeg`, `["go2rtc"]` for `go2rtc`, `["hailortcli"]` for `hailo`), and `platforms` (`["windows", "linux"]` vs `["linux"]` for `hailo`/`edgetpu` hardware).
   - **Dependency Checker (`importlib.util.find_spec` + binary/driver probes):** Never executes heavy imports; fast & safe even when optional packages are missing.

2. **Live Status Calculation (4-State + `retrying`/`loading`):**
   - `loaded`: Present in `vis.data[LOADED]` (or `loading`/`retrying` mapped cleanly with `raw_state` preserved).
   - `failed`: Present in `vis.data[FAILED]` (include `errors` + `validation_error` + `domains` from `Component.as_status_dict()`).
   - `missing_dependency`: Not loaded/failed (or failed with `ComponentErrorSource.IMPORT`) AND dependency probe detects missing Python package(s) or required native binary/OS support (`missing_dependencies: [...]`, `platform_supported: bool`).
   - `disabled`: Configured = False (`name not in vis.config` and not in `CORE_COMPONENTS | DEFAULT_COMPONENTS`) and all dependencies are satisfied.

3. **Endpoints on `ComponentsAPIHandler` (`viseron/tns/components/webserver/api/v1/components.py`):**
   - `GET /api/v1/components` (`Role.ADMIN` or authenticated user; check `include_internal` query arg defaulting `false` so Phase 4 shows the 24 user-facing components, with `?include_internal=true` returning all 25):
     - Returns `{ "components": [ { name, title, description, tags, category, domains, internal, configured, state, raw_state, errors, validation_error, domain_entries, dependencies: { satisfied, missing_packages, missing_binaries, platform_supported, notes }, config_template } ] }`.
   - `GET /api/v1/components/(?P<component_name>[a-z0-9_]+)` (`Role.ADMIN`):
     - Returns full detail for a single component including serialized `schema` (reusing Pydantic/Voluptuous schema serializer adapted from `scripts/gen_docs` — safe against unguarded imports once Part A import guards are applied!), current `config` snippet from `vis.config` (with `!secret` / sensitive fields redacted or preserved via `TuneAPIHandler._sanitize_yaml_objects`), and `yaml_template`.
   - `PUT /api/v1/components/(?P<component_name>[a-z0-9_]+)` or `POST /api/v1/components/(?P<component_name>[a-z0-9_]+)/config` (`Role.ADMIN`):
     - Validates proposed component YAML/JSON against `component_module.CONFIG_SCHEMA` (using `tns.helpers.config_validation.validate_config`), updates `CONFIG_PATH` (`config.yaml`) via `ruamel.yaml` preserving comments & `!secret` tags, and optionally triggers `reload_config()` (reusing `tns.reload.reload_config`), returning validation errors cleanly on HTTP 400.

4. **Prerequisite for `/api/v1/components` Schema Serialization:**
   - Guarding the 6 failing top-level component imports (`codeprojectai`, `deepstack`, `gstreamer`, `hailo`, `mqtt`, `telegram`) plus `onvif` and `webserver/api/v1/tuning/labels.py` (ultralytics) MUST happen in Plans 3.1–3.3 so `importlib.import_module(f"tns.components.{name}")` succeeds for **all 25 components** to read `CONFIG_SCHEMA` even on hosts where optional ML/protocol wheels aren't installed.

---

## Suggested Phase 3 Plan Breakdown

- **Plan 3.1 (Camera & Hardware Acceleration Parity):**
  - Cross-platform `find_ffmpeg_binary()` / `find_ffprobe_binary()` / `find_mp4box_binary()`; remove `/home/abc/bin` symlinks in `ffmpeg/stream.py` and `gstreamer/stream.py`.
  - Fix Windows FFmpeg `-strftime 1 %s.m4s` -> `%Y%m%d%H%M%S.m4s` + `_get_orig_ctime` parsing.
  - Fix `domains/camera/__init__.py` `TEMP_DIR + ...` path concatenation, `fragmenter_process.py` Windows path normalization in `_get_open_files()`, `bash -c cat | ffmpeg` replacement with Python pipe, and Windows-safe `DEFAULT_FILENAME_PATTERN` (`:` -> `-`).
  - Add Windows/Ubuntu FFmpeg hardware acceleration profiles (`d3d11va`, `dxva2`, `cuda`, `qsv`, guarded `vaapi`) and guard `gi` import in `gstreamer`.
- **Plan 3.2 (AI Detectors & Post-Processors Parity):**
  - Fix `darknet` (`sys.executable -m`, `.dll`/`.so` handling, native `DEFAULT_*` model path fallback), `edgetpu` (remove hardcoded `/usr/bin/python3.9`, `-m` invocation, native model path fallback), `hailo` (lazy `hailo_platform` import, `linux`-only graceful degradation).
  - Guard top-level imports in `codeprojectai`, `deepstack`, and `webserver/api/v1/tuning/labels.py` (`ultralytics`), plus clean `ImportError` -> `DomainNotReady`/diagnostic handling for `dlib`, `fastalpr`, `compreface`, `yolo`.
- **Plan 3.3 (Protocols, Notifications & Tiered Storage Parity):**
  - Guard top-level optional imports in `onvif`, `mqtt`, `telegram`; fix `telegram` `rescaled_thumbnail.jpg` CWD write + file handle leak; normalize `PUBLIC_IMAGES_PATH`.
  - Fix `storage` default `"/"` tier path in native mode (`DATA_DIR` fallback + auto-create instead of `"mount to container"` error) and normalize `TierPath` separator handling on Windows (`os.sep` instead of trailing `"/"`).
  - Use `find_ffmpeg_binary()` in `storage/timelapse_render.py` and `timelapse_segments.py`.
- **Plan 3.4 (`/api/v1/components` Registry, Live Status & Config Schema API):**
  - Implement `tns/components/registry.py` (metadata for all 24 user-facing + `data_stream` internal, dependency probes, schema serializer for both Voluptuous and Pydantic schemas, YAML template generator).
  - Implement `viseron/tns/components/webserver/api/v1/components.py` (`GET /api/v1/components`, `GET /api/v1/components/<name>`, `PUT /api/v1/components/<name>`) with unit/API tests covering all 25 components and all 4 UI states (`loaded`, `failed`, `disabled`, `missing_dependency`).

---

## Unresolved / Environment Notes

- Host currently runs global Python `3.15.0` where optional ML wheels (`ultralytics`, `torch`, `fast-alpr`, `dlib`, `face-recognition`, `paho-mqtt`, `python-telegram-bot`, `deepstack-python`, `codeproject-ai-api`, `PyGObject`, `hailo_platform`, `tflite_runtime`) are not installed (`REQ` / `STATE` already notes provisioning a Python 3.11/3.12 venv in Phase 3/5). Tests in Phase 3 should verify both: (a) graceful degradation/import-safety when optional deps are absent, and (b) mocked/live functional parity for all components & hardware accel profiles.
- Live hardware tests for physical Coral EdgeTPU USB/PCIe, Hailo-8 PCIe, physical ONVIF PTZ cameras, and external MQTT/CompreFace/DeepStack/CodeProject.AI servers require physical hardware/services if tested end-to-end; unit + mock integration tests can verify all code paths deterministically.
