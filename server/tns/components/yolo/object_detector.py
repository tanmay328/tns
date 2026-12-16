"""YOLO object detector."""

from __future__ import annotations

import importlib
import importlib.util
import logging
import os
import sys
import threading
from typing import TYPE_CHECKING, Any, cast

import numpy as np

from tns.const import CONFIG_DIR
from tns.domains.object_detector import AbstractObjectDetector
from tns.domains.object_detector.detected_object import DetectedObject
from tns.exceptions import DomainNotReady
from tns.helpers.ultralytics_settings import set_ultralytics_settings

from .const import (
    COMPONENT,
    CONFIG_DEVICE,
    CONFIG_HALF_PRECISION,
    CONFIG_IOU,
    CONFIG_MIN_CONFIDENCE,
    CONFIG_MODEL_PATH,
    CONFIG_OBJECT_DETECTOR,
    DEFAULT_BUNDLED_MODEL_NAME,
    ENV_MODELS_DIR,
)

if TYPE_CHECKING:
    from ultralytics import YOLO as _YOLO  # noqa: F401
    from ultralytics.engine.results import Results

    from tns import TNS

LOGGER = logging.getLogger(__name__)

# Exposed at module scope for test monkeypatching; lazily imported in ObjectDetector.
YOLO: Any = None

_CPU_THREADS_LOCK = threading.Lock()
_CPU_THREADS_CONFIGURED = False
_RUNTIME_INFO_LOCK = threading.Lock()
_ACTIVE_RUNTIME_INFO: dict[int, dict[str, Any]] = {}


def _probe_cuda_available() -> bool:
    """Return True if PyTorch CUDA is importable and reports an available GPU."""
    try:
        import torch  # noqa: PLC0415
    except ImportError:
        return False

    try:
        cuda_mod = getattr(torch, "cuda", None)
        is_avail = getattr(cuda_mod, "is_available", None)
        return bool(callable(is_avail) and is_avail())
    except Exception:  # noqa: BLE001
        return False


def _probe_openvino_available() -> bool:
    """Return True if the optional OpenVINO runtime package is discoverable."""
    try:
        return importlib.util.find_spec("openvino") is not None
    except (ImportError, ValueError):
        return False


def _cuda_supports_fp16(torch_mod: Any) -> bool:
    """Return True when CUDA compute capability >= 5.3 (or unprobed mock)."""
    cuda_mod = getattr(torch_mod, "cuda", None)
    get_cap = getattr(cuda_mod, "get_device_capability", None)
    if callable(get_cap):
        try:
            cap = get_cap(0)
            if isinstance(cap, tuple) and len(cap) >= 1 and isinstance(cap[0], int):
                major = cap[0]
                minor = cap[1] if len(cap) > 1 and isinstance(cap[1], int) else 0
                return (major, minor) >= (5, 3)
        except Exception:  # noqa: BLE001
            return True
    return True


