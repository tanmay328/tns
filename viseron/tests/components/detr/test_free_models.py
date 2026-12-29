"""The four free AI models: files, results, chips that fail, and many cameras."""

from __future__ import annotations

import os
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from tns.components.detr import measure, runtime
from tns.components.detr.object_detector import ObjectDetector
from tns.exceptions import DomainNotReady
from tns.helpers import accelerators, ai_models
from tns.helpers.ai_models import (
    LABELS,
    MODELS,
    ModelFileError,
    checked_model_path,
    get_model,
    label_of,
)

CARD = accelerators.InferenceDevice(
    accelerators.BACKEND_ONNX,
    "dml:0",
    accelerators.KIND_DISCRETE_GPU,
    "Test card",
    0,
    "0",
    accelerators.PROVIDER_DIRECTML,
)
SIGN = (0.36, 0.16, 0.64, 0.53)


def _number_of(model: ai_models.AiModel, label: str) -> int:
    return next(number for number in range(100) if label_of(model, number) == label)


class _Session:
    """Finds what it is told to, like a model would answer."""

    def __init__(self, model, label="stop sign", box=SIGN, raw=0.95) -> None:
        self.model, self.label, self.box, self.raw = model, label, box, raw
        self.runs = self.at_once = self.most_at_once = 0
        self.fails = False

    def run(self, picture):
        self.at_once += 1
        self.most_at_once = max(self.most_at_once, self.at_once)
        time.sleep(0.002)
        self.runs += 1
        self.at_once -= 1
        if self.fails:
            raise RuntimeError("card was removed")
        assert picture.shape == (1, 3, self.model.input_size, self.model.input_size)
        scores = np.full((3, 92), -9.0, np.float32)
        scores[1, _number_of(self.model, self.label)] = np.log(
            self.raw / (1 - self.raw)
        )
        x1, y1, x2, y2 = self.box
        boxes = np.zeros((3, 4), np.float32)
        boxes[1] = ((x1 + x2) / 2, (y1 + y2) / 2, x2 - x1, y2 - y1)
        return scores, boxes


@pytest.fixture(autouse=True)
def fixture_nothing_loaded():
    """Start and end without a loaded model."""
    runtime.release_all()
    yield
    runtime.release_all()


@pytest.fixture(name="chips")
def fixture_chips(monkeypatch: pytest.MonkeyPatch) -> dict:
    """A PC with a card and a processor, and what the models do on them."""
    sessions: dict = {}

    def opened(model, _path, device, _threads):
        session = sessions.setdefault(device.key, _Session(model))
        if isinstance(session, Exception):
            raise session
        if not runtime.finds_the_sign(model, session):
            raise runtime.WrongResultsError("wrong")
        return session

    monkeypatch.setattr(runtime, "open_session", opened)
    monkeypatch.setattr(runtime, "checked_model_path", lambda model: model.filename)
    monkeypatch.setattr(accelerators, "device_for_free_models", lambda _wanted: CARD)
    return sessions


@pytest.mark.parametrize("model", MODELS, ids=lambda model: model.id)
def test_confidence_means_the_same_for_every_model(model) -> None:
    """The limit of a model is what the tripwire calls 0.35."""
    values = np.array([0.0, model.limit, 1.0])
    assert model.confidence(values).tolist() == pytest.approx([0.0, 0.35, 1.0])
    rising = model.confidence(np.linspace(0, 1, 200))
    assert (np.diff(rising) > 0).all()


def test_one_person_is_one_box() -> None:
    """D-FINE draws several boxes for one object, and two people stay two."""
    surest = (0, 0.9, (0.4, 0.2, 0.5, 0.6))
    beside = (0, 0.8, (0.46, 0.2, 0.56, 0.6))
    other_kind = (24, 0.5, (0.41, 0.25, 0.45, 0.35))
    doubles = [(0, 0.6, (0.4, 0.21, 0.5, 0.62)), (0, 0.4, (0.41, 0.2, 0.49, 0.4))]
    found = runtime.without_doubles([*doubles, beside, other_kind, surest])
    assert found == [surest, beside, other_kind]
    assert runtime.without_doubles([]) == []
    draws_doubles = [one.id for one in MODELS if one.has_doubles]
    assert draws_doubles == ["dfine_nano", "dfine_small"]


