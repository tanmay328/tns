"""Tests for analytics fields in recording_config."""

from __future__ import annotations

import pytest

from tns.helpers.recording_config import (
    _default_analytics,
    _default_global_profile,
    _normalize_profile_fields,
)


def test_default_analytics_all_off() -> None:
    analytics = _default_analytics()
    assert analytics["trespass"]["enabled"] is False
    assert analytics["people_counter"]["enabled"] is False
    assert analytics["lpr"]["enabled"] is False
    assert _default_global_profile()["mode"] == "off"
    assert _default_global_profile()["analytics"]["trespass"]["enabled"] is False


def test_normalize_enables_yolo_when_trespass_on() -> None:
    base = _default_global_profile()
    profile = _normalize_profile_fields(
        {
            "analytics": {
                "trespass": {
                    "enabled": True,
                    "line": [{"x": 0.1, "y": 0.5}, {"x": 0.9, "y": 0.5}],
                    "trigger_event_recording": True,
                }
            }
        },
        base,
        allow_mode_preset=False,
    )
    assert profile["analytics"]["trespass"]["enabled"] is True
    assert profile["yolo"]["enabled"] is True
    assert any(lbl["label"] == "person" for lbl in profile["yolo"]["labels"])
    assert len(profile["analytics"]["trespass"]["line"]) == 2


def _trespass_profile(**tuning) -> dict:
    return _normalize_profile_fields(
        {
            "analytics": {
                "trespass": {
                    "enabled": True,
                    "line": [{"x": 0.1, "y": 0.5}, {"x": 0.9, "y": 0.5}],
                    **tuning,
                }
            }
        },
        _default_global_profile(),
        allow_mode_preset=False,
    )


def test_tripwire_tuning_defaults_when_absent() -> None:
    trespass = _trespass_profile()["analytics"]["trespass"]
    assert trespass["line_mode"] == "segment"
    assert trespass["jitter_sensitivity"] == 50


def test_tripwire_tuning_applies_valid_values() -> None:
    trespass = _trespass_profile(line_mode="Extended", jitter_sensitivity=85)[
        "analytics"
    ]["trespass"]
    assert trespass["line_mode"] == "extended"
    assert trespass["jitter_sensitivity"] == 85


@pytest.mark.parametrize(
    "tuning",
    [
        {"line_mode": "infinite"},
        {"jitter_sensitivity": 0},
        {"jitter_sensitivity": 101},
        {"jitter_sensitivity": 12.5},
        {"jitter_sensitivity": "high"},
        {"jitter_sensitivity": True},
    ],
)
def test_tripwire_tuning_rejects_invalid_values(tuning) -> None:
    with pytest.raises(ValueError, match="analytics.trespass"):
        _trespass_profile(**tuning)
