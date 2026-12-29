"""The AI models that TNS offers for object detection.

The four free ones have the Apache 2.0 licence, so TNS can be sold with them. YOLO needs
a paid licence for that and stays locked until there is one (DECISION-025).
"""

from __future__ import annotations

import hashlib
import os
import sys
import threading
from dataclasses import dataclass
from typing import Any, Final

from tns.const import CONFIG_DIR

# With a licence of Ultralytics, this is all there is to change
YOLO_UNLOCKED: Final = False

ENV_MODELS_DIR: Final = "TNS_MODELS_DIR"
MODELS_FOLDER: Final = "detr"
DEFAULT_MODEL: Final = "dfine_nano"

# What people set as confidence was chosen for YOLO. The limit of each model below is
# the value that means the same, found with a recorded hour of a busy door.
_REFERENCE_CONFIDENCE: Final = 0.35

_HUB: Final = "https://huggingface.co/onnx-community"


@dataclass(frozen=True)
class AiModel:
    """One model, with everything that TNS and the user have to know."""

    id: str
    title: str
    summary: str
    accuracy: str
    speed: str
    url: str
    sha256: str
    size: int
    input_size: int
    limit: float
    # Colours are shifted and scaled the way the model was trained
    normalize: bool
    # The numbers of the objects are those of the COCO dataset, with gaps
    coco_ids: bool
    # It often draws two boxes for one object, and somebody would count twice
    has_doubles: bool
    # Measured on an Intel Iris Xe (13th generation Core i5)
    reference_ms: float

    @property
    def filename(self) -> str:
        """Return the name of the file on the drive."""
        return f"{self.id}.onnx"

    def confidence(self, raw: Any) -> Any:
        """Translate the value of the model into the one that people set.

        Works for numbers and arrays.
        """
        low = raw * (_REFERENCE_CONFIDENCE / self.limit)
        high = _REFERENCE_CONFIDENCE + (raw - self.limit) * (
            (1.0 - _REFERENCE_CONFIDENCE) / (1.0 - self.limit)
        )
        above = raw >= self.limit
        return high * above + low * (1 - above)


MODELS: Final[tuple[AiModel, ...]] = (
    AiModel(
        id="dfine_nano",
        title="D-FINE nano",
        summary="Fast. The best choice for most PCs.",
        accuracy="Good",
        speed="Fast",
        url=(
            f"{_HUB}/dfine-nano-coco-ONNX/resolve/"
            "89df95b0e8575ff9879f13351bafe69bbe8e6823/onnx/model.onnx"
        ),
        sha256="f7febe9695cd6f71120abbeb0642d3d6b6c6bcc36f0ba1d79b66d302b5860814",
        size=15434994,
        input_size=640,
        limit=0.45,
        normalize=False,
        coco_ids=False,
        has_doubles=True,
        reference_ms=21.0,
    ),
    AiModel(
        id="dfine_small",
        title="D-FINE small",
        summary="Calmer: takes objects for people less often. About half as fast.",
        accuracy="Very good",
        speed="Medium",
        url=(
            f"{_HUB}/dfine_s_coco-ONNX/resolve/"
            "a3cf03147a9b86c78475139115c8ac142577352d/onnx/model.onnx"
        ),
        sha256="cd8a49a945feda6d28c6304ae8ae85c2759ba1d78a5a83a22c5ce8db82ef7238",
        size=41535197,
        input_size=640,
        limit=0.55,
        normalize=False,
        coco_ids=False,
        has_doubles=True,
        reference_ms=37.0,
    ),
    AiModel(
        id="rfdetr_nano",
        title="RF-DETR nano",
        summary=(
            "Hardly ever takes an object for a person. For few cameras or a good"
            " graphics card."
        ),
        accuracy="Very good",
        speed="Slow",
        url=(
            f"{_HUB}/rfdetr_nano-ONNX/resolve/"
            "eae21cee0687a91bcf9fa071605c48d7705d2d91/onnx/model.onnx"
        ),
        sha256="9cbac6b11ce34a03034e4d5a24cfac5f18632fd6761d1311dd640232088d7fee",
        size=108074865,
        input_size=384,
        limit=0.55,
        normalize=True,
        coco_ids=True,
        has_doubles=False,
        reference_ms=47.0,
    ),
    AiModel(
        id="rfdetr_small",
        title="RF-DETR small",
        summary="The most accurate, says its maker. Needs a strong graphics card.",
        accuracy="Excellent",
        speed="Very slow",
        url=(
            f"{_HUB}/rfdetr_small-ONNX/resolve/"
            "63463b68b200177d1fea7015f11f3cebb0ba4eeb/onnx/model.onnx"
        ),
        sha256="121cc1476a7b69d865ca4bdc2bca59a3239020d227e4c3f35a811bef81aeb7f1",
        size=114680416,
        input_size=512,
        limit=0.55,
        normalize=True,
        coco_ids=True,
        has_doubles=False,
        reference_ms=90.0,
    ),
)
_BY_ID: Final = {model.id: model for model in MODELS}