@pytest.mark.parametrize("name", ["dfine_nano", "rfdetr_nano"])
def test_doubles_are_removed_where_a_model_draws_them(name) -> None:
    """RF-DETR draws hardly any, and removing them would only lose people."""
    model = get_model(name)
    scores = np.full((2, 91 if model.coco_ids else 80), -9.0, np.float32)
    scores[:, _number_of(model, "person")] = (3.0, 2.0)
    boxes = np.array([[0.5, 0.5, 0.2, 0.6], [0.5, 0.4, 0.18, 0.3]], np.float32)
    found = runtime.read_results(model, scores, boxes, 0.25)
    assert len(found) == (1 if model.has_doubles else 2)


def test_names_of_the_objects() -> None:
    """All models use the names that are in the settings of people."""
    assert len(LABELS) == len(set(LABELS)) == 80
    nano, detr = get_model("dfine_nano"), get_model("rfdetr_nano")
    for label in ("person", "car", "dog", "tv", "toothbrush", "stop sign"):
        assert label_of(nano, _number_of(nano, label)) == label
        assert label_of(detr, _number_of(detr, label)) == label
    assert _number_of(nano, "person") == 0
    assert _number_of(detr, "person") == 1
    # The numbers COCO left out, and numbers that do not exist
    assert label_of(detr, 12) is label_of(detr, 0) is label_of(nano, 80) is None


def test_missing_and_damaged_files(tmp_path, monkeypatch) -> None:
    """Both are told in words that help, and a repaired file works at once."""
    model = get_model("dfine_nano")
    good = b"model"
    small = SimpleNamespace(
        **{
            **vars(model),
            "filename": model.filename,
            "size": len(good),
            "sha256": __import__("hashlib").sha256(good).hexdigest(),
        }
    )
    monkeypatch.setattr(ai_models, "model_folders", lambda: [str(tmp_path)])
    with pytest.raises(ModelFileError, match="D-FINE nano is missing"):
        checked_model_path(small)
    path = tmp_path / model.filename
    path.write_bytes(b"wrong")
    with pytest.raises(ModelFileError, match="damaged"):
        checked_model_path(small)
    path.write_bytes(good)
    os.utime(path, (1, 1))
    assert checked_model_path(small) == str(path)


def test_only_folders_of_this_pc_are_used(monkeypatch, tmp_path) -> None:
    """The offline installer can bring the models along."""
    monkeypatch.setenv(ai_models.ENV_MODELS_DIR, str(tmp_path))
    folders = ai_models.model_folders()
    assert folders[0] == os.path.join(str(tmp_path), "detr")
    assert len(folders) == len(set(folders))


@pytest.mark.parametrize("model", MODELS, ids=lambda model: model.id)
def test_a_card_that_works(chips, model) -> None:
    """The box and the confidence arrive as they should."""
    loaded = runtime.acquire(model, None, holder=1)
    assert loaded.fell_back is None
    ((number, confidence, box),) = loaded.detect(
        np.zeros((720, 1280, 3), np.uint8), 0.25, None
    )
    assert label_of(model, number) == "stop sign"
    assert confidence == pytest.approx(float(model.confidence(0.95)), abs=0.01)
    assert box == pytest.approx(SIGN, abs=0.001)
    assert list(chips) == [CARD.key]


@pytest.mark.parametrize(
    "fault",
    [
        RuntimeError("no driver"),
        _Session(get_model("dfine_nano"), label="person"),
        _Session(get_model("dfine_nano"), box=(0.0, 0.0, 0.2, 0.2)),
        _Session(get_model("dfine_nano"), raw=0.02),
    ],
    ids=["error", "wrong object", "wrong place", "finds nothing"],
)
def test_the_processor_takes_over(chips, fault) -> None:
    """A card can fail, or run without an error and give nonsense."""
    chips[CARD.key] = fault
    loaded = runtime.acquire(get_model("dfine_nano"), None, holder=1)
    assert loaded.fell_back == "Test card"
    assert loaded.device.is_processor
    assert loaded.detect(np.zeros((9, 9, 3), np.uint8), 0.25, None)


def test_a_card_fails_while_it_runs(chips) -> None:
    """The picture is not lost, and the next ones go to the processor."""
    loaded = runtime.acquire(get_model("dfine_nano"), None, holder=1)
    chips[CARD.key].fails = True
    assert loaded.detect(np.zeros((9, 9, 3), np.uint8), 0.25, None)
    assert loaded.fell_back == "Test card"


