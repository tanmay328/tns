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
from tns.watchdog.thread_watchdog import ThreadWatchDog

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

    ptz_instance = MagicMock(zoom_only=False)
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


def test_onvif_shares_client_and_wsdl_proxies_and_rotates_on_password_change(
    vis: MockTNS,
) -> None:
    """Multi-channel NVR shares ONVIFClient & WSDL proxies; password change rotates."""
    for idx in range(1, 5):
        cam = MockCamera(
            vis=vis,
            identifier=f"nvr_ch{idx}",
            config={"host": "192.168.1.100"},
        )
        vis.domain_registry.set_state(
            CAMERA_DOMAIN, f"nvr_ch{idx}", DomainState.LOADED, instance=cam
        )

    cam_reauth = MockCamera(
        vis=vis,
        identifier="nvr_ch5_reauth",
        config={"host": "192.168.1.100"},
    )
    vis.domain_registry.set_state(
        CAMERA_DOMAIN, "nvr_ch5_reauth", DomainState.LOADED, instance=cam_reauth
    )

    config = validate_config(
        CONFIG_SCHEMA,
        {
            "onvif": {
                "cameras": {
                    "nvr_ch1": {"port": 80, "username": "admin", "password": "pw1"},
                    "nvr_ch2": {"port": 80, "username": "admin", "password": "pw1"},
                    "nvr_ch3": {"port": 80, "username": "admin", "password": "pw1"},
                    "nvr_ch4": {"port": 80, "username": "admin", "password": "pw1"},
                    "nvr_ch5_reauth": {
                        "port": 80,
                        "username": "admin",
                        "password": "pw2",
                    },
                }
            }
        },
    )

    created_clients: list[MagicMock] = []
    client_passwords: list[str] = []

    def _fake_client(
        _host: str,
        _port: int,
        _username: str,
        password: str,
        **_kwargs: Any,
    ) -> MagicMock:
        client_passwords.append(password)
        client = MagicMock()
        client.devicemgmt = MagicMock(side_effect=object)
        client.media = MagicMock(side_effect=object)
        client.ptz = MagicMock(side_effect=object)
        client.imaging = MagicMock(side_effect=object)
        created_clients.append(client)
        return client

    ptz_instance = MagicMock(zoom_only=False)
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

        assert client_passwords == ["pw1", "pw2"]
        assert len(created_clients) == 2

        shared = controller.get_onvif_client("nvr_ch1")
        assert shared is created_clients[0]
        assert controller.get_onvif_client("nvr_ch2") is shared
        assert controller.get_onvif_client("nvr_ch3") is shared
        assert controller.get_onvif_client("nvr_ch4") is shared

        reauth_client = controller.get_onvif_client("nvr_ch5_reauth")
        assert reauth_client is created_clients[1]
        assert reauth_client is not shared

        # Wrapped WSDL proxy factories cache one service instance per client key.
        dev_proxy_a = shared.devicemgmt()
        dev_proxy_b = controller.get_onvif_client("nvr_ch4").devicemgmt()
        assert dev_proxy_a is dev_proxy_b
        assert shared.media() is controller.get_onvif_client("nvr_ch3").media()
        assert shared.ptz() is controller.get_onvif_client("nvr_ch2").ptz()
        assert shared.imaging() is controller.get_onvif_client("nvr_ch4").imaging()

        unload(vis)


def test_onvif_setup_and_unload_cleans_thread_and_watchdog(vis: MockTNS) -> None:
    """setup() + unload() cleanly stops, joins, and unregisters _run_thread."""
    config = validate_config(
        CONFIG_SCHEMA,
        {"onvif": {"cameras": {"front_cam": {}}}},
    )
    saved_items = ThreadWatchDog.registered_items[:]
    ThreadWatchDog.registered_items.clear()
    try:
        assert onvif_component.setup(vis, config) is True
        controller = vis.data[onvif_component.COMPONENT]
        run_thread = controller._run_thread
        assert run_thread is not None
        assert run_thread in ThreadWatchDog.registered_items

        unload(vis)

        assert controller._run_thread is None
        assert not run_thread.is_alive()
        assert run_thread not in ThreadWatchDog.registered_items
    finally:
        ThreadWatchDog.registered_items[:] = saved_items


