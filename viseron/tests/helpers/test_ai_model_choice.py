"""The AI model in the settings: changing it keeps everything else."""

from __future__ import annotations

import copy
from typing import Any

import pytest
import yaml
from ruamel.yaml.comments import CommentedMap

from tns.helpers import recording_config
from tns.helpers.recording_config import (
    get_recording_settings,
    update_camera_recording_override,
    update_recording_settings,
)

LINE = [{"x": 0.2, "y": 0.5}, {"x": 0.8, "y": 0.6}]


def _camera_ai(fps: float) -> dict[str, Any]:
    return {
        "fps": fps,
        "scan_on_motion_only": False,
        "labels": [
            {"label": "person", "confidence": 0.5, "trigger_event_recording": True},
            {"label": "dog", "confidence": 0.7, "trigger_event_recording": False},
        ],
        "tripwire": {
            "line": LINE,
            "label": "person",
            "direction": "both",
            "line_mode": "segment",
            "jitter_sensitivity": 40,
            "trespass": {"enabled": True, "trigger_event_recording": True},
            "people_counter": {"enabled": True, "trigger_event_recording": False},
        },
        "mask": [
            {"coordinates": [{"x": 1, "y": 1}, {"x": 9, "y": 1}, {"x": 9, "y": 9}]}
        ],
    }


@pytest.fixture(name="path")
def fixture_path(tmp_path) -> str:
    """Three cameras, two of them with YOLO from before."""
    cameras = ("gate", "hall", "yard")
    config = {
        "ffmpeg": {
            "camera": {
                name: {"name": name, "host": "127.0.0.1", "path": f"/{name}"}
                for name in cameras
            }
        },
        "nvr": {name: {} for name in cameras},
        "yolo": {
            "object_detector": {
                "model_path": "yolov8n.pt",
                "min_confidence": 0.3,
                "iou": 0.6,
                "cameras": {"gate": _camera_ai(10.1), "hall": _camera_ai(5.0)},
            }
        },
    }
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    return str(path)