class ModelFileError(Exception):
    """A model is not on the drive, or its file is not the right one."""


def get_model(name: str | None) -> AiModel | None:
    """Return a free model, or None if the name belongs to something else."""
    return _BY_ID.get(str(name or "").strip())


def is_free_model(name: str | None) -> bool:
    """Return if TNS may be sold with this model."""
    return get_model(name) is not None


def model_folders() -> list[str]:
    """Return where models may be, the most important first. Nothing is downloaded."""
    folders: list[str] = []
    if chosen := os.environ.get(ENV_MODELS_DIR, "").strip():
        folders += [os.path.join(chosen, MODELS_FOLDER), chosen]
    folders.append(os.path.join(CONFIG_DIR, "models", MODELS_FOLDER))
    package = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for base in (
        os.path.dirname(package),
        os.path.dirname(os.path.dirname(package)),
        package,
        os.path.dirname(os.path.abspath(sys.executable)),
    ):
        folders.append(os.path.join(base, "models", MODELS_FOLDER))
    return list(dict.fromkeys(folders))


def find_model(model: AiModel) -> str | None:
    """Return the file of a model, or None if it is not on this PC."""
    for folder in model_folders():
        path = os.path.join(folder, model.filename)
        if os.path.isfile(path):
            return path
    return None


_CHECKED: dict[tuple[str, int, int], bool] = {}
_CHECKED_LOCK = threading.Lock()


def file_sha256(path: str) -> str:
    """Return the checksum of a file."""
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        while piece := file.read(1024 * 1024):
            digest.update(piece)
    return digest.hexdigest()


def checked_model_path(model: AiModel) -> str:
    """Return the file of a model that is the right one.

    Raises:
        ModelFileError: It is missing or damaged. The text is meant for people.
    """
    path = find_model(model)
    if path is None:
        raise ModelFileError(
            f"The file of the AI model {model.title} is missing"
            f" ({model.filename}). Install TNS again, or choose another model."
        )
    state = os.stat(path)
    key = (path, state.st_size, state.st_mtime_ns)
    with _CHECKED_LOCK:
        if key not in _CHECKED:
            _CHECKED[key] = (
                state.st_size == model.size and file_sha256(path) == model.sha256
            )
        if not _CHECKED[key]:
            raise ModelFileError(
                f"The file of the AI model {model.title} is damaged or not the right"
                f" one ({path}). Install TNS again, or choose another model."
            )
    return path


# In the order of the numbers that D-FINE uses, with the names that TNS always used
LABELS: Final[tuple[str, ...]] = tuple(
    """person|bicycle|car|motorcycle|airplane|bus|train|truck|boat|traffic light|
fire hydrant|stop sign|parking meter|bench|bird|cat|dog|horse|sheep|cow|elephant|bear|
zebra|giraffe|backpack|umbrella|handbag|tie|suitcase|frisbee|skis|snowboard|sports ball|
kite|baseball bat|baseball glove|skateboard|surfboard|tennis racket|bottle|wine glass|
cup|fork|knife|spoon|bowl|banana|apple|sandwich|orange|broccoli|carrot|hot dog|pizza|
donut|cake|chair|couch|potted plant|bed|dining table|toilet|tv|laptop|mouse|remote|
keyboard|cell phone|microwave|oven|toaster|sink|refrigerator|book|clock|vase|scissors|
teddy bear|hair drier|toothbrush""".replace("\n", "").split("|")
)
# COCO left these numbers out
_COCO_GAPS: Final = frozenset({12, 26, 29, 30, 45, 66, 68, 69, 71, 83, 91})
_COCO_IDS: Final = tuple(number for number in range(1, 91) if number not in _COCO_GAPS)
LABEL_OF_COCO_ID: Final = dict(zip(_COCO_IDS, LABELS, strict=True))


def label_of(model: AiModel, number: int) -> str | None:
    """Return the name of an object, or None for a number without a meaning."""
    if model.coco_ids:
        return LABEL_OF_COCO_ID.get(number)
    return LABELS[number] if 0 <= number < len(LABELS) else None
