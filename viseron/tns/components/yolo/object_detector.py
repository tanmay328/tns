"""YOLO object detector."""

from __future__ import annotations

from dataclasses import dataclass, field
import importlib
import importlib.util
import logging
import os
from queue import Empty, LifoQueue
import shutil
import sys
import threading
import time
from typing import TYPE_CHECKING, Any, cast

import numpy as np

from tns.const import CONFIG_DIR
from tns.domains.object_detector import AbstractObjectDetector
from tns.domains.object_detector.detected_object import DetectedObject
from tns.exceptions import DomainNotReady
from tns.helpers import accelerators
from tns.helpers.ultralytics_settings import set_ultralytics_settings

from .const import (
    COMPONENT,
    CONFIG_CPU_THREADS,
    CONFIG_DEVICE,
    CONFIG_HALF_PRECISION,
    CONFIG_INFERENCE_CONCURRENCY,
    CONFIG_IOU,
    CONFIG_MIN_CONFIDENCE,
    CONFIG_MODEL_PATH,
    CONFIG_OBJECT_DETECTOR,
    DEFAULT_BUNDLED_MODEL_NAME,
    DEFAULT_CPU_THREADS,
    DEFAULT_INFERENCE_CONCURRENCY,
    ENV_MODELS_DIR,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from ultralytics import YOLO as _YOLO  # noqa: F401
    from ultralytics.engine.results import Results

    from tns import TNS

LOGGER = logging.getLogger(__name__)

# Exposed at module scope for test monkeypatching; lazily imported in ObjectDetector.
YOLO: Any = None

_CPU_THREADS_LOCK = threading.Lock()
_CPU_THREADS_CONFIGURED = False
_LAST_CPU_THREADS: int | None = None
_RUNTIME_INFO_LOCK = threading.Lock()
_ACTIVE_RUNTIME_INFO: dict[int, dict[str, Any]] = {}
_MODEL_POOL_LOCK = threading.Lock()
_OPENVINO_EXPORT_LOCK = threading.Lock()
_OPENVINO_EXPORT_FAILED: set[str] = set()
_OPENVINO_SUFFIX = "_openvino_model"
_WARMUP_STATUS_KEY = "_warmup_status"
_MODEL_POOL_KEY = "_model_pool"
_UI_PREWARM_HOLDER = "_ui_prewarm"
_DEFAULT_WARMUP_WIDTH = 640
_DEFAULT_WARMUP_HEIGHT = 480
_MAX_WARMUP_DIM = 1920
_MIN_WARMUP_DIM = 16
_MIN_FRAME_RES_LEN = 2
_LATEST_WARMUP_STATUS: dict[str, Any] = {
    "status": "idle",
    "model_path": None,
    "device": None,
    "accelerator_tier": None,
    "half_precision": False,
    "error": None,
    "started_at": None,
    "ready_at": None,
    "active_models": [],
}

RuntimeKey = tuple[str, str, str, bool]


@dataclass
class _SharedYoloRuntime:
    """Shared refcounted YOLO runtime entry for one (model, tier, device, fp16) key."""

    key: RuntimeKey
    target_concurrency: int = 1
    primary_detector: Any = None
    slots: LifoQueue[Any] = field(default_factory=LifoQueue)
    total_slots: int = 0
    slot_creation_lock: threading.Lock = field(default_factory=threading.Lock)
    slot_factory: Callable[[], Any] | None = None
    holders: set[int | str] = field(default_factory=set)
    status: str = "warming_up"
    error: str | None = None
    load_error: BaseException | None = None
    warmup_event: threading.Event = field(default_factory=threading.Event)
    started_at: float = field(default_factory=time.time)
    ready_at: float | None = None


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


def _resolve_target_cpu_threads(cpu_threads: int | str | None) -> int:
    """Resolve requested cpu_threads ('auto' or positive integer) into an int >= 1."""
    if (
        isinstance(cpu_threads, int)
        and not isinstance(cpu_threads, bool)
        and cpu_threads >= 1
    ):
        return int(cpu_threads)
    if isinstance(cpu_threads, str):
        cleaned = cpu_threads.strip().lower()
        if cleaned and cleaned != "auto":
            try:
                parsed = int(cleaned)
                if parsed >= 1:
                    return parsed
            except ValueError:
                pass
    return min(4, max(1, (os.cpu_count() or 4) // 2))


def _configure_cpu_threads(cpu_threads: int | str | None = DEFAULT_CPU_THREADS) -> int:
    """Configure PyTorch CPU intra-op threads cleanly without redundant updates."""
    global _CPU_THREADS_CONFIGURED, _LAST_CPU_THREADS  # noqa: PLW0603
    target_threads = _resolve_target_cpu_threads(cpu_threads)
    with _CPU_THREADS_LOCK:
        if _CPU_THREADS_CONFIGURED and target_threads == _LAST_CPU_THREADS:
            return target_threads
        try:
            import torch  # noqa: PLC0415
        except ImportError:
            return target_threads

        set_num_threads = getattr(torch, "set_num_threads", None)
        if callable(set_num_threads):
            try:
                set_num_threads(target_threads)
                LOGGER.debug(
                    "Configured PyTorch CPU thread cap to %d threads",
                    target_threads,
                )
            except (RuntimeError, OSError, AttributeError) as err:
                LOGGER.debug("Could not set PyTorch CPU thread cap: %s", err)
        _CPU_THREADS_CONFIGURED = True
        _LAST_CPU_THREADS = target_threads
    return target_threads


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


def _locate_openvino_model_dir(model_path: str) -> str | None:
    """Return an existing OpenVINO IR dir for model_path (next to it or bundled)."""
    found = _find_openvino_model_dir(model_path)
    if found:
        return found
    normalized = (model_path or "").rstrip("/\\")
    stem = os.path.splitext(os.path.basename(normalized))[0]
    if not stem:
        return None
    for base_dir in _candidate_model_search_dirs():
        candidate = os.path.join(base_dir, f"{stem}{_OPENVINO_SUFFIX}")
        if os.path.isdir(candidate):
            return candidate
    return None


def _openvino_export_root(model_path: str) -> str:
    """Writable folder for exported IR: <config>/models/yolo, else beside the model."""
    if CONFIG_DIR:
        return os.path.join(CONFIG_DIR, "models", "yolo")
    return os.path.dirname(os.path.abspath(model_path)) or os.getcwd()


def _export_openvino_model(model_path: str) -> str | None:
    """Export a PyTorch YOLO model to OpenVINO IR once; None if impossible.

    Serialized process-wide so N cameras starting together export once. A failed
    export is remembered for the process so later cameras skip straight to the
    next tier instead of retrying a slow export.
    """
    if not str(model_path).lower().endswith(".pt"):
        return None
    with _OPENVINO_EXPORT_LOCK:
        existing = _locate_openvino_model_dir(model_path)
        if existing:
            return existing
        if model_path in _OPENVINO_EXPORT_FAILED:
            return None
        stem = os.path.splitext(os.path.basename(model_path))[0]
        target_root = _openvino_export_root(model_path)
        target = os.path.join(target_root, f"{stem}{_OPENVINO_SUFFIX}")
        started = time.monotonic()
        LOGGER.info("Exporting YOLO model %s to OpenVINO (one-time)", model_path)
        try:
            set_ultralytics_settings()
            exported = _resolve_yolo_class()(model_path).export(
                format="openvino", verbose=False
            )
            out_dir = str(exported)
            if os.path.isdir(out_dir):
                os.makedirs(target_root, exist_ok=True)
                if os.path.abspath(out_dir) != os.path.abspath(target):
                    if os.path.isdir(target):
                        shutil.rmtree(out_dir, ignore_errors=True)
                    else:
                        shutil.move(out_dir, target)
        except Exception as err:  # noqa: BLE001
            _OPENVINO_EXPORT_FAILED.add(model_path)
            LOGGER.warning(
                "OpenVINO export of %s failed, using the next accelerator tier: %s",
                model_path,
                err,
            )
            return None
        if not os.path.isdir(target):
            _OPENVINO_EXPORT_FAILED.add(model_path)
            LOGGER.warning(
                "OpenVINO export of %s produced no model folder (%s); "
                "using the next accelerator tier",
                model_path,
                out_dir,
            )
            return None
        LOGGER.info(
            "Exported OpenVINO model to %s in %.1fs",
            target,
            time.monotonic() - started,
        )
        return target


def _ensure_openvino_model(model_path: str) -> str | None:
    """Return an OpenVINO IR dir for model_path, exporting it when needed."""
    return _locate_openvino_model_dir(model_path) or _export_openvino_model(
        model_path
    )


def _resolve_openvino_target(
    requested: str | None,
) -> accelerators.InferenceDevice | None:
    """Pick the OpenVINO device: the requested one if present, else the best."""
    if requested:
        match = accelerators.find_openvino_device(requested)
        if match is not None:
            return match
        LOGGER.warning(
            "Requested OpenVINO device %r not found; using the best available",
            requested,
        )
    best = accelerators.best_inference_device(
        backends=(accelerators.BACKEND_OPENVINO,)
    )
    return best if best.backend == accelerators.BACKEND_OPENVINO else None


def _openvino_tier_or_cpu(
    requested: str | None,
    resolved_model_path: str,
    cpu_threads: int | str | None,
) -> tuple[str, str, bool]:
    target = _resolve_openvino_target(requested)
    if target is not None and _ensure_openvino_model(resolved_model_path):
        return ("openvino", target.device, False)
    _configure_cpu_threads(cpu_threads)
    return ("cpu", "cpu", False)


def _normalize_intel_device(lowered: str) -> str | None:
    """Map OpenVINO-style names (intel:gpu, GPU.1, npu, xpu:0) to Ultralytics."""
    name = lowered.removeprefix("intel:")
    if name in ("openvino", "auto", ""):
        return None
    if name.startswith(("gpu", "xpu")):
        index = "".join(ch for ch in name if ch.isdigit())
        return f"xpu:{index or 0}"
    if name.startswith("npu"):
        return "npu"
    return "cpu"


def resolve_yolo_runtime_tier(
    configured_device: str | None,
    resolved_model_path: str,
    half_precision: bool = False,
    cpu_threads: int | str | None = DEFAULT_CPU_THREADS,
) -> tuple[str, str, bool]:
    """Resolve YOLO acceleration to the best device present on this host.

    ``auto`` ranks CUDA > OpenVINO discrete GPU > integrated GPU > NPU >
    bounded PyTorch CPU (see ``tns.helpers.accelerators``). An
    explicit device is honored; OpenVINO tiers need an IR model, which is
    exported once on demand, and fall back to CPU if that is impossible.

    Returns:
        Tuple of ``(accelerator_tier, effective_device, use_half)``.
    """
    explicit = configured_device.strip() if isinstance(configured_device, str) else ""
    if explicit and explicit.lower() != "auto":
        lowered = explicit.lower()
        if lowered == "cpu":
            _configure_cpu_threads(cpu_threads)
            return ("cpu", "cpu", False)
        if lowered.startswith("cuda") or lowered.isdigit():
            return ("cuda", explicit, bool(half_precision))
        if lowered == "openvino" or lowered.startswith(
            ("intel", "xpu", "npu", "gpu.")
        ):
            if not _probe_openvino_available():
                LOGGER.warning(
                    "YOLO device %r needs OpenVINO, which is not installed; using CPU",
                    explicit,
                )
                _configure_cpu_threads(cpu_threads)
                return ("cpu", "cpu", False)
            return _openvino_tier_or_cpu(
                _normalize_intel_device(lowered), resolved_model_path, cpu_threads
            )
        return (lowered, explicit, bool(half_precision))

    best = accelerators.best_inference_device()

    if best.backend == accelerators.BACKEND_CUDA:
        use_half = True
        try:
            import torch  # noqa: PLC0415

            use_half = bool(half_precision) or _cuda_supports_fp16(torch)
        except ImportError:
            use_half = True
        return ("cuda", best.device, use_half)

    if best.backend == accelerators.BACKEND_OPENVINO:
        return _openvino_tier_or_cpu(best.device, resolved_model_path, cpu_threads)

    _configure_cpu_threads(cpu_threads)
    return ("cpu", "cpu", False)


def resolve_model_to_load(accelerator_tier: str, resolved_model_path: str) -> str:
    """Return the IR dir on the OpenVINO tier, else the resolved model path."""
    if accelerator_tier == "openvino":
        ov_dir = _locate_openvino_model_dir(resolved_model_path)
        if ov_dir:
            return ov_dir
    return resolved_model_path


def describe_inference_device(accelerator_tier: str, effective_device: str) -> str:
    """Human label for the device a runtime actually uses (health telemetry)."""
    if accelerator_tier == "openvino":
        dev = accelerators.find_openvino_device(effective_device)
        if dev is not None:
            return dev.label
    for dev in accelerators.probe_inference_devices():
        if dev.backend == accelerator_tier and dev.device == effective_device:
            return dev.label
    return f"{accelerator_tier} ({effective_device})"


def _probe_cuda_device_meta() -> tuple[int | None, str | None]:
    """Return (device_count, device_name) when CUDA is available."""
    try:
        import torch  # noqa: PLC0415

        cuda_mod = getattr(torch, "cuda", None)
        if cuda_mod is None or not bool(cuda_mod.is_available()):
            return None, None
        count = (
            int(cuda_mod.device_count())
            if callable(cuda_mod.device_count)
            else None
        )
        name = None
        get_name = getattr(cuda_mod, "get_device_name", None)
        if callable(get_name) and count:
            try:
                name = str(get_name(0))
            except Exception:  # noqa: BLE001
                name = None
        return count, name
    except Exception:  # noqa: BLE001
        return None, None


def _get_vis_yolo_store(vis: TNS | None) -> dict[str, Any]:
    """Return per-TNS component storage dictionary defensively."""
    if vis is None or not isinstance(getattr(vis, "data", None), dict):
        return {}
    comp_data = vis.data.get(COMPONENT)
    if not isinstance(comp_data, dict):
        comp_data = {}
        vis.data[COMPONENT] = comp_data
    return comp_data


def _get_model_pool(vis: TNS | None) -> dict[RuntimeKey, _SharedYoloRuntime]:
    """Return per-TNS shared YOLO model pool dictionary."""
    store = _get_vis_yolo_store(vis)
    pool = store.get(_MODEL_POOL_KEY)
    if not isinstance(pool, dict):
        pool = {}
        store[_MODEL_POOL_KEY] = pool
    return pool


def _set_warmup_status(
    vis: TNS | None,
    *,
    status: str,
    model_path: str | None = None,
    device: str | None = None,
    accelerator_tier: str | None = None,
    half_precision: bool = False,
    error: str | None = None,
    started_at: float | None = None,
    ready_at: float | None = None,
) -> None:
    """Update cached YOLO warmup status for UI telemetry."""
    payload = {
        "status": status,
        "model_path": model_path,
        "device": device,
        "accelerator_tier": accelerator_tier,
        "half_precision": bool(half_precision),
        "error": error,
        "started_at": started_at,
        "ready_at": ready_at,
    }
    store = _get_vis_yolo_store(vis)
    if store is not None:
        store[_WARMUP_STATUS_KEY] = dict(payload)
    with _RUNTIME_INFO_LOCK:
        _LATEST_WARMUP_STATUS.update(payload)


def get_yolo_warmup_status(vis: TNS | None = None) -> dict[str, Any]:
    """Return live YOLO warmup state ('idle' | 'warming_up' | 'ready' | 'failed')."""
    with _MODEL_POOL_LOCK:
        pool = _get_model_pool(vis) if vis is not None else {}
        entries = list(pool.values())
        active_models = [
            {
                "model_path": entry.key[0],
                "accelerator_tier": entry.key[1],
                "device": entry.key[2],
                "half_precision": bool(entry.key[3]),
                "status": entry.status,
                "error": entry.error,
                "holders": len(entry.holders),
                "concurrency": entry.target_concurrency,
                "ready_at": entry.ready_at,
            }
            for entry in entries
        ]
        warming_entry = next(
            (entry for entry in entries if entry.status == "warming_up"), None
        )
        ready_entry = next(
            (entry for entry in reversed(entries) if entry.status == "ready"), None
        )
        failed_entry = next(
            (entry for entry in reversed(entries) if entry.status == "failed"), None
        )

        chosen = warming_entry or ready_entry or failed_entry
        if chosen is not None:
            return {
                "status": chosen.status,
                "model_path": chosen.key[0],
                "accelerator_tier": chosen.key[1],
                "device": chosen.key[2],
                "half_precision": bool(chosen.key[3]),
                "error": chosen.error,
                "started_at": chosen.started_at,
                "ready_at": chosen.ready_at,
                "active_models": active_models,
            }

        store = _get_vis_yolo_store(vis)
        cached = store.get(_WARMUP_STATUS_KEY) if vis is not None else None
        if isinstance(cached, dict):
            return {**cached, "active_models": active_models}

    with _RUNTIME_INFO_LOCK:
        return {**_LATEST_WARMUP_STATUS, "active_models": []}


def _resolve_yolo_class() -> Any:
    """Return monkeypatched YOLO class or lazily import ultralytics.YOLO."""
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
    return yolo_cls


def _resolve_warmup_shape(frame_res: tuple[int, int] | None) -> tuple[int, int]:
    """Return valid bounded (height, width) dummy shape for YOLO model warmup."""
    if (
        isinstance(frame_res, tuple)
        and len(frame_res) >= _MIN_FRAME_RES_LEN
        and isinstance(frame_res[0], int)
        and isinstance(frame_res[1], int)
        and not isinstance(frame_res[0], bool)
        and not isinstance(frame_res[1], bool)
        and frame_res[0] >= _MIN_WARMUP_DIM
        and frame_res[1] >= _MIN_WARMUP_DIM
    ):
        width = min(int(frame_res[0]), _MAX_WARMUP_DIM)
        height = min(int(frame_res[1]), _MAX_WARMUP_DIM)
        return height, width
    return _DEFAULT_WARMUP_HEIGHT, _DEFAULT_WARMUP_WIDTH


def _warmup_yolo_detector(
    detector: Any,
    *,
    conf: float,
    iou: float,
    quantize: int,
    device: str,
    frame_res: tuple[int, int] | None = None,
) -> None:
    """Run a single dummy inference so Ultralytics fuses layers & warms kernels once."""
    predict_fn = getattr(detector, "predict", None)
    if not callable(predict_fn):
        return
    height, width = _resolve_warmup_shape(frame_res)
    dummy = np.zeros((height, width, 3), dtype=np.uint8)
    started = time.monotonic()
    try:
        predict_fn(
            dummy,
            conf=conf,
            iou=iou,
            quantize=quantize,
            device=device,
            verbose=False,
        )
        LOGGER.info(
            "Warmed up YOLO detector on %s (%dx%d) in %.2fs",
            device,
            width,
            height,
            time.monotonic() - started,
        )
    except Exception as err:  # noqa: BLE001
        LOGGER.debug("Non-fatal YOLO warmup skip on %s: %s", device, err)


def _acquire_shared_runtime(
    vis: TNS | None,
    *,
    key: RuntimeKey,
    holder_id: int | str,
    requested_concurrency: int,
    predict_conf: float,
    predict_iou: float,
    frame_res: tuple[int, int] | None = None,
) -> _SharedYoloRuntime:
    """Acquire or initialize a shared warmed YOLO runtime entry."""
    set_ultralytics_settings()
    yolo_cls = _resolve_yolo_class()
    model_to_load, accelerator_tier, effective_device, use_half = key
    quantize = 16 if use_half else 32
    is_real_holder = holder_id != _UI_PREWARM_HOLDER

    def _build_and_warmup_slot() -> Any:
        instance = yolo_cls(model_to_load)
        _warmup_yolo_detector(
            instance,
            conf=predict_conf,
            iou=predict_iou,
            quantize=quantize,
            device=effective_device,
            frame_res=frame_res,
        )
        return instance

    while True:
        wait_event: threading.Event | None = None
        creator = False
        with _MODEL_POOL_LOCK:
            pool = _get_model_pool(vis)
            if not is_real_holder:
                for old_key in list(pool.keys()):
                    if old_key != key:
                        old_entry = pool[old_key]
                        old_entry.holders.discard(_UI_PREWARM_HOLDER)
                        if not old_entry.holders and old_entry.status != "warming_up":
                            pool.pop(old_key, None)

            entry = pool.get(key)
            if entry is not None:
                entry.target_concurrency = max(
                    entry.target_concurrency, requested_concurrency
                )
                entry.holders.add(holder_id)
                if is_real_holder:
                    entry.holders.discard(_UI_PREWARM_HOLDER)
                if entry.status == "ready" and entry.primary_detector is not None:
                    _set_warmup_status(
                        vis,
                        status="ready",
                        model_path=model_to_load,
                        device=effective_device,
                        accelerator_tier=accelerator_tier,
                        half_precision=use_half,
                        started_at=entry.started_at,
                        ready_at=entry.ready_at,
                    )
                    return entry
                wait_event = entry.warmup_event
            else:
                entry = _SharedYoloRuntime(
                    key=key,
                    target_concurrency=max(1, requested_concurrency),
                    slot_factory=_build_and_warmup_slot,
                    holders={holder_id},
                    status="warming_up",
                )
                pool[key] = entry
                creator = True
                _set_warmup_status(
                    vis,
                    status="warming_up",
                    model_path=model_to_load,
                    device=effective_device,
                    accelerator_tier=accelerator_tier,
                    half_precision=use_half,
                    started_at=entry.started_at,
                )

        if not creator and wait_event is not None:
            wait_event.wait()
            with _MODEL_POOL_LOCK:
                if entry.status == "ready" and entry.primary_detector is not None:
                    return entry
                load_err = entry.load_error
                entry.holders.discard(holder_id)
                if not entry.holders:
                    pool = _get_model_pool(vis)
                    if pool.get(key) is entry:
                        pool.pop(key, None)
            if load_err is not None:
                raise DomainNotReady from load_err
            continue

        try:
            detector = _build_and_warmup_slot()
        except Exception as error:  # noqa: BLE001
            LOGGER.error("YOLO model file not loaded: %s", error)
            with _MODEL_POOL_LOCK:
                entry.status = "failed"
                entry.error = str(error)
                entry.load_error = error
                pool = _get_model_pool(vis)
                if pool.get(key) is entry:
                    pool.pop(key, None)
                _set_warmup_status(
                    vis,
                    status="failed",
                    model_path=model_to_load,
                    device=effective_device,
                    accelerator_tier=accelerator_tier,
                    half_precision=use_half,
                    error=str(error),
                    started_at=entry.started_at,
                )
                entry.warmup_event.set()
            raise DomainNotReady from error

        ready_ts = time.time()
        with _MODEL_POOL_LOCK:
            entry.primary_detector = detector
            entry.total_slots = 1
            entry.slots.put(detector)
            entry.status = "ready"
            entry.error = None
            entry.load_error = None
            entry.ready_at = ready_ts
            _set_warmup_status(
                vis,
                status="ready",
                model_path=model_to_load,
                device=effective_device,
                accelerator_tier=accelerator_tier,
                half_precision=use_half,
                started_at=entry.started_at,
                ready_at=ready_ts,
            )
            entry.warmup_event.set()
        return entry


def _release_shared_runtime(
    vis: TNS | None, entry: _SharedYoloRuntime | None, holder_id: int | str
) -> None:
    """Release a camera/prewarm holder from a shared YOLO runtime entry."""
    if entry is None:
        return
    with _MODEL_POOL_LOCK:
        entry.holders.discard(holder_id)
        if not entry.holders:
            pool = _get_model_pool(vis)
            if pool.get(entry.key) is entry:
                pool.pop(entry.key, None)
            while not entry.slots.empty():
                try:
                    entry.slots.get_nowait()
                except Empty:
                    break
            entry.primary_detector = None
            entry.total_slots = 0
            if not pool:
                _set_warmup_status(vis, status="idle")


def trigger_yolo_warmup(
    vis: TNS | None,
    *,
    model_path: str | None = None,
    device: str | None = None,
    half_precision: bool = False,
    inference_concurrency: int = DEFAULT_INFERENCE_CONCURRENCY,
    cpu_threads: int | str = DEFAULT_CPU_THREADS,
) -> dict[str, Any]:
    """Start non-blocking background YOLO model load + warmup for Settings UI."""
    resolved_model_path = resolve_yolo_model_path(model_path)
    accelerator_tier, effective_device, use_half = resolve_yolo_runtime_tier(
        device,
        resolved_model_path,
        half_precision=bool(half_precision),
        cpu_threads=cpu_threads,
    )
    model_to_load = resolve_model_to_load(accelerator_tier, resolved_model_path)

    key: RuntimeKey = (model_to_load, accelerator_tier, effective_device, use_half)
    with _MODEL_POOL_LOCK:
        pool = _get_model_pool(vis)
        existing = pool.get(key)
        if existing is not None:
            if existing.status == "ready":
                _set_warmup_status(
                    vis,
                    status="ready",
                    model_path=model_to_load,
                    device=effective_device,
                    accelerator_tier=accelerator_tier,
                    half_precision=use_half,
                    started_at=existing.started_at,
                    ready_at=existing.ready_at,
                )
                return get_yolo_warmup_status(vis)
            if existing.status == "warming_up":
                return get_yolo_warmup_status(vis)

        _set_warmup_status(
            vis,
            status="warming_up",
            model_path=model_to_load,
            device=effective_device,
            accelerator_tier=accelerator_tier,
            half_precision=use_half,
            started_at=time.time(),
        )

    def _run_background_warmup() -> None:
        try:
            _acquire_shared_runtime(
                vis,
                key=key,
                holder_id=_UI_PREWARM_HOLDER,
                requested_concurrency=max(1, int(inference_concurrency)),
                predict_conf=0.25,
                predict_iou=0.7,
                frame_res=(_DEFAULT_WARMUP_WIDTH, _DEFAULT_WARMUP_HEIGHT),
            )
        except Exception as err:  # noqa: BLE001
            LOGGER.warning("Background YOLO warmup failed: %s", err)

    thread = threading.Thread(
        target=_run_background_warmup,
        name="yolo_warmup",
        daemon=True,
    )
    thread.start()
    return get_yolo_warmup_status(vis)


def get_yolo_accelerator_info() -> dict[str, Any]:
    """Return active and host-detected YOLO AI accelerator telemetry."""
    cuda_available = _probe_cuda_available()
    openvino_available = _probe_openvino_available()
    cuda_count, cuda_name = (
        _probe_cuda_device_meta() if cuda_available else (None, None)
    )

    with _RUNTIME_INFO_LOCK:
        active = (
            dict(list(_ACTIVE_RUNTIME_INFO.values())[-1])
            if _ACTIVE_RUNTIME_INFO
            else None
        )
        warmup_status = dict(_LATEST_WARMUP_STATUS)

    base_meta = {
        "cuda_available": cuda_available,
        "openvino_available": openvino_available,
        "cuda_device_count": cuda_count,
        "cuda_device_name": cuda_name,
        "warmup_status": warmup_status.get("status", "idle"),
        "inference_devices": [
            {**dev.as_dict(), "label": dev.label}
            for dev in accelerators.probe_inference_devices()
        ],
    }

    if active is not None:
        return {
            "ai_accelerator": active["accelerator_tier"],
            "device": active["effective_device"],
            "device_name": active.get("device_name"),
            "half_precision": bool(active["use_half"]),
            "model_path": active["model_path"],
            "inference_concurrency": active.get(
                "inference_concurrency", DEFAULT_INFERENCE_CONCURRENCY
            ),
            "cpu_threads": active.get("cpu_threads", DEFAULT_CPU_THREADS),
            **base_meta,
        }

    best = accelerators.best_inference_device()
    detected_tier = best.backend
    detected_device = best.device

    return {
        "ai_accelerator": detected_tier,
        "device": detected_device,
        "device_name": best.label,
        "half_precision": detected_tier == "cuda",
        "model_path": None,
        "inference_concurrency": DEFAULT_INFERENCE_CONCURRENCY,
        "cpu_threads": DEFAULT_CPU_THREADS,
        **base_meta,
    }


def setup(vis: TNS, config: dict[str, Any], identifier: str) -> bool:
    """Set up the YOLO object_detector domain."""
    ObjectDetector(vis, config, identifier)

    return True


def unload(vis: TNS) -> None:
    """Unload all shared YOLO runtime pool entries for the component/domain."""
    with _MODEL_POOL_LOCK:
        pool = _get_model_pool(vis)
        released_ids: set[int] = set()
        for entry in pool.values():
            for holder in entry.holders:
                if isinstance(holder, int):
                    released_ids.add(holder)
            entry.holders.clear()
            while not entry.slots.empty():
                try:
                    entry.slots.get_nowait()
                except Empty:
                    break
            entry.primary_detector = None
            entry.total_slots = 0
        pool.clear()
        _set_warmup_status(vis, status="idle")

    if released_ids:
        with _RUNTIME_INFO_LOCK:
            for obj_id in released_ids:
                _ACTIVE_RUNTIME_INFO.pop(obj_id, None)


class ObjectDetector(AbstractObjectDetector):
    """YOLO object detection."""

    def __init__(
        self, vis: TNS, config: dict[str, Any], camera_identifier: str
    ) -> None:
        super().__init__(
            vis, COMPONENT, config[CONFIG_OBJECT_DETECTOR], camera_identifier
        )

        raw_concurrency = self._config.get(
            CONFIG_INFERENCE_CONCURRENCY, DEFAULT_INFERENCE_CONCURRENCY
        )
        inference_concurrency = (
            max(1, int(raw_concurrency))
            if isinstance(raw_concurrency, (int, float))
            and not isinstance(raw_concurrency, bool)
            else DEFAULT_INFERENCE_CONCURRENCY
        )
        raw_cpu_threads = self._config.get(CONFIG_CPU_THREADS, DEFAULT_CPU_THREADS)

        resolved_model_path = resolve_yolo_model_path(
            self._config.get(CONFIG_MODEL_PATH)
        )
        accelerator_tier, effective_device, use_half = resolve_yolo_runtime_tier(
            self._config.get(CONFIG_DEVICE),
            resolved_model_path,
            half_precision=bool(self._config.get(CONFIG_HALF_PRECISION, False)),
            cpu_threads=raw_cpu_threads,
        )
        self._accelerator_tier = accelerator_tier
        self._effective_device = effective_device
        self._use_half = use_half
        self._inference_concurrency = inference_concurrency
        self._cpu_threads = raw_cpu_threads

        model_to_load = resolve_model_to_load(accelerator_tier, resolved_model_path)
        device_name = describe_inference_device(accelerator_tier, effective_device)

        runtime_key: RuntimeKey = (
            model_to_load,
            accelerator_tier,
            effective_device,
            use_half,
        )
        frame_res = getattr(self._camera, "resolution", None)
        self._runtime_entry: _SharedYoloRuntime | None = _acquire_shared_runtime(
            self._vis,
            key=runtime_key,
            holder_id=id(self),
            requested_concurrency=inference_concurrency,
            predict_conf=self._config[CONFIG_MIN_CONFIDENCE],
            predict_iou=self._config[CONFIG_IOU],
            frame_res=frame_res if isinstance(frame_res, tuple) else None,
        )
        self._detector = self._runtime_entry.primary_detector

        with _RUNTIME_INFO_LOCK:
            _ACTIVE_RUNTIME_INFO[id(self)] = {
                "accelerator_tier": accelerator_tier,
                "effective_device": effective_device,
                "use_half": use_half,
                "model_path": model_to_load,
                "inference_concurrency": inference_concurrency,
                "cpu_threads": raw_cpu_threads,
                "device_name": device_name,
            }

        LOGGER.info(
            "Loaded YOLO model: %s (tier=%s, device=%s [%s], fp16=%s, concurrency=%d)",
            model_to_load,
            accelerator_tier,
            effective_device,
            device_name,
            use_half,
            inference_concurrency,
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

    def _run_predict(self, detector: Any, frame: np.ndarray) -> list[DetectedObject]:
        """Run YOLO prediction on one detector slot and postprocess results."""
        try:
            results = detector.predict(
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

        return self.postprocess(cast("list[Results]", results))

    def return_objects(self, frame: np.ndarray) -> list[DetectedObject] | None:
        """Perform object detection."""
        entry = getattr(self, "_runtime_entry", None)
        if entry is None or self._detector is not entry.primary_detector:
            return self._run_predict(self._detector, frame)

        slot: Any = None
        try:
            slot = entry.slots.get_nowait()
        except Empty:
            with entry.slot_creation_lock:
                if (
                    entry.total_slots < entry.target_concurrency
                    and entry.slot_factory is not None
                ):
                    try:
                        slot = entry.slot_factory()
                        entry.total_slots += 1
                    except Exception:  # noqa: BLE001
                        slot = None
            if slot is None:
                deadline = getattr(self, "_active_frame_deadline", None)
                if deadline is not None:
                    remaining = max(0.05, deadline - time.time())
                    try:
                        slot = entry.slots.get(timeout=remaining)
                    except Empty:
                        LOGGER.debug(
                            "Skipped YOLO inference for %s: slot busy past "
                            "max_frame_age",
                            self._camera_identifier,
                        )
                        return None
                else:
                    slot = entry.slots.get()

        try:
            return self._run_predict(slot, frame)
        finally:
            entry.slots.put(slot)

    def unload(self) -> None:
        """Unload the object detector."""
        with _RUNTIME_INFO_LOCK:
            _ACTIVE_RUNTIME_INFO.pop(id(self), None)
        super().unload()
        entry = getattr(self, "_runtime_entry", None)
        self._runtime_entry = None
        self._detector = None
        _release_shared_runtime(getattr(self, "_vis", None), entry, id(self))
