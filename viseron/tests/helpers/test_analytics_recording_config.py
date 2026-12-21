"""Tests for analytics fields in recording_config."""

from __future__ import annotations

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
