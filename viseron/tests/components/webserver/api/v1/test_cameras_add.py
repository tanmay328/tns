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
        "Example@123",
    )
    assert url == (
        "rtsp://admin:Example%40123@192.168.11.24:554"
        "/video/live?channel=2&subtype=0"
    )


def test_add_camera_to_config_writes_ffmpeg_nvr_motion_yolo_go2rtc(tmp_path) -> None:
    """Adding a camera writes all sections cleanly and blocks duplicates."""
    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text("# header comment\nffmpeg:\n  camera: {}\n", encoding="utf-8")

    with patch(
        "tns.components.webserver.api.v1.cameras.resolve_onvif_port",
        return_value=8899,
    ) as mock_resolve:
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
                "password": "Example@123",
                "substream_path": "/video/live?channel=2&subtype=1",
                "enable_go2rtc": True,
                "motion_detector": "background_subtractor",
                "enable_yolo": True,
            },
        )
    mock_resolve.assert_called_once_with(
        "192.168.11.24",
        port="auto",
        username="admin",
        password="Example@123",
    )
    assert result["identifier"] == "camera_2"
    assert result["onvif_enabled"] is True
    assert result["onvif_port"] == 8899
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
    assert loaded["detr"]["object_detector"]["model_path"] == "dfine_nano"
    assert loaded["go2rtc"]["streams"]["camera_2"] == [
        "rtsp://admin:Example%40123@192.168.11.24:554/video/live?channel=2&subtype=0"
    ]
    assert loaded["go2rtc"]["streams"]["camera_2__sub"] == [
        "rtsp://admin:Example%40123@192.168.11.24:554/video/live?channel=2&subtype=1"
    ]
    assert loaded["onvif"]["cameras"]["camera_2"] == {
        "port": 8899,
        "username": "admin",
        "password": "Example@123",
    }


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
            "password": "Example@123",
        }
        with tempfile.TemporaryDirectory() as tmp_dir:
            cfg_file = f"{tmp_dir}/config.yaml"
            with (
                patch("tns.components.webserver.api.v1.cameras.CONFIG_PATH", cfg_file),
                patch(
                    "tns.components.webserver.api.v1.cameras.reload_config"
                ) as mock_reload,
                patch(
                    "tns.components.webserver.api.v1.cameras.resolve_onvif_port",
                    return_value=8899,
                ) as mock_resolve,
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
                resp_data = json.loads(resp_ok.body)
                assert resp_data["onvif_enabled"] is True
                assert resp_data["onvif_port"] == 8899
                mock_resolve.assert_called_once()
                mock_reload.assert_called_once()

                resp_dup = self.fetch_with_auth(
                    "/api/v1/cameras",
                    method="POST",
                    body=json.dumps(payload),
                )
                assert resp_dup.code == HTTPStatus.CONFLICT

    def test_post_cameras_onvif_explicit_port_opt_out_and_validation(self) -> None:
        """Supports explicit onvif_port override, enable_onvif=false, and validation."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            cfg_file = f"{tmp_dir}/config.yaml"
            with (
                patch("tns.components.webserver.api.v1.cameras.CONFIG_PATH", cfg_file),
                patch("tns.components.webserver.api.v1.cameras.reload_config"),
            ):
                # Explicit onvif_port=8000 needs no network mocking and persists 8000.
                resp_explicit = self.fetch_with_auth(
                    "/api/v1/cameras",
                    method="POST",
                    body=json.dumps(
                        {
                            "identifier": "cam_explicit",
                            "name": "Explicit Port Cam",
                            "host": "192.168.11.30",
                            "port": 554,
                            "path": "/stream1",
                            "username": "rtsp_user",
                            "password": "rtsp_password",
                            "onvif_port": 8000,
                            "onvif_username": "onvif_admin",
                            "onvif_password": "onvif_password",
                        }
                    ),
                )
                assert resp_explicit.code == HTTPStatus.CREATED
                explicit_data = json.loads(resp_explicit.body)
                assert explicit_data["onvif_enabled"] is True
                assert explicit_data["onvif_port"] == 8000

                # enable_onvif=false skips probing and omits onvif.cameras entry.
                with patch(
                    "tns.components.webserver.api.v1.cameras.resolve_onvif_port"
                ) as mock_resolve:
                    resp_opt_out = self.fetch_with_auth(
                        "/api/v1/cameras",
                        method="POST",
                        body=json.dumps(
                            {
                                "identifier": "cam_no_onvif",
                                "name": "No ONVIF Cam",
                                "host": "192.168.11.31",
                                "port": 554,
                                "path": "/stream1",
                                "enable_onvif": False,
                            }
                        ),
                    )
                assert resp_opt_out.code == HTTPStatus.CREATED
                opt_out_data = json.loads(resp_opt_out.body)
                assert opt_out_data["onvif_enabled"] is False
                assert opt_out_data["onvif_port"] is None
                mock_resolve.assert_not_called()

                # Invalid onvif_port returns 400 Bad Request.
                for bad_port in ("bad_port", 70000, -1, True):
                    resp_bad = self.fetch_with_auth(
                        "/api/v1/cameras",
                        method="POST",
                        body=json.dumps(
                            {
                                "identifier": "cam_bad_port",
                                "name": "Bad Port Cam",
                                "host": "192.168.11.32",
                                "port": 554,
                                "path": "/stream1",
                                "onvif_port": bad_port,
                            }
                        ),
                    )
                    assert resp_bad.code == HTTPStatus.BAD_REQUEST

            with open(cfg_file, encoding="utf-8") as cfg_handle:
                loaded = YAML(typ="safe").load(cfg_handle.read())
            assert loaded["onvif"]["cameras"]["cam_explicit"] == {
                "port": 8000,
                "username": "onvif_admin",
                "password": "onvif_password",
            }
            assert "cam_no_onvif" not in loaded["onvif"]["cameras"]


def test_remove_cameras_prunes_empty_sections(tmp_path) -> None:
    """Removing all cameras prunes empty camera sections so config stays valid."""
    from tns.components.webserver.api.v1.cameras import (  # noqa: PLC0415
        remove_cameras_from_config,
    )

    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        """
ffmpeg:
  camera:
    cam_1:
      name: Cam 1
      host: 192.168.1.10
      port: 554
      path: /s1
nvr:
  cam_1: {}
onvif:
  cameras:
    cam_1:
      port: 80
go2rtc:
  streams:
    cam_1: rtsp://192.168.1.10:554/s1
background_subtractor:
  motion_detector:
    cameras:
      cam_1: {}
storage: {}
""".lstrip(),
        encoding="utf-8",
    )

    removed = remove_cameras_from_config(str(cfg), ["cam_1"])
    assert removed == ["cam_1"]

    loaded = YAML(typ="safe").load(cfg.read_text(encoding="utf-8"))
    assert "ffmpeg" not in loaded
    assert "nvr" not in loaded
    assert "onvif" not in loaded
    assert "background_subtractor" not in loaded
    assert "streams" not in loaded["go2rtc"]
    assert "storage" in loaded


def test_post_cameras_everything_off_defaults_and_credentials_substream(
    tmp_path,
) -> None:
    """Omitting detector/recording leaves Everything Off; credentials substream."""
    from tns.components.webserver.api.v1.cameras import (  # noqa: PLC0415
        _get_camera_credentials,
        _update_camera_credentials,
    )

    cfg_path = tmp_path / "config.yaml"
    with patch(
        "tns.components.webserver.api.v1.cameras.resolve_onvif_port",
        return_value=80,
    ):
        _add_camera_to_config(
            str(cfg_path),
            {
                "identifier": "idle_cam_1",
                "name": "Idle Cam 1",
                "host": "192.168.11.55",
                "port": 554,
                "path": "/stream1",
                "username": "admin",
                "password": "pw",
            },
        )

    loaded = YAML(typ="safe").load(cfg_path.read_text(encoding="utf-8"))
    assert "background_subtractor" not in loaded
    assert "mog2" not in loaded
    assert "detr" not in loaded
    assert loaded["ffmpeg"]["camera"]["idle_cam_1"]["recorder"] == {
        "continuous_recording": False
    }

    details = _get_camera_credentials(str(cfg_path), "idle_cam_1")
    assert details["substream_path"] == ""

    _update_camera_credentials(
        str(cfg_path),
        "idle_cam_1",
        {"substream_path": "Streaming/Channels/102"},
    )
    updated_details = _get_camera_credentials(str(cfg_path), "idle_cam_1")
    assert updated_details["substream_path"] == "/Streaming/Channels/102"

    _update_camera_credentials(str(cfg_path), "idle_cam_1", {"substream_path": ""})
    cleared_details = _get_camera_credentials(str(cfg_path), "idle_cam_1")
    assert cleared_details["substream_path"] == ""


class TestCamerasEverythingOffAndCredentialsAPI(TestAppBaseAuth):
    """HTTP API tests for Everything Off defaults and credentials substream_path."""

    def test_post_cameras_omitted_defaults_and_get_put_credentials_substream(
        self,
    ) -> None:
        """POST /api/v1/cameras defaults Everything Off; credentials substream."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            cfg_file = f"{tmp_dir}/config.yaml"
            with (
                patch("tns.components.webserver.api.v1.cameras.CONFIG_PATH", cfg_file),
                patch("tns.components.webserver.api.v1.cameras.reload_config"),
                patch(
                    "tns.components.webserver.api.v1.cameras.resolve_onvif_port",
                    return_value=80,
                ),
            ):
                resp_add = self.fetch_with_auth(
                    "/api/v1/cameras",
                    method="POST",
                    body=json.dumps(
                        {
                            "identifier": "front_view_only",
                            "name": "Front View Only",
                            "host": "192.168.11.60",
                            "port": 554,
                            "path": "/main",
                        }
                    ),
                )
                assert resp_add.code == HTTPStatus.CREATED

                with open(cfg_file, encoding="utf-8") as cfg_handle:
                    loaded = YAML(typ="safe").load(cfg_handle.read())
                assert "background_subtractor" not in loaded
                assert "mog2" not in loaded
                assert "detr" not in loaded
                assert loaded["ffmpeg"]["camera"]["front_view_only"]["recorder"] == {
                    "continuous_recording": False
                }

                get_before = self.fetch_with_auth(
                    "/api/v1/cameras/front_view_only/credentials",
                    method="GET",
                )
                assert get_before.code == HTTPStatus.OK
                assert json.loads(get_before.body)["substream_path"] == ""

                put_resp = self.fetch_with_auth(
                    "/api/v1/cameras/front_view_only/credentials",
                    method="PUT",
                    body=json.dumps({"substream_path": "/sub/stream2"}),
                )
                assert put_resp.code == HTTPStatus.OK

                get_after = self.fetch_with_auth(
                    "/api/v1/cameras/front_view_only/credentials",
                    method="GET",
                )
                assert get_after.code == HTTPStatus.OK
                assert json.loads(get_after.body)["substream_path"] == "/sub/stream2"

    def test_post_cameras_accepts_onvif_motion_detector(self) -> None:
        """POST /api/v1/cameras accepts motion_detector='onvif' and falls back."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            cfg_file = f"{tmp_dir}/config.yaml"
            with (
                patch("tns.components.webserver.api.v1.cameras.CONFIG_PATH", cfg_file),
                patch("tns.components.webserver.api.v1.cameras.reload_config"),
                patch(
                    "tns.components.webserver.api.v1.cameras.resolve_onvif_port",
                    return_value=80,
                ),
            ):
                resp_onvif = self.fetch_with_auth(
                    "/api/v1/cameras",
                    method="POST",
                    body=json.dumps(
                        {
                            "identifier": "cam_onvif_md",
                            "name": "ONVIF Motion Cam",
                            "host": "192.168.11.61",
                            "port": 554,
                            "path": "/main",
                            "enable_onvif": True,
                            "motion_detector": "onvif",
                            "trigger_motion_recording": True,
                        }
                    ),
                )
                assert resp_onvif.code == HTTPStatus.CREATED

                resp_fallback = self.fetch_with_auth(
                    "/api/v1/cameras",
                    method="POST",
                    body=json.dumps(
                        {
                            "identifier": "cam_non_onvif_md",
                            "name": "RTSP Only Cam",
                            "host": "192.168.11.62",
                            "port": 554,
                            "path": "/main",
                            "enable_onvif": False,
                            "motion_detector": "onvif",
                            "trigger_motion_recording": True,
                        }
                    ),
                )
                assert resp_fallback.code == HTTPStatus.CREATED

            with open(cfg_file, encoding="utf-8") as cfg_handle:
                loaded = YAML(typ="safe").load(cfg_handle.read())

            assert "cam_onvif_md" in loaded["onvif"]["motion_detector"]["cameras"]
            assert "cam_non_onvif_md" in loaded["mog2"]["motion_detector"]["cameras"]