def _configure_cpu_threads() -> None:
    """Cap PyTorch CPU intra-op threads once so go2rtc and Tornado are never starved."""
    global _CPU_THREADS_CONFIGURED  # noqa: PLW0603
    with _CPU_THREADS_LOCK:
        if _CPU_THREADS_CONFIGURED:
            return
        try:
            import torch  # noqa: PLC0415
        except ImportError:
            return

        set_num_threads = getattr(torch, "set_num_threads", None)
        if callable(set_num_threads):
            target_threads = min(4, max(1, (os.cpu_count() or 4) // 2))
            try:
                set_num_threads(target_threads)
                LOGGER.debug(
                    "Configured PyTorch CPU thread cap to %d threads",
                    target_threads,
                )
            except (RuntimeError, OSError, AttributeError) as err:
                LOGGER.debug("Could not set PyTorch CPU thread cap: %s", err)
        _CPU_THREADS_CONFIGURED = True


def _candidate_model_search_dirs() -> list[str]:
    """Return ordered local offline bundle directories for YOLO model lookup."""
    dirs: list[str] = []

    env_models_dir = os.environ.get(ENV_MODELS_DIR, "").strip()
    if env_models_dir:
        dirs.append(os.path.join(env_models_dir, "yolo"))
        dirs.append(env_models_dir)

    env_config_dir = os.environ.get("TNS_CONFIG_DIR", "").strip()
    if env_config_dir:
        cfg_models_dir = os.path.join(env_config_dir, "models", "yolo")
        if cfg_models_dir not in dirs:
            dirs.append(cfg_models_dir)

    if CONFIG_DIR:
        cfg_models_dir = os.path.join(CONFIG_DIR, "models", "yolo")
        if cfg_models_dir not in dirs:
            dirs.append(cfg_models_dir)

    # Phase 6 offline installer & repository bundle locations
    tns_pkg_dir = os.path.dirname(os.path.abspath(__file__))
    tns_root = os.path.abspath(os.path.join(tns_pkg_dir, "..", ".."))
    app_root = os.path.abspath(os.path.join(tns_root, ".."))
    repo_root = os.path.abspath(os.path.join(app_root, ".."))
    exe_dir = os.path.dirname(os.path.abspath(sys.executable))

    for base_dir in (app_root, repo_root, tns_root, exe_dir):
        if base_dir:
            bundle_dir = os.path.join(base_dir, "models", "yolo")
            if bundle_dir not in dirs:
                dirs.append(bundle_dir)

    return dirs


def _find_openvino_model_dir(model_path: str) -> str | None:
    """Return '<stem>_openvino_model' dir next to model_path if present."""
    if not model_path:
        return None
    normalized = model_path.rstrip("/\\")
    if normalized.endswith("_openvino_model") and os.path.isdir(normalized):
        return normalized
    stem, _ext = os.path.splitext(normalized)
    if not stem:
        return None
    ov_dir = f"{stem}_openvino_model"
    if os.path.isdir(ov_dir):
        return ov_dir
    return None


def resolve_yolo_model_path(configured_path: str | None) -> str:
    """Resolve YOLO model path from offline bundle dirs before Ultralytics."""
    raw = configured_path.strip() if isinstance(configured_path, str) else ""
    model_name = raw or DEFAULT_BUNDLED_MODEL_NAME

    if os.path.isabs(model_name):
        if os.path.exists(model_name):
            return model_name
        return model_name

    search_dirs = _candidate_model_search_dirs()
    for base_dir in search_dirs:
        candidate = os.path.join(base_dir, model_name)
        if os.path.exists(candidate):
            return candidate

    if _probe_openvino_available():
        stem, _ext = os.path.splitext(model_name)
        if stem:
            ov_name = f"{stem}_openvino_model"
            for base_dir in search_dirs:
                candidate = os.path.join(base_dir, ov_name)
                if os.path.isdir(candidate):
                    return candidate

    return model_name


def resolve_yolo_runtime_tier(
    configured_device: str | None,
    resolved_model_path: str,
    half_precision: bool = False,
) -> tuple[str, str, bool]:
    """Resolve 3-tier YOLO acceleration ('cuda' -> 'openvino' -> bounded 'cpu').

    Returns:
        Tuple of ``(accelerator_tier, effective_device, use_half)``.
    """
    explicit = configured_device.strip() if isinstance(configured_device, str) else ""
    if explicit and explicit.lower() != "auto":
        lowered = explicit.lower()
        if lowered == "cpu":
            _configure_cpu_threads()
            return ("cpu", "cpu", False)
        if lowered.startswith("cuda") or lowered.isdigit():
            return ("cuda", explicit, bool(half_precision))
        if lowered.startswith("intel") or lowered == "openvino":
            return ("openvino", "cpu" if lowered == "openvino" else explicit, False)
        return (lowered, explicit, bool(half_precision))

    # Tier 1: NVIDIA CUDA GPU
    if _probe_cuda_available():
        use_half = True
        try:
            import torch  # noqa: PLC0415

            use_half = bool(half_precision) or _cuda_supports_fp16(torch)
        except ImportError:
            use_half = True
        return ("cuda", "cuda:0", use_half)

    # Tier 2: Intel OpenVINO exported model directory
    if _probe_openvino_available() and _find_openvino_model_dir(resolved_model_path):
        return ("openvino", "cpu", False)

    # Tier 3: Bounded-thread CPU fallback
    _configure_cpu_threads()
    return ("cpu", "cpu", False)


def get_yolo_accelerator_info() -> dict[str, Any]:
    """Return active and host-detected YOLO AI accelerator telemetry."""
    cuda_available = _probe_cuda_available()
    openvino_available = _probe_openvino_available()

    with _RUNTIME_INFO_LOCK:
        active = (
            dict(list(_ACTIVE_RUNTIME_INFO.values())[-1])
            if _ACTIVE_RUNTIME_INFO
            else None
        )

    if active is not None:
        return {
            "ai_accelerator": active["accelerator_tier"],
            "device": active["effective_device"],
            "half_precision": bool(active["use_half"]),
            "model_path": active["model_path"],
            "cuda_available": cuda_available,
            "openvino_available": openvino_available,
        }

    if cuda_available:
        detected_tier = "cuda"
        detected_device = "cuda:0"
    elif openvino_available and _find_openvino_model_dir(resolve_yolo_model_path(None)):
        detected_tier = "openvino"
        detected_device = "cpu"
    else:
        detected_tier = "cpu"
        detected_device = "cpu"

    return {
        "ai_accelerator": detected_tier,
        "device": detected_device,
        "half_precision": detected_tier == "cuda",
        "model_path": None,
        "cuda_available": cuda_available,
        "openvino_available": openvino_available,
    }


def setup(vis: TNS, config: dict[str, Any], identifier: str) -> bool:
    """Set up the YOLO object_detector domain."""
    ObjectDetector(vis, config, identifier)

    return True


class ObjectDetector(AbstractObjectDetector):
    """YOLO object detection."""

    def __init__(
        self, vis: TNS, config: dict[str, Any], camera_identifier: str
    ) -> None:
        super().__init__(
            vis, COMPONENT, config[CONFIG_OBJECT_DETECTOR], camera_identifier
        )

        set_ultralytics_settings()

        yolo_cls = YOLO
        if yolo_cls is None:
            try:
                from ultralytics import YOLO as ULTRALYTICS_YOLO  # noqa: N814, PLC0415
            except ImportError as error:
                LOGGER.error("Optional dependency 'ultralytics' missing: %s", error)
                raise DomainNotReady(
                    f"Optional dependency 'ultralytics' missing: {error}"
                ) from error
            yolo_cls = ULTRALYTICS_YOLO

        resolved_model_path = resolve_yolo_model_path(
            self._config.get(CONFIG_MODEL_PATH)
        )
        accelerator_tier, effective_device, use_half = resolve_yolo_runtime_tier(
            self._config.get(CONFIG_DEVICE),
            resolved_model_path,
            half_precision=bool(self._config.get(CONFIG_HALF_PRECISION, False)),
        )
        self._accelerator_tier = accelerator_tier
        self._effective_device = effective_device
        self._use_half = use_half

        model_to_load = resolved_model_path
        if accelerator_tier == "openvino":
            ov_dir = _find_openvino_model_dir(resolved_model_path)
            if ov_dir:
                model_to_load = ov_dir

        try:
            self._detector = yolo_cls(model_to_load)
        except Exception as error:
            LOGGER.error("YOLO model file not loaded: %s", error)
            raise DomainNotReady from error

        with _RUNTIME_INFO_LOCK:
            _ACTIVE_RUNTIME_INFO[id(self)] = {
                "accelerator_tier": accelerator_tier,
                "effective_device": effective_device,
                "use_half": use_half,
                "model_path": model_to_load,
            }

        LOGGER.info(
            "Loaded YOLO model: %s (tier=%s, device=%s, fp16=%s)",
            model_to_load,
            accelerator_tier,
            effective_device,
            use_half,
        )
        LOGGER.info(f"Labels: {self._detector.names}")

    def preprocess(self, frame: np.ndarray) -> np.ndarray:
        """Preprocess frame before detection."""
        return np.array(frame)

    def postprocess(self, results: list[Results]) -> list[DetectedObject]:
        """Return yolo detections as DetectedObject."""
        objects = []

        for result in results:
            if result.boxes is None or len(result.boxes) == 0:
                continue

            classes_names = result.names
            boxes = result.boxes

            for i in range(len(boxes)):  # pylint: disable=consider-using-enumerate
                box = boxes[i]
                cls = int(box.cls[0])
                [x1, y1, x2, y2] = box.xyxy[0]
                x1, y1, x2, y2 = int(x1), int(y1), int(x2), int(y2)
                objects.append(
                    DetectedObject.from_absolute(
                        label=classes_names[cls],
                        confidence=float(box.conf),
                        x1=x1,
                        y1=y1,
                        x2=x2,
                        y2=y2,
                        frame_res=self._camera.resolution,
                        model_res=cast("tuple[int, int]", result.orig_shape[::-1]),
                    )
                )
        return objects

    def return_objects(self, frame: np.ndarray) -> list[DetectedObject]:
        """Perform object detection."""
        try:
            results = self._detector.predict(
                frame,
                conf=self._config[CONFIG_MIN_CONFIDENCE],
                iou=self._config[CONFIG_IOU],
                quantize=(16 if self._use_half else 32),
                device=self._effective_device,
                verbose=False,
            )
        except ValueError as error:
            LOGGER.error(f"Error calling yolo prediction check yolo config: {error}")
            return []

        # predict() is typed as returning an iterator/list of Results or Tensor, but
        # with stream=False (default) and a non-embedding model it is a list[Results].
        return self.postprocess(cast("list[Results]", results))

    def unload(self) -> None:
        """Unload the object detector."""
        with _RUNTIME_INFO_LOCK:
            _ACTIVE_RUNTIME_INFO.pop(id(self), None)
        super().unload()
        del self._detector
