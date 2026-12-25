"""Tests for /api/v1/cameras/devices (NVR/DVR -> channels tree)."""

from __future__ import annotations

import json
import tempfile
from http import HTTPStatus
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, PropertyMock, patch

import pytest
from ruamel.yaml import YAML

from tests.components.webserver.common import TestAppBaseAuth
from tns import TNS
from tns.components.storage import Storage
from tns.components.storage.const import COMPONENT as STORAGE_COMPONENT
from tns.components.webserver.auth import Role, User

if TYPE_CHECKING:
    from collections.abc import Iterator

    from tornado.httpclient import HTTPResponse

NVR_HOST = "192.0.2.10"
MODULE = "tns.components.webserver.api.v1.cameras"

CONFIG = f"""\
ffmpeg:
  camera:
    nvr_ch1:
      name: NVR ch 1
      host: {NVR_HOST}
      port: 554
      path: /ch1
      username: admin
      password: old
    nvr_ch2:
      name: NVR ch 2
      host: {NVR_HOST}
      port: 554
      path: /ch2
      username: admin
      password: old
"""


@pytest.fixture(autouse=True)
def mock_storage_for_devices_api() -> Iterator[None]:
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


class TestCameraDevicesAPI(TestAppBaseAuth):
    """HTTP tests for the device tree and one-shot device credentials."""

    def _fetch_as_role(self, role: Role, path: str, **kwargs: Any) -> HTTPResponse:
        user = User(
            name=f"User {role.value}",
            username=f"user_{role.value}",
            password="pw",
            role=role,
        )
        with (
            patch(
                "tns.components.webserver.request_handler.TNSRequestHandler.current_user",
                new_callable=PropertyMock,
                return_value=user,
            ),
            patch(
                "tns.components.webserver.request_handler.TNSRequestHandler.validate_access_token",
                return_value=True,
            ),
        ):
            return self.fetch_with_auth(path, **kwargs)

    def test_devices_empty_on_clean_install(self) -> None:
        """No cameras -> empty device list, not an error."""
        resp = self.fetch_with_auth("/api/v1/cameras/devices", method="GET")
        assert resp.code == HTTPStatus.OK
        assert json.loads(resp.body) == {"devices": []}

    def test_device_credentials_rbac_and_validation(self) -> None:
        """Only admins may change device credentials; host is required."""
        path = "/api/v1/cameras/devices/credentials"
        body = json.dumps({"host": NVR_HOST, "password": "x"})
        assert self.fetch(path, method="PUT", body=body).code == (
            HTTPStatus.UNAUTHORIZED
        )
        for non_admin in (Role.READ, Role.WRITE):
            resp = self._fetch_as_role(non_admin, path, method="PUT", body=body)
            assert resp.code == HTTPStatus.FORBIDDEN
        resp_bad = self.fetch_with_auth(
            path, method="PUT", body=json.dumps({"password": "x"})
        )
        assert resp_bad.code == HTTPStatus.BAD_REQUEST

    def test_device_credentials_unknown_host_404(self) -> None:
        """A host with no channels is a 404 and config is untouched."""
        with patch(f"{MODULE}.collect_camera_hosts", return_value={}):
            resp = self.fetch_with_auth(
                "/api/v1/cameras/devices/credentials",
                method="PUT",
                body=json.dumps({"host": NVR_HOST, "password": "x"}),
            )
        assert resp.code == HTTPStatus.NOT_FOUND

    def test_device_credentials_updates_every_channel(self) -> None:
        """One request rewrites all channels on the host and reloads once."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            cfg_file = f"{tmp_dir}/config.yaml"
            with open(cfg_file, "w", encoding="utf-8") as handle:
                handle.write(CONFIG)
            with (
                patch(f"{MODULE}.CONFIG_PATH", cfg_file),
                patch(f"{MODULE}.reload_config") as mock_reload,
                patch(
                    f"{MODULE}.collect_camera_hosts",
                    return_value={
                        "nvr_ch1": NVR_HOST,
                        "nvr_ch2": NVR_HOST,
                        "elsewhere": "198.51.100.7",
                    },
                ),
            ):
                resp = self.fetch_with_auth(
                    "/api/v1/cameras/devices/credentials",
                    method="PUT",
                    body=json.dumps(
                        {"host": NVR_HOST.upper(), "username": "svc", "password": "new"}
                    ),
                )
                assert resp.code == HTTPStatus.OK
                payload = json.loads(resp.body)
                assert payload["updated"] == ["nvr_ch1", "nvr_ch2"]
                assert payload["missing"] == []
                assert mock_reload.call_count == 1
                with open(cfg_file, encoding="utf-8") as handle:
                    loaded = YAML(typ="safe").load(handle.read())
            for cam_id in ("nvr_ch1", "nvr_ch2"):
                assert loaded["ffmpeg"]["camera"][cam_id]["username"] == "svc"
                assert loaded["ffmpeg"]["camera"][cam_id]["password"] == "new"
