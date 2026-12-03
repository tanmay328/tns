---
phase: 3
plan: 3
completed_at: 2026-12-03T16:59:00+05:30
---

# Summary: Optional-Dependency Guards for External AI, Face/LPR/YOLO & Tuning APIs

## Results
- 3/3 tasks completed across `viseron/` (`2a2f3833`, `a78c9d3e`, `f3341d3d`)
- All Task 1–3 verification commands, Ruff lint/format checks (10/10 files), and AI optional-import & regression tests (`41 passed`) passed on Windows (`Python 3.12.1`)

## Tasks Completed
| Task | Description | Commit | Status |
|------|-------------|--------|--------|
| 1 | Guard optional SDK imports in CodeProject.AI, DeepStack, and CompreFace | `2a2f3833` | ✅ |
| 2 | Guard optional ML imports and normalize face recognition path (`dlib`, `fastalpr`, `yolo`, `ultralytics_settings`, `tuning/labels`, `face_recognition/const`) | `a78c9d3e` | ✅ |
| 3 | Add unit tests verifying optional AI dependency guards and tuning API resilience | `f3341d3d` | ✅ |

## Deviations Applied
- **[Rule 1 - Bug / Lint]** Fixed two Ruff `N811` (`Constant ... imported as non-constant`) errors present in the resumed partial edits (`tns/components/fastalpr/license_plate_recognition.py` using `from fast_alpr import ALPR as FAST_ALPR` and `tns/components/yolo/object_detector.py` using `from ultralytics import YOLO as ULTRALYTICS_YOLO` with `# noqa: N814, PLC0415`).

## Files Changed
- `viseron/tns/components/codeprojectai/__init__.py` — Lazy-imported `CodeProjectAITrain` in `setup()` when `train=True`, raising `ComponentNotReady` on `ImportError` (Task 1, `2a2f3833`).
- `viseron/tns/components/deepstack/__init__.py` — Lazy-imported `DeepstackTrain` in `setup()` when `train=True`, raising `ComponentNotReady` on `ImportError` (Task 1, `2a2f3833`).
- `viseron/tns/components/compreface/face_recognition.py` — Moved `CompreFace` import under `if TYPE_CHECKING:` and lazy-imported in `CompreFaceService.__init__`, raising `DomainNotReady` on `ImportError` (Task 1, `2a2f3833`).
- `viseron/tns/domains/face_recognition/const.py` — Normalized `DEFAULT_FACE_RECOGNITION_PATH` to `os.path.join(CONFIG_DIR, "face_recognition", "faces")` (Task 2, `a78c9d3e`).
- `viseron/tns/components/dlib/face_recognition.py` — Removed top-level `.predict`/`.train` imports and lazy-imported them in `setup()` and `FaceRecognition.face_recognition()`, raising `DomainNotReady` on `ImportError` (Task 2, `a78c9d3e`).
- `viseron/tns/components/fastalpr/license_plate_recognition.py` — Moved `fast_alpr.ALPR` import under `if TYPE_CHECKING:`, exposed module-level `ALPR: Any = None` for test patching, lazy-imported `ALPR` in `_get_alpr()` raising `DomainNotReady` on `ImportError`, and set `DEVICE_PROVIDERS["auto"] = None` (Task 2, `a78c9d3e`).
- `viseron/tns/helpers/ultralytics_settings.py` — Lazy-imported `ultralytics.settings` in `set_ultralytics_settings()` so missing `ultralytics` logs debug and returns cleanly (Task 2, `a78c9d3e`).
- `viseron/tns/components/yolo/object_detector.py` — Moved `ultralytics` imports under `if TYPE_CHECKING:`, exposed `YOLO: Any = None` for test patching, moved `set_ultralytics_settings()` and lazy `YOLO` import into `ObjectDetector.__init__`, raising `DomainNotReady` on `ImportError` (Task 2, `a78c9d3e`).
- `viseron/tns/components/webserver/api/v1/tuning/labels.py` — Removed top-level `ultralytics` import and module-level `set_ultralytics_settings()` call; moved both into `_load_yolo_labels()` and caught `ImportError` alongside `(OSError, RuntimeError)` returning `None` (Task 2, `a78c9d3e`).
- `viseron/tests/components/test_ai_optional_imports.py` — Added 10 unit tests covering blocked optional module imports, `ComponentNotReady`/`DomainNotReady` runtime failures, `TuneAPIHandler`/`get_available_labels`/`set_ultralytics_settings` resilience, and `DEFAULT_FACE_RECOGNITION_PATH` normalization (Task 3, `f3341d3d`).

## Verification
- Task 2 import check (`sys.modules['ultralytics'] = None; sys.modules['fast_alpr'] = None; sys.modules['face_recognition'] = None` -> import `tune`, `dlib.face_recognition`, `fastalpr.license_plate_recognition`, `yolo.object_detector`): ✅ `OK`
- `pytest viseron/tests/components/test_ai_optional_imports.py -v`: ✅ `10 passed in 2.31s`
- Combined AI regression run (`test_ai_optional_imports.py`, `codeprojectai/test_object_detector.py`, `deepstack/test_face_recognition.py`, `fastalpr/test_license_plate_recognition.py`, `yolo/test_object_detector.py`): ✅ `41 passed in 12.86s`
- `ruff check --config viseron/pyproject.toml` on all 10 modified/added files: ✅ `All checks passed!`
- `ruff format --check --config viseron/pyproject.toml` on all 10 modified/added files: ✅ `10 files already formatted`

## Deferred
- Pre-existing Windows storage tier validation failure observed when running `viseron/tests/components/webserver/api/v1/test_tune.py` (`24 failed` in `TestTuneAPIHandler.setUp` -> `setup_tns` -> `storage.recorder: The /segments folder does not exist. Please mount it to the container.`). Out of scope for Plan 3.3 (addressed by storage tier path adaptation in Plan 3.5).
