---
phase: 3
plan: 2
wave: 1
depends_on: []
files_modified:
  - viseron/tns/components/darknet/const.py
  - viseron/tns/components/darknet/__init__.py
  - viseron/tns/components/darknet/darknet.py
  - viseron/tns/components/edgetpu/const.py
  - viseron/tns/components/edgetpu/__init__.py
  - viseron/tns/components/hailo/const.py
  - viseron/tns/components/hailo/__init__.py
  - viseron/tests/components/test_ai_detectors_native.py
autonomous: true
gap_closure: false

must_haves:
  truths:
    - "darknet spawns darknet_subprocess via sys.executable -u -m with PYTHONPATH and resolves native .dll/.so libraries and model paths cleanly"
    - "edgetpu replaces hardcoded /usr/bin/python3.9 and python3.9 commands with cross-platform interpreter discovery and native model fallbacks"
    - "hailo imports cleanly on Windows and non-Hailo Linux hosts without hailo_platform installed and degrades gracefully with ComponentNotReady on missing hardware/driver"
  artifacts:
    - "viseron/tns/components/darknet/__init__.py uses sys.executable -m tns.components.darknet.darknet_subprocess"
    - "viseron/tns/components/edgetpu/__init__.py contains zero hardcoded /usr/bin/python3.9 paths"
    - "viseron/tns/components/hailo/__init__.py lazy-imports Hailo8Work so import tns.components.hailo succeeds without hailo_platform"
    - "viseron/tests/components/test_ai_detectors_native.py exists and passes"
  key_links:
    - "darknet/edgetpu subprocess spawning propagates viseron/ package root in PYTHONPATH matching storage_subprocess.py so from manager import connect resolves regardless of CWD"
    - "hailo.CONFIG_SCHEMA and edgetpu.CONFIG_SCHEMA remain inspectable without hailo_platform or pycoral installed"
---

# Plan 3.2: Subprocess & Accelerator AI Detectors Parity (`darknet`, `edgetpu`, `hailo`)

## Objective
Remove hardcoded container/Linux binary paths, unguarded hardware SDK imports, and container-only `/detectors/models/*` / `/classifiers/models/*` defaults across the three local hardware/subprocess AI detector components (`darknet`, `edgetpu`, and `hailo`).

Purpose: Ensure all three components import cleanly on Windows and Ubuntu for schema discovery and spawn portable subprocesses or report clear diagnostics when native accelerators/libraries are missing.
Output: Updated `darknet`, `edgetpu`, and `hailo` components plus unit tests in `viseron/tests/components/test_ai_detectors_native.py`.

## Context
Load these files for context:
- .gsd/SPEC.md
- .gsd/phases/3/RESEARCH.md
- viseron/tns/components/storage/storage_subprocess.py
- viseron/tns/components/darknet/const.py
- viseron/tns/components/darknet/__init__.py
- viseron/tns/components/darknet/darknet.py
- viseron/tns/components/edgetpu/const.py
- viseron/tns/components/edgetpu/__init__.py
- viseron/tns/components/hailo/const.py
- viseron/tns/components/hailo/__init__.py

## Tasks

