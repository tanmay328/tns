"""Tests for camera individual & bulk retry connection endpoints."""

from __future__ import annotations

import json
from http import HTTPStatus
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, PropertyMock, patch

import pytest

from tests.components.webserver.common import TestAppBaseAuth
from tns import TNS
from tns.components.storage import Storage
from tns.components.storage.const import COMPONENT as STORAGE_COMPONENT
from tns.components.webserver.auth import Role, User
from tns.domain_registry import DomainEntry, DomainState
from tns.reload import retry_camera_domains

if TYPE_CHECKING:
    from collections.abc import Iterator


@pytest.fixture(autouse=True)
def mock_storage_for_retry_api() -> Iterator[None]:
    """Avoid PostgreSQL and tier path dependencies during API tests."""

    def _fake_storage_setup(vis: TNS, _config: object) -> bool:
        storage = MagicMock(spec=Storage)
        storage.camera_requested_files_count = {}
        vis.data[STORAGE_COMPONENT] = storage
        return True

    with (
        patch("tns.components.storage.config._check_path_exists"),
        patch("tns.components.storage.setup", side_effect=_fake_storage_setup),
        patch.object(TNS, "start_event_writer"),
    ):
        yield


def test_retry_camera_domains_restarts_stopped_healthy_camera() -> None:
    """Healthy loaded camera that is off gets started without unloading domains."""
    vis = MagicMock()
    vis.reload_lock.__enter__ = MagicMock(return_value=None)
    vis.reload_lock.__exit__ = MagicMock(return_value=None)
    vis.data = {}

    cam = MagicMock(is_on=False, connected=False)
    nvr = MagicMock()
    cam_entry = DomainEntry("ffmpeg", "p", "camera", "camera_1", {})
    cam_entry.state = DomainState.LOADED
    nvr_entry = DomainEntry("nvr", "p", "nvr", "camera_1", {})
    nvr_entry.state = DomainState.LOADED

    vis.domain_registry.get_all_instances.side_effect = lambda dom: (
        {"camera_1": cam} if dom == "camera" else {"camera_1": nvr}
    )
    vis.domain_registry.get_by_identifier.side_effect = lambda dom, _cid: (
        cam_entry if dom == "camera" else nvr_entry
    )

    cfg = {"ffmpeg": {"camera": {"camera_1": {}}}, "nvr": {"camera_1": {}}}
    with patch("tns.reload.load_config", return_value=cfg):
        res = retry_camera_domains(vis, ["camera_1"])

    assert res == {"retried": ["camera_1"], "missing": []}
    cam.start_camera.assert_called_once()


@pytest.mark.parametrize("asked_for", [["camera_3"], None])
def test_only_the_failed_one_of_16_cameras_starts_again(vis, asked_for) -> None:
    """Whoever asks: the page, the button of a camera, or "Retry all"."""
    identifiers = [f"camera_{number}" for number in range(1, 17)]
    config = {
        "ffmpeg": {"camera": {identifier: {} for identifier in identifiers}},
        "nvr": {identifier: {} for identifier in identifiers},
    }
    registry = vis.domain_registry
    cameras = {}

    def register_all(*_args, **_kwargs) -> None:
        for component, domain in (("ffmpeg", "camera"), ("nvr", "nvr")):
            for identifier in identifiers:
                registry.register(component, "path", domain, identifier, {})

    register_all()
    for identifier in identifiers:
        failed = identifier == "camera_3"
        cameras[identifier] = MagicMock(is_on=True, connected=True)
        for domain in ("camera", "nvr"):
            entry = registry.get_by_identifier(domain, identifier)
            entry.state = DomainState.FAILED if failed else DomainState.LOADED
            entry.instance = None if failed else cameras[identifier]
    vis.initialized_event.set()

    started = []

    def unload(_vis, domain, identifier) -> set[str]:
        assert identifier == "camera_3"
        registry.unregister(domain, identifier)
        return set()

    with (
        patch("tns.reload.load_config", return_value=config),
        patch("tns.reload.unload_domain_chain", side_effect=unload),
        patch("tns.reload.setup_components", side_effect=register_all),
        patch(
            "tns.reload.setup_domains",
            side_effect=lambda _vis: started.extend(registry.get_pending()),
        ),
    ):
        result = retry_camera_domains(vis, asked_for)

    assert result == {"retried": ["camera_3"], "missing": []}
    assert {entry.identifier for entry in started} == {"camera_3"}
    for identifier, camera in cameras.items():
        camera.stop_camera.assert_not_called()
        camera.start_camera.assert_not_called()
        if identifier != "camera_3":
            entry = registry.get_by_identifier("camera", identifier)
            assert entry.instance is camera


