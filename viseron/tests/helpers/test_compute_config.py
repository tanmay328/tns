"""Tests for compute accelerator catalog, resolve, and status inventory."""

from __future__ import annotations

from tns.helpers.compute_config import (
    build_compute_inventory,
    build_compute_row,
    COMPUTE_CAPABLE_COMPONENTS,
    default_compute_config,
    inject_compute_prefs_into_component_config,
    normalize_compute_payload,
    recommend_compute,
    resolve_component_device,
    resolve_global_ai_device,
    _CATALOG_BY_NAME,
)


def test_catalog_covers_expected_components():
    names = {spec.name for spec in COMPUTE_CAPABLE_COMPONENTS}
    assert {
        "yolo",
        "darknet",
        "edgetpu",
        "hailo",
        "fastalpr",
        "dlib",
        "ffmpeg",
        "gstreamer",
        "deepstack",
        "codeprojectai",
        "compreface",
    } <= names


def test_resolve_global_auto_prefers_cuda():
    assert resolve_global_ai_device("auto", cuda_available=True) == "cuda:0"
    assert resolve_global_ai_device("auto", cuda_available=False) == "cpu"
    assert (
        resolve_global_ai_device(
            "auto", cuda_available=False, openvino_available=True
        )
        == "openvino"
    )


def test_resolve_yolo_and_fastalpr_inherit():
    yolo = _CATALOG_BY_NAME["yolo"]
    falpr = _CATALOG_BY_NAME["fastalpr"]
    yolo_res = resolve_component_device(
        yolo, {"device": "inherit"}, "auto", cuda_available=True
    )
    assert yolo_res["device"] == "cuda:0"
    falpr_res = resolve_component_device(
        falpr, {"device": "inherit"}, "cuda:0", cuda_available=True
    )
    assert falpr_res["device"] == "cuda"


def test_recommend_cuda_host():
    cfg = recommend_compute(cuda_available=True, ffmpeg_candidates=["cuda", "d3d11va"])
    assert cfg["global_ai_device"] == "cuda:0"
    assert cfg["ffmpeg_hwaccel"] == "cuda"


def test_badge_on_with_recording_features():
    spec = _CATALOG_BY_NAME["yolo"]
    info = {
        "name": "yolo",
        "configured": True,
        "state": "loaded",
        "raw_state": "loaded",
        "domain_entries": [
            {
                "domain": "object_detector",
                "identifier": "cam1",
                "state": "loaded",
            }
        ],
    }
    row = build_compute_row(
        spec,
        info,
        {
            "yolo": {"enabled": True},
            "analytics": {
                "trespass": {"enabled": True},
                "people_counter": {"enabled": False},
                "lpr": {"enabled": False},
            },
        },
        default_compute_config(),
    )
    assert row["badge"] == "on"
    assert "Used by Recording" in row["features"]
    assert "Tripwire" in row["features"]
    assert row["runtime"]


def test_badge_off_with_recording_warning():
    spec = _CATALOG_BY_NAME["yolo"]
    row = build_compute_row(
        spec,
        {
            "name": "yolo",
            "configured": False,
            "state": "disabled",
            "raw_state": None,
            "domain_entries": [],
        },
        {"yolo": {"enabled": True}, "analytics": {}},
        default_compute_config(),
    )
    assert row["badge"] == "off_needs_config"
    assert row["warning"]
    assert "Recording" in row["warning"]


def test_remote_badge():
    spec = _CATALOG_BY_NAME["deepstack"]
    row = build_compute_row(
        spec, None, {}, default_compute_config()
    )
    assert row["badge"] == "remote"
    assert row["options"] == []


def test_inventory_summary_counts():
    inv = build_compute_inventory(
        compute_prefs=default_compute_config(),
        components_by_name={
            "yolo": {
                "name": "yolo",
                "configured": True,
                "state": "loaded",
                "raw_state": "loaded",
                "domain_entries": [],
            },
            "ffmpeg": {
                "name": "ffmpeg",
                "configured": True,
                "state": "loaded",
                "raw_state": "loaded",
                "domain_entries": [],
            },
        },
        recording_settings={"yolo": {"enabled": False}, "analytics": {}},
        health={"hwaccel_backend": "d3d11va", "cuda_available": False},
    )
    assert inv["summary"]["on"] >= 2
    assert inv["summary"]["remote"] == 3
    assert len(inv["rows"]) == len(COMPUTE_CAPABLE_COMPONENTS)


def test_normalize_and_inject_on_enable():
    base = default_compute_config()
    normalized = normalize_compute_payload(
        {
            "global_ai_device": "cuda:0",
            "components": {"yolo": {"device": "inherit"}},
        },
        base,
        cuda_available=True,
    )
    injected = inject_compute_prefs_into_component_config(
        "yolo",
        {"object_detector": {"cameras": {}}},
        normalized,
        cuda_available=True,
    )
    assert injected["object_detector"]["device"] == "cuda:0"