def test_ptz_initialize_raises_not_supported_without_ptz_config() -> None:
    """Cameras without PTZConfiguration raise PTZNotSupportedError cleanly."""
    import asyncio  # noqa: PLC0415
    from types import SimpleNamespace  # noqa: PLC0415

    from tns.components.onvif.ptz import PTZ, PTZNotSupportedError  # noqa: PLC0415

    camera = MagicMock()
    camera.identifier = "nvr_non_ptz_ch1"
    client = MagicMock()
    media_service = MagicMock()
    media_service.get_selected_profile.return_value = SimpleNamespace(
        token="MainProfile",
        PTZConfiguration=None,
    )
    ptz = PTZ(camera, client, {}, auto_config=True, media_service=media_service)
    ptz.get_service_capabilities = AsyncMock(return_value=None)

    assert asyncio.run(ptz.get_configuration_options()) is None
    with pytest.raises(PTZNotSupportedError):
        asyncio.run(ptz.initialize())


def test_ptz_initialize_rejects_stub_node_without_capabilities() -> None:
    """Stub PTZ nodes with no spaces, home, or presets raise PTZNotSupportedError."""
    import asyncio  # noqa: PLC0415
    from types import SimpleNamespace  # noqa: PLC0415

    from tns.components.onvif.ptz import PTZ, PTZNotSupportedError  # noqa: PLC0415

    camera = MagicMock()
    camera.identifier = "cpplus"
    client = MagicMock()
    media_service = MagicMock()
    media_service.get_selected_profile.return_value = SimpleNamespace(
        token="MainProfile",
        PTZConfiguration=SimpleNamespace(token="PTZ000"),
    )
    ptz = PTZ(camera, client, {}, auto_config=True, media_service=media_service)
    ptz.get_service_capabilities = AsyncMock(return_value=None)
    ptz.get_configurations = AsyncMock(return_value=None)
    ptz.get_configuration_options = AsyncMock(return_value=None)
    ptz.get_nodes = AsyncMock(
        return_value=[
            SimpleNamespace(
                SupportedPTZSpaces=None,
                MaximumNumberOfPresets=0,
                HomeSupported=False,
            )
        ]
    )

    with pytest.raises(PTZNotSupportedError):
        asyncio.run(ptz.initialize())


def test_onvif_run_and_initialize_inside_running_loop_clears_ptz_on_unload(
    vis: MockTNS,
) -> None:
    """Setup inside an active loop succeeds and unload resets ptz_support."""
    import asyncio  # noqa: PLC0415

    cam = MockCamera(
        vis=vis,
        identifier="nvr_ch11",
        config={"host": "192.168.11.75"},
    )
    vis.domain_registry.set_state(
        CAMERA_DOMAIN, "nvr_ch11", DomainState.LOADED, instance=cam
    )
    config = validate_config(
        CONFIG_SCHEMA,
        {"onvif": {"cameras": {"nvr_ch11": {"port": 80}}}},
    )
    ptz_instance = MagicMock(zoom_only=False)
    ptz_instance.initialize = AsyncMock()
    device_instance = MagicMock()
    device_instance.initialize = AsyncMock()
    media_instance = MagicMock()
    media_instance.initialize = AsyncMock()
    imaging_instance = MagicMock()
    imaging_instance.initialize = AsyncMock()

    with (
        patch("onvif.ONVIFClient", return_value=MagicMock()),
        patch("tns.components.onvif.device.Device", return_value=device_instance),
        patch("tns.components.onvif.media.Media", return_value=media_instance),
        patch("tns.components.onvif.imaging.Imaging", return_value=imaging_instance),
        patch("tns.components.onvif.ptz.PTZ", return_value=ptz_instance),
    ):
        controller = ONVIF(vis, config["onvif"])

        async def _call_from_running_loop() -> None:
            controller.initialize()

        asyncio.run(_call_from_running_loop())
        assert "nvr_ch11" in controller._ptz_services
        assert cam.ptz_support == "onvif+auto"

        unload(vis)
        assert cam.ptz_support is None
