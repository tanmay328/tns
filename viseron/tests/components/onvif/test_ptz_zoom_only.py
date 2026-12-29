"""A camera behind a recorder that has a motor for its zoom, but none to turn."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest

from tns.components.onvif.ptz import PTZ, can_turn


def _range(low: float, high: float) -> SimpleNamespace:
    return SimpleNamespace(Min=low, Max=high)


def _config(pan: Any, tilt: Any) -> SimpleNamespace:
    area = SimpleNamespace(XRange=pan, YRange=tilt)
    return SimpleNamespace(token="01100", PanTiltLimits=SimpleNamespace(Range=area))


@pytest.mark.parametrize(
    ("config", "turns"),
    [
        (_config(_range(0.0, 0.0), _range(0.0, 0.0)), False),
        (_config(_range(-1.0, 1.0), _range(-1.0, 1.0)), True),
        (_config(_range(-1.0, 1.0), _range(0.0, 0.0)), True),
        # Most cameras do not say
        (_config(None, None), True),
        (SimpleNamespace(token="a", PanTiltLimits=None), True),
        (SimpleNamespace(token="a"), True),
    ],
)
def test_can_turn(config: SimpleNamespace, turns: bool) -> None:
    """Only limits of zero say that there is no motor."""
    assert can_turn(config) is turns


@pytest.mark.parametrize(
    ("limit", "sent"),
    [
        (0.0, {"Zoom": {"x": 0.5}}),
        (1.0, {"PanTilt": {"x": 0.0, "y": 0.0}, "Zoom": {"x": 0.5}}),
    ],
)
def test_zoom_only_sends_no_turn(limit: float, sent: dict[str, Any]) -> None:
    """Cameras refuse a command with a part they do not have."""
    config = _config(_range(-limit, limit), _range(-limit, limit))
    service = MagicMock()
    service.GetNodes.return_value = [
        SimpleNamespace(
            SupportedPTZSpaces=object(), MaximumNumberOfPresets=0, HomeSupported=False
        )
    ]
    media = MagicMock()
    media.get_selected_profile.return_value = SimpleNamespace(
        token="profile", PTZConfiguration=config
    )
    client = MagicMock()
    client.ptz.return_value = service
    ptz = PTZ(MagicMock(identifier="gate"), client, {}, True, media)

    async def run() -> None:
        await ptz.initialize()
        await ptz.continuous_move(0.0, 0.0, 0.5)

    asyncio.run(run())
    assert ptz.zoom_only is (limit == 0)
    assert service.ContinuousMove.call_args.kwargs["Velocity"] == sent