@pytest.fixture(autouse=True)
def fixture_store(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Keep the saved defaults in memory."""
    store: dict[str, Any] = {}
    monkeypatch.setattr(
        recording_config, "_load_recording_store", lambda _vis: copy.deepcopy(store)
    )
    monkeypatch.setattr(
        recording_config,
        "_save_recording_store",
        lambda _vis, data: (store.clear(), store.update(copy.deepcopy(data))),
    )
    return store


def _read(path: str) -> dict[str, Any]:
    with open(path, encoding="utf-8") as file:
        return yaml.safe_load(file)


@pytest.mark.parametrize("everywhere", [True, False])
def test_change_from_yolo_keeps_everything(path, tmp_path, everywhere) -> None:
    """Labels, speed, lines, counters and masks of all cameras move along."""
    before = _read(path)["yolo"]["object_detector"]["cameras"]
    if everywhere:
        payload = {
            "yolo": {"model_path": "dfine_small"},
            "apply_to_all_cameras": False,
        }
        update_recording_settings(None, path, payload)
    else:
        update_camera_recording_override(
            None, path, "gate", {"yolo": {"model_path": "dfine_small"}}
        )
    after = _read(path)
    assert "yolo" not in after
    ai = after["detr"]["object_detector"]
    assert ai["model_path"] == "dfine_small"
    assert ai["min_confidence"] == 0.3
    assert "iou" not in ai
    assert ai["cameras"]["hall"] == before["hall"]
    gate = ai["cameras"]["gate"]
    assert (gate["fps"], gate["mask"]) == (10.1, before["gate"]["mask"])
    assert gate["tripwire"] == before["gate"]["tripwire"]
    assert [one["confidence"] for one in gate["labels"]] == [0.5, 0.7]
    assert "yard" not in ai["cameras"]
    (copy_of_settings,) = tmp_path.glob("config.yaml.before-detr-*")
    assert _read(str(copy_of_settings))["yolo"]["object_detector"]["cameras"] == before

    settings = get_recording_settings(None, path)
    assert settings["yolo"]["model_path"] == "dfine_small"
    assert settings["cameras"]["gate"]["analytics"]["people_counter"]["enabled"]


def test_limits_that_the_page_does_not_show_stay(path) -> None:
    """The size of an object is set on the tuning page, and saving keeps it."""
    config = _read(path)
    size = {"height_min": 0.05, "width_max": 0.6, "trigger_recorder": True}
    config["yolo"]["object_detector"]["cameras"]["gate"]["labels"][1].update(size)
    with open(path, "w", encoding="utf-8") as file:
        yaml.safe_dump(config, file)
    update_recording_settings(None, path, {"yolo": {"model_path": "dfine_nano"}})
    update_camera_recording_override(None, path, "gate", {"yolo": {"fps": 7}})
    label = _read(path)["detr"]["object_detector"]["cameras"]["gate"]["labels"][1]
    assert (label["height_min"], label["width_max"]) == (0.05, 0.6)
    assert "trigger_recorder" not in label


def test_change_between_free_models(path, tmp_path) -> None:
    """No new copy, and only the name changes."""
    for model in ("dfine_nano", "rfdetr_nano", "rfdetr_small", "dfine_nano"):
        payload = {"yolo": {"model_path": model}, "apply_to_all_cameras": False}
        update_recording_settings(None, path, payload)
        ai = _read(path)["detr"]["object_detector"]
        assert ai["model_path"] == model
        assert set(ai["cameras"]) == {"gate", "hall"}
    assert len(list(tmp_path.glob("config.yaml.before-*"))) == 1


def test_change_while_the_ai_is_off_for_new_cameras(path) -> None:
    """The general switch is for new cameras, the others keep their AI."""
    before = _read(path)["yolo"]["object_detector"]["cameras"]
    payload = {
        "yolo": {"enabled": False, "model_path": "dfine_nano"},
        "apply_to_all_cameras": False,
    }
    update_recording_settings(None, path, payload)
    ai = _read(path)["detr"]["object_detector"]
    assert (ai["model_path"], ai["cameras"]) == ("dfine_nano", before)


def test_yolo_is_locked_but_goes_on_where_it_is(path) -> None:
    """Whoever has it keeps it until a free model is chosen. No way back."""
    update_camera_recording_override(
        None, path, "gate", {"yolo": {"model_path": "yolov8n.pt", "fps": 7}}
    )
    ai = _read(path)["yolo"]["object_detector"]
    assert ai["cameras"]["gate"]["fps"] == 7
    with pytest.raises(ValueError, match="needs a licence"):
        update_recording_settings(None, path, {"yolo": {"model_path": "yolov8s.pt"}})
    update_camera_recording_override(
        None, path, "gate", {"yolo": {"model_path": "dfine_nano"}}
    )
    with pytest.raises(ValueError, match="needs a licence"):
        update_recording_settings(None, path, {"yolo": {"model_path": "yolov8n.pt"}})
    assert "yolo" not in _read(path)


def test_with_a_licence_it_can_be_chosen_again(path, monkeypatch) -> None:
    """One switch in the code, and the settings go back the same way."""
    before = _read(path)["yolo"]["object_detector"]["cameras"]
    change = {"apply_to_all_cameras": False}
    update_recording_settings(
        None, path, {**change, "yolo": {"model_path": "dfine_nano"}}
    )
    monkeypatch.setattr(recording_config, "YOLO_UNLOCKED", True)
    update_recording_settings(
        None, path, {**change, "yolo": {"model_path": "yolov8n.pt"}}
    )
    after = _read(path)
    assert "detr" not in after
    assert after["yolo"]["object_detector"]["cameras"] == before


def test_switching_the_ai_off_removes_only_that_camera(path) -> None:
    """The other camera keeps its AI, and the last one takes the block along."""
    off = {
        "yolo": {"enabled": False},
        "analytics": {
            "trespass": {"enabled": False},
            "people_counter": {"enabled": False},
        },
    }
    update_camera_recording_override(
        None, path, "hall", {"yolo": {"model_path": "dfine_nano"}}
    )
    update_camera_recording_override(None, path, "gate", off)
    assert list(_read(path)["detr"]["object_detector"]["cameras"]) == ["hall"]
    update_camera_recording_override(None, path, "hall", off)
    assert not {"detr", "yolo"} & set(_read(path))


def test_old_default_of_yolo_is_not_used_for_new_installations(
    tmp_path, fixture_store
) -> None:
    """YOLO was the default before, and is saved as such."""
    fixture_store["defaults"] = {"yolo": {"model_path": "yolov8n.pt"}}
    path = tmp_path / "config.yaml"
    path.write_text("ffmpeg:\n  camera: {}\n", encoding="utf-8")
    settings = get_recording_settings(None, str(path))
    assert settings["yolo"]["model_path"] == "dfine_nano"
    domain, _cameras = recording_config.ai_domain_for_new_cameras(
        None, recording_config._load_yaml_rt(str(path))[1]
    )
    assert domain["model_path"] == "dfine_nano"


def test_an_outdated_device_is_not_used(path, fixture_store) -> None:
    """The processor was saved once. Nobody sees that, so it must not come back."""
    fixture_store["defaults"] = {"yolo": {"device": "cpu", "enabled": True}}
    settings = get_recording_settings(None, path)
    assert settings["yolo"]["device"] is None
    payload = {"yolo": settings["yolo"], "apply_to_all_cameras": True}
    payload["yolo"]["model_path"] = "dfine_nano"
    update_recording_settings(None, path, payload)
    ai = _read(path)["detr"]["object_detector"]
    assert set(ai["cameras"]) == {"gate", "hall", "yard"}
    assert "device" not in ai


@pytest.mark.parametrize(("chosen", "expected"), [("auto", None), ("cpu", "cpu")])
def test_a_new_camera_gets_the_chosen_device(fixture_store, chosen, expected) -> None:
    """Chosen under Compute, not in the saved defaults of the AI."""
    fixture_store["defaults"] = {"yolo": {"device": "gpu", "enabled": True}}
    fixture_store["compute"] = {"global_ai_device": chosen}
    domain, cam = CommentedMap(), CommentedMap()
    recording_config.apply_recording_defaults_to_camera(
        payload={},
        cam_entry=CommentedMap(),
        motion_detector="none",
        enable_yolo=True,
        yolo_domain=domain,
        yolo_cam=cam,
    )
    assert domain.get("device") == expected
