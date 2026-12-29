"""Object detector with the free AI models."""

from __future__ import annotations

import logging
import threading
from typing import TYPE_CHECKING, Any

from tns.domains.object_detector import AbstractObjectDetector
from tns.domains.object_detector.detected_object import DetectedObject
from tns.exceptions import DomainNotReady
from tns.helpers.ai_models import DEFAULT_MODEL, get_model, label_of

from . import runtime
from .const import (
    COMPONENT,
    CONFIG_CPU_THREADS,
    CONFIG_DEVICE,
    CONFIG_MIN_CONFIDENCE,
    CONFIG_MODEL_PATH,
    CONFIG_OBJECT_DETECTOR,
    DEFAULT_CPU_THREADS,
)

if TYPE_CHECKING:
    import numpy as np

    from tns import TNS

LOGGER = logging.getLogger(__name__)

_LAST_STATUS: dict[str, Any] = {}


def setup(vis: TNS, config: dict[str, Any], identifier: str) -> bool:
    """Set up object detection for a camera."""
    ObjectDetector(vis, config, identifier)
    return True


def unload(_vis: TNS) -> None:
    """Unload the models."""
    runtime.release_all()


def _status_of(loaded: runtime.Runtime) -> dict[str, Any]:
    return {
        "model_path": loaded.model.id,
        "accelerator_tier": loaded.device.backend,
        "device": loaded.device.device,
        "half_precision": False,
        "status": loaded.status,
        "error": loaded.error,
        "holders": len(loaded.holders),
        "concurrency": 1,
        "started_at": loaded.started_at,
        "ready_at": loaded.ready_at,
    }


def get_warmup_status() -> dict[str, Any]:
    """Return what is loaded, in the form that the settings page knows from YOLO."""
    models = [_status_of(one) for one in runtime.loaded()]
    for wanted in ("warming_up", "ready", "failed"):
        for status in models:
            if status["status"] == wanted:
                _LAST_STATUS.update(status)
                return {**status, "active_models": models}
    return {"status": "idle", "model_path": None, **_LAST_STATUS, "active_models": []}


def trigger_warmup(
    model_name: str | None, device: str | None, cpu_threads: int | str | None
) -> dict[str, Any]:
    """Load a model in the background, so it is ready when the settings are saved."""
    model = get_model(model_name) or get_model(DEFAULT_MODEL)
    assert model is not None  # noqa: S101

    def load() -> None:
        try:
            runtime.acquire(model, device, cpu_threads, holder=runtime.UI_HOLDER)
        except Exception as error:  # noqa: BLE001
            LOGGER.warning("The AI model %s could not be loaded: %s", model.id, error)
            _LAST_STATUS.update(status="failed", model_path=model.id, error=str(error))

    _LAST_STATUS.clear()
    threading.Thread(target=load, name="ai_model_warmup", daemon=True).start()
    return {"active_models": [], "status": "warming_up", "model_path": model.id}


class ObjectDetector(AbstractObjectDetector):
    """Finds objects with D-FINE or RF-DETR."""

    def __init__(
        self, vis: TNS, config: dict[str, Any], camera_identifier: str
    ) -> None:
        super().__init__(
            vis, COMPONENT, config[CONFIG_OBJECT_DETECTOR], camera_identifier
        )
        model = get_model(self._config.get(CONFIG_MODEL_PATH)) or get_model(
            DEFAULT_MODEL
        )
        assert model is not None  # noqa: S101
        self._model = model
        self._least = float(self._config[CONFIG_MIN_CONFIDENCE])
        try:
            self._runtime: runtime.Runtime | None = runtime.acquire(
                model,
                self._config.get(CONFIG_DEVICE),
                self._config.get(CONFIG_CPU_THREADS, DEFAULT_CPU_THREADS),
                holder=id(self),
            )
        except Exception as error:
            raise DomainNotReady(str(error)) from error
        LOGGER.info(
            "AI of %s: %s on %s",
            camera_identifier,
            model.title,
            self._runtime.device.label,
        )

    @property
    def fell_back(self) -> str | None:
        """Return the graphics card that does not work, if there is one."""
        return self._runtime.fell_back if self._runtime else None

    def preprocess(self, frame: np.ndarray) -> np.ndarray:
        """Return the picture as it is, each model prepares its own."""
        return frame

    def return_objects(self, frame: np.ndarray) -> list[DetectedObject] | None:
        """Return the objects in a picture, None if there was no time for it."""
        loaded = self._runtime
        if loaded is None:
            return None
        found = loaded.detect(frame, self._least, self._active_frame_deadline)
        if found is None:
            LOGGER.debug("No time for a picture of %s", self._camera_identifier)
            return None
        width, height = self._camera.resolution
        objects = []
        for number, confidence, (x1, y1, x2, y2) in found:
            if (label := label_of(self._model, number)) is None:
                continue
            objects.append(
                DetectedObject(
                    label, confidence, x1, y1, x2, y2, (int(width), int(height))
                )
            )
        return objects

    def unload(self) -> None:
        """Unload the object detector."""
        super().unload()
        loaded, self._runtime = getattr(self, "_runtime", None), None
        runtime.release(loaded, id(self))
