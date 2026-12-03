---
phase: 3
plan: 3
wave: 1
depends_on: []
files_modified:
  - viseron/tns/components/codeprojectai/__init__.py
  - viseron/tns/components/deepstack/__init__.py
  - viseron/tns/components/compreface/face_recognition.py
  - viseron/tns/components/dlib/face_recognition.py
  - viseron/tns/domains/face_recognition/const.py
  - viseron/tns/components/fastalpr/license_plate_recognition.py
  - viseron/tns/components/yolo/object_detector.py
  - viseron/tns/helpers/ultralytics_settings.py
  - viseron/tns/components/webserver/api/v1/tuning/labels.py
  - viseron/tests/components/test_ai_optional_imports.py
autonomous: true
gap_closure: false

must_haves:
  truths:
    - "Importing tns.components.codeprojectai, deepstack, compreface, dlib, fastalpr, yolo, and webserver.api.v1.tune succeeds even when optional ML/SDK packages are missing"
    - "When optional dependencies are missing at runtime setup, components/domains raise ComponentNotReady or DomainNotReady with clear diagnostics instead of unhandled ModuleNotFoundError"
    - "DEFAULT_FACE_RECOGNITION_PATH uses os.path.join and /api/v1/tune works when ultralytics is absent"
  artifacts:
    - "viseron/tns/components/codeprojectai/__init__.py and deepstack/__init__.py lazy-import training helpers inside setup()"
    - "viseron/tns/helpers/ultralytics_settings.py and webserver/api/v1/tuning/labels.py lazy-import ultralytics"
    - "viseron/tests/components/test_ai_optional_imports.py exists and passes"
  key_links:
    - "compreface/face_recognition.py lazy-imports CompreFace so webserver/api/v1/compreface.py imports safely"
    - "webserver/api/v1/tune.py imports tuning/labels.py safely without requiring ultralytics/torch"
---

# Plan 3.3: Optional-Dependency Guards for External AI, Face/LPR/YOLO & Tuning APIs

## Objective
Guard all top-level optional SDK and ML package imports in `codeprojectai`, `deepstack`, `compreface`, `dlib`, `fastalpr`, `yolo`, `ultralytics_settings`, and `webserver/api/v1/tuning/labels.py`, normalize `DEFAULT_FACE_RECOGNITION_PATH`, and ensure clear `ComponentNotReady` / `DomainNotReady` diagnostics when optional dependencies are absent.

Purpose: Allow TNS and `/api/v1/components` + `/api/v1/tune` to import and inspect every AI component schema on any host without installing optional ML/external SDKs, while failing gracefully with actionable messages if a user enables an uninstalled backend.
Output: Guarded AI component/domain modules, guarded tuning/API helpers, and `viseron/tests/components/test_ai_optional_imports.py`.

## Context
Load these files for context:
- .gsd/SPEC.md
- .gsd/phases/3/RESEARCH.md
- viseron/tns/components/codeprojectai/__init__.py
- viseron/tns/components/deepstack/__init__.py
- viseron/tns/components/compreface/face_recognition.py
- viseron/tns/components/webserver/api/v1/compreface.py
- viseron/tns/components/dlib/face_recognition.py
- viseron/tns/domains/face_recognition/const.py
- viseron/tns/components/fastalpr/license_plate_recognition.py
- viseron/tns/components/yolo/object_detector.py
- viseron/tns/helpers/ultralytics_settings.py
- viseron/tns/components/webserver/api/v1/tuning/labels.py

## Tasks

