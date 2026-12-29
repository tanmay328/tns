"""How many cameras each AI model can handle on this PC, and which one fits."""

from __future__ import annotations

import logging
import statistics
import threading
import time
from typing import TYPE_CHECKING, Any, Final

from tns.helpers import accelerators
from tns.helpers.ai_models import (
    DEFAULT_MODEL,
    MODELS,
    YOLO_UNLOCKED,
    AiModel,
    checked_model_path,
    find_model,
)

from . import runtime

if TYPE_CHECKING:
    from collections.abc import Callable

LOGGER = logging.getLogger(__name__)

_PICTURES: Final = 25
# Live view and recording need the graphics chip too. With 4 and 8 fake cameras, all
# together got 78 to 85 % of what the time for a single picture would allow.
_USABLE_SHARE: Final = 0.8
COUNTING_FPS: Final = 5
SMOOTH_FPS: Final = 10
# A model is only suggested if it can still do more than this
_SPARE: Final = 1.25
_USUAL_PICTURES: Final = 4 * COUNTING_FPS
# The most accurate first
_BY_ACCURACY: Final = ("rfdetr_small", "rfdetr_nano", "dfine_small", "dfine_nano")

_MEASURING = threading.Lock()


def _milliseconds(model: AiModel, chip: Any, measured: dict[str, Any]) -> float | None:
    """Return the time for one picture, None if nobody knows it for this PC."""
    if measured.get("chip") == chip.key:
        value = measured.get("ms", {}).get(model.id)
        return float(value) if value else None
    if chip.kind == accelerators.KIND_INTEGRATED_GPU and not chip.is_untested:
        return model.reference_ms
    return None


def _cameras(milliseconds: float, fps: int) -> int:
    return int(_USABLE_SHARE * 1000 / milliseconds / fps)


def suggest(times: dict[str, float | None], needed: float) -> str:
    """Return the most accurate model that is fast enough for this PC."""
    wanted = max(needed, _USUAL_PICTURES) * _SPARE
    for name in _BY_ACCURACY:
        milliseconds = times.get(name)
        if milliseconds and _USABLE_SHARE * 1000 / milliseconds >= wanted:
            return name
    return DEFAULT_MODEL


def overview(
    device: str | None, measured: dict[str, Any], pictures_needed: float
) -> dict[str, Any]:
    """Return everything the settings page shows about the models."""
    chip = accelerators.device_for_free_models(device)
    times = {model.id: _milliseconds(model, chip, measured) for model in MODELS}
    best = suggest(times, pictures_needed)
    models = [
        {
            "id": model.id,
            "title": model.title,
            "summary": model.summary,
            "accuracy": model.accuracy,
            "speed": model.speed,
            "installed": find_model(model) is not None,
            "locked": False,
            "suggested": model.id == best,
            "ms": times[model.id],
            "cameras_counting": (
                _cameras(value, COUNTING_FPS) if (value := times[model.id]) else None
            ),
            "cameras_smooth": (
                _cameras(value, SMOOTH_FPS) if (value := times[model.id]) else None
            ),
        }
        for model in MODELS
    ]
    models.append(
        {
            "id": "yolov8n.pt",
            "title": "YOLO",
            "summary": "" if YOLO_UNLOCKED else "Licence needed",
            "accuracy": "Good",
            "speed": "Fast",
            "installed": True,
            "locked": not YOLO_UNLOCKED,
            "suggested": False,
            "ms": None,
            "cameras_counting": None,
            "cameras_smooth": None,
        }
    )
    return {
        "models": models,
        "chip": chip.name,
        "chip_untested": chip.is_untested,
        "measured": measured.get("chip") == chip.key,
        "measuring": _MEASURING.locked(),
    }


def start_measuring(
    device: str | None, save: Callable[[dict[str, Any]], None]
) -> bool:
    """Try all models in the background. Return False if that is already going on."""
    if not _MEASURING.acquire(blocking=False):
        return False

    def work() -> None:
        try:
            chip = accelerators.device_for_free_models(device)
            found = {
                model.id: milliseconds
                for model in MODELS
                if (milliseconds := _measure(model, chip)) is not None
            }
            save({"chip": chip.key, "ms": found})
        except Exception:  # noqa: BLE001
            LOGGER.exception("The AI models could not be measured")
        finally:
            _MEASURING.release()

    threading.Thread(target=work, name="ai_model_measuring", daemon=True).start()
    return True


def _measure(model: AiModel, chip: accelerators.InferenceDevice) -> float | None:
    """Return the usual time for one picture on a chip in milliseconds."""
    if find_model(model) is None:
        return None
    try:
        session = runtime.open_session(
            model, checked_model_path(model), chip, runtime.processor_threads(None)
        )
    except Exception as error:  # noqa: BLE001
        LOGGER.warning("%s does not run on %s: %s", model.title, chip.label, error)
        return None
    picture = runtime.test_picture()
    times = []
    for _number in range(_PICTURES):
        begin = time.perf_counter()
        session.run(runtime.prepare(model, picture))
        times.append((time.perf_counter() - begin) * 1000)
    return round(statistics.median(times), 1)
