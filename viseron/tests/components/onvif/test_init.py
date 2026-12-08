"""Tests for the ONVIF component initialization, reload, and unload."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import voluptuous as vol

from tns.components import onvif as onvif_component
from tns.components.data_stream import COMPONENT as DATA_STREAM
from tns.components.onvif import CAMERA_SCHEMA, CONFIG_SCHEMA, ONVIF, unload
from tns.const import EVENT_DOMAIN_REGISTERED
from tns.domain_registry import DomainState, EventDomainRegisteredData
from tns.domains.camera.const import DOMAIN as CAMERA_DOMAIN
from tns.events import Event
from tns.helpers.config_validation import validate_config

from tests.common import MockCamera

if TYPE_CHECKING:
    from tests.conftest import MockTNS


def test_camera_schema_optional_port_and_credentials() -> None:
    """CAMERA_SCHEMA defaults port=80 and username/password='' when omitted."""
    minimal = validate_config(
        CONFIG_SCHEMA,
        {"onvif": {"cameras": {"front_cam": {}}}},
    )
    cam_cfg = minimal["onvif"]["cameras"]["front_cam"]
    assert cam_cfg["port"] == 80
    assert cam_cfg["username"] == ""
    assert cam_cfg["password"] == ""

    explicit = validate_config(
        CAMERA_SCHEMA,
        {
            "port": "8899",
            "username": None,
            "password": "secret",
        },
    )
    assert explicit["port"] == 8899
    assert explicit["username"] is None
    assert explicit["password"] == "secret"

    with pytest.raises(vol.Invalid):
        CAMERA_SCHEMA({"port": 70000})


def test_onvif_initialize_handles_no_registered_cameras(vis: MockTNS) -> None:
    """ONVIF.initialize() does not fail when no cameras are registered yet."""
    config = validate_config(
        CONFIG_SCHEMA,
        {"onvif": {"cameras": {"front_cam": {}}}},
    )
    controller = ONVIF(vis, config["onvif"])
    controller.initialize()
    assert controller._onvif_clients == {}
    unload(vis)


def test_onvif_initialize_attaches_existing_isolates_errors_and_unloads(
    vis: MockTNS,
) -> None:
    """ONVIF attaches to loaded cameras, isolates failures, and cleans up on unload."""
    unsub_event = MagicMock()
    vis.listen_event.return_value = unsub_event

    cam_ok = MockCamera(
        vis=vis,
        identifier="cam_ok",
        config={"host": "192.168.1.10"},
    )
    cam_fail = MockCamera(
        vis=vis,
        identifier="cam_fail",
        config={"host": "192.168.1.11"},
    )
    cam_late = MockCamera(
        vis=vis,
        identifier="cam_late",
        config={"host": "192.168.1.12"},
    )
    # Mark cam_ok and cam_fail as already loaded before ONVIF initializes (hot-reload).
    vis.domain_registry.set_state(
        CAMERA_DOMAIN, "cam_ok", DomainState.LOADED, instance=cam_ok
    )
    vis.domain_registry.set_state(
        CAMERA_DOMAIN, "cam_fail", DomainState.LOADED, instance=cam_fail
    )

    config = validate_config(
        CONFIG_SCHEMA,
        {
            "onvif": {
                "cameras": {
                    "cam_fail": {"port": 80, "username": None, "password": None},
                    "cam_ok": {"port": 8899, "username": "admin", "password": "pw"},
                    "cam_late": {},
                }
            }
        },
    )

    client_calls: list[tuple[str, int, str, str]] = []

    def _fake_client(
        host: str,
        port: int,
        username: str,
        password: str,
        **_kwargs: Any,
    ) -> MagicMock:
        client_calls.append((host, port, username, password))
        if host == "192.168.1.11":
            raise ConnectionError("camera offline")
        return MagicMock()

    ptz_instance = MagicMock()
    ptz_instance.initialize = AsyncMock()
    device_instance = MagicMock()
    device_instance.initialize = AsyncMock()
    media_instance = MagicMock()
    media_instance.initialize = AsyncMock()
    imaging_instance = MagicMock()
    imaging_instance.initialize = AsyncMock()

    with (
        patch("onvif.ONVIFClient", side_effect=_fake_client),
        patch("tns.components.onvif.device.Device", return_value=device_instance),
        patch("tns.components.onvif.media.Media", return_value=media_instance),
        patch("tns.components.onvif.imaging.Imaging", return_value=imaging_instance),
        patch("tns.components.onvif.ptz.PTZ", return_value=ptz_instance),
    ):
        controller = ONVIF(vis, config["onvif"])
        controller.initialize()

        assert "cam_ok" in controller._onvif_clients
        assert "cam_fail" not in controller._onvif_clients
        assert ("192.168.1.11", 80, "", "") in client_calls
        assert ("192.168.1.10", 8899, "admin", "pw") in client_calls

        vis.listen_event.assert_called_once_with(
            EVENT_DOMAIN_REGISTERED.format(domain=CAMERA_DOMAIN),
            controller._camera_registered,
        )

        # Duplicate event for cam_ok is ignored; event for cam_late initializes it.
        controller._camera_registered(
            Event(
                name=EVENT_DOMAIN_REGISTERED.format(domain=CAMERA_DOMAIN),
                data=EventDomainRegisteredData(
                    domain=CAMERA_DOMAIN,
                    identifier="cam_ok",
                    instance=cam_ok,
                ),
                timestamp=0.0,
            )
        )
        assert len([c for c in client_calls if c[0] == "192.168.1.10"]) == 1

        controller._camera_registered(
            Event(
                name=EVENT_DOMAIN_REGISTERED.format(domain=CAMERA_DOMAIN),
                data=EventDomainRegisteredData(
                    domain=CAMERA_DOMAIN,
                    identifier="cam_late",
                    instance=cam_late,
                ),
                timestamp=0.0,
            )
        )
        assert "cam_late" in controller._onvif_clients
        assert ("192.168.1.12", 80, "", "") in client_calls

        unload(vis)

    vis.data[DATA_STREAM].unsubscribe_data.assert_called_once()
    unsub_event.assert_called_once()
    ptz_instance.stop_patrol.assert_called()
    assert controller._stop_event.is_set()
    assert controller._onvif_clients == {}
    assert controller._device_services == {}
    assert controller._media_services == {}
    assert controller._imaging_services == {}
    assert controller._ptz_services == {}
    assert onvif_component.COMPONENT not in vis.data