def test_the_processor_fails_too(chips) -> None:
    """The error reaches everybody who waited, and the next try starts again."""
    chips[CARD.key] = RuntimeError("no driver")
    chips[accelerators.processor().key] = RuntimeError("no memory")
    for holder in (1, 2):
        with pytest.raises(RuntimeError):
            runtime.acquire(get_model("dfine_nano"), None, holder=holder)
    assert runtime.loaded() == []


def test_many_cameras_share_one_model(chips) -> None:
    """Sixteen cameras start together. One goes, and the others go on."""
    model = get_model("dfine_nano")
    found, frame = [], np.zeros((36, 64, 3), np.uint8)

    def camera(number: int) -> None:
        loaded = runtime.acquire(model, None, holder=number)
        found.extend(bool(loaded.detect(frame, 0.25, None)) for _ in range(5))

    threads = [threading.Thread(target=camera, args=(n,)) for n in range(16)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert found == [True] * 80
    assert chips[CARD.key].most_at_once == 1
    (loaded,) = runtime.loaded()
    for number in range(15):
        runtime.release(loaded, number)
    assert loaded.detect(frame, 0.25, None)
    runtime.release(loaded, 15)
    assert runtime.loaded() == []
    assert loaded.detect(frame, 0.25, None) is None


@pytest.mark.usefixtures("chips")
def test_a_picture_that_is_too_old_is_left_out() -> None:
    """A slow model does not make all cameras late."""
    loaded = runtime.acquire(get_model("dfine_nano"), None, holder=1)
    with loaded._lock:
        frame = np.zeros((9, 9, 3), np.uint8)
        assert loaded.detect(frame, 0.25, time.time() - 1) is None


def test_missing_model_tells_the_camera_why(monkeypatch) -> None:
    """The text ends in an alert."""

    def missing(*_args, **_kwargs):
        raise ModelFileError("The file of the AI model D-FINE nano is missing")

    monkeypatch.setattr(runtime, "acquire", missing)
    monkeypatch.setattr(
        "tns.domains.object_detector.AbstractObjectDetector.__init__",
        lambda self, _vis, _component, config, _cam: setattr(self, "_config", config),
    )
    config = {"object_detector": {"min_confidence": 0.25, "cameras": {"gate": {}}}}
    with pytest.raises(DomainNotReady, match="is missing"):
        ObjectDetector(None, config, "gate")


def test_the_test_picture_is_always_the_same() -> None:
    """The self-check depends on it."""
    assert (runtime.test_picture() == runtime.test_picture()).all()


@pytest.mark.parametrize(
    ("times", "needed", "best"),
    [
        # This laptop
        ({"dfine_nano": 21, "dfine_small": 37, "rfdetr_nano": 47}, 10, "dfine_nano"),
        # A strong card
        ({"dfine_nano": 3, "rfdetr_nano": 5, "rfdetr_small": 8}, 40, "rfdetr_small"),
        # The same with many cameras
        ({"dfine_nano": 3, "rfdetr_nano": 5, "rfdetr_small": 8}, 90, "rfdetr_nano"),
        # Too slow for all of them, or not known
        ({"dfine_nano": 200, "rfdetr_nano": 900}, 80, "dfine_nano"),
        ({}, 0, "dfine_nano"),
    ],
)
def test_suggestion(times, needed, best) -> None:
    """The most accurate one that is fast enough, and nano if in doubt."""
    assert measure.suggest(times, needed) == best


def test_page_shows_the_lock_and_real_numbers(monkeypatch) -> None:
    """Estimates only for chips that TNS was tried on, measured values for others."""
    monkeypatch.setattr(accelerators, "device_for_free_models", lambda _wanted: CARD)
    page = measure.overview(None, {}, 10)
    assert [one["id"] for one in page["models"] if one["locked"]] == ["yolov8n.pt"]
    assert page["chip_untested"]
    assert page["models"][0]["cameras_counting"] is None
    speed = {"chip": CARD.key, "ms": {"dfine_nano": 10.0}}
    page = measure.overview(None, speed, 10)
    assert page["measured"]
    assert page["models"][0]["cameras_counting"] == 16
    assert page["models"][0]["suggested"]