@pytest.mark.parametrize("is_on", [True, False])
def test_page_does_not_interrupt_a_running_camera(is_on: bool) -> None:
    """A page with an old status asks for a retry although the camera records."""
    vis = MagicMock()
    vis.data = {}
    camera = MagicMock(is_on=is_on, connected=False)
    entry = MagicMock(state=DomainState.LOADED)
    vis.domain_registry.get_all_instances.return_value = {"camera_1": camera}
    vis.domain_registry.get_by_identifier.return_value = entry
    with patch("tns.reload.load_config", return_value={}):
        result = retry_camera_domains(vis, ["camera_1"], automatic=True)
        assert result == {"retried": [] if is_on else ["camera_1"], "missing": []}
        camera.stop_camera.assert_not_called()
        assert camera.start_camera.call_count == (0 if is_on else 1)
        # Somebody pressed the button
        retry_camera_domains(vis, ["camera_1"])
    assert camera.start_camera.call_count == (1 if is_on else 2)


def test_retry_camera_domains_rebuilds_camera_missing_nvr() -> None:
    """Camera missing NVR domain is unloaded and re-setup without touching others."""
    vis = MagicMock()
    vis.reload_lock.__enter__ = MagicMock(return_value=None)
    vis.reload_lock.__exit__ = MagicMock(return_value=None)
    vis.data = {}

    cam1 = MagicMock(is_on=False, connected=False)
    cam2 = MagicMock(is_on=True, connected=True)
    nvr2 = MagicMock()

    entries = {
        ("camera", "camera_1"): DomainEntry("ffmpeg", "p", "camera", "camera_1", {}),
        ("nvr", "camera_1"): DomainEntry("nvr", "p", "nvr", "camera_1", {}),
        ("camera", "tns_2"): DomainEntry("ffmpeg", "p", "camera", "tns_2", {}),
        ("nvr", "tns_2"): DomainEntry("nvr", "p", "nvr", "tns_2", {}),
    }
    entries[("camera", "camera_1")].state = DomainState.LOADED
    entries[("nvr", "camera_1")].state = DomainState.FAILED
    entries[("camera", "tns_2")].state = DomainState.LOADED
    entries[("nvr", "tns_2")].state = DomainState.LOADED

    vis.domain_registry.get_all_instances.side_effect = lambda dom: (
        {"camera_1": cam1, "tns_2": cam2} if dom == "camera" else {"tns_2": nvr2}
    )
    vis.domain_registry.get_by_identifier.side_effect = lambda dom, cid: entries.get(
        (dom, cid)
    )

    cfg = {
        "ffmpeg": {"camera": {"camera_1": {}, "tns_2": {}}},
        "nvr": {"camera_1": {}, "tns_2": {}},
    }
    with (
        patch("tns.reload.load_config", return_value=cfg),
        patch("tns.reload.unload_domain_chain", return_value=set()) as mock_unload,
        patch("tns.reload._apply_setup_plan") as mock_apply,
    ):
        res = retry_camera_domains(vis, None)

    assert res == {"retried": ["camera_1"], "missing": []}
    cam2.stop_camera.assert_not_called()
    assert any(call.args[2] == "camera_1" for call in mock_unload.call_args_list)
    mock_apply.assert_called_once()


class TestCamerasRetryAPI(TestAppBaseAuth):
    """Tornado API tests for POST /api/v1/cameras/retry and /cameras/<id>/retry."""

    def test_retry_endpoints_require_admin_and_dispatch(self) -> None:
        """Admin can retry individual or all cameras; non-admin gets 403."""
        with (
            patch(
                "tns.components.webserver.request_handler.TNSRequestHandler.current_user",
                new_callable=PropertyMock,
                return_value=User(
                    name="Reader",
                    username="reader",
                    password="pw",
                    role=Role.READ,
                ),
            ),
            patch(
                "tns.components.webserver.request_handler.TNSRequestHandler.validate_access_token",
                return_value=True,
            ),
        ):
            resp_read = self.fetch_with_auth(
                "/api/v1/cameras/retry", method="POST", body=""
            )
        assert resp_read.code == HTTPStatus.FORBIDDEN

        with patch(
            "tns.components.webserver.api.v1.cameras.retry_camera_domains",
            return_value={"retried": ["camera_1"], "missing": []},
        ) as mock_retry:
            resp_all = self.fetch_with_auth(
                "/api/v1/cameras/retry", method="POST", body=""
            )
            assert resp_all.code == HTTPStatus.OK
            assert json.loads(resp_all.body)["count"] == 1
            mock_retry.assert_called_once_with(self.vis, None)

        with patch(
            "tns.components.webserver.api.v1.cameras.retry_camera_domains",
            return_value={"retried": ["camera_1"], "missing": []},
        ) as mock_retry:
            for query, automatic in (("", False), ("?automatic=true", True)):
                resp_one = self.fetch_with_auth(
                    f"/api/v1/cameras/camera_1/retry{query}", method="POST", body=""
                )
                assert resp_one.code == HTTPStatus.OK
                mock_retry.assert_called_with(
                    self.vis, ["camera_1"], automatic=automatic
                )

        with patch(
            "tns.components.webserver.api.v1.cameras.retry_camera_domains",
            return_value={"retried": [], "missing": ["ghost_cam"]},
        ):
            resp_404 = self.fetch_with_auth(
                "/api/v1/cameras/ghost_cam/retry", method="POST", body=""
            )
            assert resp_404.code == HTTPStatus.NOT_FOUND
