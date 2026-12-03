---
phase: 3
plan: 2
completed_at: 2026-12-03T13:27:30+05:30
duration_minutes: 24
---

# Summary: Plan 3.2 — Subprocess & Accelerator AI Detectors Parity (`darknet`, `edgetpu`, `hailo`)

## Results
- 3/3 tasks completed and committed inside `viseron/`
- All task verifications, `pytest`, `ruff check`, and `ruff format --check` passed after final edits

## Tasks Completed
| Task | Description | Commit (`viseron/`) | Status |
|------|-------------|---------------------|--------|
| 1 | Fix Darknet subprocess invocation, native DLL/SO lookup, and model path defaults | `cb8b2deb` | ✅ |
| 2 | Fix EdgeTPU interpreter/model discovery and guard Hailo top-level imports | `4861af1a` | ✅ |
| 3 | Add unit tests for Darknet, EdgeTPU, and Hailo cross-platform parity | `80d6bbaf` | ✅ |

## Deviations Applied
- `[Rule 3 - Blocking]` Added `# ruff: noqa: S101` to `viseron/tests/components/test_ai_detectors_native.py` so running `ruff check --config viseron/pyproject.toml ...` from the workspace root passes without modifying out-of-scope `viseron/pyproject.toml` (where `per-file-ignores = {"tests/**" = ["S101", ...]}` only matches relative to `viseron/`). `RUF100` is globally ignored in `viseron/pyproject.toml`, so `ruff check` from inside `viseron/` also passes cleanly.

## Files Changed
- `viseron/tns/components/darknet/const.py` — Added `_default_darknet_path()` preserving `/detectors/models/darknet/*` when present and falling back to `TNS_MODELS_DIR` or `os.path.join(CONFIG_DIR, "models", "darknet", ...)`.
- `viseron/tns/components/darknet/__init__.py` — Updated `DarknetDNN.spawn_subprocess()` to invoke `[sys.executable, "-u", "-m", "tns.components.darknet.darknet_subprocess", ...]` as an argument list with `viseron/` prepended to `PYTHONPATH`; clarified `LoadDarknetError` message in `DarknetNative.__init__`.
- `viseron/tns/components/darknet/darknet.py` — Added `_darknet_library_candidates()` and `_load_darknet_library()` supporting Windows `.dll` candidates (`darknet_half.dll`, `darknet.dll`, `libdarknet.dll`), POSIX `.so` candidates, `TNS_DARKNET_LIB` override, and clear `FileNotFoundError` diagnostics.
- `viseron/tns/components/edgetpu/const.py` — Added `ENV_EDGETPU_PYTHON = "TNS_EDGETPU_PYTHON"` and `_default_edgetpu_path()` native fallback for detector and classifier models/labels.
- `viseron/tns/components/edgetpu/__init__.py` — Added `find_edgetpu_python()` (`TNS_EDGETPU_PYTHON` -> `/usr/bin/python3.9` -> `shutil.which("python3.9")` -> `sys.executable`), `_run_edgetpu_python()` with `ComponentNotReady` diagnostics for missing `pycoral`/`tflite_runtime`, `sys.argv[1]` argument passing in `read_label_file()`, `MakeInterpreterError` wrapping in `EdgeTPU.__init__`, and list-based `-m tns.components.edgetpu.edgetpu_subprocess` invocation with `PYTHONPATH` in `EdgeTPU.spawn_subprocess()`.
- `viseron/tns/components/hailo/const.py` — Added `_default_label_path()` falling back from `/detectors/models/darknet/coco.names` to `TNS_MODELS_DIR` / `os.path.join(CONFIG_DIR, "models", "darknet", "coco.names")`.
- `viseron/tns/components/hailo/__init__.py` — Moved `from .hailo_process import Hailo8Work` into `if TYPE_CHECKING:` and lazy-imported it inside `Hailo8Detector.__init__` after an `is_windows()` check and `ModuleNotFoundError -> ComponentNotReady` guard.
- `viseron/tests/components/test_ai_detectors_native.py` — Added 12 unit tests covering Darknet, EdgeTPU, and Hailo cross-platform parity.

## Verification
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); from tns.components.darknet import const; assert 'darknet' in const.DEFAULT_MODEL_PATH; print(const.DEFAULT_MODEL_PATH, const.DEFAULT_MODEL_CONFIG, const.DEFAULT_LABEL_PATH)"`: ✅ Printed `C:\Users\ACER\AppData\Local\TNS\config\models\darknet\default.weights ...`
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); import tns.components.hailo as hailo; import tns.components.edgetpu as edgetpu; assert hailo.CONFIG_SCHEMA is not None; assert edgetpu.CONFIG_SCHEMA is not None; print('OK', edgetpu.find_edgetpu_python(), hailo.const.DEFAULT_LABEL_PATH)"`: ✅ Printed `OK C:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe C:\Users\ACER\AppData\Local\TNS\config\models\darknet\coco.names`
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe viseron/tests/components/darknet/test_init.py viseron/tests/components/test_ai_detectors_native.py -v`: ✅ `15 passed`
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe viseron/tests/components/edgetpu/test_init.py viseron/tests/test_cross_platform_native.py -v`: ✅ `11 passed`
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe check --config viseron/pyproject.toml viseron/tns/components/darknet viseron/tns/components/edgetpu viseron/tns/components/hailo viseron/tests/components/test_ai_detectors_native.py`: ✅ `All checks passed!`
- `Push-Location viseron; c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe check tns/components/darknet tns/components/edgetpu tns/components/hailo tests/components/test_ai_detectors_native.py; Pop-Location`: ✅ `All checks passed!`
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe format --check --config viseron/pyproject.toml ...`: ✅ `8 files already formatted`

## Deferred
- `viseron/tests/components/darknet/test_native_process.py::test_work_is_picklable` fails pre-existing on Windows (`1 failed, 1 passed` both before and after Plan 3.2 edits; zero regression in `native_process.py`) because `viseron/tests/common.py:57` uses `set_spawning_popen(object())` which lacks `duplicate_for_child` on `win32`. Out of scope for Plan 3.2.