<task type="auto">
  <name>Guard optional SDK imports in CodeProject.AI, DeepStack, and CompreFace</name>
  <files>
    viseron/tns/components/codeprojectai/__init__.py
    viseron/tns/components/deepstack/__init__.py
    viseron/tns/components/compreface/face_recognition.py
  </files>
  <action>
    Eliminate top-level optional SDK crashes for HTTP AI servers:

    Steps:
    1. In `viseron/tns/components/codeprojectai/__init__.py`:
       - Remove line 8 (`from tns.components.codeprojectai.face_recognition import CodeProjectAITrain`) from top level.
       - Inside `setup()` when `config[CONFIG_FACE_RECOGNITION][CONFIG_TRAIN]` is True, wrap `from tns.components.codeprojectai.face_recognition import CodeProjectAITrain` in `try ... except ModuleNotFoundError as err:` raising `ComponentNotReady(f"Optional dependency missing for codeprojectai: {err}") from err`.
    2. In `viseron/tns/components/deepstack/__init__.py`:
       - Remove line 8 (`from tns.components.deepstack.face_recognition import DeepstackTrain`) from top level.
       - Inside `setup()` when `config[CONFIG_FACE_RECOGNITION][CONFIG_TRAIN]` is True, wrap `from tns.components.deepstack.face_recognition import DeepstackTrain` in `try ... except ModuleNotFoundError as err:` raising `ComponentNotReady(f"Optional dependency missing for deepstack: {err}") from err`.
    3. In `viseron/tns/components/compreface/face_recognition.py`:
       - Move `from compreface import CompreFace` (line 11) inside `if TYPE_CHECKING:`.
       - Inside `CompreFaceService.__init__`, lazy-import `from compreface import CompreFace` wrapped in `try ... except ModuleNotFoundError as err:` raising `DomainNotReady(f"Optional dependency 'compreface-sdk' missing: {err}") from err`. This automatically keeps `viseron/tns/components/webserver/api/v1/compreface.py` import-safe without needing to duplicate guards there.

    AVOID: Catching bare `Exception` around imports when `ModuleNotFoundError` / `ImportError` is the target failure.
    USE: `try ... except ImportError as err:` raising `ComponentNotReady` / `DomainNotReady` with `from err`.
  </action>
  <verify>
    c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); sys.modules['codeprojectai'] = None; sys.modules['deepstack'] = None; sys.modules['compreface'] = None; import tns.components.codeprojectai as cp; import tns.components.deepstack as ds; import tns.components.compreface as cf; import tns.components.webserver.api.v1.compreface as api_cf; assert cp.CONFIG_SCHEMA and ds.CONFIG_SCHEMA and cf.CONFIG_SCHEMA and api_cf.ComprefaceAPIHandler; print('OK')"
  </verify>
  <done>
    `codeprojectai`, `deepstack`, `compreface`, and `webserver.api.v1.compreface` all import cleanly with simulated missing SDK modules (`sys.modules[...] = None`).
  </done>
</task>

<task type="auto">
  <name>Guard optional ML imports and paths in dlib, fastalpr, yolo, and tuning labels</name>
  <files>
    viseron/tns/components/dlib/face_recognition.py
    viseron/tns/domains/face_recognition/const.py
    viseron/tns/components/fastalpr/license_plate_recognition.py
    viseron/tns/components/yolo/object_detector.py
    viseron/tns/helpers/ultralytics_settings.py
    viseron/tns/components/webserver/api/v1/tuning/labels.py
  </files>
  <action>
    Guard optional local ML package imports and normalize paths:

    Steps:
    1. In `viseron/tns/domains/face_recognition/const.py` (line 25):
       - Import `os` and replace `DEFAULT_FACE_RECOGNITION_PATH = f"{CONFIG_DIR}/face_recognition/faces"` with `os.path.join(CONFIG_DIR, "face_recognition", "faces")`.
    2. In `viseron/tns/components/dlib/face_recognition.py`:
       - Remove top-level `from .predict import predict` and `from .train import train` (lines 15-16); import them lazily inside `setup()` and `FaceRecognition.face_recognition()` wrapped in `try ... except ImportError as err:` raising `DomainNotReady(f"Optional dependency missing for dlib ({err}); install dlib, face-recognition, Pillow, and scikit-learn") from err`.
    3. In `viseron/tns/components/fastalpr/license_plate_recognition.py`:
       - Move `from fast_alpr import ALPR` (line 11) inside `if TYPE_CHECKING:` and lazy-import it in `LicensePlateRecognition._get_alpr()` catching `ImportError` -> `DomainNotReady`.
       - In `DEVICE_PROVIDERS` / `_get_alpr()`, on Windows when `device == "auto"`, keep `None` (lets `onnxruntime` pick DirectML/CUDA/CPU automatically).
    4. In `viseron/tns/helpers/ultralytics_settings.py`:
       - Remove top-level `from ultralytics import settings` (line 5). Inside `set_ultralytics_settings()`, try `from ultralytics import settings`; if `ImportError`, log debug and return cleanly without raising!
    5. In `viseron/tns/components/yolo/object_detector.py`:
       - Move `from ultralytics import YOLO` and `from ultralytics.engine.results import Results` into `if TYPE_CHECKING:` and lazy-import `YOLO` inside `ObjectDetector.__init__` raising `DomainNotReady` on `ImportError`. Call `set_ultralytics_settings()` safely inside `ObjectDetector.__init__` before instantiating `YOLO(model)` (rather than at module import time).
    6. In `viseron/tns/components/webserver/api/v1/tuning/labels.py`:
       - Remove top-level `from ultralytics import YOLO` (line 6) and module-level `set_ultralytics_settings()` call (line 42).
       - Inside `_load_yolo_labels(model_path)`: call `set_ultralytics_settings()`, then `try: from ultralytics import YOLO` and handle `ImportError` alongside `(OSError, RuntimeError)` by logging warning and returning `None`.

    AVOID: Calling `set_ultralytics_settings()` at module top level in `labels.py` or `yolo/object_detector.py`, which breaks `/api/v1/tune` whenever `ultralytics`/`torch` is not installed.
    USE: Lazy `from ultralytics import YOLO` inside `_load_yolo_labels()` and `ObjectDetector.__init__`.
  </action>
  <verify>
    c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); sys.modules['ultralytics'] = None; sys.modules['fast_alpr'] = None; sys.modules['face_recognition'] = None; import tns.components.webserver.api.v1.tune as tune; import tns.components.dlib.face_recognition as df; import tns.components.fastalpr.license_plate_recognition as fa; import tns.components.yolo.object_detector as yo; assert tune.TuneAPIHandler and df.FaceRecognition and fa.LicensePlateRecognition and yo.ObjectDetector; print('OK')"
  </verify>
  <done>
    `webserver.api.v1.tune`, `dlib.face_recognition`, `fastalpr.license_plate_recognition`, and `yolo.object_detector` all import cleanly when `ultralytics`, `fast_alpr`, and `face_recognition` are absent, and `DEFAULT_FACE_RECOGNITION_PATH` uses native `os.path.join`.
  </done>
