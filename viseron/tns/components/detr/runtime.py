"""Loads a model once for all cameras and runs it on the best chip of the PC."""

from __future__ import annotations

import logging
import math
import os
import threading
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Final, Protocol

import cv2
import numpy as np

from tns.const import CONFIG_DIR
from tns.helpers import accelerators
from tns.helpers.ai_models import (
    MODELS_FOLDER,
    AiModel,
    checked_model_path,
    label_of,
)

from .const import DEFAULT_CPU_THREADS

if TYPE_CHECKING:
    from collections.abc import Callable

    from tns.helpers.accelerators import InferenceDevice

LOGGER = logging.getLogger(__name__)

_MEAN: Final = np.array([0.485, 0.456, 0.406], np.float32)
_DEVIATION: Final = np.array([0.229, 0.224, 0.225], np.float32)
_BOX_VALUES: Final = 4
# Two boxes with this much in common are one object. So is a box that lies this far
# inside a surer one. Chosen with two recorded hours and 136 people who cross a line.
_SAME_AREA: Final = 0.7
_INSIDE: Final = 0.9
# Weaker than this is never used, whatever the settings are
_LEAST_RAW: Final = 0.05
_WARM_UP_ROUNDS: Final = 2
UI_HOLDER: Final = "ui"

_Box = tuple[float, float, float, float]
# Number of the object, confidence, relative box
_Found = tuple[int, float, _Box]


# Where the stop sign of the test picture is
_SIGN: Final = (0.36, 0.16, 0.64, 0.53)
_SIGN_TOLERANCE: Final = 0.05


class WrongResultsError(Exception):
    """A chip runs the model, but the results are wrong."""