<task type="auto">
  <name>Fix Darknet subprocess invocation, native DLL/SO lookup, and model path defaults</name>
  <files>
    viseron/tns/components/darknet/const.py
    viseron/tns/components/darknet/__init__.py
    viseron/tns/components/darknet/darknet.py
  </files>
  <action>
    Adapt Darknet for native Windows & Ubuntu execution:

    Steps:
    1. In `viseron/tns/components/darknet/const.py`:
       - Add a helper `_default_darknet_path(filename: str) -> str` that returns `f"/detectors/models/darknet/{filename}"` if `os.path.exists(f"/detectors/models/darknet/{filename}")` (preserving container behavior), otherwise `os.path.join(os.getenv("TNS_MODELS_DIR") or os.path.join(CONFIG_DIR, "models"), "darknet", filename)`.
       - Use it for `DEFAULT_MODEL_PATH`, `DEFAULT_MODEL_CONFIG`, and `DEFAULT_LABEL_PATH`.
    2. In `viseron/tns/components/darknet/__init__.py`:
       - Import `sys` and update `DarknetDNN.spawn_subprocess()` (line 269-287) to invoke `[sys.executable, "-u", "-m", "tns.components.darknet.darknet_subprocess", "--manager-port", str(self._server_port), "--manager-authkey", str(self._authkey_store.authkey), "--model-path", str(self._config[CONFIG_MODEL_PATH]), "--model-config", str(self._config[CONFIG_MODEL_CONFIG]), "--model-width", str(self.model_width), "--model-height", str(self.model_height), "--backend", str(self.dnn_preferable_backend), "--target", str(self.dnn_preferable_target), "--loglevel", "DEBUG"]`.
       - Build `env` with `viseron/` package root prepended to `PYTHONPATH` (mirroring `TierCheckWorker.spawn_subprocess()` in `storage_subprocess.py:229-240`) so `from manager import connect` and `tns` resolve from any working directory!
       - In `DarknetNative.__init__`, if child initialization fails or native Darknet library is missing, keep `self.stop()` + clear `LoadDarknetError` message.
    3. In `viseron/tns/components/darknet/darknet.py`:
       - In `DarknetWrapper.__init__(self, half_precision)` (line 66-68): select candidate library names by OS (`["darknet_half.dll", "darknet.dll", "libdarknet.dll"]` if `half_precision` else `["darknet.dll", "libdarknet.dll"]` on `sys.platform == "win32"`; `"libdarknet_half.so"` / `"libdarknet.so"` on POSIX), allow optional `TNS_DARKNET_LIB` override, and raise `FileNotFoundError` / `OSError` with a clear diagnostic message if none can be loaded via `CDLL(..., RTLD_GLOBAL)` (note on Windows, pass `RTLD_GLOBAL` or standard `CDLL(path)` cleanly since `CDLL` handles both).

    AVOID: Splitting commands with `.split(" ")` because model paths on Windows frequently contain spaces (e.g. `C:\Users\...\TNS\config\models\...`).
    USE: Argument list `[sys.executable, "-u", "-m", ...]` with `PYTHONPATH` configured.
  </action>
  <verify>
    c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); from tns.components.darknet import const; assert 'darknet' in const.DEFAULT_MODEL_PATH; print(const.DEFAULT_MODEL_PATH, const.DEFAULT_MODEL_CONFIG, const.DEFAULT_LABEL_PATH)"
  </verify>
  <done>
    `darknet` resolves native model paths when `/detectors/models/darknet` is absent, builds a list command using `sys.executable -u -m tns.components.darknet.darknet_subprocess` with `PYTHONPATH`, and resolves Windows `.dll` vs POSIX `.so` libraries cleanly.
  </done>
</task>