</task>

<task type="auto">
  <name>Add unit tests verifying optional AI dependency guards and tuning API resilience</name>
  <files>
    viseron/tests/components/test_ai_optional_imports.py
  </files>
  <action>
    Create `viseron/tests/components/test_ai_optional_imports.py` covering:
    1. Clean module import + `CONFIG_SCHEMA` access with `sys.modules` blocking `codeprojectai`, `deepstack`, `compreface`, `face_recognition`, `dlib`, `fast_alpr`, `ultralytics`.
    2. Runtime error handling:
       - `codeprojectai.setup()` and `deepstack.setup()` with `train: True` raise `ComponentNotReady` when SDK missing (and return `True` when `train: False`).
       - `compreface.face_recognition.CompreFaceService`, `dlib.face_recognition.setup`, `fastalpr.license_plate_recognition.LicensePlateRecognition`, and `yolo.object_detector.ObjectDetector` raise `DomainNotReady` when their optional package is absent.
    3. `webserver.api.v1.tune` (`TuneAPIHandler`) and `get_available_labels("yolo", {"model_path": "yolov8n.pt"})` do not raise `ModuleNotFoundError` when `ultralytics` is absent (`_load_yolo_labels` returns `None`), and `set_ultralytics_settings()` is a safe no-op without `ultralytics`.
    4. `DEFAULT_FACE_RECOGNITION_PATH` uses `os.path.join(CONFIG_DIR, "face_recognition", "faces")`.

    AVOID: Leaving mocked `None` entries in `sys.modules` after tests complete.
    USE: `monkeypatch.setitem(sys.modules, ...)` and `importlib.reload(...)` cleanly in isolated tests.
  </action>
  <verify>
    c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe viseron/tests/components/test_ai_optional_imports.py -v && c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe check --config viseron/pyproject.toml viseron/tns/components/codeprojectai/__init__.py viseron/tns/components/deepstack/__init__.py viseron/tns/components/compreface/face_recognition.py viseron/tns/components/dlib/face_recognition.py viseron/tns/domains/face_recognition/const.py viseron/tns/components/fastalpr/license_plate_recognition.py viseron/tns/components/yolo/object_detector.py viseron/tns/helpers/ultralytics_settings.py viseron/tns/components/webserver/api/v1/tuning/labels.py viseron/tests/components/test_ai_optional_imports.py && c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe format --check --config viseron/pyproject.toml viseron/tns/components/codeprojectai/__init__.py viseron/tns/components/deepstack/__init__.py viseron/tns/components/compreface/face_recognition.py viseron/tns/components/dlib/face_recognition.py viseron/tns/domains/face_recognition/const.py viseron/tns/components/fastalpr/license_plate_recognition.py viseron/tns/components/yolo/object_detector.py viseron/tns/helpers/ultralytics_settings.py viseron/tns/components/webserver/api/v1/tuning/labels.py viseron/tests/components/test_ai_optional_imports.py
  </verify>
  <done>
    All tests in `test_ai_optional_imports.py` pass on Windows and Ruff check + format check pass with zero errors.
  </done>
</task>

## Must-Haves
After all tasks complete, verify:
- [ ] `codeprojectai`, `deepstack`, `compreface`, `dlib`, `fastalpr`, `yolo`, and `webserver/api/v1/tune` import cleanly when optional packages are missing
- [ ] Missing optional packages produce `ComponentNotReady` or `DomainNotReady` during runtime setup rather than unhandled `ModuleNotFoundError` at import time
- [ ] `DEFAULT_FACE_RECOGNITION_PATH` uses `os.path.join`

## Success Criteria
- [ ] All tasks verified passing
- [ ] Must-haves confirmed
- [ ] No regressions in tuning or AI tests
