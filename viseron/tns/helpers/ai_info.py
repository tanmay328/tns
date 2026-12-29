"""What the AI runs on, for the health page, the settings and the component page.

YOLO and its libraries are only touched if YOLO is really in use: they are not part of
an installation for customers, and loading them takes seconds.
"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING, Any

from tns.components.detr import runtime
from tns.components.detr.object_detector import get_warmup_status
from tns.helpers import accelerators

if TYPE_CHECKING:
    from tns import TNS

_YOLO_MODULE = "tns.components.yolo.object_detector"


def yolo_is_running() -> bool:
    """Return True if a camera uses YOLO right now."""
    module = sys.modules.get(_YOLO_MODULE)
    return bool(module and getattr(module, "_ACTIVE_RUNTIME_INFO", None))


def ai_status(vis: TNS | None) -> dict[str, Any]:
    """Return which model is loaded or on its way."""
    if yolo_is_running():
        from tns.components.yolo.object_detector import (  # noqa: PLC0415
            get_yolo_warmup_status,
        )

        return get_yolo_warmup_status(vis)
    return get_warmup_status()


def ai_accelerator_info() -> dict[str, Any]:
    """Return the chips of this PC and the one that the AI uses."""
    if yolo_is_running():
        from tns.components.yolo.object_detector import (  # noqa: PLC0415
            get_yolo_accelerator_info,
        )

        return get_yolo_accelerator_info()
    devices = accelerators.devices_for_free_models()
    loaded = [one for one in runtime.loaded() if one.status == "ready"]
    chip = loaded[0].device if loaded else devices[0]
    cards = [one for one in devices if one.provider == accelerators.PROVIDER_CUDA]
    return {
        "ai_accelerator": chip.backend,
        "device": chip.device,
        "device_name": chip.label,
        "half_precision": False,
        "model_path": loaded[0].model.id if loaded else None,
        "cuda_available": bool(cards),
        "openvino_available": True,
        "cuda_device_count": len(cards) or None,
        "cuda_device_name": cards[0].name if cards else None,
        "warmup_status": get_warmup_status()["status"],
        "inference_devices": [{**one.as_dict(), "label": one.label} for one in devices],
    }