<task type="auto">
  <name>Fix EdgeTPU interpreter/model discovery and guard Hailo top-level imports</name>
  <files>
    viseron/tns/components/edgetpu/const.py
    viseron/tns/components/edgetpu/__init__.py
    viseron/tns/components/hailo/const.py
    viseron/tns/components/hailo/__init__.py
  </files>
  <action>
    Remove hardcoded `/usr/bin/python3.9` and container paths in `edgetpu` and guard `hailo_platform` top-level imports in `hailo`:

    Steps:
    1. In `viseron/tns/components/edgetpu/const.py`:
       - Add `ENV_EDGETPU_PYTHON = "TNS_EDGETPU_PYTHON"`.
       - Resolve `DEFAULT_DETECTOR_*` and `DEFAULT_CLASSIFIER_*` model/label paths so `/detectors/models/edgetpu/...` and `/classifiers/models/edgetpu/...` are used if they exist on disk, otherwise fall back to `TNS_MODELS_DIR` / `os.path.join(CONFIG_DIR, "models", "edgetpu", ...)` and `os.path.join(CONFIG_DIR, "models", "edgetpu", "classifiers", ...)`.
    2. In `viseron/tns/components/edgetpu/__init__.py`:
       - Add `find_edgetpu_python() -> str`: check `os.getenv(ENV_EDGETPU_PYTHON)` (validate `os.path.isfile` if set, else raise `ComponentNotReady`), then `"/usr/bin/python3.9"` if `os.path.isfile("/usr/bin/python3.9")`, then `shutil.which("python3.9")`, else fallback to `sys.executable`.
       - Update `available_devices()`, `read_label_file()`, and `get_available_devices()` (lines 151-215) to call `find_edgetpu_python()` instead of `"/usr/bin/python3.9"`, and pass `[python_exe, "-c", ...]` with clear `ComponentNotReady` / `DomainNotReady` error logging if `pycoral` or `tflite_runtime` is not installed in that interpreter (keep `ast.literal_eval` parsing; use `json` or raw string arg safely without unescaped quote breakage in `read_label_file` by passing `sys.argv[1]`!).
       - Update `EdgeTPU.spawn_subprocess()` (lines 331-349) to invoke `[find_edgetpu_python(), "-u", "-m", "tns.components.edgetpu.edgetpu_subprocess", "--manager-port", str(self._server_port), "--manager-authkey", str(self._authkey_store.authkey), "--device", str(device), "--model", str(self._model), "--model-type", str(self._domain), "--loglevel", "DEBUG"]` with `PYTHONPATH` including the `viseron/` package root (just like `storage_subprocess.py`).
    3. In `viseron/tns/components/hailo/const.py`:
       - Resolve `DEFAULT_LABEL_PATH` with native fallback to `TNS_MODELS_DIR` / `os.path.join(CONFIG_DIR, "models", "darknet", "coco.names")` if `/detectors/models/darknet/coco.names` does not exist.
    4. In `viseron/tns/components/hailo/__init__.py`:
       - Remove top-level `from .hailo_process import Hailo8Work` (line 48); move it inside `if TYPE_CHECKING:` for typing and import it lazily inside `Hailo8Detector.__init__`.
       - In `Hailo8Detector.__init__`, check `if is_windows():` -> log clear error `"Hailo-8 PCIe acceleration is only supported on Linux"` and raise `ComponentNotReady`; wrap `from .hailo_process import Hailo8Work` in `try ... except ModuleNotFoundError as err:` raising `ComponentNotReady(f"Optional dependency missing for hailo: {err}") from err`.

    AVOID: Leaving `from .hailo_process import Hailo8Work` at module top level in `hailo/__init__.py` because `hailo_process.py` imports `hailo_platform` and crashes `import tns.components.hailo` on Windows and non-Hailo Linux hosts.
    AVOID: Using string interpolation `f"read_label_file('{file_path}')"` inside `-c` because Windows backslash paths break Python string literals; pass `file_path` as `sys.argv[1]` to `-c`!
    USE: `[python_exe, "-c", "import sys; from pycoral.utils.dataset import read_label_file; print(read_label_file(sys.argv[1]))", file_path]`.
  </action>
  <verify>
    c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); import tns.components.hailo as hailo; import tns.components.edgetpu as edgetpu; assert hailo.CONFIG_SCHEMA is not None; assert edgetpu.CONFIG_SCHEMA is not None; print('OK', edgetpu.find_edgetpu_python(), hailo.const.DEFAULT_LABEL_PATH)"
  </verify>
  <done>
    `import tns.components.hailo` and `import tns.components.edgetpu` succeed cleanly on Windows without `hailo_platform` or `pycoral` installed, `find_edgetpu_python()` resolves cleanly without hardcoding `/usr/bin/python3.9`, and Hailo raises `ComponentNotReady` when hardware/SDK is unavailable.
  </done>