class Session(Protocol):
    """A loaded model on one chip."""

    def run(self, picture: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Return the scores (n, classes) and the boxes (n, 4)."""


def processor_threads(wanted: int | str | None) -> int:
    """Return how many threads the AI gets, so that live view keeps some."""
    cores = os.cpu_count() or 1
    if isinstance(wanted, int) and not isinstance(wanted, bool) and wanted >= 1:
        return min(wanted, cores)
    return max(1, min(4, cores // 2))


def _sorted_outputs(outputs: list[np.ndarray]) -> tuple[np.ndarray, np.ndarray]:
    boxes = next(value for value in outputs if value.shape[-1] == _BOX_VALUES)
    scores = next(value for value in outputs if value.shape[-1] != _BOX_VALUES)
    return scores[0], boxes[0]


class OpenVinoSession:
    """Intel graphics, and every processor."""

    def __init__(self, path: str, size: int, device: str, threads: int) -> None:
        import openvino as ov  # noqa: PLC0415

        core = ov.Core()
        options: dict[str, Any] = {"PERFORMANCE_HINT": "LATENCY"}
        if device == "CPU":
            options["INFERENCE_NUM_THREADS"] = threads
        else:
            # Building the program for a graphics chip takes long, so it is kept
            options["CACHE_DIR"] = os.path.join(
                CONFIG_DIR, "models", MODELS_FOLDER, "cache"
            )
        model = core.read_model(path)
        model.reshape({model.inputs[0].any_name: [1, 3, size, size]})
        self._request = core.compile_model(
            model, device, options
        ).create_infer_request()

    def run(self, picture: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Return the scores and the boxes."""
        return _sorted_outputs(list(self._request.infer([picture]).values()))


class OnnxSession:
    """NVIDIA and AMD cards."""

    def __init__(self, path: str, provider: str, number: int) -> None:
        import onnxruntime as ort  # noqa: PLC0415

        options = ort.SessionOptions()
        options.log_severity_level = 3
        if provider == accelerators.PROVIDER_DIRECTML:
            options.enable_mem_pattern = False
            options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        self._session = ort.InferenceSession(
            path, options, providers=[(provider, {"device_id": number})]
        )
        if provider not in self._session.get_providers():
            raise RuntimeError(f"{provider} does not work on this PC")
        self._input = self._session.get_inputs()[0].name

    def run(self, picture: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Return the scores and the boxes."""
        return _sorted_outputs(self._session.run(None, {self._input: picture}))


def test_picture() -> np.ndarray:
    """Draw a stop sign (RGB), which every model knows."""
    picture = np.zeros((480, 640, 3), np.uint8)
    picture[:] = (150, 190, 230)
    picture[330:] = (90, 130, 70)
    cv2.rectangle(picture, (312, 230), (328, 440), (130, 130, 130), -1)
    corners = [math.radians(22.5 + 45 * number) for number in range(8)]
    for radius, colour in ((95, (255, 255, 255)), (87, (200, 20, 30))):
        shape = [
            (320 + radius * math.cos(angle), 165 + radius * math.sin(angle))
            for angle in corners
        ]
        cv2.fillPoly(picture, [np.array(shape, np.int32)], colour)
    font = cv2.FONT_HERSHEY_DUPLEX
    cv2.putText(picture, "STOP", (253, 185), font, 1.9, (255, 255, 255), 5, cv2.LINE_AA)
    return picture


def finds_the_sign(model: AiModel, session: Session) -> bool:
    """Return if the results of a chip can be trusted.

    Some graphics cards run a model without any error, and what comes out is nonsense.
    Nobody would notice that nothing is detected.
    """
    scores, boxes = session.run(prepare(model, test_picture()))
    return any(
        label_of(model, number) == "stop sign"
        and all(abs(a - b) < _SIGN_TOLERANCE for a, b in zip(box, _SIGN, strict=True))
        for number, _confidence, box in read_results(model, scores, boxes, 0.6)
    )


def open_session(
    model: AiModel, path: str, device: InferenceDevice, threads: int
) -> Session:
    """Load a model on a chip and run it once, which also shows if it works."""
    session: Session
    if device.backend == accelerators.BACKEND_ONNX:
        session = OnnxSession(path, device.provider or "", device.number)
    else:
        session = OpenVinoSession(
            path, model.input_size, device.native_id or "CPU", threads
        )
    for _round in range(_WARM_UP_ROUNDS):
        works = finds_the_sign(model, session)
    if not works:
        raise WrongResultsError("it runs, but does not find what is in the picture")
    return session


def prepare(model: AiModel, frame: np.ndarray) -> np.ndarray:
    """Make a picture (RGB) what the model expects."""
    size = (model.input_size, model.input_size)
    picture = cv2.resize(frame, size, interpolation=cv2.INTER_LINEAR)
    values = picture.astype(np.float32) / 255.0
    if model.normalize:
        values = (values - _MEAN) / _DEVIATION
    return np.ascontiguousarray(values.transpose(2, 0, 1)[None])


def _is_double(box: _Box, surer: _Box) -> bool:
    width = min(box[2], surer[2]) - max(box[0], surer[0])
    height = min(box[3], surer[3]) - max(box[1], surer[1])
    if width <= 0 or height <= 0:
        return False
    shared = width * height
    one, other = ((b[2] - b[0]) * (b[3] - b[1]) for b in (box, surer))
    return (
        shared / (one + other - shared) > _SAME_AREA
        or shared / min(one, other) > _INSIDE
    )


def without_doubles(found: list[_Found]) -> list[_Found]:
    """Keep only the surest of several boxes for the same object."""
    kept: list[_Found] = []
    for number, confidence, box in sorted(found, key=lambda one: -one[1]):
        if not any(
            number == other and _is_double(box, surer) for other, _, surer in kept
        ):
            kept.append((number, confidence, box))
    return kept


def read_results(
    model: AiModel, scores: np.ndarray, boxes: np.ndarray, least: float
) -> list[_Found]:
    """Return number, confidence and relative box of everything that was found."""
    raw = 1.0 / (1.0 + np.exp(-scores.astype(np.float32)))
    numbers = raw.argmax(axis=1)
    best = raw[np.arange(len(raw)), numbers]
    confidence = model.confidence(best)
    found = []
    for index in np.flatnonzero((best >= _LEAST_RAW) & (confidence >= least)):
        x, y, width, height = (float(value) for value in boxes[index])
        x1, x2 = (min(max(x + side * width / 2, 0.0), 1.0) for side in (-1, 1))
        y1, y2 = (min(max(y + side * height / 2, 0.0), 1.0) for side in (-1, 1))
        if x2 > x1 and y2 > y1:
            found.append(
                (int(numbers[index]), float(confidence[index]), (x1, y1, x2, y2))
            )
    return without_doubles(found) if model.has_doubles else found


@dataclass
class Runtime:
    """One model on one chip, used by all cameras one after the other."""

    model: AiModel
    device: InferenceDevice
    threads: int
    session: Session | None = None
    # Why the processor does the work of the graphics card
    fell_back: str | None = None
    holders: set[int | str] = field(default_factory=set)
    status: str = "warming_up"
    error: str | None = None
    started_at: float = field(default_factory=time.time)
    ready_at: float | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock)
    ready: threading.Event = field(default_factory=threading.Event)

    def load(self) -> None:
        """Load the model, on the processor if the chip does not work."""
        try:
            path = checked_model_path(self.model)
            try:
                self.session = open_session(self.model, path, self.device, self.threads)
            except Exception as error:  # noqa: BLE001
                self._use_processor(path, error)
            self.status, self.ready_at = "ready", time.time()
        except Exception as error:
            self.status, self.error = "failed", str(error)
            raise
        finally:
            self.ready.set()

    def _use_processor(self, path: str, error: Exception) -> None:
        if self.device.is_processor:
            raise error
        LOGGER.warning(
            "The AI does not run on %s, the processor does it now: %s",
            self.device.label,
            error,
        )
        self.fell_back = self.device.name
        self.device = accelerators.processor()
        self.session = open_session(self.model, path, self.device, self.threads)

    def detect(
        self, frame: np.ndarray, least: float, until: float | None
    ) -> list[_Found] | None:
        """Return what is in a picture, or None if other cameras took too long."""
        picture = prepare(self.model, frame)
        wait = -1.0 if until is None else max(0.05, until - time.time())
        if not self._lock.acquire(timeout=wait):
            return None
        try:
            if self.session is None:
                return None
            try:
                scores, boxes = self.session.run(picture)
            except Exception as error:  # noqa: BLE001
                self._use_processor(checked_model_path(self.model), error)
                scores, boxes = self.session.run(picture)
            # They belong to the session and change with the next picture
            scores, boxes = scores.copy(), boxes.copy()
        finally:
            self._lock.release()
        return read_results(self.model, scores, boxes, least)


_Key = tuple[str, str, int]
_RUNTIMES: dict[_Key, Runtime] = {}
_RUNTIMES_LOCK = threading.Lock()


def acquire(
    model: AiModel,
    device: str | None,
    threads: int | str | None = DEFAULT_CPU_THREADS,
    *,
    holder: int | str,
    on_status: Callable[[], None] | None = None,
) -> Runtime:
    """Return the loaded model. The first one who asks loads it, the others wait."""
    chip = accelerators.device_for_free_models(device)
    count = processor_threads(threads)
    key = (model.id, chip.key, count)
    with _RUNTIMES_LOCK:
        runtime = _RUNTIMES.get(key)
        first = runtime is None
        if runtime is None:
            runtime = _RUNTIMES[key] = Runtime(model, chip, count)
        runtime.holders.add(holder)
        if holder != UI_HOLDER:
            runtime.holders.discard(UI_HOLDER)
    if on_status:
        on_status()
    try:
        if first:
            runtime.load()
        else:
            runtime.ready.wait()
            if runtime.status == "failed":
                raise RuntimeError(runtime.error)  # noqa: TRY301
    except Exception:
        release(runtime, holder)
        with _RUNTIMES_LOCK:
            if _RUNTIMES.get(key) is runtime:
                del _RUNTIMES[key]
        raise
    return runtime


def release(runtime: Runtime | None, holder: int | str) -> None:
    """Give a model back. The last one unloads it."""
    if runtime is None:
        return
    with _RUNTIMES_LOCK:
        runtime.holders.discard(holder)
        if runtime.holders:
            return
        for key, known in list(_RUNTIMES.items()):
            if known is runtime:
                del _RUNTIMES[key]
    runtime.session = None


def release_all() -> None:
    """Unload everything."""
    with _RUNTIMES_LOCK:
        runtimes = list(_RUNTIMES.values())
        _RUNTIMES.clear()
    for runtime in runtimes:
        runtime.holders.clear()
        runtime.session = None


def loaded() -> list[Runtime]:
    """Return the models that are loaded or on their way."""
    with _RUNTIMES_LOCK:
        return list(_RUNTIMES.values())
