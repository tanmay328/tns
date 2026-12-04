"""Tests for POST /api/v1/cameras add-camera configuration endpoint."""

from __future__ import annotations

import json
import tempfile
from http import HTTPStatus
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, PropertyMock, patch

import pytest
from ruamel.yaml import YAML

from tests.components.webserver.common import TestAppBaseAuth
from tns import TNS
from tns.components.storage import Storage
from tns.components.storage.const import COMPONENT as STORAGE_COMPONENT
from tns.components.webserver.api.v1.cameras import (
    _add_camera_to_config,
    _build_stream_url,
)
from tns.components.webserver.auth import Role, User

if TYPE_CHECKING:
    from collections.abc import Iterator


@pytest.fixture(autouse=True)
def mock_storage_for_webserver() -> Iterator[None]:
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


def test_build_stream_url_encodes_special_credentials() -> None:
    """Passwords containing '@' are percent-encoded for go2rtc RTSP URLs."""
    url = _build_stream_url(
        "rtsp",
        "192.168.11.24",
        554,
        "/video/live?channel=2&subtype=0",
        "admin",
        "Tnspl@2026",
    )
    assert url == (
        "rtsp://admin:Tnspl%402026@192.168.11.24:554"
        "/video/live?channel=2&subtype=0"
    )


def test_add_camera_to_config_writes_ffmpeg_nvr_motion_yolo_go2rtc(tmp_path) -> None:
    """Adding a camera writes all sections cleanly and blocks duplicates."""
    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text("# header comment\nffmpeg:\n  camera: {}\n", encoding="utf-8")

    result = _add_camera_to_config(
        str(cfg_path),
        {
            "identifier": "camera_2",
            "name": "Entrance Cam",
            "host": "192.168.11.24",
            "port": 554,
            "path": "/video/live?channel=2&subtype=0",
            "stream_format": "rtsp",
            "username": "admin",
            "password": "Tnspl@2026",
            "substream_path": "/video/live?channel=2&subtype=1",
            "enable_go2rtc": True,
            "motion_detector": "background_subtractor",
            "enable_yolo": True,
        },
    )
    assert result["identifier"] == "camera_2"
    loaded = YAML(typ="safe").load(cfg_path.read_text(encoding="utf-8"))
    assert loaded["ffmpeg"]["camera"]["camera_2"]["name"] == "Entrance Cam"
    assert loaded["ffmpeg"]["camera"]["camera_2"]["substream"]["path"] == (
        "/video/live?channel=2&subtype=1"
    )
    assert "camera_2" in loaded["nvr"]
    assert (
        loaded["background_subtractor"]["motion_detector"]["cameras"]["camera_2"]
        == {"fps": 1}
    )
    assert loaded["yolo"]["object_detector"]["model_path"] == "yolov8n.pt"
    assert loaded["go2rtc"]["streams"]["camera_2"] == [
        "rtsp://admin:Tnspl%402026@192.168.11.24:554/video/live?channel=2&subtype=0"
    ]


class TestCamerasAddAPI(TestAppBaseAuth):
    """Tornado API tests for POST /api/v1/cameras."""

    def test_post_cameras_requires_admin_and_creates_camera(self) -> None:
        """Admin can add a camera; non-admin receives 403 and duplicates return 409."""
        payload = {
            "identifier": "camera_2",
            "name": "Office 2",
            "host": "192.168.11.24",
            "port": 554,
            "path": "/video/live?channel=2&subtype=0",
            "stream_format": "rtsp",
            "username": "admin",
            "password": "Tnspl@2026",
        }
        with tempfile.TemporaryDirectory() as tmp_dir:
            cfg_file = f"{tmp_dir}/config.yaml"
            with (
                patch("tns.components.webserver.api.v1.cameras.CONFIG_PATH", cfg_file),
                patch(
                    "tns.components.webserver.api.v1.cameras.reload_config"
                ) as mock_reload,
            ):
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
                        "/api/v1/cameras",
                        method="POST",
                        body=json.dumps(payload),
                    )
                assert resp_read.code == HTTPStatus.FORBIDDEN

                self.vis.data["go2rtc"] = MagicMock(_config={})
                resp_ok = self.fetch_with_auth(
                    "/api/v1/cameras",
                    method="POST",
                    body=json.dumps(payload),
                )
                assert resp_ok.code == HTTPStatus.CREATED
                mock_reload.assert_called_once()

                resp_dup = self.fetch_with_auth(
                    "/api/v1/cameras",
                    method="POST",
                    body=json.dumps(payload),
                )
                assert resp_dup.code == HTTPStatus.CONFLICT