</task>

<task type="auto">
  <name>Add unit tests for Darknet, EdgeTPU, and Hailo cross-platform parity</name>
  <files>
    viseron/tests/components/test_ai_detectors_native.py
  </files>
  <action>
    Create `viseron/tests/components/test_ai_detectors_native.py` covering:
    1. `darknet`:
       - Native default model/config/label paths when `/detectors/models/darknet` is missing vs `TNS_MODELS_DIR` override.
       - `DarknetDNN.spawn_subprocess()` passes `[sys.executable, "-u", "-m", "tns.components.darknet.darknet_subprocess", ...]` as a list (safe for spaces in paths) with `viseron/` in `PYTHONPATH`.
       - `DarknetWrapper` picks `.dll` candidates on `win32` and `libdarknet*.so` on Linux, and raises clear error when library is missing.
    2. `edgetpu`:
       - `find_edgetpu_python()` precedence (`TNS_EDGETPU_PYTHON` -> `/usr/bin/python3.9` -> `shutil.which("python3.9")` -> `sys.executable`), and `ComponentNotReady` when `TNS_EDGETPU_PYTHON` points to nonexistent path.
       - `read_label_file()` passes `file_path` via `argv` safely with Windows backslashes.
       - `EdgeTPU.spawn_subprocess()` uses `find_edgetpu_python()` and `-m tns.components.edgetpu.edgetpu_subprocess` with `PYTHONPATH`.
       - Native default model paths when `/detectors/models/edgetpu` is absent.
    3. `hailo`:
       - `importlib.reload(tns.components.hailo)` succeeds with `sys.modules["hailo_platform"] = None` and exposes `CONFIG_SCHEMA`.
       - `Hailo8Detector` raises `ComponentNotReady` cleanly on Windows or when `hailo_platform` is missing.
       - `hailo.const.DEFAULT_LABEL_PATH` falls back to native `CONFIG_DIR`/`TNS_MODELS_DIR` path.

    AVOID: Reusing or mutating global `os.environ` outside `monkeypatch`.
    USE: `monkeypatch`, `unittest.mock.patch`, and `pytest.raises(ComponentNotReady)`.
  </action>
  <verify>
    c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe viseron/tests/components/darknet/test_init.py viseron/tests/components/test_ai_detectors_native.py -v && c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe check --config viseron/pyproject.toml viseron/tns/components/darknet viseron/tns/components/edgetpu viseron/tns/components/hailo viseron/tests/components/test_ai_detectors_native.py && c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe format --check --config viseron/pyproject.toml viseron/tns/components/darknet/const.py viseron/tns/components/darknet/__init__.py viseron/tns/components/darknet/darknet.py viseron/tns/components/edgetpu/const.py viseron/tns/components/edgetpu/__init__.py viseron/tns/components/hailo/const.py viseron/tns/components/hailo/__init__.py viseron/tests/components/test_ai_detectors_native.py
  </verify>
  <done>
    All tests in `test_init.py` and `test_ai_detectors_native.py` pass on Windows, and Ruff check + format check pass cleanly.
  </done>
</task>

## Must-Haves
After all tasks complete, verify:
- [ ] `darknet` spawns subprocesses via `sys.executable -u -m` with `PYTHONPATH` and handles Windows `.dll` vs Linux `.so`
- [ ] `edgetpu` has no hardcoded `/usr/bin/python3.9` or unescaped Windows path `-c` string injection
- [ ] `hailo` imports cleanly without `hailo_platform` and degrades gracefully on Windows / non-Hailo Linux
- [ ] All three components fall back to native `TNS_MODELS_DIR` / `CONFIG_DIR/models` when `/detectors/models` does not exist

## Success Criteria
- [ ] All tasks verified passing
- [ ] Must-haves confirmed
- [ ] No regressions in `tests/components/darknet/`
